# Existing data (`read_existing`)

A [data root](data_root.md) can already hold entry folders when a database
meets it:

- the folders of a database whose file was lost, or was never saved;
- the task force's repository, with its results;
- files downloaded with another tool, or your own models (see
  [the example below](#example-your-own-models)).

When a database is created with such a data root, or given one it did not
have, it lists what it can read from the folders and asks whether to read
it in. `read_existing` decides:

| `read_existing` | |
|---|---|
| `None` (default) | List what the data root holds and ask, if the data root is new to the database |
| `True` | Read without asking; with `Database.open`, also reads folders added to the data root since |
| `False` | Leave the folders |

Where no one can answer, in a script run without a terminal, the default
stops with an error asking for `True` or `False`.

## Example: a lost database file

The quickstart's first example keeps its database in memory, so when
Python exits only the folders in `checks` remain:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

entry_id = attrs.rcsb_entry_container_identifiers.entry_id
queries = {"mine": entry_id.in_(["5rvt", "5rvu"])}
db = tfvp.Database(queries=queries, data_root="checks")
db.update(steps=["reduce", "clashscore", "cablam"], start="beginning")
```

A new database over the same folders reads them back, without validating
anything again:

```python
db = tfvp.Database("checks.sqlite", queries=queries, data_root="checks")
```

```text
Creating new database at /…/checks.sqlite
The data root /…/checks holds what this database does not have yet:
  2 entry folders: 2 follow the layout '{query}/{protein}/{entry}'
  queries from the folders: mine 2
  2 look like PDB IDs and are looked up at RCSB; the others and any RCSB does not know are read as local files (metadata from the model file)
  files: cif 2, pdb 2
  results in validation_summary.json: cablam 2, clashscore 2, reduce 2
Nothing in the data root is changed; entry folders read in keep their place.
Read them into the database? [y/N] y
```

```python
db.validate(steps=["reduce", "clashscore", "cablam"])
```

```text
{'validated': 0, 'errors': 0, 'up_to_date': 2, 'waiting_for_files': 0, 'files_deleted': 0}
```

## Example: the task force's repository

The [Coronavirus Structural Task Force's repository](https://github.com/thorn-lab/coronavirus_structural_task_force)
kept its structures and validation results in `pdb/{protein}/{organism}/{entry}`.
With the [COVID preset](../guide/quickstart.md#11-presets), whose layout and
query names match it, a database reads that tree, here a clone of the
repository as it was before `pdb/` was removed:

```python
db = tfvp.Database("covid.sqlite", **tfvp.presets.covid(), data_root="coronavirus_structural_task_force")
```

```text
The data root /…/coronavirus_structural_task_force holds what this database does not have yet:
  3436 entry folders: 3436 follow the layout 'pdb/{protein}/{query}/{entry}'
  queries from the folders: SARS-CoV-2 3027, SARS-CoV 282
  folder names that are no query of this database, kept as labels: ACE2 65, Cathepsin_L 38, TCP2 18, Beta-2 microglobulin 6
  3436 look like PDB IDs and are looked up at RCSB; the others and any RCSB does not know are read as local files (metadata from the model file)
  files: pdb 3447, cif 3438, mtz 2190, sf_cif 2183
  results read from program output files: phenix_cablam 3340, phenix_charts 3340, phenix_clashscore 3340, phenix_reduce 3340, phenix_molprobity 3207, pdb_redo 2171, phenix_xtriage 2148, ccpem_em_map_fit 315
Nothing in the data root is changed; entry folders read in keep their place.
Read them into the database? [y/N]
```

The repository has no `validation_summary.json`, so the results come from
the programs' output files where the task force kept them. The human
interaction partners (ACE2, ...) were sorted by protein, not by organism,
so their folder names become labels. Then search once from the beginning,
which links the entries to the queries that find them, and continue with
`update` as usual.

## Example: your own models

To validate models you already have in a database, your own or files
downloaded elsewhere, put each in a folder of its own, named like the model, and make
that folder the data root of a database. For example, the deposited 5rvt
and a model of your own (here 5rvu, renamed):

```python
from pathlib import Path

import requests

for folder, entry in {"5rvt": "5rvt", "nsp3_refined": "5rvu"}.items():
    Path("my_models", folder).mkdir(parents=True, exist_ok=True)
    text = requests.get(f"https://files.rcsb.org/download/{entry}.cif").text
    Path("my_models", folder, f"{folder}.cif").write_text(text)
```

```text
my_models/
├── 5rvt/          5rvt.cif
└── nsp3_refined/  nsp3_refined.cif
```

```python
import tfvp

db = tfvp.Database("my_models.sqlite", data_root="my_models", layout="{entry}", attributes=[], read_existing=True)
```

```text
The data root /…/my_models holds what this database does not have yet:
  2 entry folders: 2 follow the layout '{entry}'
  1 look like PDB IDs and are looked up at RCSB; the others and any RCSB does not know are read as local files (metadata from the model file)
  files: cif 2
Nothing in the data root is changed; entry folders read in keep their place.
```

`read_existing=True` reads the folders: each becomes an entry, named after
its folder. `5rvt` is an RCSB entry, so its metadata comes from RCSB;
`nsp3_refined` is not, so it is a local entry, described by its model
file and never downloaded. Without `read_existing=True` the database lists
the folders and asks first (see the top of this page).
The database needs no queries. Then validate:

```python
db.validate(steps=["reduce", "clashscore", "cablam"])
db.metrics(["clashscore.clashscore", "cablam.outliers_percent"])
```

```text
             id  clashscore.clashscore  cablam.outliers_percent
0          5rvt               1.888931                 0.609756
1  nsp3_refined               2.808989                 0.609756
```

This takes about half a minute. Each folder now also holds `validation/`
with the tools' output and a `README.md`. To validate a model added later,
put it in a new folder and open the database with `read_existing=True`:
only the new folder is read, and only it is validated:

```python
Path("my_models/nsp3_refined_v2").mkdir()
Path("my_models/nsp3_refined_v2/nsp3_refined_v2.cif").write_text(Path("my_models/nsp3_refined/nsp3_refined.cif").read_text())

db = tfvp.Database.open("my_models.sqlite", read_existing=True)
db.validate(steps=["reduce", "clashscore", "cablam"])
```

```text
The data root /…/my_models holds what this database does not have yet:
  1 entry folders: 1 follow the layout '{entry}'
  0 look like PDB IDs and are looked up at RCSB; the others are read as local files (metadata from the model file)
  files: cif 1
Nothing in the data root is changed; entry folders read in keep their place.
{'validated': 1, 'errors': 0, 'up_to_date': 2, 'waiting_for_files': 0, 'files_deleted': 0, 'protein_folders': 0}
```

A model replaced in its folder is not noticed; pass `force=True` with that
entry (`entries=["nsp3_refined"]`) to validate it again.

## What is read

- **Entries.** Every folder holding a model file (`.cif` or `.pdb`) is an
  entry. Where the folder path follows the [layout](layout.md), the
  layout's fields give the entry ID, its query and attribute values: with
  `pdb/{protein}/{query}/{entry}`, `pdb/nsp3/SARS-CoV-2/5rvt/` is 5rvt,
  found by the query `SARS-CoV-2`. A folder name in the place of `{query}`
  that is no query of the database is kept as a label: it is listed in
  `queries` and keeps the entry's folder, but nothing is searched for it,
  and `db.remove(queries=[label])` removes it. Other folders are read if
  their models have one name, which is the entry ID. A folder holding models
  of several entries, or a model directly in the data root, is left out,
  with the reason.
- **Metadata.** IDs RCSB knows get RCSB's metadata and attributes, as
  entries found by a search do. The others are local entries: title,
  method, version and polymer entities come from the model file, attribute
  values from the folder names (where the layout has them). Local entries
  are never downloaded, and a search that finds one makes it an RCSB entry.
- **Files.** The files in the folder, with the revision they belong to,
  from the mmCIF's revision history. Files of an older model (an older
  major version than RCSB's; see [Validate](../guide/validate.md#what-runs-again-and-what-does-not))
  are downloaded again when needed, and their results redone.
- **Results.** Each step's result from `validation/validation_summary.json`,
  or, for steps that can read their program's output files, from those:
  the Phenix steps, CCP-EM's map fit, Privateer and PDB-REDO, also where the
  task force's repository kept them (`validation/molprobity/`,
  `validation/Xtriage_output.log`, `validation/ccpem-validation/`) in
  folders without a summary. Results read from output files are kept until
  the entry's model is revised, whatever program version made them.

Entry folders read in stay where they are: `layout()` does not move them,
even if the layout would name them differently. Entries already in the
database are only checked for files and results it has not recorded.

Not read: the history of runs, the RMSD pairs between entries (the next
`rmsd` run computes them), and the dates each query was searched, which is
why a database read this way searches once from `"beginning"`.
`db.remove(entries=[...])` removes entries read in by mistake.
