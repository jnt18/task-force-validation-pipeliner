# Configuration

The defaults search RCSB PDB, download the model and experimental data of
each entry and run the built-in validation steps. Each of the three stages
can be extended with your own code, without changing anything for the
defaults:

| Stage | What you add | Page |
|---|---|---|
| Search | Attributes: values stored for every entity or entry, computed by your own class | [Search: your own attributes](search.md) |
| Download | File types: files from any URL, downloaded next to the entry's model | [Download: your own files](download.md) |
| Validate | Validation steps: your own checks, run and recorded like the built-in ones | [Validate: your own steps](validate.md) |

Attributes and file types are part of a database's definition: they are
stored in its file and come back with `tfvp.Database.open`. Validation
steps are chosen for each run (`db.validate(steps=[...])`).

## How the stages fit together

The three stages pass data through the database and the entry folders,
and find it by name:

1. **Search** stores a row per entry in the `entry` table and a row per
   matched entity in the `entity` table. Each attribute is a column: of
   `entity` (entity-level, the default) or `entry` (`level = "entry"`).
   `db.entries()` shows the entry table, with entity-level attributes as
   lists.
2. **Download** gives each file type the entry's row. A field of a
   `UrlFile` template, such as `{id}` or `{kind}`, is a column of that
   row. The files go into the entry folder, and the `file` table records
   them under the file type's name, their `kind`.
3. **Validate** fills the parameters of each step's `run` by name: a
   fixed input (`entry_id`, `out_dir`, ...), another step's result,
   `<kind>_path` for a file the file type `kind` finds in the entry
   folder, or any column of `db.entries()`, your attributes included.

So adding an attribute `kind` makes `{kind}` usable in folder names and
URLs and `kind` usable as a step parameter, and adding a file type
`assembly` makes `assembly_path` a step parameter that `update` downloads
for. A name that could mean two things (an attribute named like a step)
is warned about when validation starts.

Download and validate are built the same way: what you write (a file
type, a step) works on its own, a runner applies it to one entry
(`tfvp.download.runner`, `tfvp.validate.runner`), and the database only
decides what each entry needs and records the outcome. [How tfvp runs a
stage](../api/internals.md#how-tfvp-runs-a-stage) puts the two side by
side; search and attributes are in `tfvp.database.search`.

```{toctree}
:maxdepth: 1

search
download
validate
```
