# Agreement with the licensed programs

The open-source steps redo the task force's checks without Phenix, CCP-EM
or a local AUSPEX and Haruspex. This page lists every difference from the
original pipeline and what it does to the numbers; the pages below compare
the open-source steps with Phenix and with CCP-EM in detail. Use them to
judge whether open-source numbers are close enough for your purpose, or
whether to run the [licensed steps](licensed/index.md).

- [Comparison with Phenix](agreement_phenix.md)
- [Comparison with CCP-EM](agreement_ccpem.md)

## Differences from the original pipeline

All comparisons used entries from the original repository, run on their own
input files.

| Area | Original | Here | Effect on the numbers |
|---|---|---|---|
| Programs | Phenix (~1.19), CCP-EM 1.5, local AUSPEX/Haruspex | cctbx, servalcat, BioTEMPy; AUSPEX/Haruspex in Docker | See below |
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
