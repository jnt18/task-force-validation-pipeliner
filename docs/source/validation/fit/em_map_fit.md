# `em_map_fit`: model-map fit of cryo-EM structures

:::{admonition} ✓ Same numbers as CCP-EM 2
:class: agreement-same
This is the open-source version of the check. Where you have CCP-EM, the licensed step [`ccpem_em_map_fit`](../licensed/ccpem_em_map_fit.md) runs it as the task force did. In our test (6nur) every reported number matched CCP-EM 2's job; the task force's 2021 values, from CCP-EM 1.5, differ. See [Differences from the licensed step](#differences-from-the-licensed-step) and the [summary of all differences](../differences.md).
:::

**Applies to:** cryo-EM entries with a map · **Needs:** the `validate` extra
· **Output:** `validation/em_validation/model_map_validation.json`

## What it checks

The raw images of a cryo-EM experiment are not in the PDB, but the
reconstructed map is, so the fit of the model to the map can be measured
[1]. The task force used CCP-EM's model validation task, which
reports [1, 2, 3]:

- **Model-map Fourier shell correlation (FSC)**: the agreement between map
  and model per resolution shell. For a well-fitted model, a model-map FSC
  of 0.5 roughly corresponds to the map's resolution (which is where the FSC
  between two half-maps drops below 0.143 [4]). FSCavg averages
  it over the shells up to the resolution [5].
- **Real-space cross-correlation (CCC)** and **mutual information (MI)**:
  single numbers for the global agreement of model and map
  [6].
- **Segment Manders' overlap coefficient (SMOC)**: the fit of each residue
  [7]. Z-scores relative to the neighbouring residues point to local
  misfits.

The task force flagged entries with an average FSC below 0.4, MI below 0.4
or more than 10 % SMOC outliers [2].

## What `tfvp` does

It reproduces CCP-EM's *Atomic model validation* job
(`pipeliner.atomic_model_validation` in ccpem-pipeliner 1.6.1) [8] with
the same open-source programs and settings:

| Score | Program | What it measures |
|---|---|---|
| FSCavg | servalcat [9] | Model-map FSC inside a soft-edged mask around the model, averaged up to the map resolution and weighted by the number of Fourier coefficients per shell. Also stored: over all shells, and up to FSC = 0.5. |
| CCC, MI, overlap | TEMPy (`TEMPy.scores`) [10] | Real-space correlation, mutual information and overlap, with the map contoured at the recommended level. |
| SMOC outliers | TEMPy (`TEMPy.smoc`) [10, 7] | Share of residues whose SMOC has a Z-score below −2.0 relative to residues within 12 Å. |

The contour is the authors' recommended level from the entry's EMDB header
(`emd-XXXX.xml`) [11]. Without one, it is 1.5 × the spread of map values
above the background peak, CCP-EM's default. The resolution comes from the
model, then the EMDB header. `tool_output/` holds the raw program outputs,
including `smoc_per_residue.tsv`.

Each residue's position for the SMOC Z-scores is chosen as CCP-EM does:
CA for amino acids, P/C3'/C1' for nucleotides, the centre for anything
else, so RNA and ligands are scored too. Maps that store their offset in the
MRC ORIGIN field (rather than NSTART) are handled: servalcat ignores ORIGIN,
so it gets a copy of the model shifted to match.

| Metric | Meaning | Better |
|---|---|---|
| `resolution` | Resolution used (Å) | lower |
| `fsc_avg` | FSCavg, model vs map | higher |
| `ccc_mask` | CCC within the contoured map | higher |
| `mi_mask` | MI within the contoured map | higher |
| `smoc_outlier_percent` | SMOC outliers (%) | lower |

```python
db.update(download=True, validate=True, steps=["em_map_fit"],
          step_options={"em_map_fit": {"resolution": 3.5, "timeout": 7200}})
```

Options: `resolution` (Å, used only when neither the model nor the EMDB
header has one), `timeout` (seconds per program, default 3600).

## Differences from the licensed step

### Agreement with CCP-EM 2

