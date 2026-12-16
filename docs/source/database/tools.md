---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.tools.Tool
---

# Licensed programs (`tools`)

`tools` tells a database where licensed programs are installed on this
computer, for the [licensed validation steps](../validation/licensed/index.md)
(`phenix_molprobity`, ...). Without it, only the open-source steps run, and a
licensed step is skipped with the reason instead of being replaced by its
open-source counterpart.

```python
db = tfvp.Database("covid.sqlite", queries=..., data_root="data",
                   tools={"phenix": "/Applications/phenix-1.21.2-5419"})
```

- **Keys** are the licensed packages: `phenix`, `ccpem` (CCP-EM), `ccp4`
  (CCP4, for Privateer) and `netnglyc`. Each licensed step's name starts with its
  package: `phenix_molprobity` runs Phenix.
- **Values** are the package's folder, or `tfvp.Tool(path, version=...,
  commands=...)`. Programs are looked up in `build/bin/`, `bin/` and the
  folder itself.
- **The version** is read from the program when the database is defined
  (`phenix.version`), or given with `Tool(path, version="1.21.2")` where it
  cannot be read: CCP-EM, CCP4 and NetNGlyc have no version command, so
  they always need it. It is stored with the database and recorded with every
  result.
- **Commands** replace a step's default command lines, which are those of
  the original task force pipeline; see
  [Licensed software](../validation/licensed/index.md) (section "Commands").

`db.check_tools()` checks the folder, the version and the programs, and
runs each licensed step once on a copy of an entry; see
[Licensed software](../validation/licensed/index.md).

## Like the data root, the path belongs to the computer

Tools are stored in the database file, so `Database.open(path)` finds them
again. On another computer, give the new path; the version and commands are
kept:

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/opt/phenix-1.21.2-5419"})
```

Omitting `tools` keeps the stored ones; `tools={"phenix": None}` removes one.

## What counts as a change

| Change | Result |
|---|---|
| A new tool, or a new path for the same version | Applies; nothing is redone |
| Another version | `SettingsChanged`; with `accept_changes=True` the package's steps are redone |
| Other commands | `SettingsChanged`; with `accept_changes=True` the steps whose commands changed are redone |
| A tool removed | `SettingsChanged`; with `accept_changes=True` its steps no longer run; their results stay |

So one database never mixes results of two versions of a program, or of two
command lines, under one step name.
