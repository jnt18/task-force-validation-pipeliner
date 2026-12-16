# Search: your own attributes

`db.search` stores, for every entity (or entry) it finds, the values of
the database's attributes: columns of the `entity` and `entry` tables. Most
come from RCSB (`tfvp.search.attributes.RcsbAttribute`, see
[Attributes](../database/attributes.md)); an attribute of your own is a
class with a `compute` method.

`compute` names what it reads, as a validation step's `run` does: here
`description`, another attribute. Each parameter gets a list, one value
per entity being computed, and `compute` returns one value per entity, in
the same order. It runs for all new entities at once, so an attribute
fetching data from elsewhere can ask for many at a time.

```python
import tfvp
from rcsbapi.search import search_attributes as attrs
from tfvp.search.attributes import RcsbAttribute

class Kind:
    """Antibody or not, from the description RCSB gives each entity."""

    def compute(self, description: list) -> list:
        words = ("Fab", "heavy chain", "light chain")
        return ["antibody" if any(w in (d or "") for w in words) else "other" for d in description]

db = tfvp.Database(
    queries={"mine": attrs.rcsb_entry_container_identifiers.entry_id.in_(["7KR0", "6XC2"])},
    attributes={"description": RcsbAttribute("rcsb_polymer_entity.pdbx_description"), "kind": Kind()},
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

## On its own

An attribute needs no database: call `compute` with lists, as the
database would.

```python
Kind().compute(description=["CC12.1 light chain", "Spike protein S1"])
```

```text
['antibody', 'other']
```

The built-in attributes take `id`, and make their own RCSB client when no
database gives them one:

```python
RcsbAttribute("rcsb_polymer_entity.pdbx_description").compute(id=["6xc2_1", "6xc2_2"])
```

```text
['Spike protein S1', 'CC12.1 light chain']
```

`tfvp.search.runner.compute_attributes` computes several attributes for
some entries straight from RCSB, each after the ones it reads, and gives
the rows a search would store: a quick way to try attributes on real data
before they go into a database. Unlike a search it computes every polymer
entity of the entries, not only those a query matches.

```python
import pandas as pd
from tfvp.search.runner import compute_attributes

found = compute_attributes(
    {"description": RcsbAttribute("rcsb_polymer_entity.pdbx_description"), "kind": Kind()}, ["6XC2"])
pd.DataFrame(found["entities"])[["id", "description", "kind"]]
```

```text
       id         description      kind
0  6xc2_1    Spike protein S1     other
1  6xc2_2  CC12.1 light chain  antibody
2  6xc2_3  CC12.1 heavy chain  antibody
```

## What `compute` gets and returns

Any object with a `compute` method is an attribute. A class in a module of
your own (`my_attributes.py`) is best: the database can then recreate it
when it is opened again (see [Reopening](#reopening)).

- **Parameters.** Each parameter of `compute` is filled by its name, with
  a list of one value per entity (or entry) being computed:

  | Name | Value |
  |---|---|
  | `id` | The entity's ID (`6xc2_2`), or the entry's for an entry-level attribute |
  | `entry_id` | The entry's ID |
  | a column of `db.entries()` | The entry's value: `title`, `method`, `release_date`, `revision_date`, `version`, `queries`, `emdb_ids`, `superseded_by` |
  | another attribute | Its value. An entity gets its own value of an entity-level attribute and its entry's value of an entry-level one; an entry gets the sorted unique values of its entities for an entity-level one |

  A name the database cannot give is an error when the database is
  made, so a typo shows at once.
- **Services.** Two parameters are no lists: `rcsb`, the database's RCSB
  client (`rcsb.attributes("entity", id, {"name": path})`, or
  `rcsb.polymers(id)` for polymer types and sequences), and `cache`, which
  keeps data fetched from elsewhere in the database (`get(namespace,
  keys)`, `set(namespace, values)`). Without a database, give `compute`
  your own, or a `tfvp.search.runner.MemoryCache()`.
- **Returns.** A list with one value per row, in order. Return `None` for
  "no value".
- **Order.** An attribute is computed after the attributes it reads,
  whatever order they are given in; `kind` above is computed after
  `description`. Attributes that read each other in a circle are an error.
- **Level.** Set `level = "entry"` on the class for one value per entry
  (a column of the `entry` table); the default, `"entity"`, gives one per
  entity (a column of the `entity` table).
- **Several values.** Set `many = True` if `compute` returns a list per
  entity or entry; it is stored sorted and without duplicates.
- **Checking.** An optional `check` method runs when the attribute is
  added and raises `ValueError` if it cannot work (a missing file, a
  service that does not answer). It may take `rcsb` and `cache`, like
  `compute`.

## How `search` runs them

`db.search` does three things in turn:

1. **Select.** It searches RCSB with each query and stores what it finds:
   a row per entry in the `entry` table (ID, title, method, dates,
   version, EMDB IDs) and a row per matched entity in the `entity` table.
   A revised entry has its attribute values cleared, so they are computed
   again.
2. **Attributes.** It goes through the attributes, each after those it
   reads (`tfvp.search.runner.order`). For each, the database selects the
   rows without a value, with the columns and attribute values `compute`
   names, and `tfvp.search.runner.compute_attribute` calls `compute` once
   with all of them; the database stores the values in the attribute's
   column. The `attribute_done` table records which values are computed.
3. **Layout.** It gives each entry its folder from the
   [layout](../database/layout.md), moving folders whose name changed.

So values are computed once per entity or entry: for new ones, for those
of revised entries, and for all of them when an attribute is added or
changed, or one it reads (directly or through others) changed. A query
only stores the entities it matches, so an attribute only sees those: a
taxonomy query never stores an antibody bound to a viral protein, so
`Kind` above only matters for queries that match whole complexes.

## Where the values are used

Every attribute is a column of `db.entries()` (an entity-level one as the
list of the entry's entities' values) and of `db.entities()`. From there
the values reach the other stages by name:

- **Folders.** `{kind}` in the [layout](../database/layout.md), as above.
- **Other attributes.** An attribute whose `compute` has a parameter
  named `kind` gets its values.
- **Downloads.** `{kind}` in the URL template of [your own
  files](download.md), and the entry row a file type's `plan` gets.
- **Validation.** A step whose `run` has a parameter named `kind` gets the
  entry's value ([your own steps](validate.md)). This works for every
  column of `db.entries()`: `title`, `queries`, `emdb_ids`, ...

## Reopening

The database stores an attribute as its import path and the arguments its
`settings()` method returns (a dict), and `tfvp.Database.open` recreates
it, as long as the module can be imported. A class defined in a notebook
cell cannot be: pass it again when opening,
`tfvp.Database.open(path, attributes={"kind": Kind()})`. Adding, changing
or removing an attribute is a change to the definition, which
`accept_changes=True` confirms.
