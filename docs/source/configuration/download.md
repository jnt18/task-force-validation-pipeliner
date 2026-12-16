# Download: your own files

`db.download` and `db.update` download each entry's files by **file
type**: `cif` and `pdb` (the model), `sf_cif` and `mtz` (structure factors
and the MTZ made from them), `em_map` and `em_header` (the EMDB map and its
header). A database can add its own, defined with the database like
attributes and stored with it.

## From a URL

`tfvp.filetypes.UrlFile` downloads one file per entry from a URL template.
The template's fields are the entry's columns (`{id}`, `{method}`, ...)
and attribute values (an attribute with several values gives its first);
an entry without a value gets no file.

```python
import tfvp
from rcsbapi.search import search_attributes as attrs
from tfvp.filetypes import UrlFile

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
an entry has several), subclass `tfvp.filetypes.FileType`. It has two
methods:

- `downloads(entry)`: what to download, as `tfvp.fetch.FileSpec(name,
  kind, url)`; `[]` if the type does not apply. `entry` is the entry's row:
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
from tfvp.fetch import EMDB_FILES, FileSpec
from tfvp.filetypes import FileType

class AllEmdbMaps(FileType):
    """Every EMDB map of a cryo-EM entry."""
    many = True

    def downloads(self, entry):
        return [FileSpec(f"emd_{emd[4:]}.map", "all_maps", f"{EMDB_FILES}/{emd}/map/emd_{emd[4:]}.map.gz")
                for emd in entry.get("emdb_ids") or []]

    def find(self, folder, entry_id):
        return sorted(folder.glob("emd_*.map"))

[spec.name for spec in AllEmdbMaps().downloads({"id": "10gh", "emdb_ids": ["EMD-45172", "EMD-75151"]})]
```

```text
['emd_45172.map', 'emd_75151.map']
```

Pass it as `file_types={"all_maps": AllEmdbMaps()}`; a step takes
`all_maps_paths: list[Path]`.

## Reopening

The database stores a file type as its import path and the arguments its
`settings()` method returns (`UrlFile` has one). A class defined in a
notebook cannot be imported again: pass it again when opening,
`tfvp.Database.open(path, file_types={"all_maps": AllEmdbMaps()})`.
Changing or removing a file type is a change to the definition, which
`accept_changes=True` confirms; files already downloaded stay.
