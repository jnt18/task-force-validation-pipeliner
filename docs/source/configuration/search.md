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

- **Order.** Attributes are computed in the order they are given; `kind`
  sees `description` because it comes after it.
- **Level.** `level = "entry"` on the class gives one value per entry
  (a column of the `entry` table); an entry's record then holds the list
  of its entities' values of entity-level attributes.
- **Several values.** `many = True` stores a list per entity.
- **Data from elsewhere.** A `compute(records, context)` that also takes
  `context` gets the database's RCSB client and a cache in the database,
  so data is fetched once.
- **Reopening.** The database stores an attribute as its import path and
  the arguments its `settings()` method returns. A class defined in a
  notebook cannot be imported again: pass it again when opening,
  `tfvp.Database.open(path, attributes={"kind": Kind()})`.

Attributes can name folders (the [layout](../database/layout.md)),
appear in URLs of [your own files](download.md) and be passed to
[your own steps](validate.md) (entry-level ones, by name).
