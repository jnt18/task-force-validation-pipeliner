# Comparison with Phenix

The `xtriage`, `molprobity`, `cablam`, `clashscore`, `reduce` and `charts`
steps reproduce the original Task Force scripts in
`utils/validate_pipline/` (`run_xtriage.sh`, `run_molprobity.sh`,
`run_cablam.sh`). Those scripts ran Phenix, probably version 1.19, from 2020
to 2023. Here the same validations run with the open-source cctbx installed
with this package.

This page lists what differs from the original approach and what that does
to the numbers. The comparisons used entries from the original repository
(<https://github.com/thorn-lab/coronavirus_structural_task_force>), run on the
original repository's own input files:

- X-ray: 2vhs, 2xu1 and 6ezp (Cathepsin L), 5rsu and 5rvt (nsp3), 7r98
  (nucleocapsid).
- Cryo-EM: 5xlr.

## Summary

| Result | Agreement with the original |
|---|---|
| xtriage resolution, completeness, ⟨I/σ⟩, Wilson B, L-test, twinning verdict | Identical on the same MTZ. Two entries differ in the 4th digit. |
| Ramachandran outliers and favoured, rotamer outliers, Cβ deviations | Identical |
| CaBLAM report `cablam.out` | Byte-identical (5rvt) |
| Histidine protonation in `{id}.H.pdb` | Identical for 5rvt; 6ezp differs in 1 of 3 |
| Asn/Gln/His flip list in `molprobity.out` | Reduce2 lists flips legacy reduce did not (5rvt: 5 vs none) |
| Clashscore | Within 0.1–0.8; exact for 5rvt, 0.01 off for 5rl4 |
| MolProbity score | Within 0.06 |
| RMS(bonds), RMS(angles) | Small differences, larger for some ligands |
| R-work, R-free | Recalculated against the data, not copied from the header (see below) |
| Ramachandran PDF | Same content (5rvt, 6ezp), see the last section |

## Input data

- **Reflection data.** The original pipeline downloaded each MTZ from RCSB's
  EDMaps service (`edmaps.rcsb.org/coefficients/{id}.mtz`,
  `utils/Update_pipeline/tcp_main.py`). Those files were map coefficients
  recalculated by REFMAC from the deposited model and data, and contain
  amplitudes only. That service no longer exists. Here the MTZ is converted
  from the deposited structure factors (`{id}-sf.cif`), so xtriage analyses
  intensities whenever they were deposited. On the same MTZ, xtriage gives the
  same numbers as the original.
- **Amplitude-only files.** Some depositions, such as PanDDA group
  depositions, contain only amplitudes. xtriage then uses the amplitudes, as
  the original did automatically.

## README "Data Summary" values

In a random sample of 60 original X-ray READMEs, the *Diffraction Data
Quality* and *R-work/R-free* values all repeat values from the model's mmCIF
header. None came from the validation run:

| README value | Original source | Here |
|---|---|---|
| Resolution | `_refine.ls_d_res_high` | xtriage |
| Completeness | `_refine.ls_percent_reflns_obs` | xtriage |
| I/sigma | `_reflns.pdbx_netI_over_sigmaI` | xtriage ⟨I/σ⟩ |
| R-work, R-free | Header values, repeated by `phenix.molprobity` run without data | Recalculated by MolProbity against the reflection data |

Resolution usually agrees; where the deposited data extend beyond the refinement resolution (1uk4, 2ahm), the README shows the refinement resolution with the data's extent next to it (see [`xtriage`](../data/xtriage.md)). Completeness and I/σ differ wherever the header
differs from what xtriage measures; for 5rl4, I/σ is 7.1 in the header and
8.9 from xtriage. Recalculated R values are usually a little higher than the
deposited ones when the structure was refined in other software: 5rl4 was
refined in BUSTER, with header values 0.180/0.205 and recalculated values
0.195/0.222.

## Hydrogens and clashscore

MolProbity's clashscore depends on how hydrogens are added. The original
`phenix.clashscore` and `phenix.molprobity` used the legacy C++ programs
`reduce` and `probe`. Current cctbx replaces them with Reduce2 and Probe2.

The original default protocol was:

- Existing hydrogens are discarded and rebuilt (`keep_hydrogens=False`).
- Each histidine's protonation state is chosen (HD1, HE2 or both), but
  Asn/Gln/His side chains are not flipped (`reduce -his -flip -pen9999`).

`run_clashscore()` in `clashscore.py` follows this protocol with Reduce2. Two
details matter:

1. `clashscore2` adds hydrogens without any flip movers unless flips are
   allowed, so it never chooses a histidine form: every histidine keeps both
   HD1 and HE2. That added up to 1.1 to the clashscore. Here every Asn, Gln
   and His is preset as "Unflipped" (Reduce2's `flipStates`). Reduce2 then
   creates placement-only movers, which still choose each histidine's form
   but never flip. Two shortcuts give the wrong result:
   - `non_flip_preference=9999` also blocks the histidine choice.
   - `preference_magnitude=9999`, Reduce2's documented `-noflip` mapping,
     also locks rotatable groups such as Lys NH3. On 5rvt it added a false
     Lys–water clash.
2. Hydrogen positions are optimised with Reduce2's current default scoring
   (bump weight 100, H-bond weight 40). The older weights in cctbx's test
   helper `_philLike` combined with a 0.25 Å probe radius break hydrogen
   bonds (cctbx issue #1072).

The `reduce` step writes `{id}.H.pdb` without flips, but with
`preference_magnitude=9999`. Reduce2 penalises "both hydrogens" on a
histidine by only 0.05 times that magnitude. So at the default magnitude many
histidines keep both hydrogens, whereas 9999 reproduces the single forms the
original `phenix.reduce -NOFLIP` chose: identical for 5rvt, and 1 of 3
histidines different for 6ezp. Legacy reduce scaled its penalties
differently, so no single Reduce2 setting reproduces both the original
clashscores and the original `.H.pdb` files.

The Asn/Gln/His flip list in `molprobity.out` comes from Reduce2 with flips
allowed, the equivalent of legacy `reduce -BUILD`. It lists flips the legacy
program did not report (5rvt: five here, none originally), and counts a
residue once per alternate conformation.

Clashscores, with the number of clashes in brackets:

| Entry | Original | This pipeline | Legacy reduce 4.15 / probe 2.18, same protocol |
|---|---|---|---|
| 5rvt | 1.89 (5) | 1.89 (5) | 1.89 (5) |
| 6ezp | 1.50 (5) | 1.20 (4) | 1.50 (5) |
| 5rsu | 2.70 (14) | 2.32 (12) | 2.51 (13) |
| 7r98 | 7.04 (77) | 7.86 (86) | 7.22 (79) |
| 2vhs | 2.39 (31) | 2.47 (32) | 2.55 (33) |
| 2xu1 | 3.94 (53) | 4.31 (58) | 4.16 (56) |
| 5rl4 | 2.53 | 2.52 | not tested |

The MolProbity score uses the clashscore and differs by at most 0.06 on
these entries.

**Why the legacy programs do not match exactly either.** The originals were
probably made with probe 2.16 (2013) and a reduce older than 4.8. Since then
both programs changed scoring parameters:

- probe 2.18 (October 2021) changed how the carbonyl radius is set.
- reduce 4.8 (June 2021) changed the carbonyl radius from 1.70 to 1.65 Å.
- reduce 4.6 (2021) and 4.16 (2025) changed the probe radius.

On 7r98, which was deposited with hydrogens, Probe2 and the legacy probe 2.18
give identical results on the deposited hydrogens. Restoring the old carbonyl
radius makes 5rsu match exactly but moves 2xu1 further away. Exact
reproduction would need the Phenix release that produced the originals, which
requires a Phenix licence. bioconda's reduce 4.15 also reports failure after
successful runs (fixed upstream in 4.17), and its probe is built for Linux
only. For these reasons this package uses Reduce2 and Probe2. They install
with cctbx on every platform, and Probe2 agrees with today's legacy probe.

## Geometry restraints

RMS(bonds) and RMS(angles) come from the restraint library of the installed
cctbx, so they differ slightly from the Phenix version used originally.
Ligands without a restraint definition in the monomer library get generic
restraints. For example, ligand C3E in 6ezp has one angle restrained to 180°
(a 18.7σ outlier) and RMS(angles) of 1.66 instead of 1.28. These values are
not shown in the README.

## Charts

The charts (`{id}_rama.pdf`, `{id}_multichart.pdf`) are matplotlib
re-implementations of `phenix.rama_chart_pdf` and `multichart`. On 5rvt
and 6ezp the Ramachandran page matches the original `{id}.H-rama.pdf`:
the same six panels, contours, points, statistics and outlier text. The
only differences are slightly larger panels and the subtitle, which names
the entry rather than the `.H.pdb` file. The contours use the cutoffs
cctbx's ramalyze classifies with (allowed: 0.0005 general, 0.002 cis-Pro,
0.001 otherwise). The original repository has no multichart output,
although `run_molprobity.sh` called `multichart`, so the strip chart
cannot be compared.
