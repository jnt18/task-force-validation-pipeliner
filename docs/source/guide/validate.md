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

## On its own: models you already have

To validate models you already have, your own or files downloaded
elsewhere, put each in a folder of its own, named like the model, and make
that folder the data root of a database. For example, the deposited 5rvt
and a model of your own (here 5rvu, renamed):

```python
from pathlib import Path

import requests

for folder, entry in {"5rvt": "5rvt", "nsp3_refined": "5rvu"}.items():
    Path("my_models", folder).mkdir(parents=True, exist_ok=True)
    text = requests.get(f"https://files.rcsb.org/download/{entry}.cif").text
    Path("my_models", folder, f"{folder}.cif").write_text(text)
```

```text
my_models/
├── 5rvt/          5rvt.cif
└── nsp3_refined/  nsp3_refined.cif
```

```python
import tfvp

db = tfvp.Database("my_models.sqlite", data_root="my_models", layout="{entry}", attributes={}, read_existing=True)
```

```text
The data root /…/my_models holds what this database does not have yet:
  2 entry folders: 2 follow the layout '{entry}'
  1 look like PDB IDs and are looked up at RCSB; the others and any RCSB does not know are read as local files (metadata from the model file)
  files: cif 2
Nothing in the data root is changed; entry folders read in keep their place.
```

`read_existing=True` reads the folders: each becomes an entry, named after
its folder. `5rvt` is an RCSB entry, so its metadata comes from RCSB;
`nsp3_refined` is not, so it is a local entry, described by its model
file and never downloaded. Without `read_existing=True` the database lists
the folders and asks first (see [Existing data](../database/read_existing.md)).
The database needs no queries. Then validate:

```python
db.validate(steps=["reduce", "clashscore", "cablam"])
db.metrics(["clashscore.clashscore", "cablam.outliers_percent"])
```

```text
┌──────────────┬───────────────────────┬─────────────────────────┐
│ id           ┆ clashscore.clashscore ┆ cablam.outliers_percent │
╞══════════════╪═══════════════════════╪═════════════════════════╡
│ 5rvt         ┆ 1.888931              ┆ 0.609756                │
│ nsp3_refined ┆ 2.808989              ┆ 0.609756                │
└──────────────┴───────────────────────┴─────────────────────────┘
```

This takes about half a minute. Each folder now also holds `validation/`
with the tools' output and a `README.md`. To validate a model added later,
put it in a new folder and open the database with `read_existing=True`:
only the new folder is read, and only it is validated:

```python
Path("my_models/nsp3_refined_v2").mkdir()
Path("my_models/nsp3_refined_v2/nsp3_refined_v2.cif").write_text(Path("my_models/nsp3_refined/nsp3_refined.cif").read_text())

db = tfvp.Database.open("my_models.sqlite", read_existing=True)
db.validate(steps=["reduce", "clashscore", "cablam"])
```

```text
The data root /…/my_models holds what this database does not have yet:
  1 entry folders: 1 follow the layout '{entry}'
  0 look like PDB IDs and are looked up at RCSB; the others are read as local files (metadata from the model file)
  files: cif 1
Nothing in the data root is changed; entry folders read in keep their place.
{'validated': 1, 'errors': 0, 'up_to_date': 2, 'waiting_for_files': 0, 'files_deleted': 0, 'protein_folders': 0}
```

A model replaced in its folder is not noticed; pass `force=True` with that
entry (`entries=["nsp3_refined"]`) to validate it again. Steps that need
more than the model read the other files in the folder: the X-ray data
steps a `<name>.mtz`, the map steps an EMDB map named as RCSB names it (see
[Data root](../database/data_root.md#an-entry-folder)).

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
