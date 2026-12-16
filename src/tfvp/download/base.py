"""The file type base class: where an entry's files come from, and where they are in its folder.

A file type has a ``name``, as a validator does: the name
``db.download(file_types=[...])`` takes, the ``file_type`` of its rows in
the ``download`` and ``file`` tables, and the parameter through which a
validator receives the file (``<name>_path``, or ``<name>_paths`` for every
file of that type). It does two things:

- ``download(...)``: fetch an entry's files and return them, ``[]`` if the
  type does not apply to the entry. Its parameters name what it reads, as
  an attribute's ``compute`` and a validator's ``run`` do: columns of the
  entry (``id``, ``method``, ``emdb_ids``, ...) and its attribute values,
  and the services ``fetch`` (downloads one URL into the entry folder) and
  ``folder`` (the entry folder);
- ``find(folder, entry_id)``: the files of that type in an entry folder,
  the primary one first (files put there by hand count too).

``download`` is what the database runs, and also how to use a file type on
its own: ``Model("cif").download(id="5rvt", folder="5rvt")``.
``tfvp.download.runner.download_entry`` downloads several types for an
entry, its columns fetched from RCSB.

The built-in types are in ``tfvp.download.filetypes``.
"""

from __future__ import annotations

from pathlib import Path


class FileType:
    """Base class of file types; subclasses implement ``download`` and ``find``.

    The counterpart of ``tfvp.search.base.Attribute`` and
    ``tfvp.validate.base.Validator``.

    Attributes:
        name: The file type's name (``"cif"``, ``"mtz"``): what
            ``db.download(file_types=[...])`` takes and validators read as
            ``<name>_path``. A Python identifier.
        many: Whether an entry can have several files of this type; validators
            then read them with ``<name>_paths`` (a list).
    """

    name = ""
    many = False

    def download(self, **columns) -> list[Path]:
        """Fetch an entry's files of this type; ``[]`` if the type does not apply to it.

        The parameters name what the type reads (see ``tfvp.download.runner``):
        the entry's columns and attribute values, ``fetch`` and ``folder``.
        ``fetch(url, file_name)`` downloads a URL into the entry folder and
        returns the path, or ``None`` if the server has no such file.

        Returns:
            The files, the primary one first.
        """
        raise NotImplementedError

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        """The files of this type in an entry folder, the primary one first.

        Args:
            folder: The entry folder.
            entry_id: The entry's ID.

        Returns:
            The paths (empty if there are none).
        """
        return []

    def settings(self) -> dict:
        """The arguments that recreate this file type (stored in the database's definition)."""
        return {}


def default_fetch(fetch, folder):
    """The ``fetch`` a file type was given, or one into ``folder`` when it runs without a database."""
    if fetch is not None:
        return fetch
    from tfvp.download.runner import Fetch

    return Fetch(folder)
