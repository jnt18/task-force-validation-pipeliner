---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.base.Validator
  - tfvp.validate.base.Metric
  - tfvp.validate.base.NotApplicable
  - tfvp.validate.base.NoInput
---

# Validate: your own validators

`db.validate` and `db.update` run **validators** on each entry: the
built-in ones are listed in [Validation](../validation/index.md), and
`tfvp.validate.registry.STEPS` has their classes. A validator of your own
subclasses `tfvp.validate.base.Validator`, with a `name` and a `run`
method whose parameters name what it reads. It returns its findings as a
dict:

```python
from pathlib import Path

import gemmi
from tfvp.validate.base import Metric, Validator

class ResolutionCheck(Validator):
    """The resolution in the model file's header."""
    name = "resolution_check"
    version = 1     # raise it when the validator changes, to redo it for every entry
    metrics = {"resolution": Metric("Resolution from the header", better="lower", unit="Å")}

    def run(self, cif_path: Path) -> dict:
        return {"resolution": gemmi.read_structure(str(cif_path)).resolution}
```

## On its own

A validator needs no database: because it names its inputs, it runs on
any file. This is how to test it while writing it. A file type's
`download` fetches an entry's files into a folder, also without a
database (see [Download: on its own](../guide/download.md#on-its-own-files-of-particular-entries)):

```python
from tfvp.download.filetypes import Model

cif_paths = Model("cif").download(id="5rvt", folder="5rvt")
ResolutionCheck().run(cif_path=cif_paths[0])
```

```text
{'resolution': 1.26}
```

## In a database

Passed to `validate` or `update` next to the built-in validators, it
runs on every entry the database has, and its result is stored like
theirs:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

db = tfvp.Database(queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["5RVT"])},
                   data_root="structures", layout="{entry}", attributes=[])
db.search(start="beginning")
db.download(file_types=["cif"])
db.validate(steps=[ResolutionCheck])
db.metrics(["resolution_check.resolution"])
```

```text
     id  resolution_check.resolution
0  5rvt                         1.26
```

## What `run` gets and returns

`tfvp.validate.runner` fills each parameter of `run` by its name, looking
the name up in this order; the first match gives the value:

| Order | Parameter name | Value |
|---|---|---|
| 1 | `entry_id`, `method`, `entry_dir`, `out_dir`, `cache`, `db` | Fixed inputs, see below |
| 2 | Another validator's name | Its result for the entry; that validator runs first |
| 3 | `<name>_path`, `<name>_paths` | The entry's file of the [file type](download.md) of that name, or all of them as a list |
| 4 | A column of `db.entries()` | The entry's value in that column |

The fixed inputs:

| Parameter | Value |
|---|---|
| `entry_id` | The entry's ID |
| `method` | Its experimental method(s), e.g. `"X-RAY DIFFRACTION"` |
| `entry_dir` | The entry folder |
| `out_dir` | The validator's folder, `validation/<name>` (or `validation/<folder>`), created for it |
| `cache` | A dict shared by the validators of one entry, for objects worth reusing (a validator must work without it) |
| `db` | The database, for validators comparing the entry with others (they run after the others) |

The file types are the built-in `cif`, `pdb`, `sf_cif`, `mtz`, `em_map`
and `em_header` (`cif_path`, `em_map_path`, ...) and the database's own
[file types](download.md) (`assembly_path`).

The columns of `db.entries()` a validator can take are `title`,
`release_date`, `revision_date` (as `"YYYY-MM-DD"`), `version`, `queries`,
`emdb_ids`, `superseded_by` and every attribute, including your
[own](search.md). An entry-level attribute (`level = "entry"`) gives its
value; an entity-level one gives the list of the entry's entities' values,
as in `db.entries()`. The columns `id`, `method` and `path` are the fixed
inputs `entry_id`, `method` and `entry_dir`.

A validator reading the release year and the result of `resolution_check`:

```python
class ReleaseYear(Validator):
    """The year the entry was released, next to the resolution in its header."""
    name = "release_year"
    metrics = {"year": Metric("Year of release")}

    def run(self, release_date: str, resolution_check: dict) -> dict:
        return {"year": int(release_date[:4]), "resolution": resolution_check["resolution"]}

db.validate(steps=[ResolutionCheck, ReleaseYear])
db.metrics(["release_year.year"])
```

```text
     id  release_year.year
0  5rvt             2020.0
```

`resolution_check` ran in the earlier run and is up to date, so this run
only runs `release_year`, which gets the stored result.

`run` returns the findings as a dict; `Path` values are stored relative
to the entry folder.

- **Missing values.** A parameter without a default is required: an entry
  without the file or value gets `no_input: needs <parameter>`, and the
  validator is not called. One with a default (`mtz_path: Path | None = None`)
  is optional and keeps its default.
- **Names nothing matches.** A parameter the database cannot give (a typo
  such as `cif_pth`) is a `ValueError` when the run starts, before
  anything is downloaded or run, listing every name there is.
- **Names that match twice.** An attribute named like a validator, or
  `<name>_path` for a file type, would get the validator's result or the
  file, not the attribute. `validate` warns about such a name, saying which value
  it gets; rename the attribute or the parameter.

To see what a validator would get for an entry without running it, give
`runner.arguments` the entry's data:

```python
from tfvp.validate.runner import EntryData, arguments

