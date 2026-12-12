---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.presets.*#10-presets
---

# Quickstart

This quickstart follows the latest structures of two subtypes of influenza A,
H1N1 and H3N2, the way the Coronavirus Structural Task Force followed
SARS-CoV-2: it searches them, names their proteins, downloads and validates
them, and runs again a week later. It starts with a quick
first example that validates a few named entries without keeping a
database. The same steps work for any organism or any other RCSB search, in
a script or in a Jupyter notebook. The last section shows the task force's ready-made definitions (presets).
The rest of the documentation explains each part in more detail and how to
extend `tfvp`: [Database](../database/index.md) the definition, and
[Validation](../validation/index.md) the validation steps.

## 1. Install

```bash
pip install "tfvp[validate] @ https://github.com/jnt18/task-force-validation-pipeliner/archive/refs/heads/master.zip"
```

Without `[validate]` you get searching, downloading and the database, and
only the validation steps `pdb_redo` and `checkmymetal`; the extra adds
cctbx, servalcat and BioTEMPy for the others. Some steps also need data or
Docker images that pip cannot install. Both functions state the size and
ask before downloading anything:

```python
import tfvp
tfvp.install_chem_data()                            # clashscore, molprobity, cablam, reduce, charts: 1.1 GB
tfvp.build_containers(auspex=True, haruspex="cpu")  # Docker images for auspex and haruspex: ~4.5 GB
```

Steps whose tools are missing are skipped with a message saying how to
install them, so the defaults work on any machine. If you only wanted to try
`tfvp` out, `tfvp.remove_chem_data()` and `tfvp.remove_containers()` delete
again what these downloaded and built (they list it and ask first).

## 2. A first example: validate a few entries

