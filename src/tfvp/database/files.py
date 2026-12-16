"""Downloaded files: what an entry needs, the background download stream, and deleting inputs."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import islice
from pathlib import Path

from tfvp.download.runner import Fetch, SharedDownloader, download_type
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
        """The row file types read from: the entry's columns and its attribute values."""
        return {**(entry.get("values") or {}), **entry}

    def _since(self, entry: dict) -> float:
        """The time after which a file can belong to the entry's current revision: the day after its date."""
        revised = entry["revision_date"] or entry["release_date"] or "1970-01-01"
        return (datetime.fromisoformat(revised).replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp()

    def _skip(self, entry: dict) -> Callable[[Path], bool]:
        """What ``Fetch`` skips for an entry: files on disk that are up to date.

        Up to date: recorded as downloaded for the entry's current revision,
        or not recorded at all and newer than the revision (a complete file
        left by an interrupted run: downloads are renamed into place only
        when complete). Read here, in the caller's thread, so the download
        threads never touch the database.
        """
        records, since = self.store.files(entry["id"]), self._since(entry)

        def skip(path: Path) -> bool:
            if not path.is_file():
                return False
            record = records.get(path.name)
            if record is None:
                return path.stat().st_mtime >= since
            return record["status"] == "ok" and same_model(record["revision"], entry["version"])

        return skip

    def _adopt_files(self, entry: dict, file_types: Sequence[str]) -> int:
        """Record files on disk that the database does not know, as each file type's ``find`` sees them.

        For validating without downloading: files put in the folder by hand,
        or left by an interrupted run. Only files newer than the day after
        the current revision's date are adopted, so they cannot belong to an
        older revision.

        Returns:
            Number of files recorded.
        """
        if not entry["path"]:
            return 0
        directory = self.data_root / entry["path"]
        if not directory.is_dir():
            return 0
        records, since, adopted = self.store.files(entry["id"]), self._since(entry), 0
        for name, file_type in self._entry_file_types(file_types).items():
            for path in file_type.find(directory, entry["id"]):
                if path.name not in records and path.stat().st_mtime >= since:
                    self.store.set_file(entry["id"], path.name, name, status="ok", revision=entry["version"],
                                        size=path.stat().st_size)
                    records[path.name] = {}
                    adopted += 1
        return adopted

    def _pending_files(self, entry: dict, file_types: Sequence[str], refetch_deleted: bool) -> list[str]:
        """The file types to download for an entry, as the ``download`` table says.

        A file type is needed if it has no record for the entry's current
        revision, failed, or one of the files it gave is gone: deleted by
        hand, or (``keep_files=False``) by tfvp and ``refetch_deleted``.
        """
        downloads, records = self.store.downloads(entry["id"]), self.store.files(entry["id"])
        directory = self.data_root / entry["path"]
        pending = []
        for name in file_types:
            record = downloads.get(name)
            if record is None or not same_model(record["entry_version"], entry["version"]) \
                    or record["status"].startswith("error"):
                pending.append(name)
                continue
            for file_name in record["files"]:
                if (directory / file_name).is_file():
                    continue
                if (records.get(file_name) or {}).get("status") != "deleted" or refetch_deleted:
                    pending.append(name)
                    break
        return pending

    def _files_ready(self, entry: dict) -> bool:
        """Whether the entry's downloads for its current revision finished (none failed or deleted)."""
        current = [r for r in self.store.files(entry["id"]).values() if same_model(r["revision"], entry["version"])]
        directory = self.data_root / entry["path"]
        return bool(current) and all(
            r["status"] == "unavailable" or (r["status"] == "ok" and (directory / r["name"]).is_file())
            for r in current)

    def _record_downloads(self, entry: dict, outcomes: dict[str, dict], transient: bool) -> list[dict]:
        """Record what ``download_type`` gave for each file type, and each file it fetched.

        Returns:
            The files fetched or made in this run (not those already there).
        """
        records = self.store.files(entry["id"])
        new = []
        for name, outcome in outcomes.items():
            self.store.set_download(entry["id"], name, entry_version=entry["version"], status=outcome["status"],
                                    files=outcome["files"])
            for result in outcome["fetched"]:
                if result["skipped"] and result["file_name"] in records:
                    continue  # already recorded; keeps its transient flag
                self.store.set_file(entry["id"], result["file_name"], result["file_type"], status=result["status"],
                                    revision=entry["version"], url=result["url"], size=result["size"],
                                    transient=transient and not result["skipped"], error=result["error"])
                if not result["skipped"]:
                    new.append(result)
        return new

    def _download_stream(self, work: list[tuple[dict, Sequence[str]]], connections: int,
                         ahead: int) -> Iterator[tuple[dict, dict[str, dict]]]:
        """Download in background threads and yield ``(entry, outcomes)`` in order, to the caller's thread.

        Each (entry, file type) runs ``download_type`` in a pool of
        ``connections`` threads; their ``fetch`` share one ``Downloader`` in
        a background event loop, so this works whether or not the caller
        runs an event loop (as Jupyter does). The database is only touched by
        the caller.

        Args:
            work: ``(entry, names of the file types to download)`` (see ``_pending_files``).
            connections: Concurrent downloads.
            ahead: How many entries to download ahead of the one the caller is at.

        Yields:
            ``(entry, {file type: download_type outcome})``.
        """
        if not work:
            return
        with SharedDownloader(lambda: self._downloader(connections=connections)) as shared:
            pool = ThreadPoolExecutor(max(connections, 1), thread_name_prefix="tfvp-download")
            try:
                started: deque = deque()
                remaining = iter(work)

                def start(entry, names):
                    folder, row, skip, claims = (self.data_root / entry["path"], self._row(entry),
                                                 self._skip(entry), {})
                    return entry, {name: pool.submit(download_type, self.file_types[name], row,
                                                     Fetch(folder, get=shared.get, skip=skip, claims=claims,
                                                           file_type=name), folder)
                                   for name in names}

                for item in islice(remaining, max(ahead, 0) + 1):
                    started.append(start(*item))
                while started:
                    entry, futures = started.popleft()
                    outcomes = {name: future.result() for name, future in futures.items()}
                    item = next(remaining, None)
                    if item is not None:
                        started.append(start(*item))
                    yield entry, outcomes
            finally:
                pool.shutdown(wait=True, cancel_futures=True)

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

