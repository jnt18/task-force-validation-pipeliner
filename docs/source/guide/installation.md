---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.install.*
---

# Installation

```bash
pip install "tfvp @ https://github.com/jnt18/task-force-validation-pipeliner/archive/refs/heads/master.zip"
```

This is enough to search, download, keep the database, write the entries'
READMEs and the website table, and run the validation steps `pdb_redo` and
`checkmymetal`. The other built-in steps need the `validate` extra (cctbx,
servalcat, BioTEMPy and their numeric libraries, about 0.4 GB):

```bash
pip install "tfvp[validate] @ https://github.com/jnt18/task-force-validation-pipeliner/archive/refs/heads/master.zip"
```

Some of them also need data or Docker images that pip cannot install. Set
them up once, from Python; each states the size and asks before downloading:

```python
import tfvp
tfvp.install_chem_data()                            # cablam, clashscore, reduce, molprobity, charts: 1.1 GB download
tfvp.build_containers(auspex=True, haruspex="cpu")  # auspex, haruspex: Docker images, ~4.5 GB
```

Downloads go to `~/.cache/tfvp`, or the folder in the environment variable
`TFVP_CACHE`. `install_chem_data(path)` uses chem_data already unpacked in
`path` without downloading; run it once in every new Python environment.
It also builds the caches MolProbity and CaBLAM read (the pickled rotamer,
Ramachandran and CaBLAM tables). If a step reports these caches missing or
out of date, for example after updating cctbx, run `install_chem_data()`
again: it downloads nothing and only rebuilds them.
The extra `render` (pyvista, which brings VTK) adds pictures of the
Haruspex maps; the step works without them. A step whose requirements are
missing is skipped with the reason and the command that fixes it.
`tfvp.remove_chem_data()` and `tfvp.remove_containers()` delete what these
downloaded and built, after listing it and asking; data you passed to
`install_chem_data(path)` is only unlinked, never deleted.

To work on tfvp itself, clone the repository and run `uv sync` (installs
both extras and pytest), then `uv run pytest`.
