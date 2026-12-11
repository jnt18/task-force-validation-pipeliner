# `xtriage`: X-ray data analysis

:::{admonition} ✓ Same numbers as Phenix on the same data
:class: agreement-same
This is the open-source version of the check. Where you have Phenix, the licensed step [`phenix_xtriage`](../licensed/phenix_xtriage.md) runs it as the task force did. In our tests xtriage gave identical results on the same MTZ (two entries differed in the 4th digit); the data it reads differ from the task force's. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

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

The deposited data can extend beyond the resolution the model was refined
to (1uk4: data to 2.21 Å, refined at 2.5 Å; the task force's MTZ files were
cut at the refinement resolution). `d_min` is what the data contain; the
summary also keeps the model's refinement resolution (`d_min_refinement`),
and the README shows it, with the data's extent next to it where they
differ: "2.50 Å (data to 2.21 Å)".

## Differences from the licensed step

Compared on entries from the original repository, run on its own input files: 2vhs, 2xu1 and 6ezp (Cathepsin L), 5rsu and 5rvt (nsp3), 7r98 (nucleocapsid); 5rl4 for some values.

| Result | Agreement with the original |
|---|---|
| Resolution, completeness, ⟨I/σ⟩, Wilson B, L-test, twinning verdict | Identical on the same MTZ; two entries differ in the 4th digit |

### Input data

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

### README "Data Summary" values

In a random sample of 60 original X-ray READMEs, the *Diffraction Data
Quality* and *R-work/R-free* values all repeat values from the model's mmCIF
header. None came from the validation run:

| README value | Original source | Here |
|---|---|---|
| Resolution | `_refine.ls_d_res_high` | xtriage |
| Completeness | `_refine.ls_percent_reflns_obs` | xtriage |
| I/sigma | `_reflns.pdbx_netI_over_sigmaI` | xtriage ⟨I/σ⟩ |
| R-work, R-free | Header values, repeated by `phenix.molprobity` run without data | Recalculated by MolProbity against the reflection data |

Resolution usually agrees; where the deposited data extend beyond the refinement resolution (1uk4, 2ahm), the README shows the refinement resolution with the data's extent next to it (see above). Completeness and I/σ differ wherever the header
differs from what xtriage measures; for 5rl4, I/σ is 7.1 in the header and
8.9 from xtriage. Recalculated R values are usually a little higher than the
deposited ones when the structure was refined in other software: 5rl4 was
refined in BUSTER, with header values 0.180/0.205 and recalculated values
0.195/0.222.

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
