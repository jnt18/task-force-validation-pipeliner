---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.metrics
  - tfvp.Database.status
  - tfvp.Database.entries
  - tfvp.Database.tables
  - tfvp.Database.coverage
  - tfvp.Database.config
  - tfvp.Database.sql#sql
  - tfvp.Database.rmsd#structure-comparisons
  - tfvp.Database.rmsd_heatmap#structure-comparisons
---

# Reading the results

Everything a database knows is in its file (see
[The database file](../../database/database_path.md)); these methods read it as polars
DataFrames:

```python
db.entries()   # one row per entry: title, method, dates, version, queries, one column per attribute, folder
db.entities()  # one row per polymer entity: its entry, the queries that matched it, entity-level attributes
db.metrics()   # one row per entry, one column per number, e.g. "molprobity.r_free"
db.metrics(["deposited.resolution", "molprobity.r_free"])   # selected numbers
db.status()    # per step: how many entries are done, failed, not applicable or still to do, and why a step was skipped
db.coverage()  # the date ranges each query has been searched for
db.entries(found), db.entities(found), db.metrics(entries=found)  # only these entries, e.g. found = db.search(...)
db.config()    # the definition: database_path, data_root, queries, attributes, layout
```

- **Metrics** are named `step.name`, or just `name` where only one step
  has it (`clashscore` alone is ambiguous: MolProbity reports one too). The
  resolution and R values as deposited are the step `deposited`. What each
  number is and which direction is better is in each step's `metrics` (see
  [Validation](../../validation/index.md)).
- **Superseded entries** are left out of these views; they stay in the
  tables.
- **Entry folders** hold each entry's `README.md` and every tool's output in
  `validation/`.

## SQL

`db.tables()` lists the tables and `db.sql(query, params)` reads any of
them, or combines several:

```python
db.sql("SELECT * FROM validation")   # each step's outcome per entry, with the full result as JSON
db.sql("""
    SELECT e.id, e.title, e.version, d.value AS deposited_r_free, c.value AS clashscore
    FROM entry e
    LEFT JOIN metric d ON d.entry_id = e.id AND d.step = 'deposited' AND d.name = 'r_free'
    LEFT JOIN metric c ON c.entry_id = e.id AND c.step = 'clashscore' AND c.name = 'clashscore'
    WHERE e.superseded_by IS NULL
""")
```

Attributes with several values are JSON lists; `json_each` unpacks them,
for example one row per entity and gene name:

```python
db.sql("SELECT en.entry_id, g.value AS gene FROM entity en, json_each(en.gene) g")
```

## Structure comparisons

The `rmsd` step stores the lowest RMSD of each pair of entries in a folder
(see [Validation](../../validation/index.md)):

```python
db.rmsd("pdb/Neuraminidase/H1N1")           # one row per pair: entry_1, chain_1, entry_2, chain_2, rmsd, aligned_atoms
db.rmsd("pdb/Neuraminidase/H1N1").pivot(on="entry_2", index="entry_1", values="rmsd")   # as a matrix
db.rmsd_heatmap("pdb/Neuraminidase")        # draw heatmap.png for any folder
```

## pandas

The DataFrames convert with `.to_pandas()` (which needs `pyarrow`), or
pandas reads the database itself, with nothing else installed:

```python
import sqlite3
import pandas as pd

with sqlite3.connect(db.database_path) as connection:
    validation = pd.read_sql_query("SELECT * FROM validation", connection)
```

polars writes any of the DataFrames as CSV, Parquet or JSON, for example
`db.entries().join(db.metrics(), on="id").write_parquet("results.parquet")`
(lists become text with
`.with_columns(pl.col(pl.List(pl.String)).list.join("; "))` before
`write_csv`).

## Entry READMEs

`validate()` and `update()` write each validated entry's `README.md`: an overview (title,
attributes, queries), the validation results and links to RCSB, PDBe and
EMDB that were checked to exist. `db.write_readmes()`
rewrites all of them, for example after adding an attribute.

The [weekly reports](reports.md), [the protein folders' pages](protein_folders.md) and
[the website table](website.md) are built from the same tables.
