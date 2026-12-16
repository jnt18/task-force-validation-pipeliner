"""RCSB search and metadata through rcsb-api (``rcsbapi.search`` and ``rcsbapi.data``).

A query is an rcsb-api search query (``(attrs.some.field == value) & TextQuery(...)``,
with ``attrs`` being ``rcsbapi.search.search_attributes``)
or the JSON that rcsb.org shows under "Search API" for an advanced search;
both become the same search node, which is stored in the database.
``search`` adds the date window (initial release or latest revision within
the range) and always returns polymer entities, which per-entity attributes
need. Paging and sorting options of copied JSON are ignored;
``results_content_type`` is kept.

Metadata comes from RCSB's data API through ``rcsbapi.data.DataQuery``, which
checks paths against RCSB's schema and fetches in concurrent batches.
``resolve_path`` says whether a path belongs to a polymer entity or an
entry, and ``find_paths`` looks up full paths, both without a request::

    from tfvp.rcsb import find_paths
    find_paths("ncbi_scientific_name")   # ['rcsb_entity_host_organism.ncbi_scientific_name', ...]
    find_paths("resolution_combined")    # ['entry.rcsb_entry_info.resolution_combined']
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rcsbapi.data import DataQuery
from rcsbapi.search import AttributeQuery
from rcsbapi.search.search_query import SearchQuery

logger = logging.getLogger("tfvp.rcsb")


def same_model(version: str | None, other: str | None) -> bool:
    """Whether two entry versions have the same coordinates: the same major version.

    wwPDB raises the major version when the model changes and the minor
    version for other changes (citations, annotation, remediation), so
    results and files of ``"1.3"`` still hold for ``"1.5"``, not for ``"2.0"``.
    """
    return bool(version and other) and version.split(".")[0] == other.split(".")[0]

INPUT_TYPES = {"entity": "polymer_entities", "entry": "entries"}  # level -> data API input type

BATCH = 100
POLYMER_PATHS = [
    "entity_poly.rcsb_entity_polymer_type",
    "entity_poly.pdbx_seq_one_letter_code_can",
]
ENTRY_PATHS = [
    "struct.title",
    "exptl.method",
    "rcsb_entry_info.resolution_combined",
    "rcsb_accession_info.initial_release_date",
    "rcsb_accession_info.revision_date",
    "rcsb_accession_info.major_revision",
    "rcsb_accession_info.minor_revision",
    "rcsb_accession_info.has_released_experimental_data",
    "rcsb_entry_container_identifiers.emdb_ids",
    "rcsb_entry_container_identifiers.polymer_entity_ids",
    "pdbx_database_PDB_obs_spr.id",
    "pdbx_database_PDB_obs_spr.replace_pdb_id",
    "refine.ls_R_factor_R_work",
    "refine.ls_R_factor_R_free",
]
# Numbers as deposited, stored in the metric table under the step "deposited".
DEPOSITED_METRICS = ("resolution", "r_work", "r_free")
SQL_TYPES = {"Float": "REAL", "Int": "INTEGER", "Long": "INTEGER", "Boolean": "INTEGER"}  # other scalars: TEXT
ALIGNMENT_PATHS = [
    "rcsb_polymer_entity_align.reference_database_name",
    "rcsb_polymer_entity_align.reference_database_accession",
    "rcsb_polymer_entity_align.aligned_regions.ref_beg_seq_id",
    "rcsb_polymer_entity_align.aligned_regions.length",
]


def load_query(query) -> dict:
    """The search node of a query.

    Args:
        query: An rcsb-api search query; a dict, JSON string or path to a
            JSON file, either the full JSON copied from rcsb.org ("Search
            API") or just its ``query`` node; or a stored node.

    Returns:
        The search node, plus ``"_content_type"`` if copied JSON restricted
        ``results_content_type``.

    Raises:
        ValueError: If no search node is found.
    """
    if isinstance(query, SearchQuery):
        return query.to_dict()
    if isinstance(query, (str, Path)) and not str(query).lstrip().startswith("{"):
        query = Path(query).read_text()
    if isinstance(query, str):
        query = json.loads(query)
    node = query.get("query", query)
    if not isinstance(node, dict) or "type" not in node:
        raise ValueError("Not an RCSB search query: expected an rcsb-api query, or JSON with a 'query' node")
    content_type = query.get("request_options", {}).get("results_content_type")
    return {**node, **({"_content_type": content_type} if content_type else {})}


class StoredQuery(SearchQuery):
    """A search node (as stored) used as an rcsb-api query, so it combines with ``&`` and ``|``."""

    def __init__(self, node: dict):
        self.node = node

    def to_dict(self) -> dict:
        return self.node

    def _assign_ids(self, node_id: int = 0):
        return self, node_id

    def assign_ids(self):
        return self

    def __invert__(self):
        raise NotImplementedError("Negate the query when building it")


def _window(attribute: str, start: str | None, end: str) -> AttributeQuery:
    if start is None:
        return AttributeQuery(attribute, "less_or_equal", end)
    return AttributeQuery(attribute, "range", {"from": start, "to": end, "include_lower": True,
                                               "include_upper": True})


def _run(query: DataQuery, ids: list) -> dict:
    """Execute a DataQuery in a worker thread (it calls ``asyncio.run``, which fails inside Jupyter)."""
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(query.exec, batch_size=BATCH, progress_bar=len(ids) > BATCH).result()
        if inspect.iscoroutine(result):  # rcsb-api under Jupyter on Python 3.14+
            result = pool.submit(asyncio.run, result).result()
    return result


def _input_type(level: str) -> str:
    if level not in INPUT_TYPES:
        raise ValueError(f"level is 'entity' (paths start at a polymer entity) or 'entry', not {level!r}")
    return INPUT_TYPES[level]


def _check(path: str, level: str) -> None:
    """Raise ValueError unless ``path`` is a full data API path from ``level`` (no request)."""
    DataQuery(input_type=_input_type(level), input_ids=["4HHB_1" if level == "entity" else "4HHB"],
              return_data_list=[path], suppress_autocomplete_warning=True)
    # rcsb-api completes a unique short path; the values are found under the full one only.
    full = [p for p in _find(path.rsplit(".", 1)[-1], level) if p == path or p.endswith("." + path)]
    if path not in full:
        raise ValueError(f"{path!r} is not a full path; use {' or '.join(repr(p) for p in full) or 'a full path'}")


def _find(name: str, level: str) -> list[str]:
    from rcsbapi.data import DATA_SCHEMA

    try:
        found = DATA_SCHEMA.find_paths(_input_type(level), name)
    except KeyError:
        return []
    return sorted(found, key=lambda path: (path.count("."), path))


def resolve_path(path: str) -> tuple[str, str]:
    """Where a data API path belongs: to a polymer entity or to an entry.

    Polymer entities and entries share no fields in RCSB's schema except
    ``rcsb_id``, so the path decides: a path that starts with ``entry.``
    (the entry seen from an entity) or that exists only from an entry is an
    entry field; any other is an entity field. Checked with rcsb-api,
    without a request.

    Args:
        path: Dotted path, e.g. ``"rcsb_entity_source_organism.ncbi_scientific_name"``
            (entity), ``"rcsb_entry_info.resolution_combined"`` or
            ``"entry.rcsb_entry_info.resolution_combined"`` (entry).

    Returns:
        ``(level, path from that level)``, e.g. ``("entry", "rcsb_entry_info.resolution_combined")``.

    Raises:
        ValueError: If RCSB's schema has no such path; for a short path the
            message lists the full ones.
    """
    if path.startswith("entry."):
        _check(path.removeprefix("entry."), "entry")
        return "entry", path.removeprefix("entry.")
    try:
        _check(path, "entity")
        return "entity", path
    except ValueError as entity_error:
        try:
            _check(path, "entry")
        except ValueError:
            raise entity_error from None
        return "entry", path


def find_paths(name: str) -> list[str]:
    """Data API paths that end in a field name, from RCSB's schema (no request).

    Args:
        name: Field name, e.g. ``"ncbi_scientific_name"`` or ``"resolution_combined"``.

    Returns:
        Full dotted paths from a polymer entity, the shortest first; entry
        fields start with ``entry.``. Each is usable in ``RcsbAttribute``.
        Empty if no field has that name.
    """
    return _find(name, "entity")


class RcsbClient:
    """Searches RCSB and fetches metadata, with rcsb-api."""

    def search(self, node: dict, start: str | None, end: str) -> list[str]:
        """Polymer entities matching a query, released or revised in a date range.

        Args:
            node: Search node from ``load_query``.
            start: First day (inclusive), or ``None`` for no lower bound.
            end: Last day (inclusive).

        Returns:
            Lowercase entity IDs, e.g. ``["6m0j_2"]``.
        """
        node = dict(node)
        content_type = node.pop("_content_type", ["experimental"])
        window = (_window("rcsb_accession_info.initial_release_date", start, end)
                  | _window("rcsb_accession_info.revision_date", start, end))
        query = StoredQuery(node) & window
        return [i.lower() for i in query(return_type="polymer_entity", return_content_type=content_type)]

    def data(self, level: str, ids: Iterable[str], paths: list[str]) -> list[dict]:
        """Data API records.

        Args:
            level: ``"entity"`` (polymer entities) or ``"entry"``.
            ids: IDs (any case).
            paths: Field paths starting at that level (see https://data.rcsb.org/data-attributes.html).

        Returns:
            One nested dict per record found, with ``rcsb_id``.
        """
        input_type = _input_type(level)
        ids = sorted({i.upper() for i in ids})
        if not ids:
            return []
        result = _run(DataQuery(input_type=input_type, input_ids=ids, return_data_list=paths,
                                suppress_autocomplete_warning=True), ids)
        return [item for item in (result.get("data") or {}).get(input_type) or [] if item]

    def polymers(self, ids: Iterable[str]) -> dict[str, dict]:
        """Polymer type and sequence of polymer entities.

        Args:
            ids: Entity IDs (any case).

        Returns:
            ``{entity_id: {"polymer_type", "sequence"}}``, e.g.
            ``{"6m0j_2": {"polymer_type": "Protein", "sequence": "RVQP..."}}``.
        """
        found = {}
        for item in self.data("entity", ids, POLYMER_PATHS):
            poly = item.get("entity_poly") or {}
            found[item["rcsb_id"].lower()] = {"polymer_type": poly.get("rcsb_entity_polymer_type"),
                                              "sequence": poly.get("pdbx_seq_one_letter_code_can")}
        return found

    def entries(self, ids: Iterable[str]) -> tuple[list[dict], dict[str, str]]:
        """Metadata of entries, shaped like ``entry`` rows, and replacements.

        Args:
            ids: Entry IDs (any case).

        Returns:
            ``(entries, replacements)``: dicts with the ``entry`` columns plus
            ``deposited`` (``{metric: value}`` for ``DEPOSITED_METRICS``) and
            ``entity_ids`` (the polymer entities, e.g. ``["6m0j_1", "6m0j_2"]``), and
            ``{old_id: new_id}`` for entries these ones superseded.
        """
        rows, replacements = [], {}
        for item in self.data("entry", ids, ENTRY_PATHS):
            accession = item.get("rcsb_accession_info") or {}
            resolution = (item.get("rcsb_entry_info") or {}).get("resolution_combined") or [None]
            refine = (item.get("refine") or [{}])[0]
            entry_id = item["rcsb_id"].lower()
            rows.append({
                "id": entry_id,
                "title": (item.get("struct") or {}).get("title"),
                "method": "; ".join(e["method"] for e in item.get("exptl") or [] if e.get("method")) or None,
                "release_date": (accession.get("initial_release_date") or "")[:10] or None,
                "revision_date": (accession.get("revision_date") or "")[:10] or None,
                "version": f"{accession.get('major_revision', 0)}.{accession.get('minor_revision', 0)}",
                "emdb_ids": (item.get("rcsb_entry_container_identifiers") or {}).get("emdb_ids") or [],
                "has_experimental_data": {"Y": 1, "N": 0}.get(accession.get("has_released_experimental_data")),
                "entity_ids": [f"{entry_id}_{n}" for n in
                               (item.get("rcsb_entry_container_identifiers") or {}).get("polymer_entity_ids") or []],
                "deposited": {"resolution": resolution[0], "r_work": refine.get("ls_R_factor_R_work"),
                              "r_free": refine.get("ls_R_factor_R_free")},
            })
            for record in item.get("pdbx_database_PDB_obs_spr") or []:
                if record.get("id") == "SPRSDE":
                    for old in (record.get("replace_pdb_id") or "").replace(",", " ").split():
                        replacements[old.lower()] = entry_id
        return rows, replacements

    def uniprot_alignments(self, ids: Iterable[str]) -> dict[str, list[dict]]:
        """Which UniProt entries polymer entities come from, and which residues.

        Args:
            ids: Entity IDs (any case).

        Returns:
            ``{entity_id: [{"accession", "start", "end"}]}``: one item per
            UniProt entry, with the first and last aligned residue of the
            UniProt sequence (1-based); entities without a mapping are left out.
        """
        found = {}
        for item in self.data("entity", ids, ALIGNMENT_PATHS):
            alignments = []
            for align in item.get("rcsb_polymer_entity_align") or []:
                regions = align.get("aligned_regions") or []
                if align.get("reference_database_name") != "UniProt" or not regions:
                    continue
                alignments.append({"accession": align["reference_database_accession"],
                                   "start": min(r["ref_beg_seq_id"] for r in regions),
                                   "end": max(r["ref_beg_seq_id"] + r["length"] - 1 for r in regions)})
            if alignments:
                found[item["rcsb_id"].lower()] = alignments
        return found

    def attributes(self, level: str, ids: Iterable[str], paths: dict[str, str]) -> dict[str, dict[str, list]]:
        """Values of data API fields.

        Args:
            level: ``"entity"`` (``ids`` are polymer entities, paths start
                there) or ``"entry"``.
            ids: IDs (any case).
            paths: ``{name: path}``, e.g. ``{"organism": "rcsb_entity_source_organism.ncbi_scientific_name"}``.

        Returns:
            ``{id: {name: [values]}}`` (lowercase IDs).
        """
        items = self.data(level, ids, sorted(set(paths.values())))
        return {item["rcsb_id"].lower(): {name: leaf_values(item, path) for name, path in paths.items()}
                for item in items}


def leaf_values(data, path: str) -> list:
    """All values at a dotted path, following lists at any level.

    Args:
        data: A data API record.
        path: Dotted path.

    Returns:
        The values as RCSB gives them (numbers stay numbers), unique, in
        order; empty if there are none.
    """
    items = [data]
    for part in path.split("."):
        found = []
        for item in items:
            value = item.get(part) if isinstance(item, dict) else None
            found.extend(value if isinstance(value, list) else [value])
        items = [i for i in found if i is not None]
    return list(dict.fromkeys(i for i in items if not isinstance(i, (dict, list))))


def field_shape(path: str, level: str) -> tuple[bool, str]:
    """Whether a data API path holds several values, and the SQLite type of a value.

    Args:
        path: Full dotted path from ``level`` (see ``resolve_path``).
        level: ``"entity"`` or ``"entry"``.

    Returns:
        ``(many, sql_type)``: ``many`` if the path passes through a list
        (e.g. one organism per source), and ``"REAL"``, ``"INTEGER"`` or
        ``"TEXT"``, from RCSB's schema.
    """
    from rcsbapi.data import DATA_SCHEMA

    types = {t["name"]: t for t in DATA_SCHEMA.schema["data"]["__schema"]["types"]}
    name, many = "CorePolymerEntity" if level == "entity" else "CoreEntry", False
    for part in path.split("."):
        kind = next(f for f in types[name]["fields"] if f["name"] == part)["type"]
        while kind["kind"] in ("NON_NULL", "LIST"):
            many |= kind["kind"] == "LIST"
            kind = kind["ofType"]
        name = kind["name"]
    return many, SQL_TYPES.get(name, "TEXT")


def entry_row(entry_id: str) -> dict:
    """An entry's row as a search stores it (``id``, ``method``, ``emdb_ids``, ...), from RCSB.

    Raises:
        ValueError: If RCSB does not know the entry.
    """
    rows, _ = RcsbClient().entries([entry_id.lower()])
    if not rows:
        raise ValueError(f"RCSB has no entry {entry_id!r}")
    return rows[0]
