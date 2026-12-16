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
database: this is how to test it while writing it. Here, on the model of
5rvt, downloaded into a database used below:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

db = tfvp.Database(queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["5RVT"])},
                   data_root="structures", layout="{entry}", attributes={})
db.search(start="beginning")
db.download(file_types=["cif"])
```

```python
ResolutionCheck().run(cif_path=Path("structures/5rvt/5rvt.cif"))
```

```text
{'resolution': 1.26}
```

## In a database

Passed to `validate` or `update` next to the built-in steps, it runs on
every entry, and its result is stored like theirs: in the entry's
`validation/validation_summary.json`, the `validation` table, and its
metrics in the `metric` table.

```python
db.validate(steps=[ResolutionCheck])
db.metrics(["resolution_check.resolution"])
```

```text
     id  resolution_check.resolution
0  5rvt                         1.26
```

The database gives each parameter its value by its name:

| Parameter | Value |
|---|---|
| `entry_id` | The entry's ID |
| `method` | Its experimental method(s), e.g. `"X-RAY DIFFRACTION"` |
| `cif_path`, `pdb_path`, `sf_cif_path`, `mtz_path`, `em_map_path`, `em_header_path` | The entry's file of that [file type](download.md) |
| `<kind>_path` | A file of one of the database's own file types, e.g. `assembly_path` |
| `<kind>_paths` | Every file of that type, a list |
| `out_dir` | The step's folder, `validation/<name>` (or `validation/<folder>`), created for it |
| `entry_dir` | The entry folder |
| an entry-level attribute's name | Its value for the entry |
| another step's name | That step's result for the entry (it runs first) |
| `cache` | A dict shared by the steps of one entry, for objects worth reusing (the step must work without it) |
| `db` | The database, for steps comparing the entry with others (they run after the other steps) |

- **Required and optional.** A parameter without a default is required:
  an entry without the file gets `no_input: needs <parameter>`, and the
  step is not called. One with a default (`mtz_path: Path | None = None`)
  is optional. A parameter the database cannot give (a typo) is an error
  before anything runs. The files a step's parameters name are what
  `update` downloads for it.
- **Not applicable.** `applies_to = tfvp.fetch.DIFFRACTION_METHODS` (or
  `(tfvp.fetch.EM_METHOD,)`) limits a step to entries of those methods;
  others get `not_applicable`. Inside `run`, `raise NotApplicable("...")`
  or `raise NoInput("...")` for what only the step can tell (no metal
  atoms in the model). Any other exception is recorded as `error: ...`,
  and the files the run wrote in `out_dir` are removed.
- **Results.** `Path` values in the result are stored relative to the
  entry folder. The numbers named in `metrics` (or computed from the
  result by a `Metric`'s `extract`) go to the `metric` table.
- **Options** passed as `step_options={"resolution_check": {...}}` are in
  `self.options`. A step keeps nothing about an entry on `self`: entries
  may be validated in other processes (`workers`).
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
