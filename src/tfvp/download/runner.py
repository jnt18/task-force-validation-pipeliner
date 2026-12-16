"""Downloading an entry's files: the download counterpart of ``tfvp.validate.runner`` and ``tfvp.search.runner``.

A file type's ``download`` names what it reads, as a validator's ``run``
does. ``arguments`` fills its parameters from the entry's row:

=================== ===================================================================
Parameter           Value
=================== ===================================================================
a column name       The entry's value: ``id``, ``method``, ``version``, ``emdb_ids``,
                    ``has_experimental_data``, ... and its attribute values (an
                    entity-level attribute as the list of its entities' values)
``**columns``       All of them (``UrlFile``, whose templates may use any)
``fetch``           A ``Fetch`` into the entry folder
``folder``          The entry folder
=================== ===================================================================

``fetch(url, file_name)`` downloads one file and returns its path, or
``None`` if the server has no such file. On its own it writes straight
into its folder, skipping files already there; the database gives one
that skips files it has up to date, fetches a file two types ask for
once, records every file, and shares one ``Downloader`` (its connection
limit and retries) between all entries.

``download_type`` runs one file type for one entry and never raises (the
counterpart of ``validate_step``); ``download_entry`` runs several for one
entry, its row fetched from RCSB, without a database (the counterpart of
``validate_entry`` and ``compute_attributes``). The HTTP part is
``tfvp.download.downloader``.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from tfvp.download.downloader import NotAvailable

if TYPE_CHECKING:
    from tfvp.download.filetypes import FileType

logger = logging.getLogger("tfvp.download")

SERVICES = ("fetch", "folder")


def _standalone_get(url: str, dest: Path, gunzip: bool) -> int:
    """Download one file with a downloader of its own, in a thread with its own event loop (works in Jupyter)."""
    from tfvp.download.downloader import Downloader

    async def get():
        async with Downloader(connections=4) as downloader:
            return await downloader.get(url, dest, gunzip)

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, get()).result()


class SharedDownloader:
    """One ``Downloader`` in a background event loop, for ``Fetch`` objects in many threads.

    Args:
        make: Creates the downloader, e.g. ``lambda: Downloader(connections=20)``.
    """

    def __init__(self, make: Callable):
        self._make = make
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="tfvp-download", daemon=True)

    def __enter__(self) -> SharedDownloader:
        self._thread.start()
        self._downloader = self._make()
        asyncio.run_coroutine_threadsafe(self._downloader.__aenter__(), self._loop).result()
        return self

    def __exit__(self, *exc) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self._downloader.__aexit__(*exc), self._loop).result()
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._loop.close()

    def get(self, url: str, dest: Path, gunzip: bool) -> int:
        """``Downloader.get``, from any thread: blocks until the file is written."""
        return asyncio.run_coroutine_threadsafe(self._downloader.get(url, dest, gunzip), self._loop).result()


class Fetch:
    """What a file type's ``download`` gets as ``fetch``: downloads URLs into one folder.

    ``Fetch("5rvt")`` is what a file type uses on its own. The database
    makes one per entry and file type, sharing ``get``, ``skip`` and
    ``claims``.

    Args:
        folder: The entry folder; created when the first file is fetched.
        get: ``get(url, dest, gunzip) -> bytes written``; default: a
            downloader of its own for each file.
        skip: ``skip(path) -> bool``: whether a file is already there and up
            to date; default: whether the file exists.
        claims: Files being fetched for the entry, shared by its file types,
            so a file two types ask for is fetched once.
        file_type: The name the fetched files are recorded under.

    Attributes:
        results: One dict per file this ``Fetch`` fetched: ``file_name``,
            ``url``, ``file_type``, ``status`` (``ok``, ``unavailable`` or
            ``error``), ``size``, ``error`` and ``skipped`` (already there).
    """

    def __init__(self, folder, *, get: Callable | None = None, skip: Callable[[Path], bool] | None = None,
                 claims: dict | None = None, file_type: str = ""):
        self.folder = Path(folder)
        self._get = get or _standalone_get
        self._skip = skip or (lambda path: path.is_file())
        self.claims = claims if claims is not None else {}
        self.file_type = file_type
        self.results: list[dict] = []

    _lock = threading.Lock()  # guards every Fetch's claims; held only to look up or add a claim

    def as_type(self, file_type: str) -> Fetch:
        """The same ``Fetch``, recording files under another file type (``Mtz`` fetches an ``sf_cif`` file)."""
        clone = copy.copy(self)  # shares the folder, claims and results
        clone.file_type = file_type
        return clone

    def __call__(self, url: str, file_name: str | None = None, gunzip: bool | None = None) -> Path | None:
        """Download ``url`` into the folder.

        Args:
            url: Where the file is.
            file_name: Its name in the folder; default: the URL's last part, without ``.gz``.
            gunzip: Whether the server sends gzip data to decompress; default: for ``.gz`` URLs.

        Returns:
            The file's path, or ``None`` if the server has no such file (HTTP 404).

        Raises:
            RuntimeError: If the download failed (after retries).
        """
        file_name = file_name or url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".gz")
        gunzip = url.endswith(".gz") if gunzip is None else gunzip
        path = self.folder / file_name
        with self._lock:
            claim = self.claims.get(file_name)
            mine = claim is None
            if mine:
                claim = self.claims[file_name] = Future()
        if mine:
            result = {"file_name": file_name, "url": url, "file_type": self.file_type, "size": None,
                      "error": None, "skipped": False}
            try:
                if self._skip(path):
                    result.update(status="ok", size=path.stat().st_size, skipped=True)
                else:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    result.update(status="ok", size=self._get(url, path, gunzip))
            except NotAvailable:
                result["status"] = "unavailable"
            except Exception as exc:  # noqa: BLE001 - recorded, then raised for the file type
                logger.warning("Could not fetch %s: %s", file_name, exc)
                result.update(status="error", error=str(exc)[:500])
            self.results.append(result)
            claim.set_result(result)
        result = claim.result()
        if result["status"] == "error":
            raise RuntimeError(f"Could not fetch {file_name}: {result['error']}")
        return path if result["status"] == "ok" else None


def parameters(file_type: FileType) -> dict[str, inspect.Parameter]:
    """The inputs a file type's ``download`` reads, by name (without ``**columns``)."""
    return {name: p for name, p in inspect.signature(file_type.download).parameters.items()
            if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)}


