# Under the hood

This page is for contributors: how `tfvp` is put together and why. Using
`tfvp` needs none of it.

## Goals

1. **The main product is the validation numbers** described in Croll et
   al. (2021), "Making the invisible enemy visible": per-entry quality
   indicators for every structure that matches a query, kept up to date
   weekly, in one SQLite file. Structure files and entry folders are a
   second product.
2. **Anyone can set up their own pipeline.** The defaults work with almost
   no configuration, and each part (queries, attributes, layout, file
   types, validation steps) can be replaced on its own.
3. **No wasted work.** Each stage asks the database what still needs doing,
   instead of walking folders or reprocessing everything.

## Package layout

| Module | Contents |
|---|---|
| `tfvp/database/` | `Database`, one mixin per part: `definition.py` (creating, opening, `config()`, `save()`), `search.py` (search, attributes, folders), `files.py` (downloads), `validation.py` (choosing and running steps), `existing.py` (reading entry folders already in the data root), `run.py` (`search()`, `download()`, `validate()`, `update()`), `results.py` (views, `tables()`, `sql()`), `compare.py` (`rmsd()`, `rmsd_heatmap()`), `reports.py` (weekly reports), `protein_folders.py` (each protein folder's README, FASTA and glycosylation table), `website.py`, `readme.py` (each entry's README) and `context.py` (what steps read from the database) |
| `tfvp/database/store.py` | `Store`, the SQLite file: schema, migrations, reading and writing records |
| `tfvp/database/settings.py` | The definition as stored, and which changes are structural |
| `tfvp/rcsb.py` | RCSB search and data API through rcsb-api; path checks (`resolve_path`, `find_paths`) |
| `tfvp/search/` | The search stage, laid out like `tfvp/download/` and `tfvp/validate/`: `attributes.py` (`Attribute`, `RcsbAttribute`, `UniProtMatch`, `FastaMatch`, the database's cache) and `runner.py` (`order`, `readers`, `compute_attribute`, `compute_attributes`, `MemoryCache`) |
| `tfvp/database/layout.py` | Folder templates |
| `tfvp/download/` | The download stage, laid out like `tfvp/validate/`: `filetypes.py` (`FileType`, the built-in types, structure factors to MTZ), `runner.py` (`Fetch`, `arguments`, `download_type`, `download_entry`, `SharedDownloader`) and `downloader.py` (the asynchronous HTTP `Downloader`) |
| `tfvp/methods.py` | The experimental method names both stages test for (`EM_METHOD`, `DIFFRACTION_METHODS`) |
| `tfvp/steps.py` | The step names, as lists by kind of check and by software, and `describe()` |
| `tfvp/validate/tools.py` | Licensed programs: where they are, their versions, command templates and running them |
| `tfvp/validate/install.py` | chem_data and the Docker images: installing and removing them |
| `tfvp/presets.py`, `tfvp/fasta/` | The task force's definitions and reference sequences |
| `tfvp/validate/` | `base.py` (`Validator`, `Metric`), `runner.py` (`arguments`, `validate_step`, `validate_entry`, `levels`), `workers.py` (worker processes, one step per call), `registry.py` (the step classes in run order; the names to choose from are in `tfvp/steps.py`), one subpackage per kind of check with one module per step, as in the Validation section of the documentation: `data/` (`xtriage.py`, `auspex.py`, `haruspex.py`), `fit/` (`em_map_fit.py`, `pdb_redo.py`), `geometry/` (`reduce.py`, `clashscore.py`, `cablam.py`, `molprobity.py`, `charts.py` with `plots.py`, `checkmymetal.py`), `comparisons/` (`sequence.py`, `rmsd.py`) and `licensed/` (steps running licensed programs: `base.py`, `phenix.py`, `ccpem.py`, `ccp4.py`, `netnglyc.py`); `docker_service.py` (containers), `readme.py` (rendering an entry's README) and `docker/` (the Dockerfiles) |

## The definition and the store

`Database` keeps its definition in the `meta` and `query` tables, so a
file is all that is needed to reopen it; the data root is stored relative to
the file. On every `Database(...)` or `Database.open(...)`,
`settings.structural_changes` compares the new definition with the stored
one; additions apply, anything else needs `accept_changes`.

Attributes are columns of `entity` or `entry`, added, dropped or emptied by
`Store.sync_attribute_columns` as the definition changes; `attribute_done`
records which values were computed, since a computed value may be NULL.
Types come from RCSB's schema for an `RcsbAttribute`, lists (`many`) are
JSON. Changing an attribute empties it and the attributes that read it
(`tfvp.search.runner.readers`), directly or through others.

Schema changes are numbered migrations (`store.MIGRATIONS`), applied when a
file is opened; `PRAGMA user_version` records how far a file is.

## A run

`update()` (`run.py`); `search()`, `download()` and `validate()` each run one stage:

1. **Search** (`search.py`): each query is wrapped as an rcsb-api query
   (`rcsb.StoredQuery`) with the date window `&`-ed on and run for polymer
   entities; entry metadata comes in batched data API requests; entries,
   entities, the query links and deposited metrics are stored; a searched
   range is recorded in `coverage` only after its entries are stored.
   Then each attribute computes the values that are missing, after the
   attributes it reads, and `layout()` assigns (and moves) folders.
2. **Download and validate** (`run.py`, `files.py`, `validation.py`,
   `tasks.py`): for each entry, the file types it needs are decided from
   the `download` table and the steps from the `validation` table (no
   result, entry revised, step version raised, input arrived after
   `no_input`, `force`/`retry_failed`). Each becomes a task for the
   scheduler (`tfvp/scheduler.py`, see below); all database writes stay
   on the main thread. A download is recorded when it ends; an entry's
   steps, summary, README and metrics when its last task ends.

Every write happens per download or per entry, so an interrupted run
leaves a consistent database and the next run continues.

## How tfvp runs a stage

Search attributes, downloads and validation are built the same way, in
three layers. Knowing one stage tells you where to look in the others.

| Layer | Search attributes | Download | Validate |
|---|---|---|---|
| **The extension**: what a user writes, knowing nothing about databases | `Attribute` (`search/attributes.py`): `compute(**columns)` returns one value per row | `FileType` (`download/filetypes.py`): `download(**columns)` fetches an entry's files with `fetch` and returns them; `find(folder, entry_id)` finds them | `Validator` (`validate/base.py`): `run(**inputs)` returns a dict |
| Its inputs | named by `compute`'s parameters: entry columns, other attributes, `rcsb`, `cache` | named by `download`'s parameters: entry columns, attribute values, `fetch`, `folder` | named by `run`'s parameters: files, entry columns, other steps' results |
| Used on its own | `attribute.compute(id=[...])` | `file_type.download(id=..., folder=...)` | `step.run(cif_path=...)` |
| **The runner**: no database | `search/runner.py` | `download/runner.py` | `validate/runner.py` |
| Decide before any work | `check_parameters` (names the database cannot give), `order` (each after what it reads; a circle is an error) | `check_parameters` (names the database cannot give) | `arguments`: `not_applicable` (`applies_to`), `no_input` (a required parameter without a value) |
| One unit of work | `compute_attribute`: one attribute for many rows at once, a list of values | `download_type`: one type for one entry, `{status, reason, result, fetched}` with status `ok`, `not_applicable`, `unavailable` or `error`, never raises | `validate_step`: `{status, reason, result}` with status `done`, `no_input`, `not_applicable` or `error`, never raises |
| One entry: `(objects or built-in names, entry, ...)` → a DataFrame | `compute_attributes`: a row per entity, every attribute, each after what it reads | `download_entry`: a row per type (`status`, `reason`, `result`), the types at the same time | `validate_entry`: a row per step (`status`, `reason`, `result`), in dependency order (`levels`); `tfvp.run_entry` runs the three in order |
| Many entries at once | one `compute` call per attribute for all rows | the scheduler: a task per (entry, file type) in threads sharing one `Downloader` (`connections`) | the scheduler: a task per (entry, step) in worker processes (`workers`), threads or the main thread |
| **The database**: bookkeeping only | `database/search.py`: which rows need a value (the `attribute_done` table: new, revised entry, the attribute or one it reads changed), storing the values | `database/files.py`: which file types are needed (the `download` table: no record, revised entry, failed, a file gone), the `fetch` that skips files it has, recording each type's status and each file | `database/validation.py`: which steps are needed (the `validation` table: no result, revised entry, new step version, new input), recording statuses, results and metrics |

Search differs in its unit of work: an attribute is computed for all rows
at once, because it usually asks a service for all of them in one request.
So a failing attribute is not one row's status: the error stops the
search, values computed before it are kept, and the next search computes
the rest.

The rules both stages keep:

- **The extension works without the database.** Everything an attribute,
  file type or step needs comes in as arguments (the entry's row, its
  files, other attributes' values or steps' results), so
  `attribute.compute`, `FileType.download` and `step.run` test it alone,
  and the database runs exactly that code.
- **Parameter names say what is read.** An attribute's `compute`, a file
  type's `download` and a validator's `run` name their inputs, so the runner fills them and orders
  attributes and steps after what they read.
- **The download and validation runners never raise for one item.** A failure becomes a status
  and the run goes on. Successes are kept; errors are retried (a file on
  the next run, a step with `retry_failed=True`).
- **No half-written files.** Downloads are written to `*.part` and renamed
  when complete; a failed step's new files in `out_dir` are removed.
- **Not applicable is decided from the entry alone:** a file type
  whose `download` asks for nothing (it reads the entry's method or EMDB
  IDs, not the server), a step whose `applies_to` excludes its method.
- **Only the main thread or process touches the database.** The runner
  gets what it needs up front (the entry's row and the files it has, the `EntryData`) and
  returns results; the database records them in order.

The work of one entry has the same shape in both: small units, some
waiting for others. An `.mtz` waits for its `-sf.cif` (inside
`Mtz.download`, which fetches it first), a step for the steps whose
results it takes (`levels`, decided up front from the step classes
alone), and comparison steps and `finish(db)` come last. So both run on
one scheduler (`tfvp/scheduler.py`, design in `docs/design/task_pool.md`):
every download and every step of every entry is a `Task` that names what
it waits for, where it runs and what it needs to itself, and starts as
soon as it can, oldest entry first, at most a window of entries in
progress. Downloads wait on the network and run in threads (`connections`)
sharing one asynchronous `Downloader`; steps wait on the CPU and run in
worker processes (`workers`), Docker steps in threads holding their
container, comparison steps in the main thread. `tfvp/database/tasks.py`
builds the tasks from what each entry needs and records outcomes as they
arrive.

## Validation steps

A step (`validate/base.py`) is a description plus `run(**inputs)`, whose
parameter names say what it reads (see [your own validators](../configuration/validate.md)).
`validate/runner.py` turns an entry into those arguments (`arguments`:
files found by the database's file types, `tfvp.download.filetypes`, the method,
attribute values, other steps' results), decides `not_applicable`
(`applies_to`) and `no_input` (a required parameter without a value)
before calling the step, and turns exceptions into `error: …` statuses,
removing the step's new output files (`validate_step`). `levels` orders the
steps of an entry by their dependencies (parameters named after other
steps, `after`), in levels whose steps are independent; `validate_entry`
runs one entry that way without a database. The database writes
`validation_summary.json` once per entry, and a failure never replaces an
earlier success there. `missing_requirements()` is checked once per run, so
a missing tool is reported once instead of failing every entry.

With `workers`, `validate/workers.py` runs steps in a pool of processes,
one step per call (`run_step`); the main process sends each step the
entry's `EntryData` (its files and the results the step reads) and
records the outcomes, so only it touches the database. `AffinityPool`
sends a step to the free process that ran the entry's steps in the same
folder, so they share the entry's `cache`.

Steps comparing entries take `db`, a `StepContext` (`database/context.py`):
the entry's attribute values and entities, entries by folder, reference
sequences and the stored comparisons. They run after the other steps, in
the main process.
Reference sequences come from the attribute that named the entities
(`reference_sequences`); `FastaMatch` and `UniProtMatch` cache, while
computing, which sequences matched, so the `sequence` step searches nothing.
After the last entry `validate()` and `update()` call every step's `finish(db)`; the
`rmsd` step uses it to update the other entries of the folders it compared
in (their metrics and `rmsd.csv`) and redraw the heatmaps once per run
rather than once per entry. Its pairs (table `rmsd_pair`) carry both
entries' versions and the step's settings, so a pair is recomputed only
when one entry was revised or the options changed; models are read once per
run and reduced to their Cα and P atoms.

Each search also records the version it sees in the `revision` table, so
the weekly reports (`reports.py`) can list revisions RCSB no longer reports
(it only gives the latest).

Heavy imports (cctbx, matplotlib, numpy, scipy) happen inside the steps'
functions, so the step classes, and with them `tfvp` itself, load without
the `validate` extra. AUSPEX and Haruspex run through `ContainerService`:
one long-lived container per run (`docker exec` per entry), with the data
root mounted at the same path inside.

## Decisions

- Users get pandas DataFrames (built by `tfvp.database.frames`, with consistent column types); inside, stages pass plain Python objects and
  talk to the database. SQL is the way to combine tables, and pandas users
  read the same file with `pandas.read_sql_query`.
- Labels are attributes: a computed value is an attribute like a fetched
  one, with no separate mechanism.
- An entry whose entities have several values goes in one folder,
  `proteinA-proteinB`.
- Superseded entries are kept and marked, with their numbers, because those
  numbers may already be cited.
- Input files are deleted only by `update(keep_files=False)`; validation
  outputs are always kept, as the verifiable source of every number.
- `UniProtMatch` caches the UniProt entries it fetched, so names stay
  stable even if UniProt renames a protein later.

## Tests and documentation

```bash
uv sync                      # tfvp with all extras, pytest and Jupyter
uv run pytest                # no network or validation tools needed: RCSB and downloads are faked
uv run --group docs sphinx-build -b html docs/source docs/build
```

The tests that need the `validate` extra skip themselves without it. Each test's docstring says what it protects against; they are listed in
[Tests](tests/index.md). The
documentation is built without the package's dependencies (they are mocked
in `docs/source/conf.py`), as on Read the Docs.
