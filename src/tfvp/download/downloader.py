"""HTTP downloads: ``Downloader``, used by ``tfvp.download.runner.download_group``.

Files are downloaded gzip-compressed where the server offers it,
decompressed on the fly and written to ``*.part`` first, so an interrupted
download never leaves a truncated file. Connection failures are retried.
"""

from __future__ import annotations

import asyncio
import logging
import zlib
from pathlib import Path

logger = logging.getLogger("tfvp.download")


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
