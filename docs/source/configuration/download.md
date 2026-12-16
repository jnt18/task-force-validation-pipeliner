# Download: your own files

`db.download` and `db.update` download each entry's files by **file
type**: `cif` and `pdb` (the model), `sf_cif` and `mtz` (structure factors
and the MTZ made from them), `em_map` and `em_header` (the EMDB map and its
header). A database can add its own, defined with the database like
attributes and stored with it.

## On its own

Each file type is an object in `tfvp.download.filetypes` (the built-in ones are
`Model("cif")`, `Model("pdb")`, `StructureFactors()`, `Mtz()`,
`EmdbMap()` and `EmdbHeader()`). Its `download` fetches one entry's files
into a folder, without a database, and returns them:

```python
from tfvp.download.filetypes import Model, Mtz

Model("cif").download("5rvt", "5rvt"), Mtz().download("5rvt", "5rvt")
```

```text
([PosixPath('5rvt/5rvt.cif')], [PosixPath('5rvt/5rvt.mtz')])
```

- **The entry's row.** Given an ID, `download` fetches the entry's row
  from RCSB, as `search` stores it, because some types depend on it: the
  structure factors exist only for diffraction entries, the map comes
  from the EMDB IDs. A dict with `id` and the fields the type reads
  (`{"id": "5rvt", "uniprot": "P0DTD1"}`) needs no request.
- **Nothing to download.** A type that does not apply, or a file the
  server does not have, gives `[]`: `EmdbMap().download("5rvt", "5rvt")` for
  this X-ray entry. An ID RCSB does not know raises `ValueError`, a failed
  download `RuntimeError`.
- **Again.** Files already in the folder are kept: a second call
  downloads only what is missing. `Mtz` also keeps the `-sf.cif` it is
  made from.

With a database, `db.download(entries=[...])` works only on entries a
search has stored; other IDs are an error that points here.

## From a URL

`tfvp.download.filetypes.UrlFile` downloads one file per entry from a URL template.
The template's fields are the entry's columns (`{id}`, `{method}`, ...)
and attribute values (an attribute with several values gives its first);
an entry without a value gets no file.

```python
import tfvp
from rcsbapi.search import search_attributes as attrs
from tfvp.download.filetypes import UrlFile

assembly = UrlFile("https://files.rcsb.org/download/{id}-assembly1.cif.gz", name="{id}-assembly1.cif")
db = tfvp.Database(queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["5RVT"])},
                   data_root="structures", layout="{entry}", attributes={},
                   file_types={"assembly": assembly})
db.search(start="beginning")
db.download(file_types=["cif", "assembly"])
```

```text
{'files': {'ok': 2, 'unavailable': 0, 'error': 0}}
```

```text
structures/
└── 5rvt/  5rvt.cif  5rvt-assembly1.cif
```

The file is recorded in the `file` table with kind `assembly`, and a
validation step receives it as `assembly_path` ([your own
steps](validate.md)); `update` downloads it for the steps that take it.
`.gz` URLs are decompressed while downloading.

## Anything else: a class

When a URL template cannot say it (the file applies to some entries only,
an entry has several), subclass `tfvp.download.filetypes.FileType`. It has two
methods:

- `plan(entry)`: what to download, as `tfvp.download.filetypes.FileSpec(name,
  url)`; `[]` if the type does not apply. `entry` is the entry's row:
  `id`, `method`, `emdb_ids`, ... and its attribute values. A file type
  learns about the entry only from these: data such as EMDB IDs comes from
  the search.
- `find(folder, entry_id)`: the files of that type in an entry folder, the
  primary one first.

Set `many = True` if an entry can have several files of the type; steps
then take them as a list, `<kind>_paths`. The built-in types are short
examples: every EMDB map of an entry, which the built-in `em_map` does not
download (it takes the first), is

```python
from tfvp.download.filetypes import EMDB_FILES, FileSpec
from tfvp.download.filetypes import FileType

class AllEmdbMaps(FileType):
    """Every EMDB map of a cryo-EM entry."""
    many = True

    def plan(self, entry):
        return [FileSpec(f"emd_{emd[4:]}.map", f"{EMDB_FILES}/{emd}/map/emd_{emd[4:]}.map.gz")
                for emd in entry.get("emdb_ids") or []]

    def find(self, folder, entry_id):
        return sorted(folder.glob("emd_*.map"))

[spec.name for spec in AllEmdbMaps().plan({"id": "10gh", "emdb_ids": ["EMD-45172", "EMD-75151"]})]
```

```text
['emd_45172.map', 'emd_75151.map']
```

Pass it as `file_types={"all_maps": AllEmdbMaps()}`; a step takes
`all_maps_paths: list[Path]`.

## How downloads work

`db.download(file_types=[...])`, and the download part of `db.update`,
runs the same code as `FileType.download`, `download_entry` in
`tfvp.download.runner`, for every entry that still needs files. The
database adds only its bookkeeping: which files are needed and what came
back ([How tfvp runs a stage](../api/internals.md#how-tfvp-runs-a-stage)
compares this with validation).

1. **Plan.** Each wanted file type's `plan(entry)` lists the entry's
   files as `FileSpec(name, url)`. `entry` is its row in the
   database: the columns of the `entry` table and its attribute values
   (`UrlFile` fills its template from these). A file two types name is
   fetched once (`plan_entry`). The database skips files the `file` table
   records as downloaded for the entry's current version;
   `FileType.download` skips files already in the folder.
2. **Fetch** (`download_group` for each group). Files are downloaded into
   the entry folder, many at a time (`connections`, shared by all entries), under a temporary name that becomes the file's name
   only when it is complete; `.gz` data is decompressed on the way. Files
   of one group (`FileSpec(group=...)`) are fetched in order and a later
   one is skipped if an earlier one fails: the `.mtz` is made from the
   `-sf.cif` after it is downloaded.
3. **Record** (database only). Each file gets a row in the `file` table:
   its file type, status
   (`ok`; `unavailable` when the server has no such file, e.g. no
   structure factors for a cryo-EM entry; or `error`, retried next run),
   size and checksum.

`update` chooses the file types itself: those named by the steps'
parameters (`cif_path` → `cif`), so a file is downloaded only if a step
reads it. With `keep_files=False` the files it downloaded are deleted
once the entry is validated.

Steps do not read the `file` table. Before validating an entry, the
runner asks each file type's `find(folder, entry_id)` for the files in
the entry folder, so a file put there by hand counts like a downloaded
one, and a step gets the first as `<kind>_path` or all of them as
`<kind>_paths` ([your own steps](validate.md)).

## Reopening

The database stores a file type as its import path and the arguments its
`settings()` method returns (`UrlFile` has one). A class defined in a
notebook cannot be imported again: pass it again when opening,
`tfvp.Database.open(path, file_types={"all_maps": AllEmdbMaps()})`.
Changing or removing a file type is a change to the definition, which
`accept_changes=True` confirms; files already downloaded stay.