data = EntryData.from_folder("5rvt", "structures/5rvt", "X-RAY DIFFRACTION", columns={"release_date": "2020-12-16"})
data.results["resolution_check"] = {"resolution": 1.26}   # as a run adds it once the step is done
arguments(ReleaseYear(), data), arguments(ResolutionCheck(), data)
```

```text
({'release_date': '2020-12-16', 'resolution_check': {'resolution': 1.26}}, {'cif_path': PosixPath('structures/5rvt/5rvt.cif')})
```

Without the result of `resolution_check`, `arguments` raises
`NoInput("needs resolution_check")`, which a run records as the status
`no_input: needs resolution_check`.

## Writing your own

| On the class | Meaning |
|---|---|
| `name` | The validator's name: what `validate(steps=[...])` takes, the parameter other validators read its result through, and its folder `validation/<name>`. A Python identifier |
| `version` | Raise it when the validator changes, to run it again for every entry |
| `metrics` | `{key: Metric(...)}`: the numbers of the result that go to the `metric` table (a `Metric`'s `extract` can compute one from the result) |
| `applies_to` | Methods it applies to, e.g. `tfvp.methods.DIFFRACTION_METHODS` or `(tfvp.methods.EM_METHOD,)`; other entries get `not_applicable` before any file is looked for |
| `after` | Validators to run after without taking their result (it reads their files), e.g. `("molprobity",)` |
| `folder` | Another folder for `out_dir` than `validation/<name>` |
| `missing_requirements()` | A class method: why the validator cannot run on this computer (a program not installed), or `None`; reported once instead of failing every entry |
| `finish(db)` | Called once after the last entry of a run, e.g. to draw a figure over several entries |

- **Options** passed as `step_options={"resolution_check": {...}}` are in
  `self.options`.
- **Nothing on `self` about an entry.** Entries may be validated in other
  processes (`workers`).
- **Inside `run`**, `raise NotApplicable("...")` or `raise NoInput("...")`
  for what only the validator can tell (no metal atoms in the model). Any
  other exception is recorded as `error: ...`, and the files the run
  wrote in `out_dir` are removed.

## How the database runs them

`db.validate(steps=...)` (and the validation part of `db.update`) runs
the same code as `validate_entry` in `tfvp.validate.runner`, for every
entry that needs it, each validator of each entry as a task
(`tfvp.database.tasks`, see "Several entries at once" below):

1. **Validators.** Each class is created with its `step_options`;
   validators using the same Docker container share one. One whose
   `missing_requirements()` names something is reported and left out.
   Each one's parameters are checked against the database's file types,
   columns and validators (errors and warnings above).
2. **Which steps an entry needs** (database only). A validator runs for
   an entry without a result, or whose result is outdated: the entry's
   model was revised (a new major version), its `version` went up, or it
   lacked an input or did not apply and a file was downloaded since.
   `force=True` reruns everything, `retry_failed=True` the errors.
3. **The entry's data.** `tfvp.validate.runner.EntryData` holds what the
   parameters can take: the entry's files, found in its folder by each
   file type's `find` (so files placed there by hand count too), its
   values in `db.entries()`, and the stored results of the validators the
   needed ones read.
4. **Running.** A validator starts once the validators whose results it
   reads are done (and in `update`, the downloads of the files it reads),
   and `runner.validate_step` runs it: it checks
   `applies_to`, fills the parameters (`runner.arguments`), creates
   `out_dir`, calls `run`, and returns `{"status", "reason", "result"}`:
   the status `done`, `no_input`, `not_applicable` or `error`, why (for
   all but `done`), and the result. It never raises, so one failing
   validator or entry does not stop the run.
5. **Recording** (database only), once the entry's last validator is done. The outcomes go into the entry's
   `validation/validation_summary.json`, where a failed rerun never
   replaces an earlier success (unless the model was revised), the
   `validation` table (status, validator version, entry version, times) and the
   `metric` table, and the entry's README is written again (unless
   `readme=False`).
6. **After the last entry,** each validator's `finish(db)` runs.

### Several entries at once

Every validator of every entry is a task, which runs as soon as what it
waits for is done, whichever entry it belongs to. Where it runs:

| Validator | Runs | At once |
|---|---|---|
| most, with `workers=4` | in one of 4 worker processes | 4 |
| most, with `workers=1` (the default), or one defined in a notebook | in a thread of the main process | 1 |
| using a Docker container (`auspex`, `haruspex`) | in a thread of the main process, beside the others | 1 per container |
| taking `db` (`sequence`, `rmsd`) | in the main thread, after the entry's other validators | 1 |

So with `workers=4` the validators of one entry that do not depend on each
other run at the same time, and a long one (`haruspex` on a cryo-EM entry)
holds up only what reads its result. Validators of an entry that write the
same folder (the geometry validators share `validation/molprobity/`) run
one at a time, in the same worker process when it is free, so they share
the entry's `cache`. Entries are taken in order, and are recorded when
their last validator is done, at most `workers + prefetch` (`update`) or
`2 * workers` (`validate`) of them in progress.

Processes are started fresh, so in a script the code must be under
`if __name__ == "__main__":`, and a validator class must be importable to
run in a worker (one defined in a notebook runs in the main process).

## Where the results are used

A validator's result goes into the entry's
`validation/validation_summary.json`, the `validation` table (its status)
and, for the numbers named in `metrics`, the `metric` table, which
`db.metrics([...])` reads; the entry's `README.md` is written from the
summary. A validator whose `run` has a parameter named after another
gets that one's result.

## Reopening

Validators are not part of a database's definition: they are chosen for
each run (`db.validate(steps=[...])`), so there is nothing to store or
pass again when opening. Their results are kept, and `version` decides
when they are out of date.
