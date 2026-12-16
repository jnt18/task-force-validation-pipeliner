# `tfvp.database`

`Database`: the definition of what to validate, the SQLite file that holds
it and the results, and running the stages for many entries.

The stage packages (`tfvp.search`, `tfvp.download`, `tfvp.validate`) do
the work for one entry and know nothing about databases. This package
decides what each entry still needs, runs the stages, and records what
comes back. Only the main thread writes to the SQLite file.

## `Database` and its modules

`database.py` holds `class Database`: every public method, with its
docstring, and a body of one call to a function in one of the modules
below. Those functions take the database as `db`. Calls between modules
name the module (`validation.needed_steps(db, ...)`), so it is clear where
each piece lives.

| Module | `Database` methods | What else it does |
|---|---|---|
| `definition.py` | `Database(...)`, `open`, `config`, `remove`, `save`, `close`, `data_root` | Checking and storing the definition; the services attributes get |
| `run.py` | `search`, `download`, `validate`, `update`, `write_readmes` | Choosing the entries, file types and steps of a run |
| `search.py` | `select`, `fetch_attributes`, `layout`, `coverage` | The date windows searched; reading entries back (`entry_records`) |
| `files.py` | | Which file types an entry needs; recording downloads; deleting files no longer needed |
| `validation.py` | `check_tools` | Which steps an entry needs; making the step objects; recording results |
| `tasks.py` | | The downloads and steps of a run as tasks for `tfvp.scheduler` |
| `existing.py` | | Reading entry folders already in the data root |
| `results.py` | `tables`, `sql`, `entries`, `entities`, `status`, `metrics` | |
| `compare.py` | `rmsd`, `rmsd_heatmap` | |
| `reports.py` | `report`, `write_reports` | |
| `protein_folders.py` | `protein_folders`, `write_protein_folders` | |
| `website.py` | `website` | |

## Supporting modules

| Module | Contents |
|---|---|
| `store.py` | `Store`, the SQLite file: schema, numbered migrations, reading and writing records |
| `settings.py` | The definition as stored, which changes are structural, and saving and recreating attributes and file types from their import path |
| `layout.py` | Folder templates (`{query}/{entry}`) |
| `frames.py` | The pandas DataFrames the methods return, with consistent column types |
| `readme.py` | Each entry's `README.md`: rendering it from the validation results, and writing it |
| `context.py` | `StepContext`: the database as comparison steps see it (their `db` parameter) |

## A run, in order

`run.update` searches (`search.py`), then decides per entry which file
types (`files.py`) and steps (`validation.py`) it needs, and hands them to
`tasks.run_tasks`. A download is recorded when it ends; an entry's
results, README and metrics when its last task ends, so an interrupted
run leaves a consistent database.
