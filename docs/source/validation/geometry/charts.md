# `charts`: MolProbity charts

```{tip}
This is the open-source version of the check. Where you have Phenix, the
licensed step [`phenix_charts`](../licensed/phenix_charts.md) runs it as the task force did. This step's
numbers differ a little from Phenix's; see [Comparison with Phenix](../agreement_phenix.md).
```

**Applies to:** all entries with protein · **Needs:** the `validate` extra,
`chem_data` · **Output:** `validation/molprobity/{id}_rama.pdf`,
`{id}_multichart.pdf`

## What it shows

- **Ramachandran page** (`{id}_rama.pdf`): six panels (general, glycine,
  cis- and trans-proline, pre-proline, Ile/Val) with the Top8000 contours,
  every residue as a point, outliers labelled, and the statistics and
  outlier list below [1, 2].
- **Multi-criterion chart** (`{id}_multichart.pdf`): per residue, a strip
  for Ramachandran, rotamer, Cβ, clash and CaBLAM results, plus the mean
  B-factor, so problem regions stand out along the sequence.

The task force produced these with `phenix.rama_chart_pdf` and `multichart`
[3].

## What `tfvp` does

Draws both with matplotlib [4] from MolProbity's results (reused
when the `molprobity` step ran in the same run). On 5rvt and 6ezp the
Ramachandran page matches the task force's: the same panels, contours,
points, statistics and outlier text; only the panels are slightly larger.
No metrics.

## Software and licence

The charts are drawn by `tfvp`'s own code (MIT); the contours are read at
run time from the Top8000 data in cctbx's `chem_data`. matplotlib is under
its PSF-based licence.

## References

1. Williams, C. J. et al. (2018). MolProbity: more and better reference data for improved all-atom structure validation. *Protein Sci.* 27, 293–315. <https://doi.org/10.1002/pro.3330>
2. Ramachandran, G. N., Ramakrishnan, C. & Sasisekharan, V. (1963). Stereochemistry of polypeptide chain configurations. *J. Mol. Biol.* 7, 95–99. <https://doi.org/10.1016/S0022-2836(63)80023-6>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
4. Hunter, J. D. (2007). Matplotlib: a 2D graphics environment. *Comput. Sci. Eng.* 9, 90–95. <https://doi.org/10.1109/MCSE.2007.55>
