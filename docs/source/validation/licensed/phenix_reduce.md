# `phenix_reduce`: Hydrogenated model with Phenix

**Program:** Phenix · **Applies to:** all entries · **Output:** `validation/licensed/phenix/molprobity/{id}.H.pdb`

## What it runs

```text
phenix.reduce -NOFLIP {model} > {id}.H.pdb
```

These are the original pipeline's commands, from `run_molprobity.sh`, which ran `phenix.reduce -NOFLIP <id>.pdb > <id>.H.pdb`. The step
runs them in its output folder, with `{model}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the model with hydrogens, `{id}.H.pdb`, which `phenix_charts` uses.

**Metrics:** none (files only).

**Status:** Runs the original command; the output is only checked to exist.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_reduce"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.update(validate=True, steps=["phenix_reduce"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
phenix.reduce -h
```

and check the step once with `db.check_tools(["phenix_reduce"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_reduce": "phenix.reduce2 {model} output.filename={id}.H.pdb",
})}
```

Newer Phenix versions have Reduce2 (`phenix.reduce2`) next to, or instead of, the legacy `phenix.reduce`. This example writes the file itself, so it needs no `>`; check the option names with `phenix.reduce2 --show-defaults`. The command must still write the file the step reads;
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

The open-source [`reduce`](../geometry/reduce.md) does the same check without Phenix; see [how their numbers compare](../geometry/reduce.md#differences-from-the-licensed-step).
