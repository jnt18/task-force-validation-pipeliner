# `tfvp`

The package. It validates the PDB entries that match RCSB searches and keeps
the results up to date. Each folder has a README like this one, saying what
its modules do and how they fit together.

## Three stages, three layers

A database is filled in three stages: **search** (which entries, and what
to store about them), **download** (their files) and **validate** (the
checks). Each stage has a package that knows nothing about databases, and
the `database` package that runs them for many entries:

| Folder | What it holds |
|---|---|
| `search/` | Attributes: the `Attribute` class, the built-in ones, and the runner that computes them |
| `download/` | File types: the `FileType` class, the built-in ones, the runner that downloads one entry, and the HTTP downloader |
| `validate/` | Validators: the `Validator` class, the built-in steps (one subfolder per kind of check), the runner that runs one entry, worker processes, licensed programs and Docker containers |
| `database/` | `Database`: the definition, the SQLite file, deciding what each entry still needs, running the stages as tasks, and everything built from the results (views, READMEs, reports, protein folders, the website table) |
| `fasta/` | The task force's reference sequences |

The three stage packages have the same layout: `base.py` (the class you
subclass), `runner.py` (running it for one entry without a database) and
the built-in classes. The database only decides what is needed and records
what comes back.

## Modules at the top

What users import, and what several packages share:

| Module | Contents |
|---|---|
| `__init__.py` | What `import tfvp` gives: `Database`, `run_entry`, `steps`, `Tool`, the install functions |
| `entry.py` | `run_entry`: the three stages for one entry, without a database |
| `steps.py` | The validation step names, as lists to choose from, and `describe()` |
| `presets.py` | The task force's definitions (queries, attributes, layout) |
| `rcsb.py` | RCSB search and data API through rcsb-api; an entry's row (`entry_row`) |
| `methods.py` | Experimental method names, which file types and steps test for |
| `scheduler.py` | Running tasks that wait for each other, in pools (the downloads and steps of a run) |

## Where to start reading

`database/database.py` lists every public method of `Database`; each calls
a function in the module of its stage. For one stage on its own, start at
the stage's `base.py`, then its `runner.py`.
