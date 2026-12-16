# Design: validation steps with explicit inputs, file types, parallel entries

Status: proposal, nothing implemented. Not part of the Sphinx docs
(`docs/source`); once built, the user-facing parts go into a new
"Configuration" section there.

## Goals

1. A validation step can be understood, and tested, without reading the
   database code: its signature says what it reads.
2. Users can download files from their own sources, defined the way
   attributes are.
3. Several entries can be validated at once.
4. Nothing changes for a user who only uses the defaults: same step names,
   file types, folder layout, results and database.

Later, out of scope here: users' own database tables.

## Principles

The same four rules for validation steps and attributes:

1. **Data an object needs per item comes in as named values**, named as
   the database's columns: `entry_id`, `method`, `cif_path`, an
   attribute's name. One value per name; a list only where the name says
   so (`..._paths`).
2. **Access to many rows comes as the database, read-only**: the public
   read methods users already know (`db.entries()`, `db.entities()`,
   `db.metrics()`, `db.sql()`, `db.rmsd()`), with the database's own names.
3. **Services come as a context**: the RCSB client, the cache of fetched
   data, the installations of licensed programs. A context gives tools,
   never data, so it does not hide what an object reads.
4. **Writes are returned, never done directly.** The runner stores them.

## Where things stand

**Steps.** `ValidationStep.run(entry)` gets an `Entry` object
(`tfvp/validate/base.py`) that mixes metadata (`pdb_id`, `exp_method`), the
entry folder, step-specific folders (`molprobity_dir`, `auspex_dir`, ...),
files found by extension (`files`, only `pdb`, `cif`, `mtz`), in-memory
results shared between steps (`results`) and a database handle (`context`,
which both reads and writes). `run` calls up to twelve hooks
(`check_input`, `is_complete`, `target`, `output_dir`, `prepare`,
`execute`, `format_result`, `summarize`, `cleanup`, `finish`,
`existing_output`, `recover`) and writes `validation_summary.json` itself.

**Files.** The same files go by four names:

| Where | Names |
|---|---|
| `step.file_types` (what `update` downloads) | `cif`, `pdb`, `mtz`, `em_map` |
| `file` table, `kind` column | `cif`, `pdb`, `sf_cif`, `mtz`, `em_map`, `em_header` |
| `Entry.files` (built by `ValidationMixin._validate_entry` with `find_structure_files`) | `pdb`, `cif`, `mtz` |
| licensed command placeholders | `{model}`, `{pdb}`, `{cif}`, `{mtz}`, `{map}` |

Maps are not in `Entry.files`: each map step calls `find_map(entry.path)`
in `check_input` and keeps the result on `self`. URLs are hard-coded in
`tfvp.fetch.plan_files`, which downloads the map of every EMDB ID of an
entry, while the steps use only one (the first by file name). Entries with
several maps are rare: 1 in a sample of 400 cryo-EM entries (10gh, two
maps, both marked "associated EM volume" by RCSB).

**What steps read.** Single-entry steps use the entry's ID, its method
and its files, nothing else. Only `rmsd` and `sequence` use more, through
`entry.context`: other entries in the folder, entity attribute values,
stored RMSD pairs, reference sequences.

**Attributes.** `compute(records, context)` gets every entity (or entry)
without a value in one call, so fetchers can batch (`RcsbAttribute`: 100
entities per request; `FastaMatch`: chunks of 2,000). A record holds `id`,
`entry_id` and the values of the attributes defined before it; not the
entry's `title` or `method`, nor the entity's sequence. `context` holds
the RCSB client and the cache.

**Running.** `update` validates one entry at a time; downloads run in a
background thread a couple of entries ahead (`prefetch`).

## 1. Steps take their inputs as arguments

A step is a description (`name`, `version`, `metrics`, options) and one
method, `run`, whose parameters are everything it reads:

```python
class XtriageStep(ValidationStep):
    name = "xtriage"
    version = 2
    metrics = {"completeness": Metric("Completeness", better="higher", unit="%"), ...}

    def run(self, entry_id: str, method: str, cif_path: Path, mtz_path: Path, out_dir: Path) -> dict:
        if not is_diffraction(method):
            raise NotApplicable("not a diffraction experiment")
        ...                                   # reads mtz_path, writes into out_dir
        return {"completeness": 98.1, "d_min": 1.26, ...}
```

Tested on its own, without a database:

