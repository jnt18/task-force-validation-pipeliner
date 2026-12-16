"""Downloaded files: what an entry needs, the background download stream, and deleting inputs."""

from __future__ import annotations

import asyncio
import queue
import threading
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta, timezone

from dataclasses import replace

from tfvp.fetch import FileSpec, fetch_group
from tfvp.rcsb import same_model


class FilesMixin:
    """The download stage (``download``, and ``update``)."""

    def _plan_files(self, entry: dict, file_types: Sequence[str]) -> list[FileSpec]:
        """What to download for an entry: the ``downloads`` of each wanted file type (see ``tfvp.filetypes``).

        File types see the entry's columns and its attribute values
        (``entry["values"]``); a file two types name is fetched once.

        Raises:
            ValueError: For a file type the database does not have.
        """
        unknown = [kind for kind in file_types if kind not in self.file_types]
        if unknown:
            raise ValueError(f"Unknown file type(s) {unknown}; this database has {list(self.file_types)} "
                             f"(add your own with tfvp.Database(..., file_types={{name: UrlFile(...)}}))")
        row = {**(entry.get("values") or {}), **entry}
        specs: dict[str, FileSpec] = {}
        for kind in file_types:
            for spec in self.file_types[kind].downloads(row):
                specs.setdefault(spec.name, replace(spec, file_type=spec.file_type or kind))
        return list(specs.values())

    def _adopt_files(self, entry: dict, file_types: Sequence[str]) -> int:
        """Record complete files on disk that the database does not know (e.g. after an interrupted run).

        Downloads are renamed into place only when complete, so a file under
        its final name is whole. Only files without any record are adopted,
        and only if they are newer than the day after the current revision's
        date, so they cannot belong to an older revision; anything else is
        downloaded again.

        Returns:
            Number of file groups recorded.
        """
        if not entry["path"]:
            return 0
        directory = self.data_root / entry["path"]
        if not directory.is_dir():
            return 0
        revised = entry["revision_date"] or entry["release_date"] or "1970-01-01"
        since = (datetime.fromisoformat(revised).replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp()
        records = self.store.files(entry["id"])
        groups: dict[str, list[FileSpec]] = {}
        for spec in self._plan_files(entry, file_types):
            groups.setdefault(spec.group or spec.name, []).append(spec)
        adopted = 0
        for specs in groups.values():
            if any(s.name in records for s in specs):
                continue
            paths = [directory / s.name for s in specs]
            if all(p.is_file() and p.stat().st_mtime >= since for p in paths):
                for spec, path in zip(specs, paths):
                    self.store.set_file(entry["id"], spec.name, spec.file_type, status="ok", revision=entry["version"],
                                        url=spec.url, size=path.stat().st_size)
                adopted += 1
        return adopted

    def _pending_groups(self, entry: dict, file_types: Sequence[str], refetch_deleted: bool) -> list[list[FileSpec]]:
        self._adopt_files(entry, file_types)
        records = self.store.files(entry["id"])
        directory = self.data_root / entry["path"]
        groups: dict[str, list[FileSpec]] = {}
        for spec in self._plan_files(entry, file_types):
            groups.setdefault(spec.group or spec.name, []).append(spec)

        def needed(spec):
            record = records.get(spec.name)
            if record is None or not same_model(record["revision"], entry["version"]) or record["status"] == "error":
                return True
            if record["status"] == "ok":
                return not (directory / spec.name).is_file()
            return record["status"] == "deleted" and refetch_deleted

        return [specs for specs in groups.values() if any(needed(s) for s in specs)]

    def _files_ready(self, entry: dict) -> bool:
        """Whether the entry's downloads for its current revision finished (none failed or deleted)."""
        current = [r for r in self.store.files(entry["id"]).values() if same_model(r["revision"], entry["version"])]
        directory = self.data_root / entry["path"]
        return bool(current) and all(
            r["status"] == "unavailable" or (r["status"] == "ok" and (directory / r["name"]).is_file())
            for r in current)

    def _record_fetch(self, entry: dict, results: list[dict], transient: bool) -> None:
        for result in results:
            spec = result["spec"]
            self.store.set_file(entry["id"], spec.name, spec.file_type, status=result["status"],
                                revision=entry["version"], url=spec.url, size=result["size"],
                                transient=transient, error=result["error"])

    def _download_stream(self, work: list[tuple[dict, list]], connections: int,
                         ahead: int) -> Iterator[tuple[dict, list[dict]]]:
        """Download in a background thread and yield ``(entry, results)`` to the caller's thread.

        The downloads run in their own thread and event loop, so this works
        whether or not the caller already runs an event loop (as Jupyter
        does). The database is only touched by the caller.

        Args:
            work: ``(entry, file groups)`` pairs.
            connections: Concurrent downloads.
            ahead: 0 to download all entries concurrently and yield them as they
                finish; ``n > 0`` to download one entry at a time, in order,
                at most ``n`` entries ahead of the caller.

        Yields:
            ``(entry, results)`` with ``fetch_group`` results.
        """
        if not work:
            return
        handoff: queue.Queue = queue.Queue(maxsize=ahead)
        stop = threading.Event()

        def put(item) -> None:
            while not stop.is_set():
                try:
                    handoff.put(item, timeout=0.2)
                    return
                except queue.Full:
                    continue

        async def download():
            async with self._downloader(connections=connections) as downloader:
                async def one(entry, groups):
                    directory = self.data_root / entry["path"]
                    found = await asyncio.gather(*(fetch_group(downloader, directory, g) for g in groups))
                    return entry, [result for group in found for result in group]

                if ahead:
                    for entry, groups in work:
                        if stop.is_set():
                            return
                        put(await one(entry, groups))
                else:
                    for finished in asyncio.as_completed([one(entry, groups) for entry, groups in work]):
                        if stop.is_set():
                            return
                        put(await finished)

        def run() -> None:
            try:
                asyncio.run(download())
            except BaseException as exc:  # noqa: BLE001 - re-raised in the caller's thread
                put(exc)
            finally:
                put(None)

        thread = threading.Thread(target=run, name="tfvp-download", daemon=True)
        thread.start()
        try:
            while (item := handoff.get()) is not None:
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            stop.set()
            thread.join(timeout=5)


    def _delete_transient(self, entry: dict) -> int:
        directory = self.data_root / entry["path"]
        deleted = 0
        for name, record in self.store.files(entry["id"]).items():
            if record["transient"] and record["status"] == "ok":
                (directory / name).unlink(missing_ok=True)
                self.store.set_file(entry["id"], name, record["kind"], status="deleted",
                                    revision=record["revision"], url=record["url"], size=record["size"],
                                    transient=True)
                deleted += 1
        return deleted

