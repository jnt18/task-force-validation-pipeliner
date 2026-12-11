# Geometry

These steps judge the model against what is known about molecules in general: contacts, backbone and side-chain conformations, and metal sites. Carbohydrates are checked by the licensed `ccp4_privateer`.

`tfvp.steps.GEOMETRY` lists the open-source steps; the licensed steps doing
the same checks are recommended where you have the programs (see
[Licensed or open source](../index.md)).

| Open-source step | Licensed step |
|---|---|
| [`reduce`](reduce.md) | [`phenix_reduce`](../licensed/phenix_reduce.md) |
| [`clashscore`](clashscore.md) | [`phenix_clashscore`](../licensed/phenix_clashscore.md) |
| [`cablam`](cablam.md) | [`phenix_cablam`](../licensed/phenix_cablam.md) |
| [`molprobity`](molprobity.md) | [`phenix_molprobity`](../licensed/phenix_molprobity.md) |
| [`charts`](charts.md) | [`phenix_charts`](../licensed/phenix_charts.md) |
| [`checkmymetal`](checkmymetal.md) | — |
| — | [`ccp4_privateer`](../licensed/ccp4_privateer.md) |

```{toctree}
:hidden:

reduce
clashscore
cablam
molprobity
charts
checkmymetal
```
