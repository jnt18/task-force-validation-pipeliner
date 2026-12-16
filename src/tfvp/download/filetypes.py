"""File types: where an entry's files come from, and where they are in its folder.

A file type has a ``name``, as a validator does: the name
``db.download(file_types=[...])`` takes, the ``kind`` column of the
``file`` table, and the parameter through which a validator receives the
file (``<name>_path``, or ``<name>_paths`` for every file of that type). It
does two things:

- ``plan(entry)``: what to download for an entry, as ``FileSpec``
  (URL and file name); ``[]`` if the type does not apply to it;
- ``find(folder, entry_id)``: the files of that kind in an entry folder,
  the primary one first.

``download(entry, folder)`` uses both to fetch one entry's files without a
database: ``Model("cif").download("5rvt", "5rvt")``.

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

    db = tfvp.Database(..., file_types=[UrlFile(
        "alphafold", "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif",
        file_name="{id}_alphafold.cif")])

and a validator that takes ``alphafold_path: Path`` gets the file. For anything a
URL template cannot say (conditions, several files), subclass ``FileType``;
the built-in types below are short examples.
"""

from __future__ import annotations

import string
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tfvp.methods import DIFFRACTION_METHODS, EM_METHOD

RCSB_FILES = "https://files.rcsb.org/download"
EMDB_FILES = "https://ftp.ebi.ac.uk/pub/databases/emdb/structures"

@dataclass(frozen=True)
class FileSpec:
    """One file an entry needs.

    Attributes:
        file_name: File name inside the entry folder.
        url: Download URL; ``None`` for files made from another one (``mtz``).
        file_type: The name of the file type it is recorded under in the ``file``
            table, e.g. ``"sf_cif"``; empty (the default): that of the file type
            that lists it.
        gunzip: Whether the URL serves gzip data to decompress.
        group: Files of one group are fetched together, in order (``-sf.cif``
            and the ``.mtz`` made from it); default: each file on its own.
    """

    file_name: str
    url: str | None
    file_type: str = ""
    gunzip: bool = True
    group: str = ""


MAP_SUFFIXES = (".mrc", ".map", ".ccp4")
SKIP_IN_NAME = ("half", "mask", "msk")  # prefer the full map over half maps and masks


class FileType:
    """Base class of file types; subclasses implement ``plan`` and ``find``.

    Attributes:
        name: The file type's name (``"cif"``, ``"mtz"``): what
            ``db.download(file_types=[...])`` takes and validators read as
            ``<name>_path``. A Python identifier.
        many: Whether an entry can have several files of this type; validators
            then read them with ``<name>_paths`` (a list).
    """

    name = ""
    many = False

    def plan(self, entry: dict) -> list[FileSpec]:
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

    def download(self, entry: str | Mapping, folder, connections: int = 4) -> list[Path]:
        """Download this type's files of one entry into a folder, without a database.

        Files already in the folder are kept, so running it again only
        fetches what is missing.

        Args:
            entry: The entry's ID, whose row (``method``, ``emdb_ids``, ...)
                is fetched from RCSB; or the row itself, a dict with ``id``
                and what ``plan`` reads (e.g. the fields of a
                ``UrlFile`` template).
            folder: The folder to download into; created if missing.
            connections: Concurrent downloads.

        Returns:
            The files of this type in the folder (``find``), the primary one
            first; empty if the type does not apply to the entry (an EM map
            of an X-ray entry) or the server has no such file.

        Raises:
            ValueError: If RCSB does not know the entry ID.
            RuntimeError: If a download failed (after retries).
        """
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        from tfvp.download.downloader import Downloader
        from tfvp.download.runner import download_entry

        row = dict(entry) if isinstance(entry, Mapping) else _rcsb_row(entry)
        folder = Path(folder)

        async def fetch() -> list[dict]:
            async with Downloader(connections=connections) as downloader:
                return await download_entry({self.name: self}, row, folder, downloader,
                                            needed=lambda spec: not (folder / spec.file_name).is_file())

        with ThreadPoolExecutor(1) as pool:  # its own event loop: works inside Jupyter too
            results = pool.submit(asyncio.run, fetch()).result()
        failed = [f"{r['spec'].file_name}: {r['error']}" for r in results if r["status"] == "error"]
        if failed:
            raise RuntimeError(f"Downloading {row['id']} failed: {'; '.join(failed)}")
        return self.find(folder, row["id"])


def _rcsb_row(entry_id: str) -> dict:
    """An entry's row as the database stores it, from RCSB."""
    from tfvp.rcsb import RcsbClient

    rows, _ = RcsbClient().entries([entry_id])
    if not rows:
        raise ValueError(f"RCSB has no entry {entry_id!r}")
    return rows[0]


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

    def plan(self, entry: dict) -> list[FileSpec]:
        url, file_name = self._fill(self.url, entry), self._fill(self.file_name, entry)
        if url is None or file_name is None:
            return []
        return [FileSpec(file_name, url, gunzip=self.gunzip)]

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

    def plan(self, entry: dict) -> list[FileSpec]:
        name = f"{entry['id']}.{self.extension}"
        return [FileSpec(name, f"{RCSB_FILES}/{name}.gz")]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        found = [p for p in _files(folder) if p.suffix.lower() == f".{self.extension}"
                 and not p.name.lower().endswith("-sf.cif")]
        # {id}.cif first: other .cif files (an assembly, a file type of your own) are not the model
        return sorted(found, key=lambda p: p.stem.lower() != entry_id.lower())


class StructureFactors(FileType):
    """``{id}-sf.cif``: deposited structure factors, for diffraction entries that have them."""

    name = "sf_cif"

    def plan(self, entry: dict) -> list[FileSpec]:
        if not any(m in _methods(entry) for m in DIFFRACTION_METHODS) or entry.get("has_experimental_data") == 0:
            return []
        name = f"{entry['id']}-sf.cif"
        return [FileSpec(name, f"{RCSB_FILES}/{name}.gz", file_type="sf_cif", group="mtz")]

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

    def plan(self, entry: dict) -> list[FileSpec]:
        sources = StructureFactors().plan(entry)
        if not sources:
            return []
        return [*sources, FileSpec(f"{entry['id']}.mtz", None, file_type="mtz", group="mtz")]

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

    name = "em_map"

    def plan(self, entry: dict) -> list[FileSpec]:
        emd = _first_emdb(entry)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return [FileSpec(f"emd_{number}.map", f"{EMDB_FILES}/{emd}/map/emd_{number}.map.gz")]

    def find(self, folder: Path, entry_id: str) -> list[Path]:
        maps = [p for p in _files(folder) if p.name.lower().endswith(MAP_SUFFIXES)]
        primary = [p for p in maps if not any(word in p.name.lower() for word in SKIP_IN_NAME)]
        return primary + [p for p in maps if p not in primary]


class EmdbHeader(FileType):
    """The EMDB header (``emd-{n}.xml``) of the entry's map: resolution, recommended contour level."""

    name = "em_header"

    def plan(self, entry: dict) -> list[FileSpec]:
        emd = _first_emdb(entry)
        if emd is None:
            return []
        number = emd.split("-")[-1]
        return [FileSpec(f"emd-{number}.xml", f"{EMDB_FILES}/{emd}/header/emd-{number}.xml", gunzip=False)]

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


#: The names of the built-in file types, which ``download`` fetches by default.
FILE_TYPES = tuple(BUILT_IN)
