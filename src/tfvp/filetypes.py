"""File types: where an entry's files come from, and where they are in its folder.

A file type has a name, its ``kind``: the ``kind`` column of the ``file``
table, the name ``db.download(file_types=[...])`` takes, and the parameter
through which a validation step receives the file (``<kind>_path``, or
``<kind>_paths`` for every file of that kind). It does two things:

- ``downloads(entry)``: what to download for an entry, as ``FileSpec``
  (URL and file name); ``[]`` if the type does not apply to it;
- ``find(folder, entry_id)``: the files of that kind in an entry folder,
  the primary one first.

``entry`` is the entry's row as the database has it: ``id``, ``method``,
``version``, ``emdb_ids``, ``has_experimental_data`` and the values of the
entry-level attributes. A file type never makes requests of its own to learn
about the entry: what it needs comes from the search (attributes).

Built in (the defaults):

=============== ================================================================
``cif``         Model, ``{id}.cif`` (PDBx/mmCIF)
``pdb``         Model, ``{id}.pdb`` (not available for very large entries)
``sf_cif``      Structure factors, ``{id}-sf.cif`` (diffraction entries with deposited data)
``mtz``         ``{id}.mtz``, converted with gemmi from ``{id}-sf.cif`` (downloaded with it)
``em_map``      EM entries: the map of the entry's first EMDB entry, ``emd_{n}.map``
``em_header``   Its header, ``emd-{n}.xml``
=============== ================================================================

Your own, from any URL::

    db = tfvp.Database(..., file_types={"alphafold": UrlFile(
        "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif", name="{id}_alphafold.cif")})

and a step that takes ``alphafold_path: Path`` gets the file. For anything a
URL template cannot say (conditions, several files), subclass ``FileType``;
the built-in types below are short examples.
"""

from __future__ import annotations

import string
from pathlib import Path

from tfvp.fetch import DIFFRACTION_METHODS, EM_METHOD, EMDB_FILES, RCSB_FILES, FileSpec

MAP_SUFFIXES = (".mrc", ".map", ".ccp4")
SKIP_IN_NAME = ("half", "mask", "msk")  # prefer the full map over half maps and masks


class FileType:
    """Base class of file types; subclasses implement ``downloads`` and ``find``.

    Attributes:
        many: Whether an entry can have several files of this type; steps then
            read them with ``<kind>_paths`` (a list).
    """

    many = False

    def downloads(self, entry: dict) -> list[FileSpec]:
        """What to download for an entry; ``[]`` if this type does not apply to it.

        Args:
            entry: The entry's row (``id``, ``method``, ``emdb_ids``, ...,
                and its entry-level attribute values).

        Returns:
            One ``FileSpec`` (file name, URL) per file.
        """
        return []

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


def _files(folder: Path) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []


def _methods(entry: dict) -> str:
    return (entry.get("method") or "").upper()


class UrlFile(FileType):
    """A file downloaded from a URL template.

    The template's fields are the entry's columns and entry-level attributes
    (``{id}``, ``{method}``, ``{uniprot}``, ...). An entry without a value for
    a field gets no file (the file type does not apply to it).

    Args:
        url: URL template, e.g. ``"https://example.org/models/{id}.cif"``.
        name: File name template in the entry folder (default: the URL's last part).
        gunzip: Whether the server sends gzip data to decompress (``.gz`` URLs).
    """

    def __init__(self, url: str, name: str | None = None, gunzip: bool | None = None):
        self.url = url
        self.name = name or url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".gz")
        self.gunzip = url.endswith(".gz") if gunzip is None else gunzip

    def __repr__(self) -> str:
        return f"UrlFile({self.url!r}, name={self.name!r})"

    def settings(self) -> dict:
        return {"url": self.url, "name": self.name, "gunzip": self.gunzip}

    def _fill(self, template: str, entry: dict) -> str | None:
        fields = [f for _, f, _, _ in string.Formatter().parse(template) if f]
        values = {}
        for field in fields:
            value = entry.get(field)
            if isinstance(value, (list, tuple)):  # an attribute with several values: the first
                value = value[0] if value else None
            if value is None or value == "":
                return None
            values[field] = value
        return template.format(**values)

    def downloads(self, entry: dict) -> list[FileSpec]:
        url, name = self._fill(self.url, entry), self._fill(self.name, entry)
        if url is None or name is None:
            return []
        return [FileSpec(name, "", url, gunzip=self.gunzip, group=name)]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        # the name template may use attributes; match the parts we know
        pattern = self.name.replace("{id}", entry_id)
        if "{" not in pattern:
            path = Path(folder) / pattern
            return [path] if path.is_file() else []
        prefix, suffix = pattern.split("{", 1)[0], pattern.rsplit("}", 1)[-1]
        return [p for p in _files(folder) if p.name.startswith(prefix) and p.name.endswith(suffix)]


