# Configuration

The defaults search RCSB PDB, download the model and experimental data of
each entry and run the built-in validators. Each of the three stages can
be extended with your own class, without changing anything for the
defaults, and the three classes are built the same way:

| | Search | Download | Validate |
|---|---|---|---|
| You add | an attribute: a value stored for every entity or entry | a file type: files downloaded into each entry folder | a validator: a check run and recorded like the built-in ones |
| Base class | `tfvp.search.attributes.Attribute` | `tfvp.download.filetypes.FileType` | `tfvp.validate.base.Validator` |
| You write | `compute(...)`: one value per row | `download(...)`: the entry's files; `find(folder, entry_id)`: the files there | `run(...)`: a dict of findings |
| Its inputs | named by `compute`'s parameters | named by `download`'s parameters | named by `run`'s parameters |
| Its name | `name` | `name` | `name` |
| On its own | `Kind().compute(description=[...])`; [Search: attributes without a database](../guide/search.md#attributes-without-a-database) | `Model("cif").download(id="5rvt", folder="5rvt")`; [Download: on its own](../guide/download.md#on-its-own-files-of-particular-entries) | `ResolutionCheck().run(cif_path=...)`; [Validate: on its own](../guide/validate.md#on-its-own-particular-entries-and-your-own-models) |
| In a database | `Database(attributes=[...])`, kept in the definition | `Database(file_types=[...])`, kept in the definition | `db.validate(steps=[...])`, chosen per run |
| Several values | `many = True` | `many = True` | |
| Cannot work here | `missing_requirements()` | | `missing_requirements()` |
| Recreated from | `settings()` | `settings()` | |
| Runner | `tfvp.search.runner` | `tfvp.download.runner` | `tfvp.validate.runner` |
| Page | [Search: your own attributes](search.md) | [Download: your own file types](download.md) | [Validate: your own validators](validate.md) |

Each page has the same sections: the class, in a database, what its
method gets and returns, what else a class can set, how the database
runs it, where its results are used, and reopening. Using it without a
database is in the user guide, for built-in and your own classes alike
(`tfvp.run_entry` tries all three at once; see [Workflow: one entry,
without a database](../guide/workflow.md#one-entry-without-a-database)).

## How the stages fit together

The three stages pass data through the database and the entry folders,
and find it by name:

1. **Search** stores a row per entry in the `entry` table and a row per
   matched entity in the `entity` table. Each attribute is a column: of
   `entity` (entity-level, the default) or `entry` (`level = "entry"`).
   `db.entries()` shows the entry table, with entity-level attributes as
   lists. An attribute's `compute` can read other attributes and the
   entries' columns.
2. **Download** fills the parameters of each file type's `download` by
   name from the entry's row: its columns and attribute values. A field
   of a `UrlFile` template, such as `{id}` or `{kind}`, is one of them.
   The files go into the entry folder, and the `download` and `file`
   tables record them under the file type's name.
3. **Validate** fills the parameters of each validator's `run` by name: a
   fixed input (`entry_id`, `out_dir`, ...), another validator's result,
   `<name>_path` for a file the file type `name` finds in the entry
   folder, or any column of `db.entries()`, your attributes included.

So adding an attribute `kind` makes `{kind}` usable in folder names and
URLs and `kind` usable as a parameter of other attributes and of
validators, and adding a file type `assembly` makes `assembly_path` a
validator parameter that `update` downloads for. A name that could mean
two things (an attribute named like a validator) is warned about when
validation starts.

In each stage, what you write works on its own, a runner applies it
without a database (`tfvp.search.runner`, `tfvp.download.runner`,
`tfvp.validate.runner`), and the database only decides what is needed
and records the outcome. [How tfvp runs a
stage](../api/internals.md#how-tfvp-runs-a-stage) puts the three side by
side.

```{toctree}
:maxdepth: 1

search
download
validate
```