```python
XtriageStep().run(entry_id="5rvt", method="X-RAY DIFFRACTION", cif_path=Path("5rvt.cif"),
                  mtz_path=Path("5rvt.mtz"), out_dir=Path("tmp"))
```

### Parameter names

Every parameter is one value, and its name says exactly what it is, in the
database's own words:

| Parameter | Type | From |
|---|---|---|
| `entry_id` | `str` | `entry.id` (named as in every other table) |
| `method` | `str` | `entry.method`, RCSB's experimental method(s), e.g. `"X-RAY DIFFRACTION"` |
| `<kind>_path` | `Path` | the one file of that kind: `cif_path`, `pdb_path`, `sf_cif_path`, `mtz_path`, `em_map_path`, `em_header_path`, and any user file type (`alphafold_path`) |
| `<kind>_paths` | `list[Path]` | every file of that kind (for file types that give several; see the example in section 2) |
| `out_dir` | `Path` | the step's folder in `validation/` |
| an entry-level attribute's name, e.g. `protein` | its value | `entry.<attribute>` |
| `db` | read-only `Database` | for steps that read other entries (section 1.6) |
| a step's name, e.g. `molprobity` | `dict` | that step's stored result for the entry (section 1.5) |

There is no `model` parameter: a step that reads the mmCIF takes
`cif_path`, one that needs the PDB format takes `pdb_path`, one that takes
either takes both with defaults (`cif_path: Path | None = None, pdb_path:
Path | None = None`) and says which it prefers. The names in the `kind`
column of the `file` table are the file type names everywhere: in
parameters, in licensed commands (`{cif_path}`), in
`db.download(file_types=[...])`.

### 1.1 Required and optional inputs

- A parameter without a default is required. If its value is missing
  (no file of that kind, an attribute without a value), the runner records
  `no_input: needs <name>` without calling the step. No `check_input`
  needed for this.
- A parameter with a default (`= None`) is optional.
- `<kind>_path` of a file type that gave several files is an error at
  definition time, naming `<kind>_paths`.
- The runner reads the signature once, when the database is defined, and
  rejects unknown parameter names, listing the valid ones. A typo is an
  error at definition time, not a silent `no_input` for every entry.
- The file types a step's parameters name are what `update` downloads for
  it; `file_types` as a separate class attribute goes away.

### 1.2 Outcomes

- `run` returns the result dict (what `summarize` returns today).
- `raise NotApplicable("reason")` and `raise NoInput("reason")` for the
  cases the inputs alone cannot decide (no metal atoms, a Cα-only model).
- Any other exception is an `error: ...`.

### 1.3 What moves out of the step into the runner

Recording `validation_summary.json`, deciding what reruns (the database
does this already; `skip_existing`, `target`, `is_complete` go), deleting
partial output after a failure (`cleanup`, `prepare`), `format_result`.
The runner creates `out_dir` before calling `run` and removes new files in
it after a failure.

