# Comparison with CCP-EM

How the open-source [`em_map_fit`](../fit/em_map_fit.md) compares with CCP-EM's
model validation, which the licensed [`ccpem_em_map_fit`](../licensed/ccpem_em_map_fit.md)
runs, and with the task force's own CCP-EM results.

## Agreement with CCP-EM 2

On PDB 6nur (EMD-0520), CCP-EM's job (ccpem-pipeliner 1.6.1 with servalcat
0.4.131) and this step (servalcat 0.4.142) agreed on every reported number:
all three FSCavg values, CCC, MI, overlap, the SMOC outlier share, every
per-residue SMOC Z-score and the default contour. A full CCP-EM installation
may bundle other program versions, which can change the numbers.

## Differences from the task force's results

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

