---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.search
  - tfvp.Database.remove#removing-what-a-search-found
---

# Search

`db.search(start, end)` asks RCSB which polymer entities match each of the
database's [queries](../database/queries.md) and were released or revised
between `start` and `end`. For the entries found it fetches their metadata
(title, method, dates, version, deposited resolution and R values), computes
the [attributes](../database/attributes.md) and gives each entry its folder
from the [layout](../database/layout.md). Nothing is downloaded, and no
[data root](../database/data_root.md) is needed. It changes the tables
`query`, `coverage`, `entry`, `entity`, `entity_query`, `attribute_done`
and `cache`, and returns the IDs of the entries it found.

Attributes of your own are in [Search: your own
attributes](../configuration/search.md).

## On its own: an RCSB search as a table

To get the results of an rcsb-api search as a table, with the RCSB fields
you choose as columns, give the query to a database without a file and
search it. Here: SARS-CoV-2 structures at 0.9 Å or better, with each
polymer's description, its UniProt accessions and the primary citation's
DOI:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs
from tfvp.search.rcsb_attribute import RcsbAttribute

query = ((attrs.rcsb_entity_source_organism.scientific_name == "Severe acute respiratory syndrome coronavirus 2")
         & (attrs.rcsb_entry_info.resolution_combined <= 0.9))
db = tfvp.Database(queries={"sub_angstrom": query}, layout="{entry}",
                   attributes=[RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description"),
                               RcsbAttribute("uniprot", "rcsb_polymer_entity_container_identifiers.uniprot_ids"),
                               RcsbAttribute("doi", "rcsb_primary_citation.pdbx_database_id_DOI")])
found = db.search(start="beginning")
len(found)
```

```text
22
```

This takes a few seconds. `start="beginning"` searches without a date
limit. `db.entries()` has one row per entry, with the entry-level
attributes (`doi`); `db.entities()` one row per polymer entity, with the
entity-level ones (`description`, `uniprot`); `db.metrics()` the deposited
resolution and R values. All are [pandas](https://pandas.pydata.org) DataFrames:

```python
db.entries(found)[["id", "release_date", "version", "doi"]]
```

```text
      id release_date version                         doi
0   44ps   2026-09-30     1.0  10.64898/2026.09.17.752399
1   7hco   2025-06-11     1.0      10.1126/sciadv.ads7187
2   7kqo   2020-12-09     1.3      10.1126/sciadv.abf8711
..   ...          ...     ...                         ...
21  9cy0   2025-11-12     1.0                        None
```

```python
db.entities(found)[["id", "entry_id", "description", "uniprot"]]
```

```text
        id entry_id                                    description   uniprot
0   44ps_1     44ps                      Papain-like protease nsp3  [P0DTD1]
1   7hco_1     7hco                       Non-structural protein 3  [P0DTD1]
2   7kqo_1     7kqo                       Non-structural protein 3  [P0DTD1]
..     ...      ...                                            ...       ...
21  9cy0_1     9cy0  Papain-like protease Non-structural protein 3  [P0DTD1]
```

Joined into one table and saved:

```python
table = db.entries(found).merge(db.metrics(["deposited.resolution", "deposited.r_free"], entries=found), on="id")
table.to_csv("sub_angstrom.csv", index=False)   # lists become text, e.g. ['q']
```

Any field of RCSB's data API can be a column:
`RcsbAttribute` takes its path (see [Attributes](../database/attributes.md)),
and `tfvp.rcsb.find_paths("pdbx_database_id_DOI")` finds the full paths of a
field name. Several queries can be searched at once; the `queries` column
says which found each entity. What a search found can be searched further
with SQL (see [Results](results/index.md)).

`search` can be run again later: with the default `start="last_update"`
it searches only what was released or revised since, so `found` holds only
the new entries.

### Attributes without a database

An attribute needs no database: call its `compute` with lists, one value
per entity, as the database would. The built-in attributes take `id`,
and make their own RCSB client when no database gives them one.
`RcsbAttribute` takes its name first, then the RCSB path:

```python
from tfvp.search.rcsb_attribute import RcsbAttribute

description = RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description")
description.compute(id=["6xc2_1", "6xc2_2"])
```

```text
['Spike protein S1', 'CC12.1 light chain']
```

`tfvp.search.runner.compute_attributes` computes several attributes for
an entry straight from RCSB, each after the ones it reads, and returns a
row per polymer entity, as `db.entities()` does. Unlike a search, it
computes every polymer entity of the entry, not only those a query
matches; a list of IDs gives the entities of each.

```python
from tfvp.search.runner import compute_attributes

compute_attributes([description], "6XC2")
```

```text
       id entry_id         description
0  6xc2_1     6xc2    Spike protein S1
1  6xc2_2     6xc2  CC12.1 light chain
2  6xc2_3     6xc2  CC12.1 heavy chain
```

This is also how to try [an attribute of your
own](../configuration/search.md) while writing it: call its `compute`,
then `compute_attributes` with it and the attributes it reads.

## Arguments

| Argument | Default | Meaning |
|---|---|---|
| `start` | `"last_update"` | `"last_update"`, `"beginning"` or a date (`"YYYY-MM-DD"`); see below |
| `end` | `"today"` | `"today"` or a date |
| `queries` | `"all"` | Names of the queries to search |

It returns the IDs of the entries found (sorted, superseded entries left
out). Passed as `entries` to `download`, `validate`, `entries()`,
`entities()`, `metrics()` and `remove`, they limit each to this search's
entries.

## Dates

- `end` is `"today"` or a date.
- `start` is `"last_update"`, `"beginning"` or a date. `"last_update"`
  continues each query from the last day it was searched up to (that day is
  searched again, for later releases on the same day). It is an error for a
  query that was never searched, so a new query is started deliberately:
  `db.search(start="beginning", queries=["H5N1"])`.
- **Gaps.** If the dates searched for a query do not join up, you get a
  warning that names the missing days:

  ```text
  UserWarning: Query 'H1N1' has never been searched for 2026-11-26 to 2026-12-02; entries
  released or revised then are missing. Run with start/end set to fill the gap.
  ```

## Removing what a search found

If a search found entries you do not want, for example because a query
was too broad, pass what it returned to `remove`. Continuing the example
above:

```python
found = db.search(start="2026-01-01")
db.entries(found)["id"].to_list()          # not what you wanted
db.remove(entries=found)                   # the database as before the search
```

```text
{'entries': 1, 'entities': 1, 'folders_deleted': 0}
```

`remove` deletes the entries with their entities, attribute values, file
records, validation results and metrics (the tables `entry`, `entity`,
`entity_query`, `attribute_done`, `file`, `validation`, `metric`,
`revision` and `rmsd_pair`). Entries found by an earlier search too are
removed as well, as are the files and results they had.
`delete_folders=True` also deletes their folders in the data root, if they
were downloaded.

The dates searched are kept, so the next search from `"last_update"` does
not find the entries again. Change the query first (a changed query is
searched again from the beginning; see
[Changing the definition](../database/accept_changes.md)), or search the
dates again with `start` and `end` to find them on purpose.
`db.remove(queries=[...])` removes whole queries with what only they found
(see [Queries](../database/queries.md#removing-a-query-and-what-it-found)).
Afterwards, `db.write_protein_folders()` and `db.write_reports()` bring the
protein folder READMEs and weekly reports up to date.
