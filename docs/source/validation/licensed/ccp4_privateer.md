# `ccp4_privateer`: Carbohydrate validation with Privateer (CCP4)

**Program:** CCP4 · **Applies to:** entries with diffraction data (an `.mtz`) and at least one sugar in the model · **Output:** `validation/licensed/ccp4/privateer/privateer.log`

## What it runs

```text
privateer -pdbin {cif_path} -mtzin {mtz_path} > privateer.log
```

These are the original pipeline's commands, from `utils/validate_pipline/run_privateer.sh`, which ran `Privateer -pdbin <id>.pdb -mtzin <id>.mtz` in `validation/privateer/` for entries with an `.mtz`. The step
runs them in its output folder, with `{cif_path}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the counts in Privateer's summary (wrong anomer, wrong configuration, unphysical puckering amplitude, higher-energy conformations) and `issues`, their sum.

**Metrics:** `ccp4_privateer.issues`, `ccp4_privateer.higher_energy_conformations`.

**Status:** No original Privateer output was kept, so the parser follows the summary Privateer prints and has not been checked against a real log. Compare the first results with `privateer.log`.

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"ccp4": tfvp.Tool("/Applications/ccp4-9", version="...")})
db.check_tools(["ccp4_privateer"])     # finds the programs, runs it once on a copy of an entry
```

```python
db.validate(steps=["ccp4_privateer"])
```

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
privateer -h
```

and check the step once with `db.check_tools(["ccp4_privateer"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"ccp4": tfvp.Tool("/Applications/ccp4-9", commands={
    "ccp4_privateer": "privateer -pdbin {cif_path} -mtzin {mtz_path} -colin-fo FP,SIGFP > privateer.log",
})}
```

Names the amplitude columns; check the option names of your version with `privateer -h`. The command must still write the file the step reads;
changing it is a structural change (`accept_changes=True`), and the step is
redone for every entry. The command as run is stored with each result and
shown in the README.

## Version

CCP4 has no version command `tfvp` can run, so give it: `tfvp.Tool(path, version="9.0")`. The version is in the CCP4 folder's name (`ccp4-9`), in CCP4i2's About dialog, and Privateer prints its own version at the top of `privateer.log`.

## Open-source counterpart

There is no open-source counterpart.
