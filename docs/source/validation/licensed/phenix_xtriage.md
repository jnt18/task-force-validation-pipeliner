# `phenix_xtriage`: X-ray data analysis with Phenix

**Program:** Phenix · **Applies to:** entries with diffraction data and an `.mtz` file · **Output:** `validation/licensed/phenix/Xtriage_output.log`

## What it runs

```text
phenix.xtriage {cif_path} {mtz_path}
```

These are the original pipeline's commands, from `utils/validate_pipline/run_xtriage.sh`, which ran `phenix.xtriage <id>.pdb <id>.mtz` in `validation/`. The step
runs them in its output folder, with `{cif_path}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads `phenix.xtriage` writes `logfile.log`; the step renames it `Xtriage_output.log`, the original's name, and reads the resolution range, the completeness in that range and the mean I/σ(I).

**Metrics:** `phenix_xtriage.d_min`, `phenix_xtriage.completeness`, `phenix_xtriage.i_over_sigma`.

**Status:** Parser checked against the original 5rvt log.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_xtriage"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.validate(steps=["phenix_xtriage"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
phenix.xtriage --help
phenix.xtriage --show-defaults
```

and check the step once with `db.check_tools(["phenix_xtriage"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_xtriage": "phenix.xtriage {mtz_path} log=Xtriage_output.log",
})}
```

Without the model, and writing the log under the name the step reads. The command must still write the file the step reads;
changing it is a structural change (`accept_changes=True`), and the step is
redone for every entry. The command as run is stored with each result and
shown in the README.

## Version

Run `phenix.version` in a terminal (after `source phenix_env.sh`); the
Phenix folder's name also says it (`phenix-1.21.2-5419`). `tfvp` runs
`phenix.version` itself when the database is defined and stores
`1.21.2-5419` (version and release tag).

Where it cannot be read, give it: `tfvp.Tool(path, version="1.21.2-5419")`.

## Open-source counterpart

The open-source [`xtriage`](../data/xtriage.md) does the same check without Phenix; see [how their numbers compare](../data/xtriage.md#differences-from-the-licensed-step).
