# `phenix_charts`: Ramachandran page and multichart with Phenix

**Program:** Phenix · **Applies to:** all entries, after `phenix_reduce` · **Output:** `validation/licensed/phenix/molprobity/{id}.H-rama.pdf` and the multichart

## What it runs

```text
rama_chart_pdf {id}.H.pdb
multichart {id}.H.pdb
```

These are the original pipeline's commands, from `utils/validate_pipline/run_rama_chart.sh`, which ran `rama_chart_pdf` and `multichart` on `<id>.H.pdb` in `validation/molprobity/`. The step
runs them in its output folder, with `{model}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads nothing: it keeps the PDF (or PNG) charts written. It needs `phenix_reduce`'s `{id}.H.pdb`; without it the result is `no_input`.

**Metrics:** none (files only).

**Status:** Runs the original commands; only checks that a chart is written. `rama_chart_pdf` and `multichart` came with the MolProbity tools of older Phenix installations; check that your installation still has them.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_charts"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.update(validate=True, steps=["phenix_charts"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
ls $PHENIX/build/bin | grep -i chart
```

and check the step once with `db.check_tools(["phenix_charts"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_charts": ["rama_chart_pdf {id}.H.pdb"],
})}
```

Only the Ramachandran page; a list runs several commands in order. The command must still write the file the step reads;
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

The open-source [`charts`](../geometry/charts.md) does the same check without Phenix; see [how their numbers compare](../geometry/charts.md#differences-from-the-licensed-step).
