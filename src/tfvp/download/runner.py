"""Downloading an entry's files: the download counterpart of ``tfvp.validate.runner``.

A file type's ``plan(entry)`` lists the entry's files as ``FileSpec``
(``tfvp.download.filetypes``). ``plan_entry`` collects them from several
file types into groups, ``download_group`` downloads one group, and
``download_entry`` does both for one entry. ``FileType.download`` and
``Database.download`` both go through ``download_entry``; the database
adds only its bookkeeping (which files are needed, recording what came
back). The HTTP part is ``tfvp.download.downloader``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from tfvp.download.downloader import NotAvailable
from tfvp.download.filetypes import FileSpec, sf_cif_to_mtz

if TYPE_CHECKING:
    from tfvp.download.filetypes import FileType

logger = logging.getLogger("tfvp.download")



async def download_group(downloader, directory: Path, specs: list[FileSpec]) -> list[dict]:
    """Download one group of files (e.g. ``-sf.cif`` and its ``.mtz``).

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
                size = await downloader.get(spec.url, directory / spec.file_name, spec.gunzip)
            else:  # derived file
                size = await asyncio.to_thread(sf_cif_to_mtz, directory / specs[0].file_name, directory / spec.file_name)
            results.append({"spec": spec, "status": "ok", "size": size, "error": None})
        except NotAvailable:
            failed = "unavailable"
            results.append({"spec": spec, "status": "unavailable", "size": None, "error": None})
        except Exception as exc:  # noqa: BLE001 - recorded and retried on the next run
            failed = "error"
            logger.warning("Could not fetch %s: %s", spec.file_name, exc)
            results.append({"spec": spec, "status": "error", "size": None, "error": str(exc)[:500]})
    return results


def plan_entry(file_types: Mapping[str, FileType], entry: Mapping,
               needed: Callable[[FileSpec], bool] | None = None) -> list[list[FileSpec]]:
    """The files to download for an entry, in the groups ``download_group`` fetches.

    Each file type's ``plan(entry)`` lists its files; a file two types list
    (the ``-sf.cif`` of ``sf_cif`` and ``mtz``) is planned once, and a file
    without a ``file_type`` gets the name its type is given under.

    Args:
        file_types: ``{name: FileType}``.
        entry: The entry's row: ``id``, ``method``, ``emdb_ids``, ... and its attribute values.
        needed: Which files still need downloading (default: all); a group
            is kept if any of its files does.

    Returns:
        Groups of files, each in order (sources before files made from them).
    """
    from dataclasses import replace

    specs: dict[str, FileSpec] = {}
    for name, file_type in file_types.items():
        for spec in file_type.plan(dict(entry)):
            specs.setdefault(spec.file_name, replace(spec, file_type=spec.file_type or name))
    groups: dict[str, list[FileSpec]] = {}
    for spec in specs.values():
        groups.setdefault(spec.group or spec.file_name, []).append(spec)
    return [group for group in groups.values() if needed is None or any(needed(spec) for spec in group)]


async def download_entry(file_types: Mapping[str, FileType], entry: Mapping, folder: Path, downloader,
                         needed: Callable[[FileSpec], bool] | None = None) -> list[dict]:
    """Download an entry's files into its folder: ``plan_entry``, then ``download_group`` for each group.

    The download counterpart of ``tfvp.validate.runner.validate_entry``.
    ``FileType.download`` calls it for one type and one entry,
    ``Database.download`` for every entry, with one shared ``downloader``.

    Args:
        file_types: ``{name: FileType}``.
        entry: The entry's row (see ``plan_entry``).
        folder: The entry folder; created if missing.
        downloader: An entered ``Downloader``.
        needed: Which files still need downloading (default: all).

    Returns:
        One ``{"spec", "status", "size", "error"}`` dict per file, as
        ``download_group`` gives them. Never raises.
    """
    groups = plan_entry(file_types, entry, needed)
    found = await asyncio.gather(*(download_group(downloader, Path(folder), group) for group in groups))
    return [result for group in found for result in group]
