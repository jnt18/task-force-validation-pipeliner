---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.base.ValidationStep
  - tfvp.validate.base.Metric
  - tfvp.validate.base.NotApplicable
  - tfvp.validate.base.NoInput
---

# Validate: your own steps

A validation step is a class with a `name` and a `run` method whose
parameters are everything it reads. It returns its findings as a dict:

```python
from pathlib import Path

import gemmi
from tfvp.validate.base import Metric, ValidationStep

class ResolutionCheck(ValidationStep):
    """The resolution in the model file's header."""
    name = "resolution_check"
    version = 1     # raise it when the step changes, to redo it for every entry
    metrics = {"resolution": Metric("Resolution from the header", better="lower", unit="Å")}

    def run(self, cif_path: Path) -> dict:
        return {"resolution": gemmi.read_structure(str(cif_path)).resolution}
```

## On its own

Because the step names its inputs, it runs on any file, without a
database: this is how to test it while writing it. A file type's
`download` fetches an entry's files into a folder, also without a
database (see [Download: on its own](../guide/download.md#on-its-own-files-of-particular-entries)):

```python
from tfvp.download.filetypes import Model

cif_paths = Model("cif").download("5rvt", "5rvt")
ResolutionCheck().run(cif_path=cif_paths[0])
```

```text
{'resolution': 1.26}
```

## In a database

Passed to `validate` or `update` next to the built-in steps, it runs on
every entry the database has, and its result is stored like theirs: in the
entry's `validation/validation_summary.json`, the `validation` table, and
its metrics in the `metric` table.

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

db = tfvp.Database(queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["5RVT"])},
                   data_root="structures", layout="{entry}", attributes={})
db.search(start="beginning")
db.download(file_types=["cif"])
db.validate(steps=[ResolutionCheck])
db.metrics(["resolution_check.resolution"])
```

```text
     id  resolution_check.resolution
0  5rvt                         1.26
```

## How parameters get their values

The runner (`tfvp.validate.runner`) reads the parameter names of `run`
and looks each name up, in this order; the first match gives the value:

| Order | Parameter name | Value |
|---|---|---|
| 1 | `entry_id`, `method`, `entry_dir`, `out_dir`, `cache`, `db` | Fixed inputs, see below |
| 2 | Another step's name | That step's result for the entry; that step runs first |
| 3 | `<kind>_path`, `<kind>_paths` | The entry's file of that [file type](download.md), or all of them as a list |
| 4 | A column of `db.entries()` | The entry's value in that column |

The fixed inputs:

| Parameter | Value |
|---|---|
| `entry_id` | The entry's ID |
| `method` | Its experimental method(s), e.g. `"X-RAY DIFFRACTION"` |
| `entry_dir` | The entry folder |
| `out_dir` | The step's folder, `validation/<name>` (or `validation/<folder>`), created for it |
| `cache` | A dict shared by the steps of one entry, for objects worth reusing (the step must work without it) |
| `db` | The database, for steps comparing the entry with others (they run after the other steps) |

The file kinds are the built-in `cif`, `pdb`, `sf_cif`, `mtz`, `em_map`
and `em_header` (`cif_path`, `em_map_path`, ...) and the database's own
[file types](download.md) (`assembly_path`).

The columns of `db.entries()` a step can take are `title`,
`release_date`, `revision_date` (as `"YYYY-MM-DD"`), `version`, `queries`,
`emdb_ids`, `superseded_by` and every attribute, including your
[own](search.md). An entry-level attribute (`level = "entry"`) gives its
value; an entity-level one gives the list of the entry's entities' values,
as in `db.entries()`. The columns `id`, `method` and `path` are the fixed
inputs `entry_id`, `method` and `entry_dir`.

A step reading the release year and the result of `resolution_check`:

```python
class ReleaseYear(ValidationStep):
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

- **Missing values.** A parameter without a default is required: an entry
  without the file or value gets `no_input: needs <parameter>`, and the
  step is not called. One with a default (`mtz_path: Path | None = None`)
  is optional and keeps its default.
