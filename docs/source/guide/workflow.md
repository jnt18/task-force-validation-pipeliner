---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.update
  - tfvp.Database.write_readmes
---

# Workflow

A database is filled in three stages, each a method with a page of its own:

| Stage | Does | Changes the tables |
|---|---|---|
| [`db.search(start, end)`](search.md) | Finds the entries matching the queries that were released or revised between two dates, with their metadata and attributes | `query`, `coverage`, `entry`, `entity`, `entity_query`, `attribute_done`, `cache` |
| [`db.download(file_types)`](download.md) | Downloads the entries' files into their folders in the [data root](../database/data_root.md) | `file` |
| [`db.validate(steps)`](validate.md) | Runs the validation steps on the files and writes each entry's README | `validation`, `metric` |

**`db.update(steps)`** runs all three, and is how a database is normally
kept up to date. It is also the fastest way to run them: every download
and every step is a task that starts as soon as what it waits for is done,
so a step starts when the files it reads are there, while other entries
download; and only the file types the steps read are downloaded (each
step's `file_types`; see `tfvp.steps.describe()`).

Each stage also works on its own: [search](search.md) to get RCSB's data
on the entries as a table, [download](download.md) to fetch the files of
particular entries, [validate](validate.md) to validate models you already
have.

## One entry, without a database

`tfvp.run_entry` does for one entry what a database does for each: it
computes the attributes, downloads the files and runs the steps, each
reading what the one before gave. It is a quick way to try a setup,
your own attributes, file types and steps included, before building a
database with it:

```python
import tfvp
from tfvp.search.rcsb_attribute import RcsbAttribute

found = tfvp.run_entry("5rvt", "5rvt",
                       attributes=[RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description")],
                       steps=["reduce", "clashscore"])
found["steps"][["step", "status", "reason"]]
```

```text
         step status reason
0      reduce   done   None
1  clashscore   done   None
```

It returns a DataFrame per stage, by the argument's name: `attributes` (a
row per entity, from `tfvp.search.runner.compute_attributes`; see
[Search](search.md#attributes-without-a-database)), `file_types` (a row
per file type, from `tfvp.download.runner.download_entry`; see
[Download](download.md#on-its-own-files-of-particular-entries)) and
`steps` (a row per step, from `tfvp.validate.runner.validate_entry`; see
[Validate](validate.md#on-its-own-particular-entries-and-your-own-models)).
The file types and steps have a status, the reason and the result.
Built-in file types and steps can be given by name, your own as
objects. Without `file_types`, `run_entry` downloads the built-in types
the steps read (here the model as mmCIF and PDB: `reduce` takes
`cif_path` and `pdb_path`).

## The stages one by one, and all at once

A database of three small crystal structures of the SARS-CoV-2 nsp3
macrodomain, kept in `macrodomain.sqlite` with its files in
`macrodomain/`. Its query names them, so the example is quick; a database
following a broader query works the same way. The stages one by one, for
what was released up to 2021:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

entry_id = attrs.rcsb_entry_container_identifiers.entry_id
db = tfvp.Database("macrodomain.sqlite", queries={"macrodomain": entry_id.in_(["5rvt", "7kr0", "7tx0"])},
                   data_root="macrodomain", layout="{query}/{entry}", attributes=[])

found = db.search(start="beginning", end="2021-12-31")   # the IDs of the entries found: ['5rvt', '7kr0']
db.entries(found)                                        # what was found, and where it would go
db.download(file_types=["cif"], entries=found)
db.validate(steps=["reduce", "clashscore", "cablam"], entries=found)
db.metrics(entries=found)
```

`search` returns the IDs of the entries it found. Passed as `entries`, they
limit `download`, `validate`, `entries()`, `entities()` and `metrics()` to
this search's entries; without `entries`, `download` and `validate` work on
every entry in the database that still needs it, from whichever search
found it. Looking at what a search found before downloading it lets you
undo the search if it found too much (see
[Removing what a search found](search.md#removing-what-a-search-found)).

Then all at once, for everything released since:

```python
db.update(steps=["reduce", "clashscore", "cablam"])
db.metrics(["clashscore.clashscore", "cablam.outliers_percent", "deposited.resolution"])
```

```text
     id  clashscore.clashscore  cablam.outliers_percent  deposited.resolution
0  5rvt               1.888931                 0.609756                  1.26
1  7kr0               4.502251                 1.212121                  0.77
2  7tx0               2.968914                 0.920245                  0.84
```

`update` searched from where the last search ended (`start="last_update"`,
the default; see [Dates](search.md#dates)) to today, found 7tx0 (released
in 2022), downloaded only its models (the steps read nothing else) and
validated it. A weekly run is then just:

```python
db = tfvp.Database.open("macrodomain.sqlite")
db.update(steps=["reduce", "clashscore", "cablam"])
```

```text
{'select': {'entities': 0, 'entries': 0, 'new_or_revised': 0, 'superseded': 0}, 'attributes': 0, 'moved': 0, 'files': {'ok': 0, 'unavailable': 0, 'error': 0}, 'validated': 0, 'errors': 0, 'up_to_date': 3, 'waiting_for_files': 0, 'files_deleted': 0}
```

Progress bars show each stage, in a terminal and in Jupyter notebooks;
each method returns the counts of its stages, and each run is recorded in
the `run` table.

## Arguments of `update`

`update` takes the arguments of the three stages: `start`, `end` and
`queries` of [search](search.md#arguments); `file_types`, `entries` and
`connections` of [download](download.md#arguments); `steps`, `entries`,
`step_options`, `readme`, `force` and `retry_failed` of
[validate](validate.md#arguments). `file_types` defaults to the types the
steps read. Two are its own:

| Argument | Default | Meaning |
|---|---|---|
| `keep_files` | `True` | `False`: delete the input files this run downloaded once the entry is validated |
| `prefetch` | `2` | Entries in progress besides those being validated (`workers`): how far downloads run ahead |

## Keeping only the numbers

The validation outputs in each entry's `validation/` folder and the
database are the results; the downloaded files are only inputs. With
`keep_files=False`, `update` deletes each entry's input files once it is
validated, so only a few entries' files are on disk at a time:

```python
db.update(steps=["reduce", "clashscore", "cablam"], keep_files=False)
```

It deletes only files it downloaded itself, so files from earlier runs are
kept. If you later add a step that needs the deleted files, `update`
downloads them again.

## Interrupted runs, new steps, revised entries

Downloading and validating cover every entry that still needs it, not
only those found in this run's dates. So a run that was interrupted, by a
crash, Ctrl-C or a lost connection, is finished by the next one, and adding
a step is running again with it included. Files are downloaded again only
when they are missing or belong to an older model of the entry (see
[Download](download.md#what-is-downloaded-again)); steps run again only
when their result is out of date (see
[Validate](validate.md#what-runs-again-and-what-does-not)). Entries revised
at RCSB are found by the next search, as it finds entries released or
revised in its dates. Superseded entries are kept and marked
(`superseded_by`), with their results; they are not downloaded or
validated again.
