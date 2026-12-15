---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.download
---

# Download

`db.download(file_types)` downloads the chosen files of the database's
entries from RCSB PDB (and EMDB, for maps) into each entry's folder in the
[data root](../database/data_root.md), as given by the
[layout](../database/layout.md). It downloads several files at once, writes
each to `*.part` first so an interrupted download never leaves a partial
file, and records every file in the `file` table. It returns the counts of
files `ok`, `unavailable` (the entry has none of that type, e.g. no
structure factors deposited) and `error`.

## On its own: files of particular entries

To download the files of particular entries, query them by ID. Their IDs
can come from anywhere, for example from an rcsb-api search, which returns
entry IDs:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

query = ((attrs.rcsb_entity_source_organism.scientific_name == "Severe acute respiratory syndrome coronavirus 2")
         & (attrs.rcsb_entry_info.resolution_combined <= 0.8))
ids = list(query())
ids
```

```text
['44PS', '7KR0', '9CY0']
```

```python
entry_id = attrs.rcsb_entry_container_identifiers.entry_id
db = tfvp.Database(queries={"mine": entry_id.in_(ids)}, data_root="structures", layout="{entry}", attributes={})
db.search(start="beginning")
db.download(file_types=["cif", "mtz"])
```

```text
{'files': {'ok': 9, 'unavailable': 0, 'error': 0}}
```

This takes a few seconds and gives one folder per entry:

```text
structures/
├── 44ps/  44ps.cif  44ps-sf.cif  44ps.mtz
├── 7kr0/  7kr0.cif  7kr0-sf.cif  7kr0.mtz
└── 9cy0/  9cy0.cif  9cy0-sf.cif  9cy0.mtz
```

`layout="{entry}"` names each folder after its entry; `attributes={}`
leaves out the attributes, which only matter here if the layout uses them
(`"{protein}/{entry}"` sorts the folders by protein, see
[Layout](../database/layout.md)). A query by ID also works for a list typed
by hand: `entry_id.in_(["5rvt", "5rvu"])`.

The database records what it downloaded, so running `download` again
fetches only what is missing, and new entries can be added by searching
another query; with a database file (`tfvp.Database("structures.sqlite",
...)`) this also works in later sessions. To download only some of the
database's entries, pass their IDs, for example those a search returned:

```python
found = db.search(start="2026-01-01")
db.download(file_types=["pdb"], entries=found)
```

```text
{'files': {'ok': 1, 'unavailable': 0, 'error': 0}}
```

What is in the folders can be listed with SQL:

```python
db.sql("SELECT entry_id, name, kind, status, size FROM file WHERE entry_id = '7kr0'")
```

```text
┌──────────┬─────────────┬────────┬────────┬──────────┐
│ entry_id ┆ name        ┆ kind   ┆ status ┆ size     │
╞══════════╪═════════════╪════════╪════════╪══════════╡
│ 7kr0     ┆ 7kr0-sf.cif ┆ sf_cif ┆ ok     ┆ 12339712 │
│ 7kr0     ┆ 7kr0.cif    ┆ cif    ┆ ok     ┆ 668616   │
│ 7kr0     ┆ 7kr0.mtz    ┆ mtz    ┆ ok     ┆ 7155960  │
└──────────┴─────────────┴────────┴────────┴──────────┘
```

## File types

| File type | Files | For |
|---|---|---|
| `cif` | `9z45.cif`, the model in mmCIF | every entry |
| `pdb` | `9z45.pdb`, the model in PDB format | entries small enough for the format |
| `mtz` | `9z45-sf.cif`, the deposited structure factors, and `9z45.mtz` converted from them | X-ray entries with deposited data |
| `em_map` | `emd_1234.map` and `emd-1234.xml`, each EMDB map and its header | cryo-EM entries |

The default is all of them. Types that do not apply to an entry are
skipped. `update` downloads only the types its validation steps read.

## Arguments

| Argument | Default | Meaning |
|---|---|---|
| `file_types` | all | The file types above |
| `entries` | `"all"` | Entry IDs to download, e.g. those `search` returned; `"all"`: every entry that still needs files |
| `connections` | `20` | Concurrent downloads |

## What is downloaded again

A file is downloaded again only if it is missing, its download failed, it
belongs to an older model of the entry (a new major version: RCSB raises
the major version when the coordinates change, the minor version for
other changes, which keep the files), or it was deleted by
`update(keep_files=False)` and a step needs it. Complete files already in
an entry's folder that the database does not know, for example after an
interrupted run, are recorded instead of downloaded again if they are newer
than the entry's last revision. Entries read from
[existing files](../database/read_existing.md) that RCSB does not have are
never downloaded.
