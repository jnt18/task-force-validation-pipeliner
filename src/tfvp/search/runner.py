"""How the database calls attributes: the search counterpart of ``tfvp.validate.runner``.

An attribute's ``compute`` names what it reads. Each parameter gets a
list, one value per row (entity or entry) being computed, and ``compute``
returns a list of values in the same order:

=================== ===================================================================
Parameter           Value (one per row)
=================== ===================================================================
``id``              The entity's ID (``6m0j_2``), or the entry's for an entry-level attribute
``entry_id``        The entry's ID
a column name       The entry's value in that column of ``Database.entries()``:
                    ``title``, ``method``, ``release_date``, ``revision_date``,
                    ``version``, ``queries``, ``emdb_ids``, ``superseded_by``
an attribute name   That attribute's value. For an entity-level attribute, an entity
                    gets its own value of another entity-level attribute and its
                    entry's value of an entry-level one; an entry gets the sorted
                    unique values of its entities for an entity-level one
=================== ===================================================================

and, not lists, the services:

=================== ===================================================================
``rcsb``            The database's ``RcsbClient``
``cache``           A cache kept in the database, for data fetched from elsewhere
                    (``get(namespace, keys)``, ``set(namespace, values)``)
=================== ===================================================================

Called without a database, a ``compute`` gets a new ``RcsbClient`` and a
``MemoryCache``, so it is tested like a step:
``Kind().compute(description=["CC12.1 light chain"])``.

An attribute reads the attributes its parameters name, so those are
computed first (``order``), and when one changes, those that read it are
computed again (``readers``). ``compute_attribute`` computes one attribute
for some rows (as the database does for the rows without a value), and
``compute_attributes`` computes every attribute for an entry straight from
RCSB, without a database (``attribute_rows`` gives the whole rows).
"""

from __future__ import annotations

import inspect
from collections.abc import Iterable, Mapping, Sequence

SERVICES = ("rcsb", "cache")
OWN_COLUMNS = ("id", "entry_id")
# Columns of Database.entries() an attribute can take (as for steps, tfvp.validate.runner.ENTRY_COLUMNS).
ENTRY_COLUMNS = ("title", "method", "release_date", "revision_date", "version", "queries", "emdb_ids",
                 "superseded_by")
LEVELS = ("entity", "entry")


class MemoryCache:
    """The attribute cache in memory, for attributes computed without a database."""

    def __init__(self):
        self.data: dict[str, dict] = {}

    def get(self, namespace: str, keys: Iterable[str] | str = "all") -> dict[str, object]:
        """``{key: value}`` for the keys found (``"all"``: everything in the namespace)."""
        stored = self.data.get(namespace, {})
        return dict(stored) if keys == "all" else {k: stored[k] for k in keys if k in stored}

    def set(self, namespace: str, values: dict[str, object]) -> None:
        """Keep values under their keys."""
        self.data.setdefault(namespace, {}).update(values)


def parameters(attribute) -> dict[str, inspect.Parameter]:
    """The inputs an attribute reads: its ``compute``'s parameters by name."""
    return {name: parameter for name, parameter in inspect.signature(attribute.compute).parameters.items()
            if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)}


def dependencies(attribute, names: Iterable[str]) -> list[str]:
    """The attributes (among ``names``) an attribute reads: the counterpart of ``tfvp.validate.runner.dependencies``."""
    names = set(names)
    return [name for name in parameters(attribute) if name in names]


def check_parameters(name: str, attribute, attribute_names: Iterable[str]) -> None:
    """Raise ``ValueError`` if an attribute's ``compute`` takes something the database cannot give.

    Args:
        name: The attribute's name.
        attribute: The attribute.
        attribute_names: The names of all the database's attributes.
    """
    others = set(attribute_names) - {name}
    for parameter in parameters(attribute):
        if parameter == name:
            raise ValueError(f"Attribute {name!r}: compute takes {name!r}, its own value")
        if parameter in (*OWN_COLUMNS, *ENTRY_COLUMNS, *SERVICES) or parameter in others:
            continue
        raise ValueError(
            f"Attribute {name!r}: compute takes {parameter!r}, which the database cannot give. Parameters are "
            f"{', '.join(OWN_COLUMNS)}, a column of the entries table ({', '.join(ENTRY_COLUMNS)}), another "
            f"attribute ({sorted(others)}), or the services {', '.join(SERVICES)}")


def order(attributes: Mapping[str, object]) -> list[str]:
    """Attribute names in the order to compute them: each after the attributes it reads.

    Attributes that do not depend on each other keep the order they are given in.

    Raises:
        ValueError: If attributes read each other in a circle.
    """
    needs = {name: set(dependencies(attribute, attributes)) - {name} for name, attribute in attributes.items()}
    ordered: list[str] = []
    while needs:
        ready = next((name for name, wanted in needs.items() if wanted <= set(ordered)), None)
        if ready is None:
            raise ValueError(f"The attributes {sorted(needs)} read each other in a circle")
        ordered.append(ready)
        del needs[ready]
    return ordered


def readers(attributes: Mapping[str, object], changed: Iterable[str]) -> set[str]:
    """The attributes that read any of ``changed``, directly or through others (not ``changed`` itself)."""
    found: set[str] = set()
    frontier = set(changed)
    while frontier:
        new = {name for name, attribute in attributes.items()
               if name not in found and set(dependencies(attribute, attributes)) & frontier}
        found |= new
        frontier = new
    return found - set(changed)


