"""Downloading files.

What an entry needs is said by its file types (``tfvp.filetypes``): each
gives ``FileSpec`` objects (file name, URL), which ``fetch_group``
downloads. Files are downloaded gzip-compressed where the server offers it,
decompressed on the fly and written to ``*.part`` first, so an interrupted
download never leaves a truncated file. ``{id}.mtz`` is converted from
``{id}-sf.cif`` with gemmi after downloading it.
"""

from __future__ import annotations

import asyncio
import logging
import zlib
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("tfvp.fetch")

RCSB_FILES = "https://files.rcsb.org/download"
EMDB_FILES = "https://ftp.ebi.ac.uk/pub/databases/emdb/structures"
#: The built-in file types, downloaded by default (see ``tfvp.filetypes``).
FILE_TYPES = ("cif", "pdb", "sf_cif", "mtz", "em_map", "em_header")
EM_METHOD = "ELECTRON MICROSCOPY"
# Methods whose deposited data are structure factors (as in tfvp.validate.base).
DIFFRACTION_METHODS = ("X-RAY DIFFRACTION", "NEUTRON DIFFRACTION", "ELECTRON CRYSTALLOGRAPHY", "FIBER DIFFRACTION",
                       "POWDER DIFFRACTION")


@dataclass(frozen=True)
class FileSpec:
    """One file an entry needs.

    Attributes:
        name: File name inside the entry folder.
        url: Download URL; ``None`` for files made from another one (``mtz``).
        file_type: The name of the file type it is recorded under in the ``file``
            table, e.g. ``"sf_cif"``; empty (the default): that of the file type
            that lists it.
        gunzip: Whether the URL serves gzip data to decompress.
        group: Files of one group are fetched together, in order (``-sf.cif``
            and the ``.mtz`` made from it); default: each file on its own.
    """

    name: str
    url: str | None
    file_type: str = ""
    gunzip: bool = True
    group: str = ""


class NotAvailable(Exception):
    """The server has no such file (HTTP 404)."""


RETRY_WAITS = (5.0, 20.0)  # seconds before the second and third attempt


class Downloader:
    """Concurrent HTTP downloads with aiohttp.

    Args:
        connections: Simultaneous downloads.
        timeout: Seconds per file (maps can be large).
    """

    def __init__(self, connections: int = 20, timeout: float = 3600):
        self.connections = connections
        self.timeout = timeout
        self._session = None
        self._semaphore = None

    async def __aenter__(self):
        import ssl

        import aiohttp
        import certifi

        # certifi's certificates, as requests uses: the system's store may lack RCSB's issuer
        context = ssl.create_default_context(cafile=certifi.where())
        self._session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=self.connections, ssl=context),
            timeout=aiohttp.ClientTimeout(total=self.timeout))
        self._semaphore = asyncio.Semaphore(self.connections)
        return self

    async def __aexit__(self, *exc):
        await self._session.close()

    async def get(self, url: str, dest: Path, gunzip: bool) -> int:
        """Download ``url`` to ``dest`` atomically.

        Args:
            url: Source URL.
            dest: Destination file.
            gunzip: Decompress gzip data while writing.

        Returns:
            Bytes written.

        Raises:
            NotAvailable: On HTTP 404.

        Connection failures, timeouts, server errors (5xx) and truncated
        downloads are retried twice, after 5 and 20 seconds (EMDB's FTP host
        refuses connections now and then).
        """
        import aiohttp

        for wait in RETRY_WAITS + (None,):
            try:
                return await self._get_once(url, dest, gunzip)
            except NotAvailable:
                raise
            except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, asyncio.TimeoutError, OSError) as exc:
                if wait is None:
                    raise
                logger.info("Retrying %s in %s s (%s)", url, wait, exc)
            except aiohttp.ClientResponseError as exc:
                if wait is None or exc.status < 500:
                    raise
                logger.info("Retrying %s in %s s (HTTP %s)", url, wait, exc.status)
            await asyncio.sleep(wait)

    async def _get_once(self, url: str, dest: Path, gunzip: bool) -> int:
        partial = dest.with_name(dest.name + ".part")
        decompressor = zlib.decompressobj(wbits=31) if gunzip else None
        size = 0
        try:
            async with self._semaphore, self._session.get(url) as response:
                if response.status == 404:
                    raise NotAvailable(url)
                response.raise_for_status()
                with open(partial, "wb") as out:
                    async for chunk in response.content.iter_chunked(1 << 20):
                        data = await asyncio.to_thread(decompressor.decompress, chunk) if decompressor else chunk
                        out.write(data)
                        size += len(data)
                    if decompressor:
                        tail = decompressor.flush()
                        out.write(tail)
                        size += len(tail)
                        if not decompressor.eof:
                            raise OSError(f"truncated gzip stream: {url}")
            partial.replace(dest)
            return size
        finally:
            partial.unlink(missing_ok=True)


