# `rmsd`: structure comparison

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** all entries (mmCIF model), inside `Database.update` · **Needs:**
the other entries' models on disk; matplotlib for the heatmap · **Output:**
`validation/rmsd.csv`; `heatmap.png` in the compared folder

## What it checks

Structures of the same protein differ by conformation, ligands and
errors. Superposing them shows the conformational spread and singles out
structures far from the others [1]. The task force compared each
new structure with the earlier ones of its protein and drew a heatmap of
the RMSDs per protein folder [2].

## What `tfvp` does

Compares each entry with the other entries in the folder its folder is in
(with `pdb/{protein}/{query}/{entry}`: the same protein from the same
query). For each pair of entries, every pair of chains of entities with the
same `protein` is superposed on its Cα (or P) atoms with gemmi [3],
which aligns the sequences and superposes with the QCP method [4]. The
lowest RMSD is kept, with the two chains and the number of atoms
superposed; superpositions covering less than half of the shorter chain do
not count. (The task force's script kept the highest RMSD of the chain
pairs, although it meant the best.)

- Each pair is computed once per pair of models (major versions) and kept in the
  database (table `rmsd_pair`), so weekly runs stay quick.
- `validation/rmsd.csv` lists the entry's comparisons, closest first.
- After each run, `heatmap.png` (matplotlib [5]) is redrawn in
  every folder compared in; the metrics of the folder's other entries are
  updated, also in their stored results and `validation_summary.json`, so their next README shows them.
- A partner is only compared with its model for its current revision; a
  model left on disk from an earlier revision is not used.

| Metric | Meaning | Better |
|---|---|---|
| `rmsd_min` | Lowest Cα/P RMSD to another entry in the folder (Å) | — |
| `rmsd_median` | Median Cα/P RMSD to the other entries (Å) | — |
| `compared` | Entries compared with | — |

Options: `depth` (0: the folder the entry's folder is in, the default; 1:
one folder above, e.g. a protein across queries), `match` (the attribute
chains must share, default `"protein"`; `""` compares all chains of the
entities a query matched), `min_coverage` (default 0.5), `heatmap` (default
`True`). With `update(keep_files=False)` the other models are gone, so
there is nothing to compare with. `db.rmsd(folder)` and
`db.rmsd_heatmap(folder)` read the stored comparisons.

## References

1. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
2. Coronavirus Structural Task Force. *coronavirus_structural_task_force* (repository; scripts in `utils/`). <https://github.com/thorn-lab/coronavirus_structural_task_force> (MIT licence).
3. Wojdyr, M. (2022). GEMMI: a library for structural biology. *J. Open Source Softw.* 7(73), 4200. <https://doi.org/10.21105/joss.04200>
4. Theobald, D. L. (2005). Rapid calculation of RMSDs using a quaternion-based characteristic polynomial. *Acta Cryst.* A61, 478–480. <https://doi.org/10.1107/S0108767305015266>
5. Hunter, J. D. (2007). Matplotlib: a 2D graphics environment. *Comput. Sci. Eng.* 9, 90–95. <https://doi.org/10.1109/MCSE.2007.55>
