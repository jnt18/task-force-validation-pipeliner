# Download: your own file types

`db.download` and `db.update` download each entry's files by **file
type**: `cif` and `pdb` (the model), `sf_cif` and `mtz` (structure factors
and the MTZ made from them), `em_map` and `em_header` (the EMDB map and its
header). A file type of your own is a `tfvp.download.filetypes.FileType`
with a `name` and a `download` method that fetches an entry's files. The
quickest is a `UrlFile`, one file per entry from a URL template:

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

A file type needs no database: call `download` with the entry's columns
it reads and a folder, and it fetches the files there and returns them.
This is how to test it while writing it.

```python
assembly.download(id="5rvt", folder="5rvt")
```

```text
[PosixPath('5rvt/5rvt-assembly1.cif')]
```

Files already in the folder are kept, so a second call fetches nothing.
`tfvp.download.runner.download_entry` runs several types for an entry and
gets the columns from RCSB (see [Download: on its
own](../guide/download.md#on-its-own-files-of-particular-entries)).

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

## What `download` gets and returns

When a URL template cannot say it (the file applies to some entries only,
an entry has several), subclass `FileType` and write `download`. Its
parameters name what it reads, as an attribute's `compute` and a
validator's `run` do; `tfvp.download.runner` fills them:

| Parameter name | Value |
|---|---|
| A column of `db.entries()` | The entry's value: `id`, `method`, `version`, `emdb_ids`, `has_experimental_data`, ... and its attribute values |
| `**columns` | All of them (`UrlFile` takes this, for its templates) |
| `fetch` | `fetch(url, file_name)` downloads one file into the entry folder and returns its path, or `None` if the server has no such file |
| `folder` | The entry folder |

`download` returns the type's files, the primary one first, or `[]` if
the type does not apply to the entry. A file type learns about the entry
only from its columns: data such as EMDB IDs comes from the search.

The built-in types are short examples. Every EMDB map of an entry, which
the built-in `em_map` does not download (it takes the first), is

```python
from tfvp.download.filetypes import EMDB_FILES, FileType

class AllEmdbMaps(FileType):
    """Every EMDB map of a cryo-EM entry."""
    name = "all_maps"
    many = True

    def download(self, emdb_ids: list, fetch) -> list:
        maps = [fetch(f"{EMDB_FILES}/{emd}/map/emd_{emd[4:]}.map.gz", f"emd_{emd[4:]}.map")
                for emd in emdb_ids or []]
        return [path for path in maps if path is not None]

    def find(self, folder, entry_id):
        return sorted(folder.glob("emd_*.map"))
```

`fetch` is any function, so a type can be tried without downloading
gigabytes of maps:

```python
asked = []
AllEmdbMaps().download(emdb_ids=["EMD-45172", "EMD-75151"], fetch=lambda url, file_name: asked.append(file_name))
asked
```

```text
['emd_45172.map', 'emd_75151.map']
```

`fetch` also takes `gunzip=False` for a server that sends the file as it
is (by default `.gz` URLs are decompressed). A type can make files from
the ones it fetched: `Mtz` fetches the `-sf.cif` and converts it.

## Writing your own

| On the class | Meaning |
|---|---|
| `name` | The file type's name: what `download(file_types=[...])` takes, the `kind` in the `file` table, and the parameter a validator reads it through, `<name>_path`. A Python identifier |
| `many` | `True` if an entry can have several files of the type; validators then take them as a list, `<name>_paths` |
| `settings()` | The arguments that recreate the file type (see [Reopening](#reopening)); `UrlFile` and `Model` have one |
| `find(folder, entry_id)` | The files of the type in an entry folder, the primary one first; validators get their files from it, so files put there by hand count too |

## How the database runs them

`db.download(file_types=[...])`, and the download part of `db.update`,
runs each file type's `download` for every entry that needs it, through
`download_type` in `tfvp.download.runner`:

1. **Which file types an entry needs** (database only). The `download`
   table records each (entry, file type), as the `validation` table
   records each step. A type runs for an entry without a record for its
   current revision, whose last download failed, or one of whose files is
   gone (deleted by hand, or by `keep_files=False` when a validator needs
   it again).
2. **Download** (`download_type`). Each (entry, file type) runs in a pool
   of threads. Its `fetch` skips files the database has up to date,
   fetches a file two types ask for once (the `-sf.cif` of `sf_cif` and
   `mtz`), and goes through one shared downloader: `connections` files at
   a time, retried when a connection fails, written under a temporary
   name that becomes the file's name only when it is complete. A type that
   raises is recorded as `error: ...`; the others go on.
3. **Record** (database only). The `download` table gets the type's
   status: `ok`, `not_applicable` (it gave nothing and asked for nothing),
   `unavailable` (the server had nothing) or `error: ...`, retried next
   run. The `file` table gets each file: its file type, status, size and
   URL.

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