def sf_cif_to_mtz(cif_path: Path, mtz_path: Path) -> int:
    """Convert a deposited structure-factor mmCIF to MTZ with gemmi.

    Args:
        cif_path: ``{id}-sf.cif``.
        mtz_path: Output MTZ.

    Returns:
        Size of the MTZ in bytes.

    Raises:
        RuntimeError: If the file has no reflection data.
    """
    import gemmi

    blocks = gemmi.as_refln_blocks(gemmi.cif.read(str(cif_path)))
    if not blocks:
        raise RuntimeError(f"No reflection data in {cif_path.name}")
    _free_set_from_status(blocks[0].block)
    partial = mtz_path.with_name(mtz_path.name + ".part")
    gemmi.CifToMtz().convert_block_to_mtz(blocks[0]).write_to_file(str(partial))
    partial.replace(mtz_path)
    return mtz_path.stat().st_size


def _free_set_from_status(block) -> None:
    """Make the MTZ's free set the one wwPDB annotates (``_refln.status`` 'f').

    gemmi prefers ``_refln.pdbx_r_free_flag``, whose free value is not always
    0 (6yb7: 1, but cctbx then takes 0, a slice of the work set), and from
    the status it maps only 'o' and 'f', leaving reflections marked 'h', '<',
    'x', ... without a flag; cctbx then drops all flags and reports R-work as
    R-free (2duc). As cctbx's own mmCIF reader and wwPDB do, every reflection
    that is not 'f' becomes a work reflection. Files without any 'f' (free
    set only in ``pdbx_r_free_flag``) are left as they are.
    """
    status = block.find_values("_refln.status")
    if not status or "f" not in list(status):
        return
    flags = block.find_values("_refln.pdbx_r_free_flag")
    if flags:
        flags.tag = "_refln.pdbx_r_free_flag_deposited"  # gemmi then takes the flags from the status
    for i, value in enumerate(status):
        if value != "f":
            status[i] = "o"


async def fetch_group(downloader, directory: Path, specs: list[FileSpec]) -> list[dict]:
    """Fetch one group of files (e.g. ``-sf.cif`` and its ``.mtz``).

    Args:
        downloader: An entered ``Downloader`` (or an object with the same ``get``).
        directory: Entry folder; created if missing.
        specs: The group's files, in order (sources before derived files).

    Returns:
        One ``{"spec", "status", "size", "error"}`` dict per file; ``status``
        is ``ok``, ``unavailable`` or ``error``. Never raises.
    """
    directory.mkdir(parents=True, exist_ok=True)
    results, failed = [], None
    for spec in specs:
        if failed:
            results.append({"spec": spec, "status": failed, "size": None,
                            "error": "source file " + ("not available" if failed == "unavailable" else "failed")})
            continue
        try:
            if spec.url:
                size = await downloader.get(spec.url, directory / spec.name, spec.gunzip)
            else:  # derived file
                size = await asyncio.to_thread(sf_cif_to_mtz, directory / specs[0].name, directory / spec.name)
            results.append({"spec": spec, "status": "ok", "size": size, "error": None})
        except NotAvailable:
            failed = "unavailable"
            results.append({"spec": spec, "status": "unavailable", "size": None, "error": None})
        except Exception as exc:  # noqa: BLE001 - recorded and retried on the next run
            failed = "error"
            logger.warning("Could not fetch %s: %s", spec.name, exc)
            results.append({"spec": spec, "status": "error", "size": None, "error": str(exc)[:500]})
    return results
