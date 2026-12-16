# `tfvp.validate`

Validators: the checks run on each entry, reproducing the Coronavirus
Structural Task Force pipeline with open-source programs, plus optional
steps that run licensed programs.

## The framework

| Module | Contents |
|---|---|
| `base.py` | `Validator`, the class every step subclasses; `Metric`; `NotApplicable` and `NoInput`; the validation summary file; `status_text` |
| `runner.py` | Running steps without a database: `EntryData` (what a step can read), `arguments` (filling `run`'s parameters), `validate_step`, `validate_entry`, `levels` (dependency order) |
| `workers.py` | Worker processes for `workers > 1`; steps sharing an entry's folder go to the process holding its cache |
| `registry.py` | The built-in step classes in run order, and the Docker images some run in |
| `docker_service.py` | Long-lived containers for the Docker-based steps (AUSPEX, Haruspex) |
| `tools.py` | Licensed programs on your computer: where they are, their versions and command templates |
| `install.py` | One-time setup: cctbx's `chem_data` and the Docker images |

## The steps

One subfolder per kind of check, as in the Validation section of the
documentation; each has its own README.

| Folder | Steps |
|---|---|
| `data/` | The experimental data: `xtriage`, `auspex`, `haruspex` |
| `fit/` | The model against its data: `em_map_fit`, `pdb_redo` |
| `geometry/` | The model's geometry: `reduce`, `clashscore`, `cablam`, `molprobity`, `charts`, `checkmymetal` |
| `comparisons/` | Against references and other entries: `sequence`, `rmsd` |
| `licensed/` | Steps running Phenix, CCP-EM, CCP4 (Privateer) and NetNGlyc |
| `docker/` | The Dockerfiles of the Docker-based steps |

A step's `run` names what it reads (files as `<type>_path`, other steps'
results, the entry's columns) and returns a dict. The database decides
which steps an entry needs and records the results
(`tfvp.database.validation`); `tfvp.database.tasks` runs one task per entry
and step. The step names to choose from are in `tfvp.steps`.
