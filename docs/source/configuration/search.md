# Search: your own attributes

`db.search` stores, for every entity (or entry) it finds, the values of
the database's **attributes**: columns of the `entity` and `entry` tables.
Most come from RCSB (`tfvp.search.attributes.RcsbAttribute`, see
[Attributes](../database/attributes.md)). An attribute of your own
subclasses `tfvp.search.attributes.Attribute`, with a `name` and a
`compute` method whose parameters name what it reads, here `description`,
another attribute:

```python
from tfvp.search.attributes import Attribute, RcsbAttribute

class Kind(Attribute):
    """Antibody or not, from the description RCSB gives each entity."""
    name = "kind"

    def compute(self, description: list) -> list:
        words = ("Fab", "heavy chain", "light chain")
        return ["antibody" if any(w in (d or "") for w in words) else "other" for d in description]
```

Each parameter gets a list, one value per entity being computed, and
`compute` returns one value per entity, in the same order. It runs for
all new entities at once, so an attribute fetching data from elsewhere can
ask for many at a time.

## On its own

An attribute needs no database: call `compute` with lists, as the
database would. This is how to test it while writing it.

```python
Kind().compute(description=["CC12.1 light chain", "Spike protein S1"])
```

```text
['antibody', 'other']
```

The built-in attributes take `id`, and make their own RCSB client when no
database gives them one. `RcsbAttribute` takes its name first, then the
RCSB path:

```python
RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description").compute(id=["6xc2_1", "6xc2_2"])
```

```text
['Spike protein S1', 'CC12.1 light chain']
```

`tfvp.search.runner.compute_attributes` computes several attributes for
an entry straight from RCSB, each after the ones it reads: a quick way to
try attributes on real data. It gives the entry's values, an
entity-level attribute as the sorted values of its entities (as file
types and validators read it), and under `entities` each entity's values.
Unlike a search it computes every polymer entity of the entry, not only
those a query matches. A list of IDs gives these by entry ID.

```python
import pandas as pd
from tfvp.search.runner import compute_attributes

found = compute_attributes([RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description"), Kind()],
                           "6XC2")
print(found["kind"])
pd.DataFrame.from_dict(found["entities"], orient="index")
```

```text
['antibody', 'other']
               description      kind
6xc2_1    Spike protein S1     other
6xc2_2  CC12.1 light chain  antibody
6xc2_3  CC12.1 heavy chain  antibody
```

## In a database

Passed in `attributes`, it is computed for every entity a search stores,
and its values are a column, named after the attribute, like the built-in
ones:

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

db = tfvp.Database(
    queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["7KR0", "6XC2"])},
    attributes=[RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description"), Kind()],
    layout="{kind}/{entry}")
db.search(start="beginning")
db.entities()
```

```text
       id entry_id queries               description      kind
0  6xc2_1     6xc2  [mine]          Spike protein S1     other
1  6xc2_2     6xc2  [mine]        CC12.1 light chain  antibody
2  6xc2_3     6xc2  [mine]        CC12.1 heavy chain  antibody
3  7kr0_1     7kr0  [mine]  Non-structural protein 3     other
```

## What `compute` gets and returns

`tfvp.search.runner` fills each parameter of `compute` by its name, with
a list of one value per entity (or entry) being computed:

| Parameter name | Value |
|---|---|
| `id` | The entity's ID (`6xc2_2`), or the entry's for an entry-level attribute |
| `entry_id` | The entry's ID |
| A column of `db.entries()` | The entry's value: `title`, `method`, `release_date`, `revision_date`, `version`, `queries`, `emdb_ids`, `superseded_by` |
| Another attribute's name | Its value. An entity gets its own value of an entity-level attribute and its entry's value of an entry-level one; an entry gets the sorted unique values of its entities for an entity-level one |

Two parameters are services, not lists:

| Parameter name | Value |
|---|---|
| `rcsb` | The database's RCSB client: `rcsb.attributes("entity", id, {"name": path})`, or `rcsb.polymers(id)` for polymer types and sequences |
| `cache` | Data fetched from elsewhere, kept in the database: `get(namespace, keys)`, `set(namespace, values)`. Without a database, pass your own or a `tfvp.search.runner.MemoryCache()` |

`compute` returns a list with one value per row, in order; `None` is "no
value". A parameter name the database cannot give is a `ValueError` when
the database is made, so a typo shows at once.

## Writing your own

| On the class | Meaning |
|---|---|
| `name` | The attribute's name: its column, `{name}` in the layout and URL templates, and the parameter other attributes and validators read it through. A Python identifier. Set it on the class, or take it as the first argument when it varies, as `RcsbAttribute` does |
| `level` | `"entity"` (the default): one value per entity, a column of the `entity` table; `"entry"`: one per entry, a column of the `entry` table |
| `many` | `True` if `compute` returns a list per row; stored sorted and without duplicates |
| `settings()` | The arguments that recreate the attribute (see [Reopening](#reopening)) |
| `missing_requirements()` | Why the attribute cannot work here (a missing file, a service that does not answer), or `None`; asked when the attribute is added, which the database then refuses. It may take `rcsb` and `cache` |

- **Order.** An attribute is computed after the attributes it reads,
  whatever order they are given in; `kind` above is computed after
  `description`. Attributes that read each other in a circle are an error.

## How the database runs them

`db.search` (and the search part of `db.update`) does three things in
turn:

1. **Select.** It searches RCSB with each query and stores what it finds:
   a row per entry in the `entry` table (ID, title, method, dates,
   version, EMDB IDs) and a row per matched entity in the `entity` table.
   A revised entry has its attribute values cleared, so they are computed
   again.
2. **Compute** (`compute_attribute` for each attribute, in
   `tfvp.search.runner.order`). The database selects the rows without a
   value, with the columns and attribute values `compute` names, and calls
   `compute` once with all of them.
3. **Record** (database only). The values go into the attribute's column;
   the `attribute_done` table records which rows are computed. Then each
   entry gets its folder from the [layout](../database/layout.md).

So values are computed once per entity or entry: for new ones, for those
of revised entries, and for all of them when an attribute is added or
changed, or one it reads (directly or through others) changed. A query
only stores the entities it matches, so an attribute only sees those: a
taxonomy query never stores an antibody bound to a viral protein, so
`Kind` above only matters for queries that match whole complexes.

## Where the results are used

Every attribute is a column of `db.entries()` (an entity-level one as the
list of the entry's entities' values) and of `db.entities()`. From there
the values reach the other stages by name:

- **Folders.** `{kind}` in the [layout](../database/layout.md), as above.
- **Other attributes.** An attribute whose `compute` has a parameter
  named `kind` gets its values.
- **Downloads.** `{kind}` in a `UrlFile` template, and the entry row a
  file type's `download` takes by name ([your own file types](download.md)).
- **Validation.** A validator whose `run` has a parameter named `kind`
  gets the entry's value ([your own validators](validate.md)).

## Reopening

The database stores an attribute as its import path and the arguments its
`settings()` method returns (a dict), and `tfvp.Database.open` recreates
it, as long as the module can be imported. A class defined in a notebook
cell cannot be: pass it again when opening,
`tfvp.Database.open(path, attributes=[Kind()])`. Adding, changing
or removing an attribute is a change to the definition, which
`accept_changes=True` confirms.