def takes_all_columns(file_type: FileType) -> bool:
    """Whether ``download`` takes ``**columns``: every column of the entry."""
    return any(p.kind == p.VAR_KEYWORD for p in inspect.signature(file_type.download).parameters.values())


def check_parameters(name: str, file_type: FileType, columns: Sequence[str]) -> None:
    """Raise ``ValueError`` if a file type's ``download`` takes something the database cannot give.

    Args:
        name: The file type's name.
        file_type: The file type.
        columns: The entry columns and attributes there are.
    """
    known = set(columns) | set(SERVICES)
    for parameter in parameters(file_type):
        if parameter not in known:
            raise ValueError(f"File type {name!r}: download takes {parameter!r}, which the database cannot give. "
                             f"Parameters are fetch, folder, or a column of the entries table or an attribute "
                             f"({', '.join(sorted(columns))})")


def arguments(file_type: FileType, row: Mapping, fetch: Fetch, folder: Path) -> dict:
    """The arguments of ``download`` for an entry: its columns by name, ``fetch`` and ``folder``.

    A column the entry has no value for is ``None`` (or the parameter's default).
    """
    services = {"fetch": fetch, "folder": folder}
    values = ({k: v for k, v in row.items() if k not in SERVICES} if takes_all_columns(file_type) else {})
    for name, parameter in parameters(file_type).items():
        if name in services:
            values[name] = services[name]
        elif name in row:
            values[name] = row[name]
        elif parameter.default is parameter.empty:
            values[name] = None
    return values


