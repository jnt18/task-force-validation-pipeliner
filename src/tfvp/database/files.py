"""Downloaded files: what an entry needs, the background download stream, and deleting inputs."""

from __future__ import annotations

import asyncio
import queue
import threading
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta, timezone

from tfvp.download.runner import download_entry, plan_entry
from tfvp.rcsb import same_model


class FilesMixin:
    """The download stage (``download``, and ``update``)."""

    def _entry_file_types(self, file_types: Sequence[str]) -> dict:
        """``{name: FileType}`` for the names given.

        Raises:
            ValueError: For a file type the database does not have.
        """
        unknown = [kind for kind in file_types if kind not in self.file_types]
        if unknown:
            raise ValueError(f"Unknown file type(s) {unknown}; this database has {list(self.file_types)} "
                             f"(add your own with tfvp.Database(..., file_types=[UrlFile(name, url)]))")
        return {kind: self.file_types[kind] for kind in file_types}

    @staticmethod
    def _row(entry: dict) -> dict:
        """The row file types plan from: the entry's columns and its attribute values."""
        return {**(entry.get("values") or {}), **entry}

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
        adopted = 0
        for specs in plan_entry(self._entry_file_types(file_types), self._row(entry)):
            if any(s.file_name in records for s in specs):
                continue
            paths = [directory / s.file_name for s in specs]
            if all(p.is_file() and p.stat().st_mtime >= since for p in paths):
                for spec, path in zip(specs, paths):
                    self.store.set_file(entry["id"], spec.file_name, spec.file_type, status="ok", revision=entry["version"],
                                        url=spec.url, size=path.stat().st_size)
                adopted += 1
        return adopted

    def _pending_files(self, entry: dict, file_types: Sequence[str], refetch_deleted: bool) -> set[str]:
        """The names of the files ``download_entry`` should fetch for an entry (by groups: see ``plan_entry``).

        A file is needed if it has no record for the entry's current
        revision, failed, was recorded but is gone, or was deleted
        (``keep_files=False``) and ``refetch_deleted``.
        """
        self._adopt_files(entry, file_types)
        records = self.store.files(entry["id"])
        directory = self.data_root / entry["path"]

        def needed(spec):
            record = records.get(spec.file_name)
            if record is None or not same_model(record["revision"], entry["version"]) or record["status"] == "error":
                return True
            if record["status"] == "ok":
                return not (directory / spec.file_name).is_file()
            return record["status"] == "deleted" and refetch_deleted

        groups = plan_entry(self._entry_file_types(file_types), self._row(entry), needed)
        return {spec.file_name for group in groups for spec in group}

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
            self.store.set_file(entry["id"], spec.file_name, spec.file_type, status=result["status"],
                                revision=entry["version"], url=spec.url, size=result["size"],
                                transient=transient, error=result["error"])

    def _download_stream(self, work: list[tuple[dict, Sequence[str], set[str]]], connections: int,
                         ahead: int) -> Iterator[tuple[dict, list[dict]]]:
        """Download in a background thread and yield ``(entry, results)`` to the caller's thread.

        The downloads run in their own thread and event loop, so this works
        whether or not the caller already runs an event loop (as Jupyter
        does). The database is only touched by the caller.

        Args:
            work: ``(entry, file types, names of the files to fetch)`` (see ``_pending_files``).
            connections: Concurrent downloads.
            ahead: 0 to download all entries concurrently and yield them as they
                finish; ``n > 0`` to download one entry at a time, in order,
                at most ``n`` entries ahead of the caller.

        Yields:
            ``(entry, results)`` with ``download_entry`` results.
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
                async def one(entry, file_types, names):
                    results = await download_entry(self._entry_file_types(file_types), self._row(entry),
                                                   self.data_root / entry["path"], downloader,
                                                   needed=lambda spec: spec.file_name in names)
                    return entry, results

                if ahead:
                    for item in work:
                        if stop.is_set():
                            return
                        put(await one(*item))
                else:
                    for finished in asyncio.as_completed([one(*item) for item in work]):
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