Steps keep no per-entry state on `self` (today `self.map_path`,
MolProbity's `self.results`), which parallel runs require.

### 1.4 Output folders

`out_dir` is `validation/<folder>`, with `folder` a class attribute that
defaults to the step's name. Steps sharing the task force's folders keep
them: `reduce`, `clashscore`, `cablam`, `molprobity` and `charts` set
`folder = "molprobity"`, so existing data roots stay valid.

### 1.5 Steps that use another step's result

Today `charts` reuses MolProbity's and CaBLAM's in-memory cctbx objects
(`entry.results`). In the new design a step names another step's result
as a parameter: `molprobity: dict` receives that step's stored result for
the entry, and the runner runs `molprobity` first (and records `no_input`
if it has no result). `charts` reads what it needs from MolProbity's
output files in place of the in-memory objects; to be measured, as it may
be slower.

### 1.6 Comparison steps

Steps that compare an entry with others (`rmsd`, `sequence`) take `db`, a
read-only `Database`, and read what they need with its public methods:

```python
class RmsdStep(ValidationStep):
    def run(self, entry_id: str, cif_path: Path, out_dir: Path, db: Database) -> dict:
        folder = db.entries([entry_id])["path"][0].rsplit("/", 1)[0]
        others = db.sql("SELECT id, version FROM entry WHERE path LIKE ? AND id != ?", [folder + "/%", entry_id])
        ...
        return {"compared": ..., "rmsd_min": ..., "pairs": [...]}   # pairs: stored by the runner
```

- Read-only means read-only: `db` has the read methods, and
  `search`/`download`/`validate`/`remove`/`sql` writes raise.
- Writes (RMSD pairs, the updated metrics of other entries) are part of
  the returned result; the runner stores them, also when the step runs in
  a worker process.
- Each worker process opens its own read-only connection (SQLite allows
  many readers).
- The signature shows that the step reads the database, not what; its
  docstring says what. Testing one needs a small database, which a
  comparison needs anyway.
- They still run after the single-entry steps, and `finish` stays for
  work after the last entry (heatmaps).

This replaces `entry.context` and `StepContext`. The `Entry` class of
`tfvp/validate/base.py` is removed.

### 1.7 Licensed steps

Command templates use the parameter names: `phenix.xtriage {mtz_path}`.
A licensed step's parameters are the placeholders its commands use, so
the same rules apply (missing file: `no_input`). The program's
installation comes from the context, as a service. Reading results from
existing program output (`existing_output`, `recover`, used when reading
an existing data root) stays, as `read(out_dir, ...)` with the same
arguments as `run`.

### 1.8 Documentation

The steps page starts with a step tested on one file (as above), then a
table of every parameter name, then the worked example of section 2, then
how the database calls steps, in one paragraph. Each built-in step's
docstring lists its parameters.

## 2. File types

A file type says where an entry's files come from and what they are
called. It is defined like an attribute, and its name is the `kind` in the
`file` table and the `<kind>_path(s)` parameter of steps.

```python
class FileType:
    many = False      # True: several files per entry, read with <kind>_paths

    def downloads(self, entry: Entry) -> list[Download]:
        """What to download for an entry, as (URL, file name) pairs; [] if it does not apply."""
```

`entry` is the row of the `entry` table, with its attribute values, so a
file type sees exactly what the database knows (principle 1). Data such as
EMDB IDs comes from the search (RCSB returns them with the entry's
metadata, stored in `entry.emdb_ids`), not from file types making requests
of their own.

- `UrlFile(url, name)` is only a template filled from the entry's fields
  and attributes, with no conditions or loops:
  `UrlFile("https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif", name="{entry_id}_af.cif")`.
- Anything with logic is a small subclass that does it in `downloads`;
  the built-ins are examples:

| Kind | Class | Logic |
|---|---|---|
| `cif`, `pdb` | `UrlFile` | none (a missing `.pdb` of a large entry is a 404, recorded as unavailable) |
| `sf_cif` | `StructureFactors` | only for diffraction methods with deposited data |
| `mtz` | `Mtz` | made from `sf_cif` (`derive`), nothing downloaded |
| `em_map`, `em_header` | `EmdbMap`, `EmdbHeader` | one map per entry: the EMDB ID with the lowest number, the one the steps use today |
| `cif` of a local entry | `CifFromPdb` | made from its `.pdb` with gemmi when the folder has no `.cif` |

- Derived files: `derived_from = "sf_cif"` and `derive(source_path,
  path)`; downloaded and derived files of one entry are fetched in
  dependency order (as the `-sf.cif`/`.mtz` group today).
- Users add types with `tfvp.Database(file_types={"alphafold": UrlFile(...)})`,
  stored in the definition as attributes are; adding one is a definition
  change like adding an attribute.
- Built-in types keep today's names, URLs and file names, except that
  only one EMDB map is downloaded per entry.

Open: whether a user file type follows the entry's RCSB revisions (today
every file is downloaded again when the model is revised); a
`follows_revision=True` flag, default `False` for user types. User types
apply to local entries too (the URL may not be RCSB's).

### Worked example: a step on every map of an entry

The benchmark for this design: a user wants a step that reads all of an
entry's EMDB maps, which nothing built in provides. Three small pieces,
none of which touches the database code:

```python
from pathlib import Path

import tfvp
from tfvp.files import Download, FileType, EMDB_FILES


class AllEmdbMaps(FileType):
    """Every EMDB map of an entry (the built-in em_map type downloads one)."""
    many = True

    def downloads(self, entry):
        return [Download(url=f"{EMDB_FILES}/{emd}/map/emd_{emd[4:]}.map.gz", name=f"emd_{emd[4:]}.map")
                for emd in entry.emdb_ids]


class MapAgreement(tfvp.ValidationStep):
    """How well an entry's maps agree with each other."""
    name = "map_agreement"
    metrics = {"min_correlation": tfvp.Metric("Lowest map-map correlation", better="higher")}

    def run(self, entry_id: str, all_maps_paths: list[Path], out_dir: Path) -> dict:
        if len(all_maps_paths) < 2:
            raise tfvp.NotApplicable("only one map")
        ...
        return {"min_correlation": 0.82}


db = tfvp.Database("covid.sqlite", file_types={"all_maps": AllEmdbMaps()})
db.update(steps=[MapAgreement])          # downloads every map of the entries it applies to, then runs it
```

Tested on its own: `MapAgreement().run(entry_id="10gh", all_maps_paths=[Path("a.map"), Path("b.map")], out_dir=Path("tmp"))`.

What makes this easy: the parameter name `all_maps_paths` alone connects
the step to the file type (`all_maps`, several files), so `update` knows
to download them and the runner knows what to pass; the file type sees the
entry's row (`entry.emdb_ids`), as the built-in one does. The test of the
design is that this example works as written and needs no other code.

## 3. Attributes

Attributes keep computing in batches, which fetchers need, and follow the
same principles:

- **Data in `records`, named as in the tables.** A record is a row:
  `id`, `entry_id`, the attributes defined before it, and, new, the
  entry's `title` and `method` and the entity's `sequence`, under their
  column names. The docs list exactly which keys a record has.
- **`context` is for services only**: the RCSB client and the cache, as
  now.
- **Optionally, a per-value form for simple attributes**, mirroring steps:

  ```python
  class Antibody:
      def value(self, description: str) -> str:   # parameter = an earlier attribute's column
          return "antibody" if "Fab" in (description or "") else "other"
  ```

  The runner calls it once per record with the columns its parameters
  name. Simple user attributes then look like simple steps; fetchers keep
  `compute(records, context)` for batching.

## 4. Several entries at once

`validate` and `update` get `workers` (default 1, as today). With more,
entries are validated in a pool of worker processes:

- The main process reads each entry's inputs from the database, sends
  them (plain values) to a worker, and records the result it gets back.
  Workers open the database only read-only, for comparison steps.
- Processes, not threads: the cctbx steps are CPU-bound and hold the GIL.
  Each worker has its own step objects.
- Comparison steps and `finish` run after the others, as they read other
  entries' results.
- Docker steps (auspex, haruspex) share their container; parallel `docker
  exec` calls into one container are to be checked.
- Downloads stay in their background thread; `prefetch` should then be at
  least `workers`.
- Memory: MolProbity on a large cryo-EM entry takes several GB; a
  per-step memory hint could cap workers later.

Expected gain: close to the number of workers for X-ray sets (the cctbx
steps use one core each), less for cryo-EM sets, where downloading maps
sets the pace. To be measured with 1, 2 and 4 workers on a fixed set
before choosing a default. Running the steps of one entry in parallel
(helps runs of one or two entries) needs the step dependencies of section
1.5 and comes after this.

## Order of work

Each phase leaves all tests passing and the built-in results unchanged.

1. **Explicit inputs.** Runner that reads signatures and builds arguments;
   `NotApplicable`/`NoInput`; the read-only `Database`; port the built-in
   steps (open source, then licensed with `{<kind>_path}` placeholders,
   then charts, then the comparison steps); remove the old `Entry`,
   `StepContext` and hooks; rewrite "Your own steps". Tests: each built-in
   step called standalone with paths from `tests/data`.
2. **File types.** `FileType`, `UrlFile`, the built-in types (one EMDB
   map, `.cif` from `.pdb` for local entries), `Database(file_types=...)`,
   stored definition; `plan_files` replaced. Test: the worked example
   above, as written. Docs: a "Configuration" section with attributes,
   file types and steps.
3. **Attributes.** Records with `title`, `method`, `sequence`; the
   optional `value` form.
4. **Workers.** Timings first, then the process pool.
5. **Own tables.** Later.

## Decided

- A local entry with only a `.pdb` gets a `.cif` derived from it with
  gemmi, so steps that take `cif_path` run.
- One EMDB map per entry is downloaded and used. Steps that need all of
  them use a file type with `many = True` (see the worked example).

## Open questions

- Which map is an entry's primary one: RCSB's metadata does not always
  say (10gh: both maps "associated EM volume"). The lowest EMDB number is
  today's behaviour; check whether `pdbx_database_related` or the EMDB
  header marks a primary map more reliably.
- Entity-level attributes for single-entry steps: a list per entry as a
  parameter, or only through `db`?