`tfvp` finds structures with RCSB PDB searches, written with
[rcsb-api](https://rcsbapi.readthedocs.io/en/latest/), the RCSB PDB's own
Python package for its APIs [(Piehl et al., 2025)](https://doi.org/10.1016/j.jmb.2025.168970).
Understanding rcsb-api is the key to writing queries and finding the fields
you need; its [search quickstart](https://rcsbapi.readthedocs.io/en/latest/search_api/quickstart.html)
is a good place to start. The simplest query names the entries themselves.
To validate a handful of structures once, query them by ID and keep the
database in memory:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

entry_id = attrs.rcsb_entry_container_identifiers.entry_id
db = tfvp.Database(queries={"mine": entry_id.in_(["5rvt", "6vsb"])}, data_root="checks")
db.update(start="beginning", download=True, validate=True, steps=tfvp.steps.GEOMETRY)
db.metrics()
```

```text
┌──────┬─────────────────────────────┬───────────────────────┬─────┐
│ id   ┆ molprobity.molprobity_score ┆ clashscore.clashscore ┆ …   │
╞══════╪═════════════════════════════╪═══════════════════════╪═════╡
│ 5rvt ┆ 0.951938                    ┆ 1.888931              ┆ …   │
│ 6vsb ┆ …                           ┆ …                     ┆ …   │
└──────┴─────────────────────────────┴───────────────────────┴─────┘
```

A `Database` without a file keeps everything in memory. Only the data root
(`checks`), with the downloaded files, each tool's output and a README per
entry, stays on disk. `entry_id.in_([...])` is an rcsb-api attribute query
([operator syntax](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#operator-syntax));
for a single entry, use `entry_id == "5rvt"`. `start="beginning"` searches
without a date limit, so every entry named is found whenever it was
released.

`steps` names the validation steps; none runs unless named.
`tfvp.steps.describe()` lists every step, and `tfvp.steps` groups them
(`tfvp.steps.GEOMETRY`, `tfvp.steps.PHENIX`, ...). The steps here are
open-source ones, so this works without any licensed software. Where you
have Phenix, CCP-EM or CCP4, the licensed steps are recommended: they run
the programs the task force used (`steps=tfvp.steps.PHENIX` with
`tools={"phenix": "/path/to/phenix"}`), while the open-source steps give
slightly different numbers (see [Validation](../validation/index.md)).

The geometry steps need the chemical data from section 1
(`tfvp.install_chem_data()`).

The rest of the quickstart builds a database that follows a search over
time. The same entry-ID query works there too, next to others, to add
particular structures to a collection. The comparisons between entries
(`rmsd`, the reference sequences of `sequence`) only see the entries of the
database, here the ones you named.

## 3. Write the queries

To follow structures as they are released, the queries describe them
instead of naming them. A query says which polymer entities belong in the
database. These match the entities whose source organism's taxonomy lineage
includes the subtype:

```python
from rcsbapi.search import search_attributes as attrs

queries = {
    "H1N1": attrs.rcsb_entity_source_organism.taxonomy_lineage.name == "H1N1",
    "H3N2": attrs.rcsb_entity_source_organism.taxonomy_lineage.name == "H3N2",
}
```

The names (`H1N1`, `H3N2`) are yours; they appear in the folders and in the
results. rcsb-api's `search_attributes` has every field of RCSB's search.
Fields are compared with `==`, `<`, `<=`, `>`, `>=` or methods such as
`.contains_phrase(...)`, and queries combine with `&`, `|` and `~`, for
example
`(attrs.rcsb_entity_source_organism.taxonomy_lineage.name == "H3N2") & (attrs.rcsb_entry_info.resolution_combined <= 3.0)`.
rcsb-api's documentation explains this
[operator syntax](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#operator-syntax),
the equivalent [fluent syntax](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#fluent-syntax),
[grouping](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#grouping-sub-queries)
and [full-text search](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#full-text-search).

To find a field, search the attribute names
([Exploring schema attributes](https://rcsbapi.readthedocs.io/en/latest/search_api/attributes.html)):

```python
for attr in attrs.search("taxonomy_lineage"):
    print(attr)
print(attrs.get_attribute_details("rcsb_entity_source_organism.taxonomy_lineage.name"))
```

RCSB lists the searchable fields with descriptions at
<https://search.rcsb.org/structure-search-attributes.html>.
You can also build the search on <https://www.rcsb.org> (**Advanced
Search**), click **Search API** above the results and save the JSON. That
file works as a query too, unchanged. `tfvp` uses its `query` part and
ignores paging and sorting.

## 4. Search, in memory

As in section 2, a `Database` without a file keeps everything in memory,
which is a good way to see what a search finds:

```python
import tfvp

db = tfvp.Database(queries=queries)
db.update(start="2026-10-28", end="2026-11-25")
db.entries()
```

`update` searches for the entities released or revised between `start` and
`end` (dates as `"YYYY-MM-DD"`; `start="beginning"` searches everything),
fetches their metadata and attributes and gives each entry a folder name.
That is all it does by default: it downloads and validates only when asked
to (section 7). `db.entries()` is a polars DataFrame with one row per entry:
its title, method, release and revision dates, version (major and minor
revision, e.g. `3.4`), the queries it matched, its attributes and its folder.

To keep what you found, save it to a file, which `tfvp.Database.open` opens
again:

```python
db.save("influenza.sqlite")
```

## 5. Name the proteins

If you have FASTA files of a reference proteome, each entity can be named
after the protein it is most similar to. `FastaMatch` searches each
reference sequence with RCSB's sequence search. `tfvp` ships the task
force's FASTA files (SARS-CoV, SARS-CoV-2 and H3N2) in `tfvp.presets.FASTA_DIR`;
H3N2's proteins also name most H1N1 entities:

```python
from tfvp.attributes import FastaMatch
from tfvp.presets import FASTA_DIR

protein = FastaMatch([FASTA_DIR / "H3N2.fasta"])   # or FastaMatch(["my_proteome.fasta"])
```

A FASTA file has one record per protein. Without FASTA files, leave the
`protein` attribute out: by default it is the UniProt protein each entity
comes from (`tfvp.attributes.UniProtMatch()`), with polyproteins split.

## 6. Add attributes

Attributes are values stored for every polymer entity (or entry), from
RCSB's data API or computed (like `protein`). These are the fields the
task force recorded for each entity: the gene names (UniProt's and the
depositors'), the entity's names, the source organism and the entity's
chains:

```python
from tfvp.attributes import RcsbAttribute

attributes = {
    "protein": protein,
    "gene": RcsbAttribute("uniprots.rcsb_uniprot_protein.gene.name.value"),
    "source_gene": RcsbAttribute("rcsb_entity_source_organism.rcsb_gene_name.value"),
    "common_names": RcsbAttribute("rcsb_polymer_entity.rcsb_macromolecular_names_combined.name"),
    "scientific_name": RcsbAttribute("rcsb_entity_source_organism.scientific_name"),
    "chains": RcsbAttribute("rcsb_polymer_entity_container_identifiers.auth_asym_ids"),
}
```

The task force also recorded each entry's title, method, version (major
and minor revision) and resolution. `tfvp` always stores these, so they
need no attribute: `title`, `method` and `version` are columns of
`db.entries()`, and the deposited resolution (and R-work, R-free) are the
metrics `deposited.resolution`, `deposited.r_work` and `deposited.r_free`.

To find a field, search RCSB's schema for its name and pick one of the full
paths:

```python
from tfvp.rcsb import find_paths

find_paths("scientific_name")
# ['rcsb_entity_host_organism.scientific_name', 'rcsb_entity_source_organism.scientific_name', ...]
```

These are fields of RCSB's Data API, a different schema from the search
fields of section 3; they are listed at
<https://data.rcsb.org/data-attributes.html>. rcsb-api's
[Data API quickstart](https://rcsbapi.readthedocs.io/en/latest/data_api/quickstart.html)
explains the schema, and its `DataSchema` finds fields too
([`find_field_names`, `find_paths`](https://rcsbapi.readthedocs.io/en/latest/data_api/query_construction.html#helpful-methods)).
rcsb-api checks the path when you create the `RcsbAttribute`, without a
request, so a mistake shows before the database sees it:
`RcsbAttribute("ncbi_scientific_name")` fails and lists the two full paths
that end in that name. The path also says where the value belongs: a field
of the entry, such as `rcsb_entry_info.resolution_combined`, is stored once
per entry; the fields above belong to each entity. Attributes are computed
in the order given, and each sees the values of those before it.

## 7. Choose the folders, then download and validate

`layout` is a template for each entry's folder, over the attributes and
`entry`, `query`, `method` and `year`. The task force's folders were
`pdb/<protein>/<taxonomy>/<entry>`. Define the database with a file and
search:

```python
db = tfvp.Database("influenza.sqlite", queries=queries, attributes=attributes,
                   layout="pdb/{protein}/{query}/{entry}")
db.update(start="2026-10-28", end="2026-11-25")
```

```text
Creating new database at /…/influenza.sqlite
```

```python
db.entries().select("id", "title", "method", "version", "gene", "chains", "path")
db.metrics(["deposited.resolution"])
```

```text
┌──────┬─────────────────────────────────┬─────────────────────┬─────────┬────────┬─────────────────┬──────────────────────────────────────┐
│ id   ┆ title                           ┆ method              ┆ version ┆ gene   ┆ chains          ┆ path                                 │
╞══════╪═════════════════════════════════╪═════════════════════╪═════════╪════════╪═════════════════╪══════════════════════════════════════╡
│ 32qc ┆ Structure of 3' cRNA bound avi… ┆ ELECTRON MICROSCOPY ┆ 1.0     ┆ ["NS"] ┆ ["D"]           ┆ pdb/Nuclear_export_protein/H1N1/32qc │
│ 9umy ┆ Cryo-EM structure of hemagglut… ┆ ELECTRON MICROSCOPY ┆ 1.0     ┆ ["HA"] ┆ ["A", "B", "C"] ┆ pdb/Hemagglutinin/H1N1/9umy          │
│ 9un0 ┆ Cryo-EM structure of hemagglut… ┆ ELECTRON MICROSCOPY ┆ 1.0     ┆ ["HA"] ┆ ["A", "B", "C"] ┆ pdb/Hemagglutinin/H1N1/9un0          │
│ 9z45 ┆ Crystal structure of H3N2 in c… ┆ X-RAY DIFFRACTION   ┆ 1.0     ┆ ["NA"] ┆ ["A"]           ┆ pdb/Neuraminidase/H3N2/9z45          │
│ …    ┆ …                               ┆ …                   ┆ …       ┆ …      ┆ …               ┆ …                                    │
└──────┴─────────────────────────────────┴─────────────────────┴─────────┴────────┴─────────────────┴──────────────────────────────────────┘
```

Downloads need a folder to go to, the data root. Give it when opening the
database to download for the first time; it is stored (relative to the
database file), so later sessions need not repeat it:

```python
db = tfvp.Database.open("influenza.sqlite", data_root="data")
db.update(search=False, download=True, validate=True, file_types=["cif", "pdb", "mtz"],
          steps=["xtriage", "cablam", "clashscore"])
```

Without a data root, `download=True` or `validate=True` stops before doing
anything and says how to set it:

```text
tfvp.database.definition.MissingDataRoot: This database has no data_root, the folder for downloads and
validation results; give it one with tfvp.Database.open('/…/influenza.sqlite', data_root=...)
```

`steps` names the validation steps, as in section 2. The steps here are
open-source ones; with Phenix, `steps=tfvp.steps.PHENIX` runs the licensed
equivalents.

`search=False` works on the entries already found. `update` then works
through them one by one: it downloads the chosen file types (no EM maps
here; `file_types=["pdb"]` gets only models) into folders such as
`data/pdb/Neuraminidase/H3N2/9z45/`, and runs the three validation steps.
Downloads run a couple of entries ahead of validation, and a progress bar
shows each stage. An entry whose entities have several proteins goes in one
folder, such as `Hemagglutinin-Neuraminidase`.

The database file and the data root can be anywhere and have any name.
Paths are relative to the current working directory. Superseded entries
need no extra step: an entry that a newer one supersedes is marked
(`superseded_by` in `db.entries()`) and left out of the results, and its
files are kept.

## 8. Look at the results

```python
db.status(["xtriage", "cablam", "clashscore"])
```

```text
┌────────────┬──────┬───────┬──────────┬────────────────┬───────┐
│ step       ┆ done ┆ error ┆ no_input ┆ not_applicable ┆ to_do │
╞════════════╪══════╪═══════╪══════════╪════════════════╪═══════╡
│ xtriage    ┆ 4    ┆ 0     ┆ 0        ┆ 3              ┆ 0     │
│ cablam     ┆ 7    ┆ 0     ┆ 0        ┆ 0              ┆ 0     │
│ clashscore ┆ 3    ┆ 4     ┆ 0        ┆ 0              ┆ 0     │
└────────────┴──────┴───────┴──────────┴────────────────┴───────┘
```

xtriage is not applicable to the three cryo-EM entries. The clashscore
errors come from cctbx: the inhibitor bound in 9z46 to 9z48 has no
restraints, so no hydrogens can be added to it. A failed step is not run
again automatically. Once you have fixed the cause, run
`db.update(search=False, validate=True, retry_failed=True, steps=[...])`
with the same steps. The error message is in the database (see below) and
in the entry's `validation/validation_summary.json`.

The numbers, one row per entry:

```python
db.metrics(["deposited.resolution", "xtriage.d_min", "cablam.outliers_percent", "clashscore.clashscore"])
```

```text
┌──────┬──────────────────────┬───────────────┬─────────────────────────┬───────────────────────┐
│ id   ┆ deposited.resolution ┆ xtriage.d_min ┆ cablam.outliers_percent ┆ clashscore.clashscore │
╞══════╪══════════════════════╪═══════════════╪═════════════════════════╪═══════════════════════╡
│ 32qc ┆ 2.60                 ┆ null          ┆ 2.12                    ┆ null                  │
│ 9umy ┆ 2.21                 ┆ null          ┆ 3.42                    ┆ 2.58                  │
│ 9un0 ┆ 2.32                 ┆ null          ┆ 1.99                    ┆ 6.99                  │
│ 9z45 ┆ 2.49                 ┆ 2.49          ┆ 2.87                    ┆ 3.11                  │
│ 9z46 ┆ 2.50                 ┆ 2.50          ┆ 2.87                    ┆ null                  │
│ 9z47 ┆ 2.20                 ┆ 2.20          ┆ 2.35                    ┆ null                  │
│ 9z48 ┆ 2.07                 ┆ 2.07          ┆ 3.13                    ┆ null                  │
└──────┴──────────────────────┴───────────────┴─────────────────────────┴───────────────────────┘
```

A metric is named `step.metric`, or just `metric` where only one step has it
(`clashscore` alone is ambiguous: MolProbity reports one too).
`db.metrics()` gives all of them. Each step's `metrics` says what the
numbers are and which direction is better (see [](../validation/index.md)). The
resolution and R values as deposited are the metrics of the step
`deposited`.

Each entry folder has a `README.md` and a `validation/` folder with every
tool's output. Everything is also in the database, one table per kind of
record. `db.tables()` lists them, and `db.sql` reads them as a polars
DataFrame:

```python
db.tables()                          # ['meta', 'query', 'coverage', 'entry', 'entity', ...]
db.sql("SELECT * FROM validation")   # each step's outcome per entry, with the full result as JSON
```

Each attribute is a column: entry-level ones of the `entry` table (which
also has each entry's title), entity-level ones such as `protein` and
`gene` of the `entity` table. To combine tables, write a join:

```python
db.sql("""
    SELECT e.id, e.title, m.value AS clashscore
    FROM entry e JOIN metric m ON m.entry_id = e.id
    WHERE m.step = 'clashscore' AND m.name = 'clashscore'
""")
```

If you prefer pandas, read the SQLite file with pandas directly:

```python
import sqlite3
import pandas as pd

with sqlite3.connect(db.database_path) as connection:
    clashscores = pd.read_sql_query("SELECT entry_id, value AS clashscore FROM metric "
                                    "WHERE step = 'clashscore' AND name = 'clashscore'", connection)
```

(`.to_pandas()` on any polars DataFrame works too, with `pyarrow`
installed.) `db.config()` shows the definition: database path, data root,
queries, attributes and layout.

## 9. Run it again

In a new session, for example once a week, open the database and run
again:

```python
db = tfvp.Database.open("influenza.sqlite")
db.update(download=True, validate=True, file_types=["cif", "pdb", "mtz"],
          steps=["xtriage", "cablam", "clashscore"])
```

`start` defaults to `"last_update"`: each query continues from the last day it
was searched up to, today. Only new or revised entries are downloaded, and
only entries without an up-to-date result are validated. If a run is
interrupted, by a crash, Ctrl-C or a lost connection, run it again and it
continues where it stopped; files that finished downloading are kept.
`Database.open` fails if the file does not exist, so a mistyped path never
creates a new database.

To add a step or a file type, run again with it included. Only what is
missing is done. Without `search` and `download`, `update` validates the
files you have, so this runs just MolProbity:

```python
db.update(search=False, validate=True, steps=["xtriage", "cablam", "clashscore", "molprobity"])
```

Steps that had no input, such as xtriage before the `mtz` file type was
downloaded, run again once the file is there.

If you give dates that leave a gap, you get a warning, for example:

```text
UserWarning: Query 'H1N1' has never been searched for 2026-11-26 to 2026-12-02; entries
released or revised then are missing. Run with start/end set to fill the gap.
```

To fill everything before your first range, run once with
`db.update(start="beginning", end="2026-10-27")`.

## 10. Presets

The task force's definitions are ready-made: `tfvp.presets.covid()` (the
queries SARS-CoV and SARS-CoV-2, proteins named after their FASTA files) and
`tfvp.presets.influenza()` (H1N1, H3N2, H5N1 and H5N8, proteins named after
the H3N2 file). Each returns the `queries`, `attributes` and `layout` of
sections 3 to 7 above, as arguments of `Database`:

```python
from tfvp import presets

db = tfvp.Database("covid.sqlite", **presets.covid())
db.update(start="beginning")
```

Like any definition, a preset can be added to, for example
`tfvp.Database("covid.sqlite", **presets.covid(), data_root="data")`, or
changed by editing the dict before passing it.

## Next steps

The rest of the documentation goes further:

- **Changing the definition** (adding a query or an attribute, moving the
  folders): [Changing the definition](../database/accept_changes.md).
- **Your own attributes**, such as a category computed from other
  attributes: [Attributes](../database/attributes.md).
- **Your own validation steps:** [Your own steps](../validation/own_steps.md).
- **Which validation steps there are**, licensed and open source, and
  what each checks, with its sources: [Validation](../validation/index.md).
- **Keeping only the numbers** (deleting input files after validation),
  resuming and redoing runs: [Search, download, validate](workflow.md).
- **Reading the results** with SQL or pandas, weekly reports, the protein
  folders and the website table: [Results](results/index.md).
