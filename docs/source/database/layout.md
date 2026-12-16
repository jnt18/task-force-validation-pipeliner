---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.database.layout.*
---

# Layout (`layout`)

`layout` is a template for each entry's folder, relative to the
[data root](data_root.md). The default is `"{query}/{protein}/{entry}"`;
the Coronavirus Structural Task Force used `"pdb/{protein}/{query}/{entry}"`:

```python
db = tfvp.Database("influenza.sqlite", queries=queries, attributes=attributes,
                   layout="pdb/{protein}/{query}/{entry}")
# data/pdb/Neuraminidase/H3N2/9z45/
```

- **Fields.** Every [attribute](attributes.md), plus `entry` (the PDB ID),
  `query` (the query's name), `method` (e.g. `x-ray_diffraction`) and
  `year` (of release). A layout must contain `{entry}`, and a field that is
  not defined is an error when the database is defined, not when files are
  written.
- **Several values.** An entry's value is its entry-level value, or the
  sorted, unique values of its entities, joined with `-`: an entry with a
  hemagglutinin and a neuraminidase goes to
  `pdb/Hemagglutinin-Neuraminidase/H3N2/…`. The same goes for an entity
  matched by several queries.
- **Folder names** keep only letters, digits and `._+-`; other characters
  become `_` (`Nuclear export protein` → `Nuclear_export_protein`). An
  entry without a value gets `none`.
- **Nesting or not.** Fields can share one folder name:
  `"{query}_{protein}/{entry}"` gives `H3N2_Neuraminidase/9z45`, while
  `"{query}/{protein}/{entry}"` nests them. Python format syntax works, for
  example `"{entry[1:3]}/{entry}"` for the wwPDB's two-letter folders, or
  `"pdb/{protein}/{query}/{year}/{entry}"` to split by year.

`search()` (and `update()`) assigns each entry its folder after the search, before anything
is downloaded, so `db.entries()` shows where each entry will go. Changing
the layout of a database with folders is a structural change (see
[Changing the definition](accept_changes.md)); the folders are then moved
to the new layout by `db.layout()`, or the next `search()` or `update()`.

## Protein folders

With a folder named after the `protein` attribute (as in
`pdb/{protein}/{query}/{entry}`), each of those folders gets a README, the
reference sequences and a glycosylation table (see
[Protein folders](../guide/results/protein_folders.md)).