On PDB 6nur (EMD-0520), CCP-EM's job (ccpem-pipeliner 1.6.1 with servalcat
0.4.131) and this step (servalcat 0.4.142) agreed on every reported number:
all three FSCavg values, CCC, MI, overlap, the SMOC outlier share, every
per-residue SMOC Z-score and the default contour. A full CCP-EM installation
may bundle other program versions, which can change the numbers.

### Differences from the task force's results

The task force ran CCP-EM 1.5 in 2021, which used REFMAC for the FSC and an
older TEMPy. Today's CCP-EM, and this step, give the same per-residue SMOC
values as that run, but:

- **FSCavg:** servalcat agrees closely with REFMAC (0.746 vs 0.740 for 6nur
  with a hard model mask); with CCP-EM 2's soft-edged mask, used here, it
  is 0.718.
- **CCC and MI** come from a different TEMPy version and are not comparable
  to the 2021 values. In current TEMPy, MI with a contour is close to zero
  for maps in a large box, because the default (C) implementation counts
  every voxel outside the contour. CCP-EM 2 reports it as it is, and so does
  this step.
- **SMOC outliers:** the 2021 Z-scores were calculated differently, so
  outlier counts differ although the SMOC values match.

The thresholds above were set on the 2021 scales and do not carry over
directly.

## Software and licences

servalcat (<https://github.com/keitaroyam/servalcat>) is under the Mozilla
Public License 2.0; BioTEMPy (TEMPy 2, <https://pypi.org/project/BioTEMPy/>)
under the GNU GPL 3.0. Both are installed by pip as separate packages with
the `validate` extra, not distributed with `tfvp`, and run as separate
programs (`servalcat fsc`, `TEMPy.scores`, `TEMPy.smoc`). Maps come from
EMDB, whose data are free of copyright restrictions (CC0)
<https://www.ebi.ac.uk/emdb/>.

## References

1. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
2. Croll, T., Diederichs, K., Fischer, F., Fyfe, C., Gao, Y., Horrell, S., Joseph, A. P., Kandler, L., Kippes, O., Kirsten, F., Müller, K., Nolte, K., Payne, A., Reeves, M. G., Richardson, J., Santoni, G., Stäb, S., Tronrud, D., Williams, C. & Thorn, A. (2021). Making the invisible enemy visible. *Nat. Struct. Mol. Biol.* 28, 404–408. <https://doi.org/10.1038/s41594-021-00593-7>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
4. Rosenthal, P. B. & Henderson, R. (2003). Optimal determination of particle orientation, absolute hand, and contrast loss in single-particle electron cryomicroscopy. *J. Mol. Biol.* 333, 721–745. <https://doi.org/10.1016/j.jmb.2003.07.013>
5. Brown, A. et al. (2015). Tools for macromolecular model building and refinement into electron cryo-microscopy reconstructions. *Acta Cryst.* D71, 136–153. <https://doi.org/10.1107/S1399004714021683>
6. Vasishtan, D. & Topf, M. (2011). Scoring functions for cryoEM density fitting. *J. Struct. Biol.* 174, 333–343. <https://doi.org/10.1016/j.jsb.2011.01.012>
7. Joseph, A. P. et al. (2016). Refinement of atomic models in high resolution EM reconstructions using Flex-EM and local assessment. *Methods* 100, 42–49. <https://doi.org/10.1016/j.ymeth.2016.03.007>
8. Burnley, T., Palmer, C. M. & Winn, M. (2017). Recent developments in the CCP-EM software suite. *Acta Cryst.* D73, 469–477. <https://doi.org/10.1107/S2059798317007859>
9. Yamashita, K., Palmer, C. M., Burnley, T. & Murshudov, G. N. (2021). Cryo-EM single-particle structure refinement and map calculation using Servalcat. *Acta Cryst.* D77, 1282–1291. <https://doi.org/10.1107/S2059798321009475>
10. Cragnolini, T. et al. (2021). TEMPy2: a Python library with improved 3D electron microscopy density-fitting and validation workflows. *Acta Cryst.* D77, 41–47. <https://doi.org/10.1107/S2059798320014928>
11. wwPDB Consortium (2024). EMDB—the Electron Microscopy Data Bank. *Nucleic Acids Res.* 52, D456–D465. <https://doi.org/10.1093/nar/gkad1019>
