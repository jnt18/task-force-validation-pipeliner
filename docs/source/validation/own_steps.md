---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.base.ValidationStep
  - tfvp.validate.base.Metric
  - tfvp.validate.base.Entry
---

# Your own steps

A step is a subclass of `tfvp.validate.base.ValidationStep` with a `name`,
an `execute` method that does the work and a `summarize` method that
returns what to keep, passed in `steps` next to the built-in ones:

```python
import tfvp
from tfvp.validate.base import Metric, ValidationStep

class ResolutionCheck(ValidationStep):
    name = "resolution_check"
    version = 1                       # raise it when the step changes, to redo it for every entry
    metrics = {"resolution": Metric("Resolution from the header", better="lower", unit="Å")}

    def execute(self, entry):         # entry.path, entry.files, entry.model_path, entry.exp_method, ...
        import gemmi
        return gemmi.read_structure(str(entry.model_path)).resolution

    def summarize(self, entry, result):   # stored in validation_summary.json and the database
        return {"resolution": result}

db.update(search=False, validate=True, steps=[*tfvp.steps.GEOMETRY, ResolutionCheck])
db.metrics(["resolution_check.resolution"])
```

- **Metrics.** The values named in `metrics` (or computed from the summary
  by a `Metric`'s `extract`) go to the `metric` table; `better` says which
  direction is better.
- **Optional hooks:** `check_input(entry)` returns a `no_input: …` or
  `not_applicable: …` reason to skip an entry; `missing_requirements()` (a
  class method) returns why the step cannot run on this machine;
  `output_dir(entry)` is removed again if the step fails; `target(entry)`
  names the file whose existence marks the step as done.
- **Options** passed in `step_options={"resolution_check": {...}}` are in
  `self.options`.
- **The database.** `entry.context` (a
  `tfvp.database.context.StepContext`) gives what is beyond the entry's own
  files: the entry's attribute values and entities, other entries by folder,
  and reference sequences. `finish(context)` runs once after the last entry
  of a run, e.g. to draw a figure over several entries (as `rmsd` does).
- A step class does not need to be importable later: steps are run
  options, not part of the definition.
