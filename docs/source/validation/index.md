---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.steps#choosing-the-steps
  - tfvp.steps.*#choosing-the-steps
---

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

## Licensed or open source

The task force ran Phenix, CCP-EM, CCP4 (Privateer) and NetNGlyc. **Where
you have these programs, use the licensed steps** (`phenix_molprobity`,
`ccpem_em_map_fit`, ...): they run the programs that produced the task
force's numbers, from your installation (see [Licensed software](licensed/index.md)).

For each of these checks `tfvp` also has an **open-source step**
(`molprobity`, `em_map_fit`, ...), which redoes it with open-source software
(cctbx, servalcat, BioTEMPy). Use them to try `tfvp` out, or where you have
no licence. Their numbers are close to the licensed programs' but not the
same; [Differences from the licensed programs](differences.md) says by how
much, check by check. Some checks exist only as open-source steps (AUSPEX,
Haruspex, PDB-REDO, CheckMyMetal, the sequence and RMSD comparisons), as in
the original pipeline.

```{note}
The licensed steps run the original pipeline's command lines and read the
original output formats (their parsers were checked against the task force's
own outputs), but they have not yet been run against current versions of
the programs. Check your setup with `db.check_tools()` (see
[Setting up the steps](setup.md)), and look at each licensed step's page for
how to check its command against your version.
```

## Choosing the steps

`update(validate=True)` runs only the steps you name. Every step has a name,
a string; `tfvp.steps` lists them all and groups them:

```python
import tfvp
from tfvp import steps

steps.describe()            # a table: step, kind, software, applies to, what it checks, counterpart
db.update(validate=True, steps=steps.PHENIX + steps.FIT)
db.update(validate=True, steps=["phenix_molprobity", "phenix_cablam", "ccpem_em_map_fit", "auspex"])
```

| List | Steps |
|---|---|
| `steps.DATA` | `xtriage`, `auspex`, `haruspex` |
| `steps.FIT` | `em_map_fit`, `pdb_redo` |
| `steps.GEOMETRY` | `reduce`, `clashscore`, `cablam`, `molprobity`, `charts`, `checkmymetal` |
| `steps.COMPARISONS` | `sequence`, `rmsd` |
| `steps.OPEN_SOURCE` | all of the above |
| `steps.PHENIX` | `phenix_xtriage`, `phenix_reduce`, `phenix_clashscore`, `phenix_cablam`, `phenix_molprobity`, `phenix_charts` |
| `steps.CCPEM` | `ccpem_em_map_fit` |
| `steps.CCP4` | `ccp4_privateer` |
| `steps.LICENSED` | all licensed steps |
| `steps.ALL` | every step |

The lists are tuples of names, so they add up (`steps.PHENIX + steps.FIT`).
The order you give does not matter: the steps always run in an order that
works (`phenix_charts` after `phenix_reduce`, for example). NetNGlyc is not a
step: with NetNGlyc in `tools` it runs on each protein folder (see
[its page](licensed/netnglyc.md)).

## The steps by kind of check

| Check | Licensed step | Open-source step | Applies to |
|---|---|---|---|
| **[Experimental data](data/index.md)** | | | |
| Diffraction data analysis | [`phenix_xtriage`](licensed/phenix_xtriage.md) | [`xtriage`](data/xtriage.md) | diffraction |
| Diffraction data pathologies (ice rings) | — | [`auspex`](data/auspex.md) | diffraction |
| Secondary structure in the map | — | [`haruspex`](data/haruspex.md) | cryo-EM |
| **[Fit to the data](fit/index.md)** | | | |
| Model-map fit: FSCavg, CCC, MI, SMOC | [`ccpem_em_map_fit`](licensed/ccpem_em_map_fit.md) | [`em_map_fit`](fit/em_map_fit.md) | cryo-EM |
| Re-refinement by PDB-REDO | — | [`pdb_redo`](fit/pdb_redo.md) | diffraction |
| **[Geometry](geometry/index.md)** | | | |
| Model with hydrogens | [`phenix_reduce`](licensed/phenix_reduce.md) | [`reduce`](geometry/reduce.md) | all |
| All-atom contacts | [`phenix_clashscore`](licensed/phenix_clashscore.md) | [`clashscore`](geometry/clashscore.md) | all |
| Backbone conformation (CaBLAM) | [`phenix_cablam`](licensed/phenix_cablam.md) | [`cablam`](geometry/cablam.md) | all |
| MolProbity summary | [`phenix_molprobity`](licensed/phenix_molprobity.md) | [`molprobity`](geometry/molprobity.md) | all |
| Ramachandran page and multichart | [`phenix_charts`](licensed/phenix_charts.md) | [`charts`](geometry/charts.md) | all |
| Carbohydrates | [`ccp4_privateer`](licensed/ccp4_privateer.md) | — | diffraction, with sugars |
| Metal sites | — | [`checkmymetal`](geometry/checkmymetal.md) | models with metals |
| **[Comparisons](comparisons/index.md)** | | | |
| Mutations, unmodelled residues, glycans | — | [`sequence`](comparisons/sequence.md) | all (mmCIF) |
| RMSD to the other structures of the protein | — | [`rmsd`](comparisons/rmsd.md) | all (mmCIF) |
| N-glycosylation sites (per protein folder) | [NetNGlyc](licensed/netnglyc.md) | sequons, in the [protein folders](../guide/results/protein_folders.md) | protein folders |

Each step writes its output into the entry's `validation/` folder (the
licensed ones into `validation/licensed/<package>/`), records its findings
in `validation/validation_summary.json` and the database, and reports the
numbers worth comparing as metrics (`db.metrics()`, see
[Results](../guide/results/index.md)). Each entry's `README.md` reports on all of
them, listing those that have not run, with the licensed results in their
own section.

Each step returns a status per entry: `done`, `skipped`, `no_input: …`
(e.g. no reflection file), `not_applicable: …` (e.g. xtriage on a cryo-EM
entry) or `error: …`. A later failure never replaces an earlier success.

What each step needs installed, and how to check it all before a long run:
[Setting up the steps](setup.md). Checks of your own: [Your own steps](own_steps.md).

## References

1. Croll, T., Diederichs, K., Fischer, F., Fyfe, C., Gao, Y., Horrell, S., Joseph, A. P., Kandler, L., Kippes, O., Kirsten, F., Müller, K., Nolte, K., Payne, A., Reeves, M. G., Richardson, J., Santoni, G., Stäb, S., Tronrud, D., Williams, C. & Thorn, A. (2021). Making the invisible enemy visible. *Nat. Struct. Mol. Biol.* 28, 404–408. <https://doi.org/10.1038/s41594-021-00593-7>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
