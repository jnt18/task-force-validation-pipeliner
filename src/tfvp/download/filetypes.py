"""File types: where an entry's files come from, and where they are in its folder.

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

Built in (the defaults):

=============== ================================================================
``cif``         Model, ``{id}.cif`` (PDBx/mmCIF)
``pdb``         Model, ``{id}.pdb`` (not available for very large entries)
``sf_cif``      Structure factors, ``{id}-sf.cif`` (diffraction entries with deposited data)
``mtz``         ``{id}.mtz``, converted with gemmi from ``{id}-sf.cif`` (downloaded for it)
``em_map``      EM entries: the map of the entry's first EMDB entry, ``emd_{n}.map``
``em_header``   Its header, ``emd-{n}.xml``
=============== ================================================================

Your own, from any URL::

    db = tfvp.Database(..., file_types=[UrlFile(
        "alphafold", "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif",
        file_name="{id}_alphafold.cif")])

and a validator that takes ``alphafold_path: Path`` gets the file. For
anything a URL template cannot say (conditions, several files), subclass
``FileType``; the built-in types below are short examples.
"""

from __future__ import annotations

import string
from pathlib import Path

from tfvp.methods import DIFFRACTION_METHODS, EM_METHOD

RCSB_FILES = "https://files.rcsb.org/download"
EMDB_FILES = "https://ftp.ebi.ac.uk/pub/databases/emdb/structures"
MAP_SUFFIXES = (".mrc", ".map", ".ccp4")
SKIP_IN_NAME = ("half", "mask", "msk")  # prefer the full map over half maps and masks


