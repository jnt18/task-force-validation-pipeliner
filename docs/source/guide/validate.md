---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.validate
---

# Validate

`db.validate(steps)` runs the [validation steps](../validation/index.md#choosing-the-steps)
on the files in each entry's folder. Each step writes its tools' output to
the entry's `validation/` folder and its findings to
`validation/validation_summary.json`; the database stores each step's
outcome and result (table `validation`) and its numbers (table `metric`,
read with `db.metrics()`). Then each entry's `README.md` is written. Only
the steps an entry still needs run (see below), so `validate` can be run
again at any time. It returns the counts of entries validated, with errors,
already up to date and waiting for files.

Validators of your own are in [Validate: your own
validators](../configuration/validate.md).

## On its own: particular entries and your own models

A step is an object with a `run` method whose parameters are the files it
reads, so it runs on any file, without a database. The built-in steps are
classes in `tfvp.validate`; `tfvp.validate.registry.STEPS` maps each
step's name to its class (`STEPS["cablam"]` is `Cablam`). A file
type's `download` fetches an entry's files
([Download: on its own](download.md#on-its-own-files-of-particular-entries)):

```python
from pathlib import Path

from tfvp.download.filetypes import Model
from tfvp.validate.geometry.cablam import Cablam

cif_path = Model("cif").download(id="5rvt", folder="5rvt")[0]
out_dir = Path("5rvt/validation/cablam")
out_dir.mkdir(parents=True, exist_ok=True)
Cablam().run(out_dir=out_dir, cif_path=cif_path)
```

```text
{'report': PosixPath('5rvt/validation/cablam/cablam.out'), 'residue_count': 164, 'outliers_percent': 0.6097560975609756, 'disfavored_percent': 4.878048780487805, 'ca_geom_outliers_percent': 0.6097560975609756}
```

A model of your own works the same way: `cif_path=Path("my_model.cif")`.

Several steps of one entry, some reading another's results (`clashscore`
uses the model with hydrogens from `reduce`), run in order with
`validate_entry`, which also creates each step's folder. It takes the
steps (built-in ones by name), the entry and its folder, whose files are
found by type, and returns a row per step: its status, why, and its
result.

```python
from tfvp.validate.runner import validate_entry

found = validate_entry(["reduce", "clashscore", "xtriage"], "5rvt", "5rvt")
found[["step", "status", "reason"]]
```

```text
         step    status          reason
0      reduce      done            None
1  clashscore      done            None
2     xtriage  no_input  needs mtz_path
```

```python
found.set_index("step")["result"]["clashscore"]
```

```text
{'report': 'validation/molprobity/clashscore.txt', 'clashscore': 1.8889308651303363}
```

- **The status.** `done`, `no_input` (an input is missing: here the
  folder has no MTZ for `xtriage`), `not_applicable` (not for this
  method) or `error`, with the reason. A step that fails does not stop
  the others; a step reading another's result is `no_input` if that
  one did not succeed.
- **The entry.** Given an ID, `validate_entry` fetches the entry's row
  from RCSB, as `download_entry` does, for the method and the columns
  the steps read. For a model of your own, give the row instead:
  `{"id": "my_model", "method": "X-RAY DIFFRACTION"}`, with the model
  in the folder as `my_model.cif`.
- **Your own validator** goes in the list as an object, so this is how
  to try one while writing it (see [Validate: your own
  validators](../configuration/validate.md)).

This takes about 15 seconds. Results are returned, not stored. To keep
them for many entries (the `metric` table, READMEs, running only what
changed), use a database: for models you already have, put each in a
folder of its own and read the folders into a database (see [Existing data:
your own models](../database/read_existing.md#example-your-own-models)).

In an entry folder, steps that need more than the model read the other
files there: the X-ray data steps a `<name>.mtz`, the map steps an EMDB
map named as RCSB names it (see [Data
root](../database/data_root.md#an-entry-folder)).

## Arguments

| Argument | Default | Meaning |
|---|---|---|
| `steps` | — | The steps to run: step names (`tfvp.steps` has lists of them) and your own step classes (see [Choosing the steps](../validation/index.md#choosing-the-steps)) |
| `entries` | `"all"` | Entry IDs to validate, e.g. those `search` returned; `"all"`: every entry that still needs it |
| `step_options` | `{}` | `{step: {option: value}}`, e.g. `{"em_map_fit": {"resolution": 3.5}}` |
| `readme` | `True` | Write `README.md` for each entry validated; `False` none |
| `force` | `False` | Run the steps again even if their results are up to date |
| `retry_failed` | `False` | Run steps again that ended with an error |

`db.write_readmes()` rewrites every entry's README, for example after
adding an attribute, which the README's overview lists.

## What runs again, and what does not

A step runs for an entry only if it has no result for it yet, or:

- **the entry's model was revised**: RCSB gave it a new major version,
  which it does when the coordinates change. Minor versions (citations,
  annotation, remediation) keep the results. The old model's results are
  dropped before the steps run again, so a step that now fails or lacks
  input does not leave the old model's numbers in the README;
- **the step changed**: its `version` went up, or, for the
  [licensed steps](../validation/licensed/index.md), the program's version
  or command;
- **it had no input** (or did not apply) and a file was downloaded since,
  so steps that lacked a file run once it arrives;
- `force=True` asks for it, or `retry_failed=True` and it failed.

A failed step is not run again on its own: fix the cause, then run with
`retry_failed=True`. A step never stops the run: an unreadable model or a
failing README is recorded for that entry and the run goes on. The error is
in `db.sql("SELECT * FROM validation")` and the entry's
`validation/validation_summary.json`. Superseded entries keep their
results and are not validated again.
