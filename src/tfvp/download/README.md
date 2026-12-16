# `tfvp.download`

File types: where an entry's files come from and where they are in its
folder. Validators read a file type's files as `<name>_path`.

| Module | Contents |
|---|---|
| `base.py` | `FileType`, the class to subclass: `download` (fetch an entry's files) and `find` (the files in a folder); `default_fetch` |
| `filetypes.py` | The built-in types: `Model` (`cif`, `pdb`), `StructureFactors` (`sf_cif`), `Mtz`, `EmdbMap`, `EmdbHeader`, `UrlFile`; `BUILT_IN` and `find_files` |
| `runner.py` | Running file types without a database: `Fetch` (downloads one URL, once per run), `download_type` for one type, `download_entry` for an entry, `SharedDownloader` for many entries |
| `downloader.py` | `Downloader`: asynchronous HTTP with a connection limit, retries and `.part` files |

A file type's `download` names what it reads (the entry's columns and
attributes, `fetch`, `folder`) and returns its files. The database decides
which types an entry needs and records each file (`tfvp.database.files`);
`tfvp.database.tasks` runs one download task per entry and type.

The same layers as the other stages:

| | Search | Download | Validate |
|---|---|---|---|
| What you write | `base.Attribute`: `compute` | `base.FileType`: `download`, `find` | `base.Validator`: `run` |
| On its own | `attribute.compute(id=[...])` | `file_type.download(id=..., folder=...)` | `step.run(cif_path=...)` |
| One unit of work | `runner.compute_attribute` | `runner.download_type` | `runner.validate_step` |
| One entry | `runner.compute_attributes` | `runner.download_entry` | `runner.validate_entry` |
| Many entries | one `compute` call for all rows | the task pool, threads sharing one `Downloader` | the task pool, worker processes |
