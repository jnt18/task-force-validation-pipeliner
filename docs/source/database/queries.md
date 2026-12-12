---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.remove_query#removing-a-query-and-what-it-found
---

# Queries (`queries`)

`queries` says which structures belong in the database: a dict of
`{name: query}`. A structure is stored if any of the queries matches one of
its polymer entities. Only the entities a query matches are stored, so the
entities of an entry that match none of the queries (an antibody bound to a
viral protein, say) are not.

```python
from rcsbapi.search import TextQuery
from rcsbapi.search import search_attributes as attrs

lineage = attrs.rcsb_entity_source_organism.taxonomy_lineage.name
queries = {
    "H1N1": lineage == "H1N1",
    "H3N2": lineage == "H3N2",
}
```

- **Names** are yours. They may contain letters, digits, `-`, `_` and `.`,
  appear as `{query}` in the [layout](layout.md) and in `db.entries()`, and
  are how `search(queries=[...])` picks some of them.
- **A query** is any of:
  - an rcsb-api search query, written with its operators: `==` (exact
    match), `<`, `<=`, `>`, `>=`, and methods such as
    `.contains_phrase(...)`, `.in_([...])` and `.exists()` on a field of
    `search_attributes`; combined with `&` (and), `|` (or) and `~` (not)
    (see rcsb-api's [query construction](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html)).
    Other rcsb-api queries work too, such as `TextQuery` (full text) or a
    [sequence or structure similarity search](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#search-service-types);
    For example `(lineage == "H3N2") & TextQuery("neuraminidase")`,
    `(lineage == "SARS-CoV") & ~(lineage == "SARS-CoV-2")` or
    `(lineage == "H3N2") & (attrs.rcsb_entry_info.resolution_combined <= 3.0)`.
    Put each comparison in brackets when combining them: `&` binds more
    tightly than `==`. To name particular entries:
    `attrs.rcsb_entry_container_identifiers.entry_id.in_(["5rvt", "6vsb"])`
    (searched with `start="beginning"`; see the
    [quickstart](../guide/quickstart.md), section 2);
  - the JSON from rcsb.org: build the search under **Advanced Search**,
    click **Search API** above the results and save it. The file's path, its
    text or the parsed dict all work.
- **Finding fields to search on.** The search fields are listed at
  <https://search.rcsb.org/structure-search-attributes.html>; taxonomy
  lineage names (as above) or IDs (`taxonomy_lineage.id`, e.g. `"2697049"`
  for SARS-CoV-2) select an organism with all its strains.

## Learning rcsb-api

Queries are rcsb-api objects, so rcsb-api's documentation
([rcsbapi.readthedocs.io](https://rcsbapi.readthedocs.io/en/latest/)) is the
place to learn writing them. `tfvp` adds nothing to its query language; it
stores the query and adds the date window (below). Most useful:

- [Search API quickstart](https://rcsbapi.readthedocs.io/en/latest/search_api/quickstart.html):
  attribute queries, full-text search and combining queries.
- [Query construction](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html):
  the [operator](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#operator-syntax)
  and [fluent](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#fluent-syntax)
  syntax, [grouping](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#grouping-sub-queries),
  [nested attributes](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#nested-attributes)
  and the other [search services](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#search-service-types)
  (sequence, structure and chemical similarity, motifs).
- [Exploring schema attributes](https://rcsbapi.readthedocs.io/en/latest/search_api/attributes.html):
  finding a field by part of its name, with its description:

  ```python
  for attr in attrs.search("taxonomy_lineage"):
      print(attr)
  ```

- [Additional examples](https://rcsbapi.readthedocs.io/en/latest/search_api/additional_examples.html)
  and the [API reference](https://rcsbapi.readthedocs.io/en/latest/search_api/api.html).
- A query rcsb-api builds can be opened in RCSB's
  [query editor](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#query-editor-link)
  or [Advanced Search](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html#advanced-search-query-builder-link)
  to check what it finds.

Attributes use the other half of rcsb-api, the Data API, whose fields
differ from the search fields; see [Attributes](attributes.md).

Please cite rcsb-api (Piehl et al., 2025,
<https://doi.org/10.1016/j.jmb.2025.168970>) when you publish results
found with `tfvp`; see [Credits](../api/credits.md).

## How a query is used

The query is stored in the database as the JSON node RCSB's Search API
takes (`query` table), so a query written with rcsb-api and one copied from
rcsb.org are the same thing, and reopening the database needs neither the
code nor the file. When `search()` (or `update()`) searches:

- it adds a date window to the query: released or revised between `start`
  and `end`;
- it asks for polymer entities, whatever a copied JSON says, because
  attributes are stored per entity;
- it ignores the paging and sorting of copied JSON, but keeps
  `results_content_type`, so computed models stay excluded unless the JSON
  asks for them.

Each query remembers the date ranges it has been searched for (`coverage`
table; `db.coverage()`), so later runs continue where it ended (see
[Search, download, validate](../guide/workflow.md)).

## Adding and changing queries

A query can be added at any time, without repeating the others, and is then
searched from the beginning once:

```python
h5n1 = lineage == "H5N1"
db = tfvp.Database.open("influenza.sqlite", queries={"H5N1": h5n1})
db.search(start="beginning", queries=["H5N1"])
```

Changing or removing a stored query is a structural change (see
[Changing the definition](accept_changes.md)): a changed query is searched
again from the beginning; a removed one forgets its searched dates, and its
entries stay.

## Removing a query and what it found

`db.remove_query(name)` removes a query together with everything only it
found:

```python
db.remove_query("H5N8")                       # the database only
db.remove_query("H5N8", delete_folders=True)  # and the entries' folders in the data root
```

It deletes the query and its searched dates, the entities only it matched,
and the entries left without entities, with their attribute values, file
records, validation results and metrics (the tables `query`, `coverage`,
`entity`, `entity_query`, `entry`, `attribute_done`, `file`, `validation`,
`metric`, `revision` and `rmsd_pair`). An entry another query also found
stays, with only that query's entities; if the layout has a `{query}`
folder, its folder moves (from `H5N1-H5N8/…` to `H5N1/…`). The entry
folders stay on disk unless `delete_folders=True`. Afterwards,
`db.write_protein_folders()` and `db.write_reports()` bring the protein
folder READMEs and the weekly reports up to date. It returns the numbers of
entries and entities removed and of folders deleted.

The Coronavirus Structural Task Force's queries are presets:
`tfvp.presets.covid()["queries"]` and `tfvp.presets.influenza()["queries"]`.
