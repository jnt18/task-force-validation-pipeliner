---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.update
  - tfvp.Database.search
  - tfvp.Database.download
  - tfvp.Database.validate
  - tfvp.Database.write_readmes
  - tfvp.Database.remove#removing-what-a-search-found
---

# Search, download, validate

A database is filled in three stages, each a method:

1. **`db.search(start, end)`.** Every query is searched in batched
   requests to RCSB for the polymer entities released or revised between
   `start` and `end`; their entries' metadata (title, method, dates,
   version, deposited resolution and R values) is fetched, the
   [attributes](../database/attributes.md) are computed and each entry gets
   its folder from the [layout](../database/layout.md). Changes the tables
   `query`, `coverage`, `entry`, `entity`, `entity_query`, `attribute_done`
   and `cache`.
2. **`db.download(file_types)`.** For each entry that needs files, the
   chosen file types are downloaded into its folder (see
   [Data root](../database/data_root.md)). Changes the `file` table.
3. **`db.validate(steps)`.** For each entry, the
   [validation steps](../validation/index.md#choosing-the-steps) it still
   needs are run on the files downloaded, and each entry's `README.md` is
   written. Changes the tables `validation` and `metric`.

**`db.update(steps)`** runs all three, and is the fastest way to do so:
downloads run in a background thread, a couple of entries ahead of
validation, so an entry is validated as soon as its files are there; and
only the file types the steps read are downloaded (each step's
`file_types`). Use the stages on their own to look before downloading, or
to validate files you already have:

```python
found = db.search(start="beginning")                    # search everything; the IDs of the entries found
db.entries(found)                                       # what was found, its attributes, where it would go
db.download(file_types=["cif", "pdb"], entries=found)   # download it
db.validate(steps=["phenix_molprobity", "phenix_cablam"], entries=found)
db.metrics(entries=found)
```

`search` returns the IDs of the entries it found. Passed as `entries` to
`download`, `validate`, `entries()`, `entities()` and `metrics()`, they
limit each to this search's entries. Without `entries`, `download` and
`validate` work on every entry in the database that still needs it, from
whichever search found it, which is what `update` does.

and later, all at once:

```python
db.update(steps=["phenix_molprobity", "phenix_cablam"])
```

Downloading and validating need a [data root](../database/data_root.md).
Progress bars show each stage, in a terminal and in Jupyter notebooks; each
method returns the counts of its stages, and each run is recorded in the
`run` table. `db.write_readmes()` rewrites every entry's README, for
example after adding an attribute, which the README's overview lists.

## Arguments

| Argument | Of | Default | Meaning |
|---|---|---|---|
| `start`, `end` | `search`, `update` | `"last_update"`, `"today"` | The dates to search (see below) |
| `queries` | `search`, `update` | `"all"` | Names of the queries to search |
| `file_types` | `download`, `update` | all (`download`); those the steps read (`update`) | Files to download (see [Data root](../database/data_root.md)) |
| `entries` | `download`, `validate`, `update` | `"all"` | Entry IDs to download and validate, e.g. those `search` returned; `"all"`: every entry that still needs it |
| `steps` | `validate`, `update` | — | The steps to run: step names (`tfvp.steps` has lists of them) and your own step classes (see [Choosing the steps](../validation/index.md#choosing-the-steps)) |
| `step_options` | `validate`, `update` | `{}` | `{step: {option: value}}`, e.g. `{"em_map_fit": {"resolution": 3.5}}` |
| `readme` | `validate`, `update` | `True` | Write `README.md` for each entry validated; `False` none |
| `force` | `validate`, `update` | `False` | Run the steps again even if their results are up to date |
| `retry_failed` | `validate`, `update` | `False` | Run steps again that ended with an error |
| `keep_files` | `update` | `True` | `False`: delete the input files this run downloaded once the entry is validated |
| `connections` | `download`, `update` | `20` | Concurrent downloads |
| `prefetch` | `update` | `2` | Entries downloaded ahead of validation |

## Dates

- `end` is `"today"` or a date (`"YYYY-MM-DD"`).
- `start` is `"last_update"`, `"beginning"` or a date. `"last_update"`
  continues each query from the last day it was searched up to (that day is
  searched again, for later releases on the same day). It is an error for a
  query that was never searched, so a new query is started deliberately:
  `db.search(start="beginning", queries=["H5N1"])`.
- **Gaps.** If the dates searched for a query do not join up, you get a
  warning that names the missing days:

  ```text
  UserWarning: Query 'H1N1' has never been searched for 2026-11-26 to 2026-12-02; entries
  released or revised then are missing. Run with start/end set to fill the gap.
  ```

A weekly run is then just:

```python
db = tfvp.Database.open("influenza.sqlite")
db.update(steps=["xtriage", "molprobity", "cablam"])
```

## Keeping only the numbers

The validation outputs in each entry's `validation/` folder and the
database are the results; the downloaded files are only inputs. With
`keep_files=False`, `update()` deletes each entry's input files once it is
validated, so only a few entries' files are on disk at a time:

```python
db.update(steps=["xtriage", "cablam", "clashscore"], keep_files=False)
```

It deletes only files it downloaded itself, so files from earlier runs are
kept. If you later add a step that needs the deleted files, `update()`
downloads them again.

## Removing what a search found

If a search found entries you do not want, for example because a query
was too broad, pass what it returned to `remove`:

```python
found = db.search(start="2026-11-01")
db.entries(found)                          # not what you wanted
db.remove(entries=found)                   # the database as before the search
db.remove(entries=found, delete_folders=True)  # also deletes their folders, if downloaded
```

`remove` deletes the entries with their entities, attribute values, file
records, validation results and metrics (the tables `entry`, `entity`,
`entity_query`, `attribute_done`, `file`, `validation`, `metric`,
`revision` and `rmsd_pair`). Entries found by an earlier search too are
removed as well, as are the files and results they had. The folders in the
data root stay unless `delete_folders=True`.

The dates searched are kept, so the next search from `"last_update"` does
not find the entries again. Change the query first (a changed query is
searched again from the beginning; see
[Changing the definition](../database/accept_changes.md)), or search the
dates again with `start` and `end` to find them on purpose.
`db.remove(queries=[...])` removes whole queries with what only they found
(see [Queries](../database/queries.md#removing-a-query-and-what-it-found)).
Afterwards, `db.write_protein_folders()` and `db.write_reports()` bring the
protein folder READMEs and weekly reports up to date.

## What is done again, and what is not

Downloading and validating cover every entry that still needs it, not
only those found in this run's dates. So a run that was interrupted, by a
crash, Ctrl-C or a lost connection, is finished by the next one, and adding
a step is running again with it included (`validate` on its own uses the
files already downloaded):

```python
db.validate(steps=["xtriage", "molprobity", "cablam", "clashscore"])
```

- **A file** is downloaded again only if it is missing, failed, belongs to
  an older revision of the entry, or was deleted by `keep_files=False` and a
  step needs it.
- **A step** runs again for an entry only if it has no result, the entry was
  revised since, the step's `version` went up, it had no input (or did not
  apply) and a file was downloaded since, or `force=True` (`retry_failed=True`
  for steps that failed).
  Files of a newly added type are validated in the same run: steps that
  lacked input run once the files arrive, also with `keep_files=False`
  (the deleted inputs are fetched again for them).
- **A revised entry** loses its older revision's results before its steps
  run again, so a step that now fails or lacks input does not leave the old
  revision's numbers in its README.
- **Superseded entries** are kept and marked (`superseded_by`), with their
  results; they are not downloaded or validated again.
- **A failed step** is not run again on its own: fix the cause, then run
  `validate` or `update` with `retry_failed=True`. A step never stops the run: an unreadable model
  or a failing README is recorded for that entry and the run goes on. The error is in `db.sql("SELECT * FROM
  validation")` and the entry's `validation/validation_summary.json`.
