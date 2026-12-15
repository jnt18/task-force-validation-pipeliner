# Data root (`data_root`)

`data_root` is the folder the entries' files and validation results go to,
one folder per entry as given by the [layout](layout.md). Only downloading
and validating need it; searching does not. So it can be given when the
database is defined, or later, before the first download:

```python
db = tfvp.Database.open("influenza.sqlite", data_root="data")
db.download(file_types=["cif", "pdb", "mtz"])
```

It is stored in the database (relative to the database file), so later
sessions need not repeat it. Without one, `download()`, `validate()`, `update()`,
and `write_readmes()` stop before doing anything and say how to set it:

```text
tfvp.MissingDataRoot: This database has no data_root, the folder for downloads and
validation results; give it one with tfvp.Database.open('/…/influenza.sqlite', data_root=...)
```

Giving a data root to a database that has none is not a change. Changing it
later is (see [Changing the definition](accept_changes.md)); the entry
folders are not moved then, so move them yourself.

## A data root that already holds data

If the data root already holds entry folders, from a database whose file
was lost, the task force's repository, files downloaded with another tool
or your own models, the database lists what it can read from them and
asks whether to read it in: see [Existing data](read_existing.md).

## An entry folder

For example `data/pdb/Neuraminidase/H3N2/9z45/`:

| File | What |
|---|---|
| `9z45.cif`, `9z45.pdb` | The model (file types `cif` and `pdb`; very large entries have no `.pdb`) |
| `9z45-sf.cif`, `9z45.mtz` | Deposited structure factors and the MTZ converted from them (file type `mtz`, X-ray entries with deposited data) |
| `emd_1234.map`, `emd-1234.xml` | Map and header of each EMDB entry (file type `em_map`, cryo-EM entries) |
| `README.md` | Overview, the validation results and links, written by `validate()` and `update()` |
| `validation/` | Every validation tool's output (see [Validation](../validation/index.md)) and `validation_summary.json`, the findings of all steps |

`download(file_types=[...])` chooses which files are downloaded, and
`update` downloads those its steps read; types that do not apply to an
entry (a map of a crystal structure) are skipped.

- **Only the results.** `update(..., keep_files=False)` deletes the input
  files a run downloaded once their entry is validated, so only a few
  entries' files are on disk at a time; the `validation/` folders and the
  database are the results. Files from earlier runs are kept, and deleted
  ones are downloaded again if a later step needs them.
- **Interrupted downloads** need nothing: files are written to `*.part`
  first, and complete files left on disk are recorded the next time they are
  needed instead of being downloaded again.
