# `phenix_cablam`: Backbone conformation (CaBLAM) with Phenix

**Program:** Phenix · **Applies to:** all entries · **Output:** `validation/licensed/phenix/molprobity/cablam.out`

## What it runs

```text
phenix.cablam {model} > cablam.out
```

These are the original pipeline's commands, from `utils/validate_pipline/run_cablam.sh`, which ran `phenix.cablam <id>.pdb > cablam.out`. The step
runs them in its output folder, with `{model}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the three `SUMMARY:` lines (disfavoured, outlier and Cα geometry outlier percentages).

**Metrics:** `phenix_cablam.outliers_percent`, `phenix_cablam.disfavored_percent`, `phenix_cablam.ca_geom_outliers_percent`.

**Status:** Parser checked against the original 5rvt `cablam.out`.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_cablam"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.update(validate=True, steps=["phenix_cablam"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
phenix.cablam --help
phenix.cablam --show-defaults
```

and check the step once with `db.check_tools(["phenix_cablam"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_cablam": "phenix.cablam {model} output=text > cablam.out",
})}
```

Asks for the text report explicitly; check the option with `--show-defaults`. The command must still write the file the step reads;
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

The open-source [`cablam`](../geometry/cablam.md) does the same check without Phenix; see [how their numbers compare](../geometry/cablam.md#differences-from-the-licensed-step).
