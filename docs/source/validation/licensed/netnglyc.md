# `netnglyc`: N-glycosylation sites with NetNGlyc

**Program:** NetNGlyc · **Applies to:** protein folders (not entries): the reference sequences in `sequence_info.fasta` · **Output:** `<protein folder>/licensed/netnglyc/netnglyc.out` and `netnglyc.json`

## What it runs

```text
netNglyc {fasta} > netnglyc.out
```

These are the original pipeline's commands, from the `NetNGlyc_<protein>` file of each protein folder, made with the NetNGlyc 1.0 web server. The step
runs them in its output folder, with `{cif_path}` and the other placeholders
filled in (see [Commands](index.md#commands)), and reads the table of predicted sites (position, sequon, potential, jury agreement, result), listed in the protein folder's README under "N-glycosylation predicted by NetNGlyc (licensed software)". It runs again only when the sequences, the version or the command change.

**Metrics:** none (files only).

**Status:** Parser checked against the original spike protein folder's NetNGlyc file (server output, the same table).

## Setting it up

```python
db = tfvp.Database.open("covid.sqlite", tools={"netnglyc": tfvp.Tool("/opt/netNglyc-1.0d", version="...")})
db.check_tools(["netnglyc"])     # finds the programs, runs it once on a copy of an entry
```

NetNGlyc runs in `db.write_protein_folders()` (and `update`, which calls it); it is not an `update` step.

## Checking the command against your version

Programs change their options between versions. Before a long run, compare
the default command with your version's help:

```bash
netNglyc -h
```

and check the step once with `db.check_tools(["netnglyc"])`: it shows the
numbers read, or the program's error.

## Changing the command

Give the step its own command (or a list of commands) in the tool:

```python
tools = {"netnglyc": tfvp.Tool("/opt/netNglyc-1.0d", commands={
    "netnglyc": "/opt/netNglyc-1.0d/netNglyc {fasta} > netnglyc.out",
})}
```

Runs the program from a full path, for an installation where `netNglyc` is not in the tool's folder, `bin/` or `build/bin/`; options of your version are listed by `netNglyc -h`. The command must still write the file the step reads;
changing it is a structural change (`accept_changes=True`), and the step is
redone for every entry. The command as run is stored with each result and
shown in the README.

## Version

NetNGlyc has no version command, so give it: `tfvp.Tool(path, version="1.0d")`. The version is in the name of the distribution file (`netNglyc-1.0d.Linux.tar.Z`) and of its folder.

## Open-source counterpart

Without NetNGlyc, the protein folders list the N-glycosylation sequons (N-X-S/T) and the glycans modelled, but no predictions (see [Protein folders](../../guide/results/protein_folders.md)).
