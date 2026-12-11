# `cablam`: backbone conformation

:::{admonition} ✓ Same numbers as Phenix
:class: agreement-same
This is the open-source version of the check. Where you have Phenix, the licensed step [`phenix_cablam`](../licensed/phenix_cablam.md) runs it as the task force did. In our tests the report was byte-identical to the task force's. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

**Applies to:** all entries with protein · **Needs:** the `validate`
extra, `chem_data` · **Output:** `validation/molprobity/cablam.out`

## What it checks

Ramachandran and rotamer criteria are often used as restraints during
refinement, which makes them less useful for validation, especially at
lower resolution. CaBLAM (Cα-Based Low-resolution Annotation Method)
checks the backbone with virtual dihedrals of Cα atoms and peptide carbonyl
orientations against high-quality structures, so it "can pinpoint local
errors at 3-4 Å resolution even if traditional criteria have been used as
restraints" [1, 2]. It also identifies probable helices and
strands [3]. The task force found that CaBLAM outliers above 2 %
mark structures with many incorrect backbone conformations: 163 entries in
2021 [2]; below about 2 % is a good first indication
[4].

## What `tfvp` does

Runs cctbx's `mmtbx.validation.cablam` and writes the same report as
`phenix.cablam`.

CaBLAM is the one geometry check that also runs on Cα-only models.

| Metric | Meaning | Better |
|---|---|---|
| `outliers_percent` | CaBLAM outliers: conformation in ≤ 1 % of reference structures (%) | lower |
| `disfavored_percent` | CaBLAM disfavoured: ≤ 5 % (%) | lower |
| `ca_geom_outliers_percent` | Cα geometry outliers: ≤ 0.5 % (%) | lower |

## Differences from the licensed step

Runs the code behind `phenix.cablam`. For 5rvt, `cablam.out` is byte-identical to the task force's.

## Software and licence

CaBLAM is part of MolProbity and of cctbx (BSD-style licence) [1, 5]. Its reference data come with cctbx's `chem_data`, which
`tfvp.install_chem_data()` downloads unchanged from cctbx's release page
(<https://github.com/cctbx/cctbx_project/releases>); its licences are in
the package's `info/licenses/`.

## References

1. Prisant, M. G., Williams, C. J., Chen, V. B., Richardson, J. S. & Richardson, D. C. (2020). New tools in MolProbity validation: CaBLAM for CryoEM backbone, UnDowser to rethink "waters," and NGL Viewer to recapture online 3D graphics. *Protein Sci.* 29, 315–329. <https://doi.org/10.1002/pro.3786>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
4. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
5. Williams, C. J. et al. (2018). MolProbity: more and better reference data for improved all-atom structure validation. *Protein Sci.* 27, 293–315. <https://doi.org/10.1002/pro.3330>
