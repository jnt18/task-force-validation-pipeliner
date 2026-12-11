# `clashscore`: all-atom contacts

:::{admonition} ≈ Close to Phenix: within 0.1–0.8
:class: agreement-close
This is the open-source version of the check. Where you have Phenix, the licensed step [`phenix_clashscore`](../licensed/phenix_clashscore.md) runs it as the task force did. In our tests clashscores were within 0.1–0.8 of the task force's (exact for 5rvt), because hydrogens are added by Reduce2 rather than the legacy reduce. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

**Applies to:** all entries · **Needs:** the `validate` extra, `chem_data`
· **Output:** `validation/molprobity/clashscore.txt`

## What it checks

Two atoms cannot overlap. With hydrogens added, MolProbity's all-atom
contact analysis counts serious steric overlaps (≥ 0.4 Å) per 1000 atoms:
the clashscore [1, 2, 3]. It catches errors
that restraints do not prevent, and is part of the MolProbity score.

## What `tfvp` does

Follows the task force's `phenix.clashscore` protocol [4]: existing
hydrogens are discarded and rebuilt with Reduce2, each histidine's
protonation state is chosen, Asn/Gln/His side chains are not flipped, and
Probe2 counts the overlaps. Reduce2 and Probe2 are cctbx's rewrites of the
legacy `reduce` [5] and `probe` [1] programs.

| Metric | Meaning | Better |
|---|---|---|
| `clashscore` | Serious overlaps per 1000 atoms | lower |

Ligands that cctbx's restraint library does not know, such as every ligand
with a five-character code (cctbx 2025.11's `chem_data` predates them), get
no hydrogens and are left out of the count; the report and the result's
`unscored_residues` name them. Structures with RNA or DNA work despite a
cctbx 2025.11 bug in reading Probe2's output for one-letter nucleotide
names, which `tfvp` works around. Probe2's atom labels are matched against
the model's own atoms rather than cut at fixed columns, so clashes are
attributed to the right residues also for chain IDs over two characters and
residue numbers above 9999.
Residues whose atom names do not match their library entry (1mag: the
ethanolamine's atom `C` is `CB` in the library) are left out the same way,
because Probe2 has no radius for their atoms. Multi-model files (NMR) keep
Asn/Gln/His unflipped in every model (cctbx 2025.11 applied the held flip
states to single-model files only). Cα- or P-only models are not applicable:
without side chains there are no hydrogens to add or contacts to count.

Options: `keep_hydrogens` (keep deposited hydrogens), `do_flips` (allow
Asn/Gln/His flips), `nuclear` (nuclear instead of electron-cloud hydrogen
positions), `fast`; all default `False`.

## Differences from the licensed step

Compared on entries from the original repository, run on its own input files: 2vhs, 2xu1 and 6ezp (Cathepsin L), 5rsu and 5rvt (nsp3), 7r98 (nucleocapsid); 5rl4 for some values.

MolProbity's clashscore depends on how hydrogens are added. The original
`phenix.clashscore` and `phenix.molprobity` used the legacy C++ programs
`reduce` and `probe`. Current cctbx replaces them with Reduce2 and Probe2.

The original default protocol was:

- Existing hydrogens are discarded and rebuilt (`keep_hydrogens=False`).
- Each histidine's protonation state is chosen (HD1, HE2 or both), but
  Asn/Gln/His side chains are not flipped (`reduce -his -flip -pen9999`).

`run_clashscore()` in `tfvp/validate/geometry/clashscore.py` follows this protocol with Reduce2. Two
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

## Software and licence

Reduce2 and Probe2 are part of cctbx (BSD-style licence) [6]; the
legacy programs are under the Apache 2.0 licence
(<https://github.com/rlabduke/reduce>, <https://github.com/rlabduke/probe>).
Atom radii and the hydrogen dictionary come from `chem_data`.

## References

1. Word, J. M. et al. (1999). Visualizing and quantifying molecular goodness-of-fit: small-probe contact dots with explicit hydrogen atoms. *J. Mol. Biol.* 285, 1711–1733. <https://doi.org/10.1006/jmbi.1998.2400>
2. Chen, V. B. et al. (2010). MolProbity: all-atom structure validation for macromolecular crystallography. *Acta Cryst.* D66, 12–21. <https://doi.org/10.1107/S0907444909042073>
3. Williams, C. J. et al. (2018). MolProbity: more and better reference data for improved all-atom structure validation. *Protein Sci.* 27, 293–315. <https://doi.org/10.1002/pro.3330>
4. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
5. Word, J. M., Lovell, S. C., Richardson, J. S. & Richardson, D. C. (1999). Asparagine and glutamine: using hydrogen atom contacts in the choice of side-chain amide orientation. *J. Mol. Biol.* 285, 1735–1747. <https://doi.org/10.1006/jmbi.1998.2401>
6. Grosse-Kunstleve, R. W., Sauter, N. K., Moriarty, N. W. & Adams, P. D. (2002). The Computational Crystallography Toolbox: crystallographic algorithms in a reusable software framework. *J. Appl. Cryst.* 35, 126–136. <https://doi.org/10.1107/S0021889801017824>
