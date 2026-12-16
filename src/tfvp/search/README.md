# `tfvp.search`

Attributes: what a database stores about each polymer entity (or entry),
such as its protein name, organism or a category of your own. Each
attribute is a column, and can name folders and be read by file types and
validators.

| Module | Contents |
|---|---|
| `base.py` | `Attribute`, the class to subclass; `Cache`; `services` (the RCSB client and cache an attribute gets without a database) |
| `runner.py` | Running attributes without a database: filling `compute`'s parameters, ordering attributes after those they read (`order`, `readers`), `compute_attribute` for many rows, `compute_attributes` for an entry |
| `rcsb_attribute.py` | `RcsbAttribute`: any field of RCSB's data API |
| `uniprot_match.py` | `UniProtMatch`: the UniProt protein each entity comes from, polyproteins split into their products (the default `protein`) |
| `fasta_match.py` | `FastaMatch`: the reference sequence each entity matches, from FASTA files |

An attribute's `compute` names what it reads (other attributes, the
entry's columns, `rcsb`, `cache`) and returns one value per row. The
database computes the rows that have no value yet
(`tfvp.database.search`); how attributes are saved in the definition and
recreated is in `tfvp.database.settings`.

Like `tfvp.download` and `tfvp.validate`: `base.py`, `runner.py`, then the
built-in classes.
