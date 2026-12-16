"""One entry, start to end, without a database: ``run_entry``.

The three stages each have a function for one entry, taking the objects
of that stage and returning ``{name: what it gave}``:

=================== ================================= =========================================
Stage               Function                          Gives
=================== ================================= =========================================
Attributes          ``search.runner.compute_attributes`` ``{attribute name: value}``
Files               ``download.runner.download_entry``   ``{file type name: [paths]}``
Validation          ``validate.runner.validate_entry``   ``{step name: result}``
=================== ================================= =========================================

``run_entry`` runs the three in order, each reading what the one before
gave, to try a setup on one entry before building a database with it.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path


def run_entry(entry: str, folder, *, attributes: Sequence = (), file_types: Sequence | None = None,
              steps: Sequence = ()) -> dict:
    """Compute an entry's attributes, download its files and validate it, without a database.

    What a database does for each entry, for one entry: a quick way to try
    attributes, file types and steps together. The file types and steps
    read the attribute values, the steps the files.

    Args:
        entry: The entry's ID.
        folder: The entry folder to download into and validate.
        attributes: The attributes to compute.
        file_types: The file types to download; default: the built-in
            types the steps read (``cif`` for a step taking ``cif_path``).
        steps: The steps to run.

    Returns:
        ``{"attributes": ..., "file_types": ..., "steps": ...}``: what
        ``compute_attributes``, ``download_entry`` and ``validate_entry``
        give.

    Raises:
        ValueError: If RCSB does not know the entry, or a step reads a file
            type that is not built in and not in ``file_types``.
        RuntimeError: If a download or a step failed.
    """
    from tfvp.download.filetypes import BUILT_IN
    from tfvp.download.runner import download_entry
    from tfvp.rcsb import entry_row
    from tfvp.search.runner import compute_attributes
    from tfvp.validate.runner import file_kinds, validate_entry

    if file_types is None:
        kinds = list(dict.fromkeys(kind for step in steps for kind in file_kinds(step)))
        unknown = [kind for kind in kinds if kind not in BUILT_IN]
        if unknown:
            raise ValueError(f"No built-in file type {', '.join(map(repr, unknown))}; pass yours in file_types")
        file_types = [BUILT_IN[kind] for kind in kinds]
    folder = Path(folder)
    row = entry_row(entry)
    found = compute_attributes(attributes, row["id"]) if attributes else {}
    row.update({a.name: found[a.name] for a in attributes})
    return {"attributes": found,
            "file_types": download_entry(file_types, row, folder),
            "steps": validate_entry(steps, row, folder, file_types=file_types)}
