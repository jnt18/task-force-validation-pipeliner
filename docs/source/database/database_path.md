# The database file (`database_path`)

`database_path` is the SQLite file that holds everything: the definition
(queries, attributes, layout, data root), which entries the queries matched,
their metadata and attributes, which files were downloaded, and the outcome
of every validation step.

```python
db = tfvp.Database("influenza.sqlite", queries=queries)   # creates the file if missing
db = tfvp.Database.open("influenza.sqlite")              # later: reopens it, fails if missing
```

- **Name and place.** Any name and any folder; paths are relative to the
  current working directory. A new file is announced (`Creating new
  database at …`), so a mistyped path is noticed. `Database.open` never
  creates a file.
- **In memory.** Leave it out, `tfvp.Database(queries=...)`, and the
  database lives in memory: good for trying a search. It is gone when Python
  exits unless you copy it with `db.save("influenza.sqlite")`, which writes
  a file that `Database.open` opens like any other.
- **Moving it.** The data root is stored relative to the file, so the file
  and the data root can be moved together.
- **Other programs.** It is an ordinary SQLite file (`db.database_path`):
  `sqlite3 influenza.sqlite` in a terminal, Python's `sqlite3` or pandas
  read it too (see [Results](../guide/results/index.md)).

## What is inside

One table per kind of record. `db.tables()` lists them and
`db.sql("SELECT * FROM <table>")` reads one as a polars DataFrame.

| Table | One row per | Columns |
|---|---|---|
| `entry` | PDB entry | `id`, `title`, `method`, `release_date`, `revision_date`, `version` (`major.minor`), `emdb_ids`, `has_experimental_data`, `path` (folder, relative to the data root), `superseded_by`, `added`, `updated`, then one column per entry-level attribute |
| `entity` | polymer entity a query matched | `id` (e.g. `9z45_1`), `entry_id`, then one column per entity-level attribute |
| `entity_query` | query that matched an entity | `entity_id`, `query` |
| `metric` | number | `entry_id`, `step`, `name`, `value`; step `deposited` holds the header's `resolution`, `r_work` and `r_free` |
| `validation` | step run on an entry | `entry_id`, `step`, `step_version`, `entry_version` (the revision validated), `status`, `result` (JSON), `finished` |
| `file` | file an entry needs | `entry_id`, `name`, `kind`, `url`, `revision`, `status` (`ok`, `unavailable`, `error`, `deleted`), `size`, `transient`, `error`, `updated` |
| `revision` | revision of an entry a search has seen | `entry_id`, `version`, `revision_date` (for the weekly reports) |
| `rmsd_pair` | pair of entries the `rmsd` step compared | `entry_1`, `entry_2`, `version_1`, `version_2`, `chain_1`, `chain_2`, `rmsd`, `aligned_atoms`, `settings` (JSON), `computed` |
| `query` | query | `name`, `json` (the RCSB Search API node), `added` |
| `coverage` | date range a query was searched for | `query`, `start`, `end` |
| `run` | run of `search()`, `download()`, `validate()` or `update()` | `id`, `kind`, `started`, `finished`, `start_date`, `end_date`, `summary` (its counts, JSON) |
| `meta` | setting | `key`, `value` (JSON): the definition |
| `attribute_done` | computed attribute value | `level`, `id`, `name` (bookkeeping, so values are computed once) |
| `cache` | fetched record | `namespace`, `key`, `value` (JSON), `fetched`: data attributes fetched elsewhere, such as UniProt entries, and what they matched (the reference sequences of the `sequence` step) |

Conventions:
- Dates are ISO text (`YYYY-MM-DD`), timestamps UTC ISO text.
- Attributes with several values, `emdb_ids` and validation results are JSON
  text. Decode them with `pl.col("gene").str.json_decode()` or, in SQL, with
  SQLite's `json_each`.
- Entities and entries are linked by `entity.entry_id`; an entry is stored
  once even if several queries match it.
- Superseded entries stay, marked in `superseded_by`; the views leave them
  out.
