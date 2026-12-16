"""``RcsbAttribute``: any field of RCSB's data API as an attribute.

The path decides the level, whether there are several values, and their
type, and is checked against RCSB's schema when the attribute is created
(``tfvp.rcsb.find_paths`` finds full paths).
"""

from __future__ import annotations

from tfvp.search.base import Attribute, services


class RcsbAttribute(Attribute):
    """A field of RCSB's data API.

    The path says where the values belong. Paths from a polymer entity
    (``"rcsb_polymer_entity.pdbx_description"``) give entity-level values;
    paths of entry fields (``"rcsb_entry_info.resolution_combined"``, or
    the same seen from an entity, ``"entry.rcsb_entry_info.resolution_combined"``)
    give entry-level values, stored once per entry. The fields are listed at
    https://data.rcsb.org/data-attributes.html, and ``tfvp.rcsb.find_paths``
    finds the full path of a field name. The values are all values at the
    path: a list if the path passes through a list in RCSB's schema (e.g. one
    organism per source), otherwise a single value, typed as in the schema
    (numbers stay numbers).

    Args:
        name: The attribute's name, e.g. ``"description"``.
        path: Dotted path.

    Raises:
        ValueError: If RCSB's schema has no such path (checked by rcsb-api,
            without a request); for a short path, the message lists the full ones.
    """

    def __init__(self, name: str, path: str):
        from tfvp.rcsb import field_shape, resolve_path

        self.name = name
        self.path = path
        try:
            self.level, self.data_path = resolve_path(path)
        except ValueError as exc:
            raise ValueError(f"RcsbAttribute({name!r}, {path!r}): {exc}") from None
        self.many, self.sql_type = field_shape(self.data_path, self.level)

    def settings(self) -> dict:
        """Arguments that recreate this attribute.

        Returns:
            ``{"name": ..., "path": ...}``.
        """
        return {"name": self.name, "path": self.path}

    def compute(self, id: list[str], rcsb=None) -> list:
        """Fetch the values.

        Args:
            id: Entity IDs, or entry IDs for an entry-level path.
            rcsb: The ``RcsbClient``; default: a new one.

        Returns:
            One value per ID, or a list of values if ``many`` (``None`` or an
            empty list where RCSB has none).
        """
        rcsb, _ = services(rcsb, None)
        found = rcsb.attributes(self.level, id, {"value": self.data_path}) if id else {}
        values = [found.get(i, {}).get("value", []) for i in id]
        return values if self.many else [v[0] if v else None for v in values]

    def __repr__(self) -> str:
        return f"RcsbAttribute({self.name!r}, {self.path!r})"
