# API reference

Every module, one page per package folder. Each page starts with the
folder's README (the same file you see when browsing the code): what the
modules are for and how they fit together. Then each module's classes
and functions, with their docstrings.

How to use `tfvp` is in the user guide and the [Database](../database/index.md),
[Validation](../validation/index.md) and [Configuration](../configuration/index.md)
sections; [Under the hood](internals.md) explains how a run works.

| Page | Folder | What it holds |
|---|---|---|
| [`tfvp`](tfvp.md) | `src/tfvp/` | What `import tfvp` gives, `run_entry`, the step names, presets, RCSB, the scheduler |
| [`tfvp.database`](database.md) | `src/tfvp/database/` | `Database` and the modules behind its methods; the SQLite file |
| [`tfvp.search`](search.md) | `src/tfvp/search/` | Attributes |
| [`tfvp.download`](download.md) | `src/tfvp/download/` | File types and downloading |
| [`tfvp.validate`](validate/index.md) | `src/tfvp/validate/` | Validators, their runner and workers, and the steps by kind |
| [The tests](tests/index.md) | `tests/` | What each test module covers |

```{toctree}
:maxdepth: 2
:hidden:

tfvp
database
search
download
validate/index
```
