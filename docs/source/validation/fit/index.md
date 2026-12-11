# Fit to the data

These steps judge how well the model explains its experimental data: the model-map fit of cryo-EM structures, and what re-refinement by PDB-REDO changes for crystal structures.

`tfvp.steps.FIT` lists the open-source steps; the licensed steps doing
the same checks are recommended where you have the programs (see
[Licensed or open source](../index.md)).

| Open-source step | Licensed step |
|---|---|
| [`em_map_fit`](em_map_fit.md) | [`ccpem_em_map_fit`](../licensed/ccpem_em_map_fit.md) |
| [`pdb_redo`](pdb_redo.md) | — |

```{toctree}
:hidden:

em_map_fit
pdb_redo
```
