# `molprobity`: MolProbity summary

:::{admonition} ≈ Close to Phenix: most values identical, scores within 0.06
:class: agreement-close
This is the open-source version of the check. Where you have Phenix, the licensed step [`phenix_molprobity`](../licensed/phenix_molprobity.md) runs it as the task force did. In our tests Ramachandran, rotamer and Cβ results were identical, the clashscore within 0.1–0.8 and the MolProbity score within 0.06; R values are recalculated. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

**Applies to:** all entries · **Needs:** the `validate` extra, `chem_data`
· **Output:** `validation/molprobity/molprobity.out`

## What it checks

Molecular geometry is constrained by chemistry: bond lengths and angles,
backbone and side-chain torsions, and the space atoms need. MolProbity
checks a model against this prior knowledge [1, 2, 3]:

- **Ramachandran plot**: backbone φ/ψ torsions [4] against
  the Top8000 reference distributions; for general residues, *favoured*
  is the region holding 98 % of reference residues, *outliers* lie outside
  99.95 %. A perfect
  Ramachandran plot at worse than 2.5 Å resolution probably means outliers
  were refined away [5].
- **Rotamers**: side-chain torsions; outliers are conformations seen in
  fewer than 0.3 % of reference residues.
- **Cβ deviations** ≥ 0.25 Å, from an ideal Cβ position computed from the
  backbone [6].
- **Clashscore** (see [`clashscore`](clashscore.md)).
- **MolProbity score**: one number combining clashscore, rotamer and
  Ramachandran results, scaled to the resolution at which such values are
  typical [1].

With reflection data, it also reports R-work and R-free: the disagreement
between model and data, with R-free from reflections left out of
refinement [5].

## What `tfvp` does

Runs cctbx's `mmtbx.validation.molprobity`, the code behind
`phenix.molprobity` [7, 8], with this package's clashscore
protocol. With an MTZ, R-work and R-free are recalculated against the
data; the task force ran it without data, so its R values were the
deposited ones.

| Metric | Meaning | Better |
|---|---|---|
| `molprobity_score` | MolProbity score | lower |
| `clashscore` | Clashscore | lower |
| `rama_favored_percent` | Ramachandran favoured (%) | higher |
| `rama_outliers_percent` | Ramachandran outliers (%) | lower |
| `rota_outliers_percent` | Rotamer outliers (%) | lower |
| `cbeta_outliers` | Cβ deviations | lower |
| `r_work`, `r_free` | R values recalculated against the data | lower |

Models without protein (DNA or RNA only) report no Ramachandran, rotamer,
Cβ or MolProbity score values, rather than cctbx's 0 % favoured and a score
computed from it; Cα-only models are not applicable.

**The free set.** R-free is computed on the reflections wwPDB marks as
free (`_refln.status` `f`), as cctbx's own reader and wwPDB do; every other
reflection is a work reflection. gemmi's default conversion took the flags
from `pdbx_r_free_flag`, whose free value is not always 0 (6yb7), and left
reflections marked `h`, `<` or `x` without a flag, after which cctbx dropped
the free set and reported R-work as R-free (2duc: 0.190 for both, now
0.189/0.215; PDB-REDO recalculates 0.189/0.214). Data without any free set
report no R-free.

## Differences from the licensed step

Compared on entries from the original repository, run on its own input files: 2vhs, 2xu1 and 6ezp (Cathepsin L), 5rsu and 5rvt (nsp3), 7r98 (nucleocapsid); 5rl4 for some values.

| Result | Agreement with the original |
|---|---|
| Ramachandran outliers and favoured, rotamer outliers, Cβ deviations | Identical |
| Clashscore | Within 0.1–0.8; exact for 5rvt (see [`clashscore`](clashscore.md#differences-from-the-licensed-step)) |
| MolProbity score | Within 0.06, following the clashscore |
| Asn/Gln/His flip list in `molprobity.out` | Reduce2 lists flips legacy reduce did not (5rvt: 5 vs none) |
| RMS(bonds), RMS(angles) | Small differences, larger for some ligands |
| R-work, R-free | Recalculated against the data, not copied from the header |

**Flip list.** The Asn/Gln/His flip list in `molprobity.out` comes from Reduce2 with flips
allowed, the equivalent of legacy `reduce -BUILD`. It lists flips the legacy
program did not report (5rvt: five here, none originally), and counts a
residue once per alternate conformation.

**Geometry restraints.** RMS(bonds) and RMS(angles) come from the restraint library of the installed
cctbx, so they differ slightly from the Phenix version used originally.
Ligands without a restraint definition in the monomer library get generic
restraints. For example, ligand C3E in 6ezp has one angle restrained to 180°
(a 18.7σ outlier) and RMS(angles) of 1.66 instead of 1.28. These values are
not shown in the README.

**R-work and R-free.** The task force ran `phenix.molprobity` without data, so its R values repeated the deposited header values. Here they are recalculated against the reflection data, and are usually a little higher when the structure was refined in other software: 5rl4 was refined in BUSTER, with header values 0.180/0.205 and recalculated values 0.195/0.222.

## Software and licence

MolProbity's validations are part of cctbx (BSD-style licence)
[7]; the Top8000 reference data come with `chem_data`
[2].

## References

1. Chen, V. B. et al. (2010). MolProbity: all-atom structure validation for macromolecular crystallography. *Acta Cryst.* D66, 12–21. <https://doi.org/10.1107/S0907444909042073>
2. Williams, C. J. et al. (2018). MolProbity: more and better reference data for improved all-atom structure validation. *Protein Sci.* 27, 293–315. <https://doi.org/10.1002/pro.3330>
3. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
4. Ramachandran, G. N., Ramakrishnan, C. & Sasisekharan, V. (1963). Stereochemistry of polypeptide chain configurations. *J. Mol. Biol.* 7, 95–99. <https://doi.org/10.1016/S0022-2836(63)80023-6>
5. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
6. Lovell, S. C. et al. (2003). Structure validation by Cα geometry: φ,ψ and Cβ deviation. *Proteins* 50, 437–450. <https://doi.org/10.1002/prot.10286>
7. Grosse-Kunstleve, R. W., Sauter, N. K., Moriarty, N. W. & Adams, P. D. (2002). The Computational Crystallography Toolbox: crystallographic algorithms in a reusable software framework. *J. Appl. Cryst.* 35, 126–136. <https://doi.org/10.1107/S0021889801017824>
8. Liebschner, D. et al. (2019). Macromolecular structure determination using X-rays, neutrons and electrons: recent developments in Phenix. *Acta Cryst.* D75, 861–877. <https://doi.org/10.1107/S2059798319011471>
