---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.check_tools#checking-the-setup-before-a-run
---

# Setting up the steps

| Step | Needs |
|---|---|
| `pdb_redo`, `checkmymetal` | network |
| `auspex` | `validate`, Docker image |
| `haruspex` | Docker image |
| `em_map_fit`, `xtriage` | `validate` |
| `reduce`, `clashscore`, `cablam`, `molprobity`, `charts` | `validate`, `chem_data` |
| `sequence` | — |
| `rmsd` | the other models; matplotlib for the heatmap |
| licensed steps | their program, in the database's `tools` |

Where:

- **`validate`**: the pip extra, `pip install "tfvp[validate] @ …"` (see [Installation](../guide/installation.md))
  (cctbx, servalcat, BioTEMPy and their numeric libraries).
- **`chem_data`**: cctbx's reference data (restraint libraries,
  Ramachandran, rotamer and CaBLAM tables), 1.1 GB to download and 4.6 GB on
  disk: `tfvp.install_chem_data()`.
- **Docker images**: `tfvp.build_containers(auspex=True)` (~2.9 GB) and
  `tfvp.build_containers(haruspex="cpu")` (~1.6 GB; `"gpu"`, ~7 GB, needs
  Linux with an NVIDIA GPU and is used with the environment variable
  `HARUSPEX_GPU=1`). AUSPEX and Haruspex then run in one container each per
  run.

`tfvp.remove_chem_data()` and `tfvp.remove_containers()` delete them again.
A step whose requirements are missing is skipped once per run with the
reason, instead of failing every entry, and `db.status()` shows the reason
in its `missing` column:

```text
Skipping auspex: Docker image auspex:amd64 not found; build it with tfvp.build_containers(auspex=True)
```

## Checking the setup before a run

`db.check_tools()` checks, before a long run, that everything the steps rely
on outside Python is in place: the Docker images, the monomer library,
cctbx, servalcat and TEMPy, and the [licensed programs](licensed/index.md) given
in `tools` with their versions. Then it runs each of those steps once, on a
copy of one entry it applies to, and reports what came out. Nothing is
stored and no result changes:

```python
import pandas as pd
pd.set_option("display.max_colwidth", 200)
report = db.check_tools()                       # or check_tools(["phenix_molprobity", "auspex"])
print(report)
report["ok"].all()                              # everything checked passed
```

```text
step               program             check         ok     details
                   Phenix 1.21.2-5419  version       true   1.21.2-5419 in /Applications/phenix-1.21.2-5419
auspex             open source         requirements  false  Docker image auspex:amd64 not found; build it with ...
auspex             open source         run           null   not run (requirements missing)
xtriage            open source         requirements  true   installed
xtriage            open source         run           true   5rvt: completeness=88.3, d_min=1.26, ...
phenix_molprobity  Phenix 1.21.2-5419  requirements  true   phenix.molprobity {cif_path}
phenix_molprobity  Phenix 1.21.2-5419  run           false  5rvt: error: phenix.molprobity exited with code 1: ...
```

By default it checks the open-source steps that need such setup and the
licensed steps of every package in `tools`; `steps=` names others.
`entry="5rvt"` runs on that entry, `run=False` only checks requirements and
versions, and `keep=True` keeps the outputs in `<data_root>/.tfvp-check/`.

The licensed steps need their programs, given as the database's `tools`; see [Licensed software](licensed/index.md).
