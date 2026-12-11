# `ccpem_em_map_fit`: Cryo-EM model-map validation with CCP-EM

**Program:** CCP-EM · **Applies to:** cryo-EM entries with a primary map · **Output:** `validation/licensed/ccpem/` (a pipeliner project; the report in `AtomicModelValidation/job001/`)

## What it runs

```text
pipeliner --new_project
pipeliner --run_job job.star
```

These are the original pipeline's commands, from CCP-EM 1.5's model validation task, run from CCP-EM's graphical interface (outputs in `validation/ccpem-validation`); there was no script. The step runs the same task in CCP-EM 2, the pipeliner job `pipeliner.atomic_model_validation`. The step
runs them in its output folder, with `{model}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads `global_report.txt` (wherever the job wrote it), in the CCP-EM 1.5 or the pipeliner format: FSCavg, CCC and MI within the contour, MolProbity score, clashscore, Ramachandran and CaBLAM outliers.

**Metrics:** `ccpem_em_map_fit.fsc_avg`, `ccpem_em_map_fit.ccc_mask`, `ccpem_em_map_fit.mi_mask`, `ccpem_em_map_fit.molprobity_score`, `ccpem_em_map_fit.clashscore`, `ccpem_em_map_fit.rama_outliers_percent`, `ccpem_em_map_fit.cablam_outliers_percent`.

**Status:** Parser checked against the original 6vsb report and the pipeliner's report format (from the ccpem-pipeliner 1.6.1 source); the `job.star` written follows that source. Not yet run with CCP-EM 2.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"ccpem": tfvp.Tool("/opt/ccpem-2.0.1", version="...")})
db.check_tools(["ccpem_em_map_fit"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.update(validate=True, steps=["ccpem_em_map_fit"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
pipeliner --help
pipeliner --default_jobstar pipeliner.atomic_model_validation
```

and check the step once with `db.check_tools(["ccpem_em_map_fit"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"ccpem": tfvp.Tool("/opt/ccpem-2.0.1", commands={
    "ccpem_em_map_fit": ["pipeliner --new_project", "pipeliner --run_job job.star --overwrite"],
})}
```

The step writes `job.star` before the commands run (model, map, `resolution`, `contourlevel`, and MolProbity, FSC, TEMPy and SMOC switched on); the second command of the example adds an option. `--default_jobstar` writes the job's options with their defaults, to compare with the step's `job.star`. The command must still write the file the step reads;
changing it is a structural change (`accept_changes=True`), and the step is
redone for every entry. The command as run is stored with each result and
shown in the README.

## Version

CCP-EM has no version command `tfvp` can run, so give it: `tfvp.Tool(path, version="2.0.1")`. The pipeliner's version is printed by

```bash
"$(head -1 "$(which pipeliner)" | cut -c3-)" -c "import pipeliner; print(pipeliner.__version__)"
```

(the Python of the `pipeliner` script); CCP-EM's own version is in its About dialog and its download name.

## Open-source counterpart

The open-source [`em_map_fit`](../fit/em_map_fit.md) does the same check without CCP-EM; see [how their numbers compare](../fit/em_map_fit.md#differences-from-the-licensed-step).