class Model(FileType):
    """The entry's model from RCSB, in one format (``cif`` or ``pdb``).

    A ``.cif`` is found by extension (not ``-sf.cif``), so models of local
    entries named any way are found too.
    """

    def __init__(self, extension: str):
        self.extension = extension

    def downloads(self, entry: dict) -> list[FileSpec]:
        name = f"{entry['id']}.{self.extension}"
        return [FileSpec(name, self.extension, f"{RCSB_FILES}/{name}.gz", group=self.extension)]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        found = [p for p in _files(folder) if p.suffix.lower() == f".{self.extension}"
                 and not p.name.lower().endswith("-sf.cif")]
        # {id}.cif first: other .cif files (an assembly, a file type of your own) are not the model
        return sorted(found, key=lambda p: p.stem.lower() != entry_id.lower())


class StructureFactors(FileType):
    """``{id}-sf.cif``: deposited structure factors, for diffraction entries that have them."""

    def downloads(self, entry: dict) -> list[FileSpec]:
        if not any(m in _methods(entry) for m in DIFFRACTION_METHODS) or entry.get("has_experimental_data") == 0:
            return []
        name = f"{entry['id']}-sf.cif"
        return [FileSpec(name, "sf_cif", f"{RCSB_FILES}/{name}.gz", group="mtz")]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.name.lower().endswith("-sf.cif")]


class Mtz(FileType):
    """``{id}.mtz``, converted from the structure factors (which are downloaded for it)."""

    def downloads(self, entry: dict) -> list[FileSpec]:
        sources = StructureFactors().downloads(entry)
        if not sources:
            return []
        return [*sources, FileSpec(f"{entry['id']}.mtz", "mtz", None, group="mtz")]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.suffix.lower() == ".mtz"]


def _first_emdb(entry: dict) -> str | None:
    if EM_METHOD not in _methods(entry):
        return None
    ids = sorted(entry.get("emdb_ids") or [], key=lambda emd: int(emd.split("-")[-1]))
    return ids[0] if ids else None


class EmdbMap(FileType):
    """The density map of a cryo-EM entry: that of its first EMDB entry (lowest number).

    Found in a folder: any ``.map``/``.mrc``/``.ccp4``, full maps before half
    maps and masks.
    """

    def downloads(self, entry: dict) -> list[FileSpec]:
        emd = _first_emdb(entry)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return [FileSpec(f"emd_{number}.map", "em_map", f"{EMDB_FILES}/{emd}/map/emd_{number}.map.gz", group=emd)]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        maps = [p for p in _files(folder) if p.name.lower().endswith(MAP_SUFFIXES)]
        primary = [p for p in maps if not any(word in p.name.lower() for word in SKIP_IN_NAME)]
        return primary + [p for p in maps if p not in primary]


class EmdbHeader(FileType):
    """The EMDB header (``emd-{n}.xml``) of the entry's map: resolution, recommended contour level."""

    def downloads(self, entry: dict) -> list[FileSpec]:
        emd = _first_emdb(entry)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return [FileSpec(f"emd-{number}.xml", "em_header", f"{EMDB_FILES}/{emd}/header/emd-{number}.xml",
                         gunzip=False, group=emd)]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.name.lower().startswith("emd") and p.suffix.lower() == ".xml"]


#: The built-in file types, by kind.
BUILT_IN: dict[str, FileType] = {
    "cif": Model("cif"),
    "pdb": Model("pdb"),
    "sf_cif": StructureFactors(),
    "mtz": Mtz(),
    "em_map": EmdbMap(),
    "em_header": EmdbHeader(),
}


def find_files(folder: Path, entry_id: str, file_types: dict[str, FileType] | None = None) -> dict[str, list[Path]]:
    """Every file of every type in an entry folder.

    Args:
        folder: The entry folder.
        entry_id: The entry's ID.
        file_types: ``{kind: FileType}``; default: the built-in ones.

    Returns:
        ``{kind: [paths, primary first]}``, only kinds with files.
    """
    found = {}
    for kind, file_type in (file_types or BUILT_IN).items():
        paths = file_type.find(Path(folder), entry_id)
        if paths:
            found[kind] = paths
    return found
