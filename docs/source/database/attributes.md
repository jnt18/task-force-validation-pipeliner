---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.attributes.*
---

# Attributes (`attributes`)

Attributes are what the database stores about each polymer entity (or
entry) beyond what `tfvp` itself needs, and what names the folders. Each is
a column: of the `entity` table for an entity-level attribute, of the
`entry` table for an entry-level one. `attributes` is a dict of
`{name: attribute}`; the default is `{"protein": UniProtMatch()}`.

```python
from tfvp.attributes import FastaMatch, RcsbAttribute
from tfvp.presets import FASTA_DIR

attributes = {
    "protein": FastaMatch([FASTA_DIR / "H3N2.fasta"]),
    "gene": RcsbAttribute("uniprots.rcsb_uniprot_protein.gene.name.value"),
    "source_gene": RcsbAttribute("rcsb_entity_source_organism.rcsb_gene_name.value"),
    "common_names": RcsbAttribute("rcsb_polymer_entity.rcsb_macromolecular_names_combined.name"),
    "scientific_name": RcsbAttribute("rcsb_entity_source_organism.scientific_name"),
    "chains": RcsbAttribute("rcsb_polymer_entity_container_identifiers.auth_asym_ids"),
}
```

- **Names** must be Python identifiers and not one of the fixed columns
  (`id`, `title`, `method`, `version`, `path`, ...) or layout fields
  (`entry`, `query`, `method`, `year`). They appear as columns of
  `db.entries()` and as fields of the [layout](layout.md).
- **Always stored, without an attribute:** each entry's `title`, `method`,
  `release_date`, `revision_date` and `version` (major and minor revision,
  e.g. `3.4`), and the deposited resolution, R-work and R-free as the
  metrics `deposited.resolution`, `deposited.r_work` and `deposited.r_free`.
- **Values** are a number or text, or a list for an attribute with several
  values per entity (stored as JSON).

The Coronavirus Structural Task Force recorded these fields; in `tfvp` they
are:

| Task force field | RCSB path | In `tfvp` |
|---|---|---|
| `version_1`, `version_2` | `rcsb_accession_info.major_revision`, `minor_revision` | `version` of every entry |
| `exp_method` | `exptl.method` | `method` of every entry |
| `resolution` | `rcsb_entry_info.resolution_combined` | metric `deposited.resolution` |
| `title` | `struct.title` | `title` of every entry |
| `gene_1` | `uniprots.rcsb_uniprot_protein.gene.name.value` | `RcsbAttribute`, above as `gene` |
| `gene_2` | `rcsb_entity_source_organism.rcsb_gene_name.value` | `RcsbAttribute`, above as `source_gene` |
| `common_names` | `rcsb_polymer_entity.rcsb_macromolecular_names_combined.name` | `RcsbAttribute`, above |
| `scientific_name` | `rcsb_entity_source_organism.scientific_name` | `RcsbAttribute`, above |
| `relevant_chains` | `rcsb_id` (entity number as chain letter) | the matched entities are the `entity` table; their author chain IDs are the `chains` attribute above |

## Built-in attribute classes

### `UniProtMatch()`: the UniProt protein

The default `protein`. It names each entity after the UniProt protein it
comes from and needs no setup:
- RCSB records which UniProt entry each entity comes from and which of its
  residues it covers; only the UniProt entries the database's entities point
  to are downloaded, once, and kept in the database (`cache` table).
- Polyproteins and other proteins cut into pieces are split into their
  mature products: the SARS-CoV-2 main protease is "3C-like proteinase
  nsp5", not "Replicase polyprotein 1ab". A fused construct gets both names.
- Other proteins get UniProt's protein name, for example
  "Angiotensin-converting enzyme 2"; other polymers their polymer type
  (`rna`, `dna`). Entities RCSB has not mapped (yet) are aligned with the
  UniProt entries the database already knows.

Options: `unmatched="not_assigned"` names entities that match nothing, such
as antibodies (`""` leaves them out of folder names);
`rename={"3C-like proteinase nsp5": "mpro"}` uses your own names;
`min_identity=0.5` is the identity needed when aligning unmapped entities.

### `FastaMatch(paths)`: your reference sequences