def shape(name: str, key: str, value, many: bool):
    """A computed value as stored: a sorted unique list if ``many``, else a single value.

    Raises:
        TypeError: If an attribute without ``many`` gives several values.
    """
    items = value if isinstance(value, (list, tuple, set)) else None
    if many:
        return sorted(dict.fromkeys(v for v in (items if items is not None else [value]) if v is not None), key=str)
    if items is None:
        return value
    items = list(dict.fromkeys(items))
    if len(items) > 1:
        raise TypeError(f"Attribute {name!r} gave several values for {key} ({items}); a class with several "
                        f"values per entity or entry sets many = True")
    return items[0] if items else None


def compute_attribute(attribute, rows: Sequence[Mapping], *, rcsb=None, cache=None) -> list:
    """Compute one attribute for some rows: the counterpart of ``validate_step``.

    Args:
        attribute: The attribute.
        rows: One dict per entity or entry, with the columns and attribute
            values its ``compute`` reads (a missing one is ``None``).
        rcsb: The ``RcsbClient`` for an attribute taking ``rcsb``; default: a new one.
        cache: The cache for an attribute taking ``cache``; default: a new ``MemoryCache``.

    Returns:
        One value per row, in order.

    Raises:
        ValueError: If ``compute`` does not return one value per row.
    """
    if not rows:
        return []
    values: dict[str, object] = {}
    for name in parameters(attribute):
        if name == "rcsb":
            if rcsb is None:
                from tfvp.rcsb import RcsbClient

                rcsb = RcsbClient()
            values[name] = rcsb
        elif name == "cache":
            values[name] = cache if cache is not None else MemoryCache()
        else:
            values[name] = [row.get(name) for row in rows]
    result = list(attribute.compute(**values))
    if len(result) != len(rows):
        raise ValueError(f"{type(attribute).__name__}.compute returned {len(result)} values for {len(rows)} "
                         f"rows; it returns one value per row, in order")
    return result


def compute_attributes(attributes: Sequence, entry: str | Iterable[str], *, rcsb=None, cache=None) -> dict:
    """Compute attributes for an entry straight from RCSB, without a database.

    The counterpart of ``download_entry`` and ``validate_entry``: what a
    search would store for the entry, to try attributes on real data. Each
    attribute is computed after the ones it reads. Unlike a search, every
    polymer entity of the entry is computed, not only those a query matches.

    Args:
        attributes: The attributes, each with its ``name``.
        entry: An entry ID, or several.
        rcsb: An ``RcsbClient``; default: a new one.
        cache: A cache; default: a new ``MemoryCache``.

    Returns:
        ``{attribute name: value, ..., "entities": {entity ID: {attribute
        name: value}}}``: the entry's values, an entity-level attribute as
        the sorted values of its entities (as file types and validators
        read it), and each entity's values of the entity-level attributes.
        For several IDs, ``{entry ID: that}``.

    Raises:
        ValueError: If RCSB does not know an entry.
    """
    ids = [entry] if isinstance(entry, str) else list(entry)
    entry_rows, entity_rows = attribute_rows(attributes, ids, rcsb=rcsb, cache=cache)
    names = [a.name for a in attributes]
    entity_names = [a.name for a in attributes if a.level == "entity"]
    found = {}
    for entry_id, row in entry_rows.items():
        found[entry_id] = {name: row[name] for name in names}
        found[entry_id]["entities"] = {e["id"]: {name: e[name] for name in entity_names}
                                       for e in entity_rows if e["entry_id"] == entry_id}
    return found[ids[0].lower()] if isinstance(entry, str) else found


def attribute_rows(attributes: Sequence, entries: Iterable[str], *, rcsb=None,
                   cache=None) -> tuple[dict[str, dict], list[dict]]:
    """The rows a search would store for some entries, with the attributes' values.

    Returns:
        ``({entry ID: entry row}, [entity rows])``, each row with its
        columns and attribute values (see ``compute_attributes``).

    Raises:
        ValueError: If RCSB does not know an entry.
    """
    if rcsb is None:
        from tfvp.rcsb import RcsbClient

        rcsb = RcsbClient()
    cache = cache if cache is not None else MemoryCache()
    attributes = {attribute.name: attribute for attribute in attributes}
    ids = [i.lower() for i in entries]
    found, _ = rcsb.entries(ids)
    unknown = sorted(set(ids) - {row["id"] for row in found})
    if unknown:
        raise ValueError(f"RCSB has no entries {', '.join(unknown)}")
    entry_rows = {row["id"]: {"id": row["id"], "entry_id": row["id"],
                              **{column: row.get(column) for column in ENTRY_COLUMNS}} for row in found}
    entity_rows = [{"id": entity_id, "entry_id": entry_id,
                    **{column: entry_rows[entry_id][column] for column in ENTRY_COLUMNS}}
                   for entry_id, row in ((r["id"], r) for r in found) for entity_id in row.get("entity_ids") or []]
    rows = {"entity": entity_rows, "entry": list(entry_rows.values())}
    for name in order(attributes):
        attribute = attributes[name]
        level, many = attribute.level, attribute.many
        values = compute_attribute(attribute, rows[level], rcsb=rcsb, cache=cache)
        for row, value in zip(rows[level], values):
            row[name] = shape(name, row["id"], value, many)
        if level == "entity":  # an entry sees the sorted unique values of its entities
            collected: dict[str, set] = {}
            for row in entity_rows:
                value = row[name]
                collected.setdefault(row["entry_id"], set()).update(
                    v for v in (value if many else [value]) or [] if v is not None)
            for entry_id, row in entry_rows.items():
                row[name] = sorted(collected.get(entry_id, set()), key=str)
        else:  # an entity sees its entry's value
            for row in entity_rows:
                row[name] = entry_rows[row["entry_id"]][name]
    return entry_rows, entity_rows
