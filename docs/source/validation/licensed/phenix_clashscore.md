# `phenix_clashscore`: All-atom contacts with Phenix

**Program:** Phenix · **Applies to:** all entries · **Output:** `validation/licensed/phenix/molprobity/clashscore.txt`

## What it runs

```text
phenix.clashscore {model} > clashscore.txt
```

These are the original pipeline's commands, from `run_molprobity.sh`, which ran `phenix.clashscore <id>.pdb > clashscore.txt`. The step
runs them in its output folder, with `{model}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the line `clashscore = 1.89` and the listed clashes.

**Metrics:** `phenix_clashscore.clashscore`.

**Status:** Parser checked against the original 5rvt `clashscore.txt`.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_clashscore"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.update(validate=True, steps=["phenix_clashscore"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
phenix.clashscore --help
phenix.clashscore --show-defaults
```

and check the step once with `db.check_tools(["phenix_clashscore"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_clashscore": "phenix.clashscore {model} keep_hydrogens=False > clashscore.txt",
})}
```

Adds an option; the output still goes to `clashscore.txt`, which the step reads. The command must still write the file the step reads;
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

The open-source [`clashscore`](../geometry/clashscore.md) does the same check without Phenix; see [how their numbers compare](../geometry/clashscore.md#differences-from-the-licensed-step).
