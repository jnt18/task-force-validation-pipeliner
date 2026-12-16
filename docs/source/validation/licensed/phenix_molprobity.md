# `phenix_molprobity`: MolProbity summary with Phenix

**Program:** Phenix · **Applies to:** all entries · **Output:** `validation/licensed/phenix/molprobity/molprobity.out` (and `molprobity_coot.py`, `molprobity_probe.txt`)

## What it runs

```text
phenix.molprobity {cif_path}
```

These are the original pipeline's commands, from `run_molprobity.sh`, which ran `phenix.molprobity <id>.pdb` without reflection data. The step
runs them in its output folder, with `{cif_path}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the Summary block of `molprobity.out`: Ramachandran outliers and favoured, rotamer outliers, Cβ deviations, clashscore, MolProbity score, R-work and R-free.

**Metrics:** `phenix_molprobity.molprobity_score`, `phenix_molprobity.clashscore`, `phenix_molprobity.rama_favored_percent`, `phenix_molprobity.rama_outliers_percent`, `phenix_molprobity.rota_outliers_percent`, `phenix_molprobity.cbeta_outliers`, `phenix_molprobity.r_work`, `phenix_molprobity.r_free`.

**Status:** Parser checked against the original 5rvt `molprobity.out`.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools(["phenix_molprobity"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.validate(steps=["phenix_molprobity"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
phenix.molprobity --help
phenix.molprobity --show-defaults
```

and check the step once with `db.check_tools(["phenix_molprobity"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_molprobity": "phenix.molprobity {cif_path} {mtz_path}",
})}
```

With the reflection data, so R-work and R-free are recalculated instead of read from the model's header, as the original did. Entries without an `.mtz` then end in an error naming `{mtz_path}`. The command must still write the file the step reads;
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

The open-source [`molprobity`](../geometry/molprobity.md) does the same check without Phenix; see [how their numbers compare](../geometry/molprobity.md#differences-from-the-licensed-step).