Names each entity after the reference sequence it matches best in FASTA
files (one record per protein), with RCSB's sequence search, as the task
force did. The task force's files for SARS-CoV, SARS-CoV-2 and H3N2 ship
with `tfvp` in `tfvp.presets.FASTA_DIR`. Entities with no hit get the name
whose hits overlap most with theirs; other polymers their polymer type.
Options: `evalue` (the search's cutoff, default 1) and `workers`
(concurrent searches, default 10). Which sequences matched each entity is
kept in the database, for the `sequence` validation step.

### `RcsbAttribute(path)`: any field of RCSB's data API

The values come from RCSB's Data API through rcsb-api's `DataQuery`
([Data API quickstart](https://rcsbapi.readthedocs.io/en/latest/data_api/quickstart.html),
[query construction](https://rcsbapi.readthedocs.io/en/latest/data_api/query_construction.html)).
Its fields differ from the search fields of [queries](queries.md); they are
listed at <https://data.rcsb.org/data-attributes.html>.
The path says where the values are stored: a path from a polymer entity
(`rcsb_entity_source_organism.scientific_name`) gives one value per
entity, a path to an entry field (`rcsb_entry_info.resolution_combined`, or
from the entity, `entry.rcsb_entry_info.resolution_combined`) one value per
entry. A path through a list in RCSB's schema gives a list.

rcsb-api checks the path when the attribute is created, without a request,
so a mistake shows before the database sees it; a path that is too short
gets the full ones suggested. To look paths up first:

```python
from tfvp.rcsb import find_paths

find_paths("scientific_name")
# ['rcsb_entity_host_organism.scientific_name', 'rcsb_entity_source_organism.scientific_name', ...]
RcsbAttribute("rcsb_entity_source_organism.scientific_name").level   # 'entity'
RcsbAttribute("rcsb_entry_info.resolution_combined").level           # 'entry'
```

`find_paths` wraps rcsb-api's `DataSchema`, whose other
[helpful methods](https://rcsbapi.readthedocs.io/en/latest/data_api/query_construction.html#helpful-methods)
explore the schema further, for example `DataSchema().find_field_names("scientific_name")`.
rcsb-api's [GraphiQL editor link](https://rcsbapi.readthedocs.io/en/latest/data_api/query_construction.html#get-editor-link)
shows a field's values for an entry before you add it.

## Your own attribute classes

Any object with a `compute(records)` method that returns `{id: value}` is
an attribute. Attributes are computed in the order they are defined, and
each record carries the values of the attributes before it, so a rule can
build on what is stored:

```python
# my_attributes.py
class Antibody:
    def compute(self, records):
        return {r["id"]: "antibody" if "Fab" in (r["description"] or "") else "other" for r in records}
```

```python
from my_attributes import Antibody

attributes = {"description": RcsbAttribute("rcsb_polymer_entity.pdbx_description"),
              "kind": Antibody()}
```

- **Records.** `compute` gets one dict per entity, `{"id", "entry_id",
  <earlier attributes>}`, with its entry's entry-level values; for an
  entry-level attribute one per entry, `{"id", <earlier attributes>}`, with
  the list of its entities' values. It is called only for those without a
  value yet.
- **Level and shape.** Set `level = "entry"` for an entry-level attribute
  (default `"entity"`) and `many = True` if it returns a list per entity or
  entry.
- **Data from elsewhere.** Give `compute` a second argument, `context`:
  `context.cache` keeps fetched data in the database (`get(namespace,
  keys)`, `set(namespace, values)`), and `context.rcsb` is the database's
  RCSB client (`context.rcsb.attributes("entity", ids, {"name": path})`, or
  `context.rcsb.polymers(ids)` for polymer types and sequences).
- **Checking.** An optional `check(context)` method runs when the attribute
  is added and raises `ValueError` if it cannot work.
- **Reopening.** The database records the class's import path and the
  arguments from its `settings()` method (a dict), and `Database.open`
  recreates it, as long as the module can be imported. A class defined in a
  notebook cell cannot be; pass it again when opening,
  `tfvp.Database.open("influenza.sqlite", attributes={"kind": Antibody()})`.

## When values are computed

Once per entity or entry: for new ones, for those of revised entries, and
for all of them when an attribute is added or changed, or one before it
changed (it may use it). A query only stores the entities it matches, so an
attribute only sees those: a taxonomy query never stores an antibody bound
to a viral protein, so `Antibody` above only matters for queries that match
whole complexes.
