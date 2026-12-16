# `tfvp.validate.geometry`

Open-source steps that check the model's geometry, with cctbx's MolProbity
tools.

| Module | Step | What it does |
|---|---|---|
| `reduce.py` | `reduce` | Adds hydrogens (`{id}.H.pdb`), which `clashscore` and `molprobity` read |
| `clashscore.py` | `clashscore` | All-atom clashscore and the clashes |
| `cablam.py` | `cablam` | CaBLAM backbone validation |
| `molprobity.py` | `molprobity` | The aggregate MolProbity validation (`molprobity.out`) |
| `charts.py` | `charts` | The Ramachandran page and per-residue strip chart, drawn by `plots.py` |
| `plots.py` | | Matplotlib replacements for Phenix's `rama_chart_pdf` and `multichart` |
| `checkmymetal.py` | `checkmymetal` | CheckMyMetal validation of metal-binding sites |

These steps share the `validation/molprobity/` folder and an entry's cache
of cctbx results, so the worker pool runs them in the same process.
