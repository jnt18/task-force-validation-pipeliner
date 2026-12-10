# Overview

Automatic validation compares each structure with what is known about
molecules in general (geometry, contacts, conformations) and with its own
experimental data, so that problems are visible before anyone builds on the
structure. The Coronavirus Structural Task Force did this for every SARS-CoV
and SARS-CoV-2 structure within a day of its release, and found many
structures that could be improved [1, 2]. Automatic checks do not replace
looking at a structure: the task force inspected representative structures
residue by residue, and recommends checking every outlier relevant to your
question yourself [2, 3].

The validation steps are the Coronavirus Structural Task Force's checks,
done with open-source software: cctbx, servalcat, BioTEMPy and gemmi, with
AUSPEX and Haruspex in Docker containers. Phenix and CCP-EM are not needed.
`update(validate=True)` runs the steps given in `steps` (default: all of
them) on every entry that needs them:

```python
db.update(download=True, validate=True, steps=["xtriage", "cablam", "clashscore", "molprobity", "charts"])
```

Each step writes its output into the entry's `validation/` folder, records
its findings in `validation/validation_summary.json` and the database, and
reports the numbers worth comparing as metrics (`db.metrics()`, see
[Results](../results/index.md)).

| Step | What it checks | Applies to | Needs |
|---|---|---|---|
| [`pdb_redo`](pdb_redo.md) | Re-refinement and WHAT_CHECK by PDB-REDO; R values before and after | diffraction (X-ray, neutron, MicroED) | network |
| [`auspex`](auspex.md) | Ice rings and other pathologies of the diffraction data | diffraction | `validate`, Docker image |
| [`haruspex`](haruspex.md) | Secondary structure recognisable in the map | cryo-EM | Docker image |
| [`em_map_fit`](em_map_fit.md) | Model-map fit: FSC, CCC, MI, SMOC | cryo-EM | `validate` |
| [`xtriage`](xtriage.md) | Data quality: completeness, strength, twinning | diffraction | `validate` |
| [`cablam`](cablam.md) | Backbone conformation at low resolution | all | `validate`, `chem_data` |
| [`clashscore`](clashscore.md) | Steric overlaps of all atoms | all | `validate`, `chem_data` |
| [`reduce`](reduce.md) | Model with hydrogens | all | `validate`, `chem_data` |
| [`molprobity`](molprobity.md) | Geometry: Ramachandran, rotamers, Cβ, clashes, MolProbity score, R values | all | `validate`, `chem_data` |
| [`charts`](charts.md) | Ramachandran page and per-residue chart | all | `validate`, `chem_data` |
| [`checkmymetal`](checkmymetal.md) | Metal and ion sites | models with metals | network |
| [`sequence`](sequence.md) | Mutations, unmodelled residues and glycans, against reference sequences | all (mmCIF) | — |
| [`rmsd`](rmsd.md) | RMSD to the other structures in the folder | all (mmCIF) | the other models; matplotlib for the heatmap |

Each step's page says what it checks and why, with the sources, what
`tfvp` runs, its outputs and metrics, its options, how it differs from the
task force's pipeline, and the software's licence.

The steps run in this order. Each entry's `README.md` reports on all of
them, listing those that have not run.

## What the steps need

- **`validate`**: the pip extra, `pip install "tfvp[validate] @ …"` (see [Installation](../installation.md))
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

### Checking the setup before a run

`db.check_tools()` checks, before a long run, that everything the steps rely
on outside Python is in place: the Docker images, the monomer library,
cctbx, servalcat and TEMPy, and the [licensed programs](licensed.md) given
in `tools` with their versions. Then it runs each of those steps once, on a
copy of one entry it applies to, and reports what came out. Nothing is
stored and no result changes:

```python
import polars as pl
pl.Config.set_fmt_str_lengths(200)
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
phenix_molprobity  Phenix 1.21.2-5419  requirements  true   phenix.molprobity {model}
phenix_molprobity  Phenix 1.21.2-5419  run           false  5rvt: error: phenix.molprobity exited with code 1: ...
```

By default it checks the open-source steps that need such setup and the
licensed steps of every package in `tools`; `steps=` names others.
`entry="5rvt"` runs on that entry, `run=False` only checks requirements and
versions, and `keep=True` keeps the outputs in `<data_root>/.tfvp-check/`.

Each step returns a status per entry: `done`, `skipped`, `no_input: …`
(e.g. no reflection file), `not_applicable: …` (e.g. xtriage on a cryo-EM
entry) or `error: …`. A later failure never replaces an earlier success.

All these steps use open-source programs. If you hold a licence for Phenix
(and, later, CCP-EM, CCP4 or NetNGlyc), the [licensed steps](licensed.md)
(`phenix_molprobity`, ...) run the original programs instead, under their
own names and in their own folder, never mixed with the open-source results.

[Writing your own steps](own_steps.md) adds checks of your own;
[Differences from the original pipeline](differences.md) and
[Comparison with Phenix](xray_geometry.md) say how the results compare with
the task force's.


## References

1. Croll, T., Diederichs, K., Fischer, F., Fyfe, C., Gao, Y., Horrell, S., Joseph, A. P., Kandler, L., Kippes, O., Kirsten, F., Müller, K., Nolte, K., Payne, A., Reeves, M. G., Richardson, J., Santoni, G., Stäb, S., Tronrud, D., Williams, C. & Thorn, A. (2021). Making the invisible enemy visible. *Nat. Struct. Mol. Biol.* 28, 404–408. <https://doi.org/10.1038/s41594-021-00593-7>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
