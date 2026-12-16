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

The three fit together through names. An attribute's name is a column of
the `entry` or `entity` table and a field of a file type's URL template; a
file type's name is the `kind` in the `file` table and the parameter
`<kind>_path` through which a step receives the file.

```{toctree}
:maxdepth: 1

search
download
validate
```
