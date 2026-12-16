# Download: your own file types

`db.download` and `db.update` download each entry's files by **file
type**: `cif` and `pdb` (the model), `sf_cif` and `mtz` (structure factors
and the MTZ made from them), `em_map` and `em_header` (the EMDB map and its
header). A file type of your own is a `tfvp.download.filetypes.FileType`
with a `name`. The quickest is a `UrlFile`, one file per entry from a URL
template:

```python
from tfvp.download.filetypes import UrlFile

assembly = UrlFile("assembly", "https://files.rcsb.org/download/{id}-assembly1.cif.gz",
                   file_name="{id}-assembly1.cif")
```

The template's fields are the entry's columns (`{id}`, `{method}`, ...)
and attribute values (an attribute with several values gives its first);
an entry without a value gets no file. `.gz` URLs are decompressed while
downloading.

## On its own

A file type needs no database: `download` fetches one entry's files into
a folder and returns them. This is how to test it while writing it.

```python
assembly.download("5rvt", "5rvt")
```

```text
[PosixPath('5rvt/5rvt-assembly1.cif')]
```

The entry's row (method, EMDB IDs, ...) comes from RCSB; files already in
the folder are kept, so a second call fetches nothing. See also
[Download: on its own](../guide/download.md#on-its-own-files-of-particular-entries).

## In a database

Passed in `file_types`, it is part of the database's definition, and
`download` and `update` fetch it like the built-in types:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

db = tfvp.Database(queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["5RVT"])},
                   data_root="structures", layout="{entry}", attributes=[],
                   file_types=[assembly])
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

## What `plan` gets and returns

When a URL template cannot say it (the file applies to some entries only,
an entry has several), subclass `FileType`. It has two methods:

- `plan(entry)`: what to download, as
  `tfvp.download.filetypes.FileSpec(file_name, url)`; `[]` if the type
  does not apply. `entry` is the entry's row: `id`, `method`, `emdb_ids`,
  ... and its attribute values. A file type learns about the entry only
  from these: data such as EMDB IDs comes from the search.
- `find(folder, entry_id)`: the files of that type in an entry folder, the
  primary one first.

The built-in types are short examples. Every EMDB map of an entry, which
the built-in `em_map` does not download (it takes the first), is

```python
from tfvp.download.filetypes import EMDB_FILES, FileSpec, FileType

class AllEmdbMaps(FileType):
    """Every EMDB map of a cryo-EM entry."""
    name = "all_maps"
    many = True

    def plan(self, entry):
        return [FileSpec(f"emd_{emd[4:]}.map", f"{EMDB_FILES}/{emd}/map/emd_{emd[4:]}.map.gz")
                for emd in entry.get("emdb_ids") or []]

    def find(self, folder, entry_id):
        return sorted(folder.glob("emd_*.map"))

[spec.file_name for spec in AllEmdbMaps().plan({"id": "10gh", "emdb_ids": ["EMD-45172", "EMD-75151"]})]
```

```text
['emd_45172.map', 'emd_75151.map']
```

A `FileSpec` can also say `gunzip=False` (the server sends the file as it
is) and `group`: files of one group are fetched in order, and a later one
is skipped if an earlier one fails (the `.mtz`, `url=None`, is made from
the `-sf.cif`).

## Writing your own

| On the class | Meaning |
|---|---|
| `name` | The file type's name: what `download(file_types=[...])` takes, the `kind` in the `file` table, and the parameter a validator reads it through, `<name>_path`. A Python identifier |
| `many` | `True` if an entry can have several files of the type; validators then take them as a list, `<name>_paths` |
| `settings()` | The arguments that recreate the file type (see [Reopening](#reopening)); `UrlFile` and `Model` have one |

## How the database runs them

`db.download(file_types=[...])`, and the download part of `db.update`,
runs the same code as `FileType.download`, `download_entry` in
`tfvp.download.runner`, for every entry that still needs files:

1. **Plan** (`plan_entry`). Each wanted file type's `plan(entry)` lists
   the entry's files. `entry` is its row in the database: the columns of
   the `entry` table and its attribute values. A file two types list is
   fetched once. The database skips files the `file` table records as
   downloaded for the entry's current version; `FileType.download` skips
   files already in the folder.
2. **Fetch** (`download_group` for each group). Files are downloaded into
   the entry folder, many at a time (`connections`, shared by all
   entries), under a temporary name that becomes the file's name only
   when it is complete; `.gz` data is decompressed on the way.
3. **Record** (database only). Each file gets a row in the `file` table:
   its file type, status (`ok`; `unavailable` when the server has no such
   file, e.g. no structure factors for a cryo-EM entry; or `error`,
   retried next run), size and checksum.

`update` chooses the file types itself: those named by the validators'
parameters (`cif_path` → `cif`), so a file is downloaded only if a
validator reads it. With `keep_files=False` the files it downloaded are
deleted once the entry is validated.

## Where the results are used

Validators do not read the `file` table. Before validating an entry, the
runner asks each file type's `find(folder, entry_id)` for the files in
the entry folder, so a file put there by hand counts like a downloaded
one, and a validator gets the first as `<name>_path` or all of them as
`<name>_paths` (`assembly_path`, `all_maps_paths`; see [your own
validators](validate.md)).

## Reopening

The database stores a file type as its import path and the arguments its
`settings()` method returns, and `tfvp.Database.open` recreates it. A
class defined in a notebook cannot be imported again: pass it again when
opening, `tfvp.Database.open(path, file_types=[AllEmdbMaps()])`. Changing
or removing a file type is a change to the definition, which
`accept_changes=True` confirms; files already downloaded stay.
