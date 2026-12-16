"""The attribute base class: what a database stores about its entities and entries.

A database's ``attributes`` are a list of attribute objects, each with a
``name``, and each attribute is a column: of the ``entity`` table (one value per polymer
entity; the default level) or of the ``entry`` table (``level = "entry"``).
A value is a single number or text, or, for an attribute with
``many = True``, a list (stored as JSON)::

    attributes = [
        RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description"),   # entity, text
        RcsbAttribute("resolutions", "rcsb_entry_info.resolution_combined"),     # entry, list
        Antibody(),                                                              # "kind", reads "description"
        UniProtMatch(),                                                          # "protein"
    ]

    class Antibody(Attribute):
        name = "kind"

        def compute(self, description: list) -> list:
            return ["antibody" if "Fab" in (d or "") else "other" for d in description]

An attribute's ``compute`` names what it reads, as a validator's
``run`` does: ``id`` and ``entry_id``, any column of ``Database.entries()``
(``title``, ``method``, ...), other attributes, and the services ``rcsb``
(the RCSB client) and ``cache`` (data fetched from elsewhere, kept in the
database). Each column parameter gets a list with one value per entity
(or entry) being computed, so an attribute fetching data asks for all of
them at once, and ``compute`` returns one value per row, in order (a list
of values per row if ``many``). ``tfvp.search.runner`` explains the
parameters and fills them.

An attribute is computed after the attributes it reads, and computed
again when one of them changes. New entities and those of revised
entries get computed; a run can be interrupted and started again.

Without a database, ``compute`` is called directly
(``Antibody().compute(description=["Fab heavy chain"])``), and the
built-in attributes create their own RCSB client and an in-memory cache.
``tfvp.search.runner.compute_attributes`` computes several for real
entries, straight from RCSB.

An optional ``missing_requirements`` method, as validators have, says why
the attribute cannot work (``None`` if it can) when it is added to a
database; it may take ``rcsb`` and ``cache`` like ``compute``.

An attribute that names entities after reference sequences can also give
those sequences, for the ``sequence`` validation step, with a
``reference_sequences(records, rcsb, cache)`` method: ``records`` are
``{"id": entity_id, "value": its value}`` and the result is
``{entity_id: [{"name", "sequence", "start"}]}``, candidates for each entity
(``start`` numbers the sequence's first residue in the reference; optionally
``id``, ``source`` and ``url`` describe where the sequence comes from, for
the protein folders' pages).

The database records an attribute as its import path plus the arguments
returned by its ``settings()`` method (none if it has no such method), so
``Database.open`` can recreate it. Classes that cannot be imported again
(defined in a notebook cell) are passed again when opening:
``Database.open(database_path, attributes=[Antibody()])``.

Built in, each in its own module: ``RcsbAttribute`` (``rcsb_attribute``),
``UniProtMatch`` (``uniprot_match``) and ``FastaMatch`` (``fasta_match``).
"""

from __future__ import annotations

from collections.abc import Iterable

NOT_ASSIGNED = "not_assigned"


class Attribute:
    """Base class of attributes; subclasses implement ``compute``.

    The counterpart of ``tfvp.download.filetypes.FileType`` and
    ``tfvp.validate.base.Validator``.

    Attributes:
        name: The attribute's name: its column, the ``{name}`` in layouts
            and URL templates, and the parameter other attributes and
            validators read it through. A Python identifier. A class sets
            it (``name = "kind"``); classes whose name varies take it as
            their first argument, as ``RcsbAttribute("description", path)``.
        level: ``"entity"`` (one value per polymer entity, the default) or
            ``"entry"`` (one per entry).
        many: Whether ``compute`` gives a list of values per row; stored
            sorted and without duplicates.
    """

    name = ""
    level = "entity"
    many = False

    def compute(self, **columns) -> list:
        """One value per row; the parameters name what the attribute reads (see ``tfvp.search.runner``)."""
        raise NotImplementedError

    def settings(self) -> dict:
        """The arguments that recreate this attribute (stored in the database's definition)."""
        return {}

    def missing_requirements(self) -> str | None:
        """Why the attribute cannot work here (a missing file, a service that does not answer), or ``None``.

        Asked when the attribute is added to a database, which then refuses
        it. Like ``compute``, it may take ``rcsb`` and ``cache``.
        """
        return None


class Cache:
    """Values an attribute fetched before, kept in the database (``tfvp.search.runner.MemoryCache`` without one).

    Args:
        store: The database's ``Store``.
    """

    def __init__(self, store):
        self._store = store

    def get(self, namespace: str, keys: Iterable[str] | str = "all") -> dict[str, object]:
        """``{key: value}`` for the keys found (``"all"``: everything in the namespace, oldest first)."""
        return self._store.cache_get(namespace, keys)

    def set(self, namespace: str, values: dict[str, object]) -> None:
        """Store JSON-serialisable values under their keys."""
        self._store.cache_set(namespace, values)


def services(rcsb, cache, need_rcsb: bool = True):
    """The services an attribute was given, or new ones when it runs without a database."""
    from tfvp.search.runner import MemoryCache

    if rcsb is None and need_rcsb:
        from tfvp.rcsb import RcsbClient

        rcsb = RcsbClient()
    return rcsb, (cache if cache is not None else MemoryCache())