class FileType:
    """Base class of file types; subclasses implement ``download`` and ``find``.

    The counterpart of ``tfvp.search.attributes.Attribute`` and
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


def _fetch(fetch, folder):
    """The ``fetch`` a file type was given, or one into ``folder`` when it runs without a database."""
    if fetch is not None:
        return fetch
    from tfvp.download.runner import Fetch

    return Fetch(folder)


def _files(folder: Path) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []


def _methods(method: str | None) -> str:
    return (method or "").upper()


def _found(*paths: Path | None) -> list[Path]:
    return [p for p in paths if p is not None]


class UrlFile(FileType):
    """A file downloaded from a URL template.

    The template's fields are the entry's columns and attribute values
    (``{id}``, ``{method}``, ``{uniprot}``, ...). An entry without a value for
    a field gets no file (the file type does not apply to it).

    Args:
        name: The file type's name, e.g. ``"alphafold"``; validators read the
            file as ``alphafold_path``.
        url: URL template, e.g. ``"https://example.org/models/{id}.cif"``.
        file_name: File name template in the entry folder (default: the URL's last part).
        gunzip: Whether the server sends gzip data to decompress (``.gz`` URLs).
    """

    def __init__(self, name: str, url: str, file_name: str | None = None, gunzip: bool | None = None):
        self.name = name
        self.url = url
        self.file_name = file_name or url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".gz")
        self.gunzip = url.endswith(".gz") if gunzip is None else gunzip

    def __repr__(self) -> str:
        return f"UrlFile({self.name!r}, {self.url!r}, file_name={self.file_name!r})"

    def settings(self) -> dict:
        return {"name": self.name, "url": self.url, "file_name": self.file_name, "gunzip": self.gunzip}

    @staticmethod
    def _fill(template: str, columns: dict) -> str | None:
        values = {}
        for field in (f for _, f, _, _ in string.Formatter().parse(template) if f):
            value = columns.get(field)
            if isinstance(value, (list, tuple)):  # an attribute with several values: the first
                value = value[0] if value else None
            if value is None or value == "":
                return None
            values[field] = value
        return template.format(**values)

    def download(self, fetch=None, folder=".", **columns) -> list[Path]:
        """Fetch the file; ``[]`` if the entry has no value for a field of the templates.

        Args:
            fetch: Downloads into the entry folder; default: into ``folder``.
            folder: The entry folder, without a database.
            **columns: The entry's columns and attribute values the templates use.
        """
        url, file_name = self._fill(self.url, columns), self._fill(self.file_name, columns)
        if url is None or file_name is None:
            return []
        return _found(_fetch(fetch, folder)(url, file_name, gunzip=self.gunzip))

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        # the name template may use attributes; match the parts we know
        pattern = self.file_name.replace("{id}", entry_id)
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
        self.name = extension

    def __repr__(self) -> str:
        return f"Model({self.extension!r})"

    def settings(self) -> dict:
        return {"extension": self.extension}

    def download(self, id: str, fetch=None, folder=".") -> list[Path]:
        name = f"{id}.{self.extension}"
        return _found(_fetch(fetch, folder)(f"{RCSB_FILES}/{name}.gz", name))

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        found = [p for p in _files(folder) if p.suffix.lower() == f".{self.extension}"
                 and not p.name.lower().endswith("-sf.cif")]
        # {id}.cif first: other .cif files (an assembly, a file type of your own) are not the model
        return sorted(found, key=lambda p: p.stem.lower() != entry_id.lower())


def _has_structure_factors(method: str | None, has_experimental_data) -> bool:
    return any(m in _methods(method) for m in DIFFRACTION_METHODS) and has_experimental_data != 0


class StructureFactors(FileType):
    """``{id}-sf.cif``: deposited structure factors, for diffraction entries that have them."""

    name = "sf_cif"

    def download(self, id: str, method: str | None = None, has_experimental_data=None, fetch=None,
                 folder=".") -> list[Path]:
        if not _has_structure_factors(method, has_experimental_data):
            return []
        name = f"{id}-sf.cif"
        return _found(_fetch(fetch, folder)(f"{RCSB_FILES}/{name}.gz", name))

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.name.lower().endswith("-sf.cif")]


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




class Mtz(FileType):
    """``{id}.mtz``, converted from the structure factors (which are downloaded for it)."""

    name = "mtz"

    def download(self, id: str, method: str | None = None, has_experimental_data=None, fetch=None,
                 folder=".") -> list[Path]:
        fetch = _fetch(fetch, folder)
        as_sf_cif = getattr(fetch, "as_type", None)  # the -sf.cif is recorded as an sf_cif file
        source = StructureFactors().download(id, method, has_experimental_data,
                                             fetch=as_sf_cif(StructureFactors.name) if as_sf_cif else fetch)
        if not source:
            return []
        mtz_path = source[0].with_name(f"{id}.mtz")
        if not mtz_path.is_file() or mtz_path.stat().st_mtime < source[0].stat().st_mtime:
            sf_cif_to_mtz(source[0], mtz_path)
        return [mtz_path]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.suffix.lower() == ".mtz"]


def _first_emdb(method: str | None, emdb_ids) -> str | None:
    if EM_METHOD not in _methods(method):
        return None
    ids = sorted(emdb_ids or [], key=lambda emd: int(emd.split("-")[-1]))
    return ids[0] if ids else None


class EmdbMap(FileType):
    """The density map of a cryo-EM entry: that of its first EMDB entry (lowest number).

    Found in a folder: any ``.map``/``.mrc``/``.ccp4``, full maps before half
    maps and masks.
    """

    name = "em_map"

    def download(self, method: str | None = None, emdb_ids=None, fetch=None, folder=".") -> list[Path]:
        emd = _first_emdb(method, emdb_ids)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return _found(_fetch(fetch, folder)(f"{EMDB_FILES}/{emd}/map/emd_{number}.map.gz", f"emd_{number}.map"))

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        maps = [p for p in _files(folder) if p.name.lower().endswith(MAP_SUFFIXES)]
        primary = [p for p in maps if not any(word in p.name.lower() for word in SKIP_IN_NAME)]
        return primary + [p for p in maps if p not in primary]


class EmdbHeader(FileType):
    """The EMDB header (``emd-{n}.xml``) of the entry's map: resolution, recommended contour level."""

    name = "em_header"

    def download(self, method: str | None = None, emdb_ids=None, fetch=None, folder=".") -> list[Path]:
        emd = _first_emdb(method, emdb_ids)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return _found(_fetch(fetch, folder)(f"{EMDB_FILES}/{emd}/header/emd-{number}.xml",
                                            f"emd-{number}.xml", gunzip=False))

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        return [p for p in _files(folder) if p.name.lower().startswith("emd") and p.suffix.lower() == ".xml"]


#: The built-in file types, by name.
BUILT_IN: dict[str, FileType] = {file_type.name: file_type for file_type in (
    Model("cif"), Model("pdb"), StructureFactors(), Mtz(), EmdbMap(), EmdbHeader())}


def find_files(folder: Path, entry_id: str, file_types: dict[str, FileType] | None = None) -> dict[str, list[Path]]:
    """Every file of every type in an entry folder.

    Args:
        folder: The entry folder.
        entry_id: The entry's ID.
        file_types: ``{name: FileType}``; default: the built-in ones.

    Returns:
        ``{name: [paths, primary first]}``, only types with files.
    """
    found = {}
    for name, file_type in (file_types or BUILT_IN).items():
        paths = file_type.find(Path(folder), entry_id)
        if paths:
            found[name] = paths
    return found


#: The names of the built-in file types, which ``download`` fetches by default.
FILE_TYPES = tuple(BUILT_IN)
