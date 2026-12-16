---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database
  - tfvp.Database.open
---

# Defining a database

Everything in `tfvp` goes through one object, `tfvp.Database`. Its arguments
define what the database holds and where it puts it; `search()`,
`download()` and `validate()` then fill it, or `update()` all three at once:

```python
import tfvp

db = tfvp.Database("influenza.sqlite", queries=queries, attributes=attributes,
                   layout="pdb/{protein}/{query}/{entry}", data_root="data")
db.update(steps=tfvp.steps.GEOMETRY, start="beginning")
```

The arguments are stored in the database file, so later sessions only need
`tfvp.Database.open("influenza.sqlite")`. One page per argument says what
it means and what to put there:

| Argument | Default | Page |
|---|---|---|
| `database_path` | `None` (in memory) | [The database file](database_path.md): where everything is stored, and how |
| `queries` | `{}` | [Queries](queries.md): which structures belong in the database |
| `data_root` | `None` | [Data root](data_root.md): where the files and validation results go |
| `attributes` | `[UniProtMatch()]` (named `protein`) | [Attributes](attributes.md): what is stored about each entity or entry |
| `layout` | `"{query}/{protein}/{entry}"` | [Layout](layout.md): the folder of each entry |
| `tools` | `{}` | [Licensed programs](tools.md): where Phenix and other licensed programs are installed, for the licensed steps |
| `read_existing` | `None` (ask) | [Existing data](read_existing.md): reading entry folders already in the data root |
| `accept_changes` | `False` | [Changing the definition](accept_changes.md): adding, changing and removing what is stored |

