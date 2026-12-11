# Differences from the licensed programs

The open-source steps redo the task force's checks without Phenix or CCP-EM,
and `tfvp` runs AUSPEX and Haruspex in Docker rather than from local
installations. This page summarises every difference from the original
pipeline and what it does to the numbers. Each open-source step's page
explains its own differences in detail, under *Differences from the
licensed step*. Use them to judge whether open-source numbers are close
enough for your purpose, or whether to run the
[licensed steps](licensed/index.md).

## How close each open-source step is

We compared the open-source steps with the task force's results on entries
from the original repository
(<https://github.com/thorn-lab/coronavirus_structural_task_force>), run on
its own input files: 2vhs, 2xu1 and 6ezp (Cathepsin L), 5rsu, 5rvt and 5rl4
(nsp3) and 7r98 (nucleocapsid) for the Phenix checks, 6nur for the cryo-EM
fit. The task force probably ran Phenix 1.19 and CCP-EM 1.5. Each step's
page opens with a box in the colour of its result:

| | Meaning |
|---|---|
| ✓ green | Same numbers as the licensed program in our tests |
| ≈ yellow | Close: most numbers identical, some differ slightly |
| ≠ red | Clearly different numbers (no step at present) |

| Open-source step | Licensed step | Agreement in our tests |
|---|---|---|
| [`xtriage`](data/xtriage.md#differences-from-the-licensed-step) | [`phenix_xtriage`](licensed/phenix_xtriage.md) | ✓ Identical on the same MTZ; the data read differ |
| [`cablam`](geometry/cablam.md#differences-from-the-licensed-step) | [`phenix_cablam`](licensed/phenix_cablam.md) | ✓ Report byte-identical (5rvt) |
| [`charts`](geometry/charts.md#differences-from-the-licensed-step) | [`phenix_charts`](licensed/phenix_charts.md) | ✓ Same content; slightly larger panels |
| [`em_map_fit`](fit/em_map_fit.md#differences-from-the-licensed-step) | [`ccpem_em_map_fit`](licensed/ccpem_em_map_fit.md) | ✓ Every number equals CCP-EM 2's job (6nur); CCP-EM 1.5's 2021 values differ |
| [`molprobity`](geometry/molprobity.md#differences-from-the-licensed-step) | [`phenix_molprobity`](licensed/phenix_molprobity.md) | ≈ Ramachandran, rotamers, Cβ identical; MolProbity score within 0.06; R values recalculated |
| [`clashscore`](geometry/clashscore.md#differences-from-the-licensed-step) | [`phenix_clashscore`](licensed/phenix_clashscore.md) | ≈ Within 0.1–0.8 (5rvt exact) |
| [`reduce`](geometry/reduce.md#differences-from-the-licensed-step) | [`phenix_reduce`](licensed/phenix_reduce.md) | ≈ Histidine forms identical for 5rvt, 1 of 3 different for 6ezp |

The licensed steps themselves have not yet been compared with the task
force's results, because they have not yet been run against current
versions of the programs.

## Everything that differs from the original pipeline

| Area | Original | Here | Effect on the numbers |
|---|---|---|---|
| Programs | Phenix (~1.19), CCP-EM 1.5, local AUSPEX/Haruspex | cctbx, servalcat, BioTEMPy; AUSPEX/Haruspex in Docker | See the table above |
| Reflection data for xtriage | REFMAC map coefficients from RCSB EDMaps (amplitudes only; the service no longer exists) | Deposited structure factors (`-sf.cif` converted to MTZ) | xtriage sees intensities where deposited; identical results on the same MTZ |
| AUSPEX | `--single-figure` plots, copy of the MTZ, hand-written comments | Same plots of the same data; no MTZ copy or comments | Same plots (5rl4); ice-ring scores and NEMOs shown in the README |
| xtriage | `phenix.xtriage` | `mmtbx.scaling.xtriage` | Identical on the same input |
| CaBLAM | `phenix.cablam` | `mmtbx.validation.cablam` | `cablam.out` byte-identical (5rvt) |
| Ramachandran, rotamers, Cβ | `phenix.molprobity` | `mmtbx.validation.molprobity` | Identical |
| Clashscore, MolProbity score | Legacy `reduce`/`probe` | Reduce2/Probe2 with the same protocol | Clashscore within 0.1–0.8 (5rvt exact, 5rl4 2.52 vs 2.53); MolProbity score within 0.06 |
| R-work/R-free | Header values, repeated by MolProbity run without data | Recalculated against the data | Usually a little higher than deposited (5rl4: 0.195/0.222 vs 0.180/0.205) |
| Hydrogenated model | `phenix.reduce -NOFLIP` | Reduce2, no flips | Same histidine forms (5rvt); 6ezp differs in 1 of 3 |
| Charts | `rama_chart_pdf`; `multichart` | matplotlib re-implementations | Same content; slightly larger panels |
| PDB-REDO | `get_pdb_redo.sh` + cleanup | Same download, layout and cleanup | Today's databank entries (PDB-REDO 8.x) replace the old ones (7.x) |
| Cryo-EM model-map fit | CCP-EM 1.5 (REFMAC FSCavg, TEMPy 1) | CCP-EM 2's job settings with servalcat and TEMPy 2 | Every number matches the CCP-EM 2 job (6nur); per-residue SMOC equals the 2021 run |
| CheckMyMetal | Results page (PDF) and plots | Same server; per-site table (JSON) and plots | Same analysis |
| Sequence alignment | One `structure_sequence_alignment.txt` per protein folder, appended to every week; chains from entity numbers | One file per entry, rewritten; chains from the model; mutations in reference numbering | Same comparisons; the reference is the sequence that matched |
| RMSD | `RMSD.csv` and `heatmap.png` per protein folder; new against old entries; kept the highest RMSD of the chain pairs | Pairs in the database, `rmsd.csv` per entry, heatmap per folder; lowest RMSD of matching chains | The original reported the worst chain pair, here the best |
| README | Text slicing; header values; GitHub links | Measured values only; missing steps listed; relative links | Some original READMEs contained garbage or empty values |

Known gaps:
- **Exact clashscores.** Reproducing the 2020–21 clashscores exactly would
  need the old Phenix release; today's legacy `reduce`/`probe` differ from
  it too.
- **Ligands cctbx does not know.** cctbx 2025.11 (the last release on
  PyPI) has no restraints for ligands missing from its `chem_data`, which
  includes every ligand with a five-character code (the PDB has issued
  these since 2025; for example A1C0M in 9z46–9z48). Such ligands get no
  hydrogens and are left out of the clashscore, which lists them
  (`unscored_residues`), and they get no geometry restraints in MolProbity.
  The rest of the structure is validated as usual.
- **Haruspex image.** The maps are identical to the original ones (6nur);
  the image's contour levels only approximate the original ChimeraX
  thresholds, which were not recorded.