def download_type(file_type: FileType, row: Mapping, fetch: Fetch, folder: Path) -> dict:
    """Run one file type's ``download`` for one entry: the counterpart of ``validate_step``. Never raises.

    Args:
        file_type: The file type.
        row: The entry's columns and attribute values.
        fetch: The ``Fetch`` it gets.
        folder: The entry folder.

    Returns:
        ``{"status", "reason", "result", "fetched"}``: ``status`` is ``ok``
        (it gave files), ``not_applicable`` (none, nothing asked for),
        ``unavailable`` (none, the server had none) or ``error``; ``reason``
        says why, for ``not_applicable`` and ``error`` (else ``None``);
        ``result`` the names of the files it gave; ``fetched`` the results
        of its ``fetch``, plus files it made itself (an MTZ from structure
        factors).
    """
    from tfvp.validate.base import NotApplicable

    try:
        paths = list(file_type.download(**arguments(file_type, row, fetch, Path(folder))) or [])
    except NotApplicable as exc:
        return {"status": "not_applicable", "reason": str(exc) or None, "result": [], "fetched": list(fetch.results)}
    except Exception as exc:  # noqa: BLE001 - recorded and retried on the next run
        return {"status": "error", "reason": str(exc)[:500] or None, "result": [], "fetched": list(fetch.results)}
    fetched = list(fetch.results)
    for path in paths:  # files it made itself
        if path.name not in fetch.claims and path.is_file():
            fetched.append({"file_name": path.name, "url": None, "file_type": fetch.file_type, "status": "ok",
                            "size": path.stat().st_size, "error": None, "skipped": False})
    if paths:
        status = "ok"
    elif any(r["status"] == "unavailable" for r in fetch.results):
        status = "unavailable"
    else:
        status = "not_applicable"
    return {"status": status, "reason": None, "result": [p.name for p in paths], "fetched": fetched}


def download_entry(file_types: Sequence[FileType | str], entry: str | Mapping, folder):
    """Download several file types of one entry into a folder, without a database.

    The counterpart of ``compute_attributes`` and ``validate_entry``. The
    file types run at the same time; a file two of them ask for (the
    ``-sf.cif`` of ``sf_cif`` and ``mtz``) is fetched once, and files
    already in the folder are kept.

    Args:
        file_types: The file types: built-in ones by name (``"cif"``) or
            objects.
        entry: The entry's ID, whose row (``method``, ``emdb_ids``, ...) is
            fetched from RCSB; or the row itself, with ``id`` and what the
            types read.
        folder: The folder to download into.

    Returns:
        A DataFrame with a row per file type: ``file_type``, ``status``
        (``ok``, ``not_applicable``, ``unavailable`` or ``error``),
        ``reason`` and ``result`` (its files).

    Raises:
        ValueError: If RCSB does not know the entry ID, or a name is not a
            built-in file type.
    """
    import pandas as pd

    from tfvp.rcsb import entry_row

    file_types = file_type_objects(file_types)
    row = dict(entry) if isinstance(entry, Mapping) else entry_row(entry)
    folder = Path(folder)
    claims: dict = {}
    with ThreadPoolExecutor(max(len(file_types), 1)) as pool:
        futures = {t.name: pool.submit(download_type, t, row, Fetch(folder, claims=claims, file_type=t.name),
                                       folder) for t in file_types}
        outcomes = {name: future.result() for name, future in futures.items()}
    return pd.DataFrame([{"file_type": name, "status": o["status"], "reason": o["reason"],
                          "result": [folder / f for f in o["result"]]} for name, o in outcomes.items()],
                        columns=["file_type", "status", "reason", "result"])


def file_type_objects(file_types: Sequence[FileType | str]) -> list[FileType]:
    """File types given by name (the built-in ones) or as objects, as objects.

    Raises:
        ValueError: If a name is not a built-in file type.
    """
    from tfvp.download.filetypes import BUILT_IN

    unknown = [t for t in file_types if isinstance(t, str) and t not in BUILT_IN]
    if unknown:
        raise ValueError(f"Unknown file type(s) {unknown}; the built-in ones are {list(BUILT_IN)}")
    return [BUILT_IN[t] if isinstance(t, str) else t for t in file_types]
