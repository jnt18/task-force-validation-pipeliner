---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.update
---

# Search, download, validate

`db.update()` runs the three stages, in this order:

1. **Search.** Every query is searched in batched requests to RCSB for the
   polymer entities released or revised between `start` and `end`; their
   entries' metadata (title, method, dates, version, deposited resolution
   and R values) is fetched, the [attributes](../database/attributes.md) are computed
   and each entry gets its folder from the [layout](../database/layout.md). The whole
   search finishes before anything is downloaded.
2. **Download.** For each entry that needs files, the chosen file types are
   downloaded into its folder (see [Data root](../database/data_root.md)).
3. **Validate.** For each entry, the [Validation](../validation/index.md) it
   still needs are run, and each entry's `README.md` is written.

Downloads run in a background thread, a couple of entries ahead of
validation. Only the search is on by default, so you can look before
downloading anything:

```python
db.update(start="beginning")                            # search everything
db.entries()                                            # what was found, and where it would go
db.update(search=False, download=True, validate=True,   # download and validate it
          steps=["phenix_molprobity", "phenix_cablam"])
```

Downloading and validating need a [data root](../database/data_root.md). Progress bars
show each stage, in a terminal and in Jupyter notebooks; `update()` returns
the counts of each stage.

## Arguments

| Argument | Default | Meaning |
|---|---|---|
| `start`, `end` | `"last_update"`, `"today"` | The dates to search (see below) |
| `queries` | `"all"` | Names of the queries to search |
| `entries` | `"all"` | Entry IDs to download and validate |
| `search` | `True` | `False`: no search; work on the entries already found |
| `download` | `False` | `True`: download the files the entries need |
| `validate` | `False` | `True`: run the validation `steps`; without `download`, on the files already downloaded |
| `file_types` | `("cif", "pdb", "mtz", "em_map")` | Files to download (see [Data root](../database/data_root.md)) |
| `steps` | none | The steps to run, required with `validate=True`: step names (`tfvp.steps` has lists of them) and your own step classes (see [Choosing the steps](../validation/index.md#choosing-the-steps)) |
| `step_options` | `{}` | `{step: {option: value}}`, e.g. `{"em_map_fit": {"resolution": 3.5}}` |
| `keep_files` | `True` | `False`: delete the input files this run downloaded once the entry is validated |
| `readme` | `True` | Write `README.md` for each entry validated; `"all"` also rewrites every other entry's (e.g. after adding an attribute, which the README's overview lists); `False` none |
| `force` | `False` | Run the steps again even if their results are up to date |
| `retry_failed` | `False` | Run steps again that ended with an error |
| `connections`, `prefetch` | `20`, `2` | Concurrent downloads; entries downloaded ahead of validation |

## Dates

- `end` is `"today"` or a date (`"YYYY-MM-DD"`).
- `start` is `"last_update"`, `"beginning"` or a date. `"last_update"`
  continues each query from the last day it was searched up to (that day is
  searched again, for later releases on the same day). It is an error for a
  query that was never searched, so a new query is started deliberately:
  `db.update(start="beginning", queries=["H5N1"])`.
- **Gaps.** If the dates searched for a query do not join up, you get a
  warning that names the missing days:

  ```text
  UserWarning: Query 'H1N1' has never been searched for 2026-11-26 to 2026-12-02; entries
  released or revised then are missing. Run with start/end set to fill the gap.
  ```

A weekly run is then just:

```python
db = tfvp.Database.open("influenza.sqlite")
db.update(download=True, validate=True, steps=["xtriage", "molprobity", "cablam"])
```

## Keeping only the numbers

The validation outputs in each entry's `validation/` folder and the
database are the results; the downloaded files are only inputs. With
`keep_files=False`, `update()` deletes each entry's input files once it is
validated, so only a few entries' files are on disk at a time:

```python
db.update(download=True, validate=True, keep_files=False, file_types=["cif", "pdb", "mtz"],
          steps=["xtriage", "cablam", "clashscore"])
```

It deletes only files it downloaded itself, so files from earlier runs are
kept. If you later add a step that needs the deleted files, `update()`
downloads them again.

## What is done again, and what is not

Downloading and validating cover every entry that still needs it, not
only those found in this run's dates. So a run that was interrupted, by a
crash, Ctrl-C or a lost connection, is finished by the next one, and adding
a file type or a step is running again with it included:

```python
db.update(search=False, validate=True, steps=["xtriage", "molprobity", "cablam", "clashscore"])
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
  with `retry_failed=True`. A step never stops the run: an unreadable model
  or a failing README is recorded for that entry and the run goes on. The error is in `db.sql("SELECT * FROM
  validation")` and the entry's `validation/validation_summary.json`.
