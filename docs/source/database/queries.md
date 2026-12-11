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
  are how `update(queries=[...])` picks some of them.
- **A query** is any of:
  - an rcsb-api search query, written with its operators: `==` (exact
    match), `<`, `<=`, `>`, `>=`, and methods such as
    `.contains_phrase(...)`, `.in_([...])` and `.exists()` on a field of
    `search_attributes`; combined with `&` (and), `|` (or) and `~` (not)
    (see <https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html>).
    For example `(lineage == "H3N2") & TextQuery("neuraminidase")`,
    `(lineage == "SARS-CoV") & ~(lineage == "SARS-CoV-2")` or
    `(lineage == "H3N2") & (attrs.rcsb_entry_info.resolution_combined <= 3.0)`.
    Put each comparison in brackets when combining them: `&` binds more
    tightly than `==`. To name particular entries:
    `attrs.rcsb_entry_container_identifiers.entry_id.in_(["5rvt", "6vsb"])`
    (searched with `update(start="beginning")`; see the
    [quickstart](../guide/quickstart.md), section 10);
  - the JSON from rcsb.org: build the search under **Advanced Search**,
    click **Search API** above the results and save it. The file's path, its
    text or the parsed dict all work.
- **Finding fields to search on.** The search fields are listed at
  <https://search.rcsb.org/structure-search-attributes.html>; taxonomy
  lineage names (as above) or IDs (`taxonomy_lineage.id`, e.g. `"2697049"`
  for SARS-CoV-2) select an organism with all its strains.

## How a query is used

The query is stored in the database as the JSON node RCSB's Search API
takes (`query` table), so a query written with rcsb-api and one copied from
rcsb.org are the same thing, and reopening the database needs neither the
code nor the file. When `update()` searches:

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
db.update(start="beginning", queries=["H5N1"])
```

Changing or removing a stored query is a structural change (see
[Changing the definition](accept_changes.md)): a changed query is searched
again from the beginning; a removed one forgets its searched dates, and its
entries stay.

The Coronavirus Structural Task Force's queries are presets:
`tfvp.presets.covid()["queries"]` and `tfvp.presets.influenza()["queries"]`.
