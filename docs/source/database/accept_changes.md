# Changing the definition (`accept_changes`)

The definition (queries, attributes, layout, data root, tools) is stored in the
database file. There are two ways to change it:

- **`tfvp.Database.open(path, ...)` adds** what you pass to the stored
  definition: a query or attribute under a new name is added (attributes
  after the stored ones), one under a stored name replaces it, and `layout`
  or `data_root` replace the stored ones. Nothing has to be repeated:

  ```python
  db = tfvp.Database.open("influenza.sqlite", queries={"H5N1": h5n1})
  ```

- **`tfvp.Database(path, ...)` replaces** the definition with the full one
  you give. That is how something is removed; `db.config()` returns the
  current definition as a dict to start from, and
  `tfvp.Database(**db.config())` defines the same database again.

Either way, the new definition is compared with the stored one:

- **Additions just apply:** a new query, a new attribute (computed for the
  existing entries on the next `search()` or `update()`), or the first data root.
- **Structural changes raise `SettingsChanged`**, listing them, unless
  `accept_changes=True` is passed:

  ```text
  tfvp.SettingsChanged: The definition changes what this database was built with:
    - the layout changed from 'pdb/{protein}/{query}/{entry}' to '{query}/{protein}/{entry}' (folders will move)
  Undo the changes, or pass accept_changes=True to apply them.
  ```

| Change | With `accept_changes=True` |
|---|---|
| A query changed | Its searched dates are reset; it is searched again from the beginning |
| A query removed | Its searched dates are forgotten; its entries stay (`db.remove(queries=name)` removes them too; see [Queries](queries.md#removing-a-query-and-what-it-found)) |
| An attribute changed, removed or moved | It and the attributes after it are computed again (they may use it); a removed one's column is dropped |
| The layout changed | The entry folders move to the new layout (`db.layout()`, or the next `search()` or `update()`) |
| The data root changed | The folders are not moved; move them yourself |
| A tool's version or commands changed, or a tool removed | The licensed steps concerned are redone, or no longer run (see [Licensed programs](tools.md)) |

Run options are not part of the definition: file types, validation steps
and step options are arguments of each `download()`, `validate()` or `update()`, so adding a step later
needs no change at all (see [Search, download, validate](../guide/workflow.md)).
