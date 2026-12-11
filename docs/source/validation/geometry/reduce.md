# `reduce`: hydrogenated model

:::{admonition} ≈ Close to Phenix: most histidine forms identical
:class: agreement-close
This is the open-source version of the check. Where you have Phenix, the licensed step [`phenix_reduce`](../licensed/phenix_reduce.md) runs it as the task force did. In our tests the histidine forms were identical for 5rvt; for 6ezp 1 of 3 differed. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

**Applies to:** all entries · **Needs:** the `validate` extra, `chem_data`
· **Output:** `validation/molprobity/{id}.H.pdb`

## What it does

Hydrogen atoms are usually not modelled in macromolecular crystallography
and are added in ideal positions for validation [1]. Reduce adds
them, chooses each histidine's protonation and, optionally, flips Asn, Gln
and His side chains whose amide or ring is better the other way round
[2]. The task force kept the hydrogenated model (`phenix.reduce
-NOFLIP`) next to the MolProbity results [3].

## What `tfvp` does

Writes the model with hydrogens added by Reduce2, without flips. It uses
Reduce2's documented no-flip setting. No metrics.

Models that do not fit PDB format (chain IDs over two characters,
five-character residue names, as in many recent mmCIF-only entries) are
written as `{id}.H.cif`; cctbx would otherwise write an empty `.pdb` file.

## Differences from the licensed step

This step writes `{id}.H.pdb` without flips, but with
`preference_magnitude=9999`. Reduce2 penalises "both hydrogens" on a
histidine by only 0.05 times that magnitude. So at the default magnitude many
histidines keep both hydrogens, whereas 9999 reproduces the single forms the
original `phenix.reduce -NOFLIP` chose: identical for 5rvt, and 1 of 3
histidines different for 6ezp. Legacy reduce scaled its penalties
differently, so no single Reduce2 setting reproduces both the original
clashscores and the original `.H.pdb` files.

How hydrogens are added, and what it does to the clashscore, is explained under [`clashscore`](clashscore.md#differences-from-the-licensed-step).

## Software and licence

Reduce2 is part of cctbx (BSD-style licence) [4]; see also
[`clashscore`](clashscore.md).

## References

1. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
2. Word, J. M., Lovell, S. C., Richardson, J. S. & Richardson, D. C. (1999). Asparagine and glutamine: using hydrogen atom contacts in the choice of side-chain amide orientation. *J. Mol. Biol.* 285, 1735–1747. <https://doi.org/10.1006/jmbi.1998.2401>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
4. Grosse-Kunstleve, R. W., Sauter, N. K., Moriarty, N. W. & Adams, P. D. (2002). The Computational Crystallography Toolbox: crystallographic algorithms in a reusable software framework. *J. Appl. Cryst.* 35, 126–136. <https://doi.org/10.1107/S0021889801017824>
