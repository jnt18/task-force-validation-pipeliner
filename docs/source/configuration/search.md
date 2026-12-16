# Search: your own attributes

`db.search` stores, for every entity (or entry) it finds, the values of
the database's attributes: columns of the `entity` and `entry` tables. Most
come from RCSB (`tfvp.attributes.RcsbAttribute`, see
[Attributes](../database/attributes.md)); an attribute of your own is a
class with a `compute` method.

`compute(records)` gets one dict per entity without a value yet, with its
`id`, `entry_id` and the values of the attributes defined before it, and
returns `{id: value}`. It runs for all new entities at once, so an
attribute fetching data from elsewhere can ask for many at a time.

```python
import tfvp
from rcsbapi.search import search_attributes as attrs
from tfvp.attributes import RcsbAttribute

class Kind:
    """Antibody or not, from the description RCSB gives each entity."""

    def compute(self, records):
        words = ("Fab", "heavy chain", "light chain")
        return {r["id"]: "antibody" if any(w in (r["description"] or "") for w in words) else "other"
                for r in records}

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

## What `compute` gets and returns

Any object with a `compute(records)` method that returns `{id: value}` is
an attribute. A class in a module of your own (`my_attributes.py`) is best:
the database can then recreate it when it is opened again (see
[Reopening](#reopening)).

- **Records.** `compute` gets one dict per entity, `{"id", "entry_id",
  <earlier attributes>}`, with its entry's entry-level values. For an
  entry-level attribute it gets one per entry, `{"id", <earlier
  attributes>}`, with the list of its entities' values of entity-level
  attributes. It is called only for those without a value yet, all at
  once, so an attribute fetching data from elsewhere can ask for many at a
  time.
- **Returns.** `{id: value}` for the records it was given. Return `None`
  for "no value": an ID left out is not marked done and is asked for again
  by the next search.
- **Order.** Attributes are computed in the order they are given; `kind`
  above sees `description` because it comes after it.
- **Level.** Set `level = "entry"` on the class for one value per entry
  (a column of the `entry` table); the default, `"entity"`, gives one per
  entity (a column of the `entity` table).
- **Several values.** Set `many = True` if `compute` returns a list per
  entity or entry; it is stored sorted and without duplicates.
- **Data from elsewhere.** Give `compute` a second argument, `context`:
  `context.cache` keeps fetched data in the database (`get(namespace,
  keys)`, `set(namespace, values)`), and `context.rcsb` is the database's
  RCSB client (`context.rcsb.attributes("entity", ids, {"name": path})`, or
  `context.rcsb.polymers(ids)` for polymer types and sequences).
- **Checking.** An optional `check(context)` method runs when the attribute
  is added and raises `ValueError` if it cannot work (a missing file, a
  service that does not answer).

## How `search` runs them

`db.search` does three things in turn:

1. **Select.** It searches RCSB with each query and stores what it finds:
   a row per entry in the `entry` table (ID, title, method, dates,
   version, EMDB IDs) and a row per matched entity in the `entity` table.
   A revised entry has its attribute values cleared, so they are computed
   again.
2. **Attributes.** It goes through the attributes in order. For each, the
   database selects the records without a value, with the values of the
   attributes before it, calls `compute` once with all of them, and stores
   the values in the attribute's column. The `attribute_done` table
   records which values are computed.
3. **Layout.** It gives each entry its folder from the
   [layout](../database/layout.md), moving folders whose name changed.

So values are computed once per entity or entry: for new ones, for those
of revised entries, and for all of them when an attribute is added or
changed, or one before it changed (it may use it). A query only stores the
entities it matches, so an attribute only sees those: a taxonomy query
never stores an antibody bound to a viral protein, so `Kind` above only
matters for queries that match whole complexes.

## Where the values are used

Every attribute is a column of `db.entries()` (an entity-level one as the
list of the entry's entities' values) and of `db.entities()`. From there
the values reach the other stages by name:

- **Folders.** `{kind}` in the [layout](../database/layout.md), as above.
- **Downloads.** `{kind}` in the URL template of [your own
  files](download.md), and the entry row a file type's `downloads` gets.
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
