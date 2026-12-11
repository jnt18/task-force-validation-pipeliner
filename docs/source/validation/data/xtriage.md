# `xtriage`: X-ray data analysis

```{tip}
This is the open-source version of the check. Where you have Phenix, the
licensed step [`phenix_xtriage`](../licensed/phenix_xtriage.md) runs it as the task force did. This step's
numbers differ a little from Phenix's; see [Comparison with Phenix](../agreement_phenix.md).
```

**Applies to:** entries with deposited structure factors (X-ray, neutron, MicroED) · **Needs:**
the `validate` extra · **Output:** `validation/Xtriage_output.log`

## What it checks

Crystal diffraction can come from more than one lattice (twinning), be
contaminated by ice, or be incomplete because of radiation damage or the
measurement strategy [1]. xtriage analyses the merged data for
these: Wilson plot adherence, diffraction strength, completeness, anomalous
signal, translational pseudo-symmetry and twinning, with a verdict for each
[2, 3]. The task force ran `phenix.xtriage` on every X-ray entry
[1, 4].

## What `tfvp` does

Runs cctbx's `mmtbx.scaling.xtriage` [5], the code behind
`phenix.xtriage`, on the MTZ converted from the deposited structure
factors. It takes the merged intensities where deposited, else the
amplitudes, and names the array on the first line of the log.

| Metric | Meaning | Better |
|---|---|---|
| `d_min` | Resolution (Å) | lower |
| `completeness` | Completeness (%) | higher |
| `i_over_sigma` | Mean I/σ(I) | higher |

Differences from the task force: it analysed map coefficients from RCSB's
EDMaps service (amplitudes only; the service no longer exists), so it never
saw intensities. On the same MTZ the results are identical. Its READMEs
showed resolution, completeness and I/σ from the mmCIF header; here they
come from this analysis (see [Comparison with Phenix](../agreement_phenix.md)).

The deposited data can extend beyond the resolution the model was refined
to (1uk4: data to 2.21 Å, refined at 2.5 Å; the task force's MTZ files were
cut at the refinement resolution). `d_min` is what the data contain; the
summary also keeps the model's refinement resolution (`d_min_refinement`),
and the README shows it, with the data's extent next to it where they
differ: "2.50 Å (data to 2.21 Å)".

## Software and licence

cctbx (<https://github.com/cctbx/cctbx_project>) is open source under a
BSD-style licence (the cctbx licence of Lawrence Berkeley National
Laboratory; some bundled parts under other open licences), installed by pip
as `cctbx-base` with the `validate` extra.

## References

1. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
2. Zwart, P. H., Grosse-Kunstleve, R. W. & Adams, P. D. (2005). Xtriage and Fest: automatic assessment of X-ray data and substructure structure factor estimation. *CCP4 Newsletter on Protein Crystallography* 43, contribution 7.
3. Liebschner, D. et al. (2019). Macromolecular structure determination using X-rays, neutrons and electrons: recent developments in Phenix. *Acta Cryst.* D75, 861–877. <https://doi.org/10.1107/S2059798319011471>
4. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
5. Grosse-Kunstleve, R. W., Sauter, N. K., Moriarty, N. W. & Adams, P. D. (2002). The Computational Crystallography Toolbox: crystallographic algorithms in a reusable software framework. *J. Appl. Cryst.* 35, 126–136. <https://doi.org/10.1107/S0021889801017824>
