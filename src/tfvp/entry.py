"""One entry, start to end, without a database: ``run_entry``.

Each stage has a function for one entry. It takes that stage's objects
(built-in ones also by name) and the entry, and returns a DataFrame:

- ``search.runner.compute_attributes``: a row per entity, a column per
  attribute.
- ``download.runner.download_entry``: a row per file type, with
  ``status``, ``reason`` and ``result`` (its files).
- ``validate.runner.validate_entry``: a row per step, with ``status``,
  ``reason`` and ``result``.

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
        file_types: The file types to download, by name (``"cif"``) or as
            objects; default: the built-in types the steps read (``cif``
            for a step taking ``cif_path``).
        steps: The steps to run, by name (``"clashscore"``) or as objects.

    Returns:
        ``{"attributes": ..., "file_types": ..., "steps": ...}``: the
        DataFrames ``compute_attributes``, ``download_entry`` and
        ``validate_entry`` give.

    Raises:
        ValueError: If RCSB does not know the entry, a name is unknown, or
            a step reads a file type that is not built in and not in
            ``file_types``.
    """
    from tfvp.download.filetypes import BUILT_IN
    from tfvp.download.runner import download_entry, file_type_objects
    from tfvp.rcsb import entry_row
    from tfvp.search.runner import attribute_rows, entities_frame
    from tfvp.validate.runner import file_kinds, step_objects, validate_entry

    steps = step_objects(steps)
    if file_types is None:
        kinds = list(dict.fromkeys(kind for step in steps for kind in file_kinds(step)))
        unknown = [kind for kind in kinds if kind not in BUILT_IN]
        if unknown:
            raise ValueError(f"No built-in file type {', '.join(map(repr, unknown))}; pass yours in file_types")
        file_types = kinds
    file_types = file_type_objects(file_types)
    folder = Path(folder)
    row = entry_row(entry)
    entity_rows = []
    if attributes:
        entry_rows, entity_rows = attribute_rows(attributes, [row["id"]])
        row.update({a.name: entry_rows[row["id"]][a.name] for a in attributes})
    return {"attributes": entities_frame(attributes, entity_rows),
            "file_types": download_entry(file_types, row, folder),
            "steps": validate_entry(steps, row, folder, file_types=file_types)}
