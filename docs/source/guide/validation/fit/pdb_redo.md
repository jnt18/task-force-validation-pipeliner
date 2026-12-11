# `pdb_redo`: PDB-REDO re-refinement

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** entries with diffraction data (X-ray, neutron, MicroED) · **Needs:** network · **Output:** `validation/pdb-redo/`

## What it checks

A deposited crystal structure is one refinement of the model against the
data, done with the software and know-how of its time. PDB-REDO re-refines
every X-ray entry of the PDB with a current, automated protocol: it
re-refines the model with REFMAC, partially rebuilds it and validates the
result, including with WHAT_CHECK [1, 2]. Comparing the deposited R values with PDB-REDO's
shows how well the model fits its data and whether it can be improved. The
task force used it as "a general indication of how well the atomic model
fits the measurement data", with the caution that a PDB-REDO model is not
"more correct" just because its R value is lower, and that a high R value
does not point to a single kind of error [5].

WHAT_CHECK, part of each PDB-REDO entry (`wo/pdbout.txt` for the original
model, `wf/pdbout.txt` for the final one), adds many sanity checks of the
geometry and packing [3, 4, 6].

## What `tfvp` does

Downloads the entry's archive from the PDB-REDO databank
(<https://pdb-redo.eu>) and unpacks it into `validation/pdb-redo/`, leaving
out what the task force's `pdbredo_cleanup.py` deleted: Coot scripts, DSSP
files, compressed copies, HTML and duplicates [7, 8]. PDB-REDO also
re-refines neutron and electron-crystallography (MicroED) entries, so the
step runs on every entry with diffraction data. Entries PDB-REDO has not
processed get `no_input` with PDB-REDO's reason, e.g. "not in the PDB-REDO
databank (No reflection data available)".

The R values before and after re-refinement, from the archive's
`data.json`, become metrics and a table in the README, as the task force's
`redo_improvement.py` compared them [7]:

| Metric | Meaning | Better |
|---|---|---|
| `r_free_deposited` | R-free in the deposited header (`RFREE`) | lower |
| `r_free_recalculated` | R-free of the deposited model recalculated by PDB-REDO (`RFCAL`) | lower |
| `r_free_final` | R-free after re-refinement (`RFFIN`) | lower |
| `r_work_final` | R-work after re-refinement (`RFIN`) | lower |

The summary also keeps the deposited and recalculated R-work.

The databank keeps only the latest PDB-REDO run of an entry, so results can
differ from the task force's: for 5rvt the original files came from
PDB-REDO 7.33 (final R-free 0.1894), today's from 8.1 (0.1905).

Option: `timeout` (seconds for the download, default 120).

## Licence and credit

PDB-REDO's data are free of copyright restrictions; its usage policy asks
users to attribute PDB-REDO and the original authors of the structure, and
modified files may only be redistributed with their parent file attributed
(<https://pdb-redo.eu/license>). Removing files is the only change `tfvp`
makes; each entry's README names PDB-REDO as the source of the folder.

## References

1. Joosten, R. P., Joosten, K., Murshudov, G. N. & Perrakis, A. (2012). PDB_REDO: constructive validation, more than just looking for errors. *Acta Cryst.* D68, 484–496. <https://doi.org/10.1107/S0907444911054515>
2. Joosten, R. P., Long, F., Murshudov, G. N. & Perrakis, A. (2014). The PDB_REDO server for macromolecular structure model optimization. *IUCrJ* 1, 213–220. <https://doi.org/10.1107/S2052252514009324>
3. Hooft, R. W. W., Vriend, G., Sander, C. & Abola, E. E. (1996). Errors in protein structures. *Nature* 381, 272. <https://doi.org/10.1038/381272a0>
4. EU 3-D Validation Network (1998). Who checks the checkers? Four validation tools applied to eight atomic resolution structures. *J. Mol. Biol.* 276, 417–436. <https://doi.org/10.1006/jmbi.1997.1526>
5. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
6. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
7. Coronavirus Structural Task Force. *coronavirus_structural_task_force* (repository; scripts in `utils/`). <https://github.com/thorn-lab/coronavirus_structural_task_force> (MIT licence).
8. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