- **Names nothing matches.** A parameter the database cannot give (a typo
  such as `cif_pth`) is a `ValueError` when the run starts, before
  anything is downloaded or run, listing every name there is.
- **Names that match twice.** An attribute named like a step, or
  `<kind>_path` for a file kind, would get the step's result or the file,
  not the attribute. `validate` warns about such a name, saying which value
  it gets; rename the attribute or the parameter.

To see what a step would get for an entry without running it, give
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

## Writing the step

- **Downloads.** The file kinds a step's parameters name are what
  `update` downloads for it.
- **Not applicable.** `applies_to = tfvp.methods.DIFFRACTION_METHODS` (or
  `(tfvp.methods.EM_METHOD,)`) limits a step to entries of those methods;
  others get `not_applicable`, before any file is looked for. Inside
  `run`, `raise NotApplicable("...")` or `raise NoInput("...")` for what
  only the step can tell (no metal atoms in the model). Any other
  exception is recorded as `error: ...`, and the files the run wrote in
  `out_dir` are removed.
- **Results.** `Path` values in the result are stored relative to the
  entry folder. The numbers named in `metrics` (or computed from the
  result by a `Metric`'s `extract`) go to the `metric` table.
- **Options** passed as `step_options={"resolution_check": {...}}` are in
  `self.options`. A step keeps nothing about an entry on `self`: entries
  may be validated in other processes (`workers`).
- **Order.** A step runs after those whose results it takes. To run after
  a step without taking its result (it reads that step's files), name it
  in `after = ("molprobity",)`.
- **After the last entry** of a run, `finish(db)` is called once, e.g. to
  draw a figure over several entries.
- **Tools.** A class method `missing_requirements()` returns why the step
  cannot run on this computer (a program not installed), reported once
  instead of failing every entry.

## Several entries at once

`db.validate(steps=..., workers=4)` validates four entries at a time, each
in its own process. Steps taking `db` and Docker-based steps run in the
main process, one entry at a time. Processes are started fresh, so in a
script the code must be under `if __name__ == "__main__":`, and a step
class must be importable to run in a worker (one defined in a notebook
runs in the main process).

## How a validation run works

`db.validate(steps=...)` (and the validation part of `db.update`) does
this:

1. **Steps.** Each step class is created with its `step_options`; steps
   using the same Docker container share one. A step whose
   `missing_requirements()` names something is reported and left out.
   Each step's parameters are checked against the database's file types,
   columns and steps (errors and warnings above).
2. **Which steps an entry needs.** A step runs for an entry without a
   result, or whose result is outdated: the entry's model was revised (a
   new major version), the step's `version` went up, or the step lacked an
   input or did not apply and a file was downloaded since. `force=True`
   reruns everything, `retry_failed=True` the errors.
3. **The entry's data.** `tfvp.validate.runner.EntryData` holds what the
   parameters can take: the entry's files, found in its folder by each
   file type's `find` (so files placed there by hand count too), its
   values in `db.entries()`, and the stored results of the steps the
   needed ones read.
4. **Running.** `runner.levels` sorts the steps into levels whose steps do
   not depend on each other, and `runner.validate_step` runs each: it checks
   `applies_to`, fills the parameters (`runner.arguments`), creates
   `out_dir`, calls `run`, and turns the outcome into a status: `done`,
   `no_input: ...`, `not_applicable: ...` or `error: ...`. It never
   raises, so one failing step or entry does not stop the run.
5. **Recording.** The outcomes go into the entry's
   `validation/validation_summary.json`, where a failed rerun never
   replaces an earlier success (unless the model was revised), the
   `validation` table (status, step version, entry version, times) and the
   `metric` table, and the entry's README is written again (unless
   `readme=False`).
6. **After the last entry,** each step's `finish(db)` runs.

With `workers`, step 4 for the steps that can run in another process
happens there, while the main process starts the next entries; steps 5
and 6 stay in the main process, in the order the entries were started.
