"""Attributes: what a database stores about its entities and entries, from RCSB, UniProt or your own code.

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

Built in:

- ``RcsbAttribute(path)``: any field of RCSB's data API, e.g.
  ``RcsbAttribute("rcsb_entity_source_organism.ncbi_scientific_name")``;
  the path decides the level, whether there are several values, and their
  type, and is checked against RCSB's schema when the attribute is created
  (``tfvp.rcsb.find_paths`` finds full paths).
- ``UniProtMatch()`` (the default ``protein``): the UniProt proteins each
  entity comes from, as mapped by RCSB, with polyproteins split into their
  mature products, so SARS-CoV-2 nsp1-nsp16 get their own names although
  they all come from ORF1ab.
- ``FastaMatch(paths)``: the reference sequence each entity matches, as the
  original task force pipeline did with its curated FASTA files.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from tqdm.auto import tqdm


logger = logging.getLogger("tfvp.search.attributes")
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


def column_type(attribute) -> str:
    """The SQLite type of an attribute's column: ``TEXT`` (JSON) for lists, else its ``sql_type`` or none."""
    return "TEXT" if attribute.many else getattr(attribute, "sql_type", "")


def read_fasta(paths: Sequence[str | Path]) -> list[tuple[str, str]]:
    """Protein names and sequences from FASTA files.

    Names follow the original pipeline: the text between the accession and
    ``OS=`` (UniProt style), otherwise the word after the accession, or the
    text in its brackets.

    Args:
        paths: FASTA files.

    Returns:
        ``(name, sequence)`` pairs; repeated sequences are kept once.
    """
    return [(r["name"], r["sequence"]) for r in fasta_records(paths)]


def accession_url(accession: str) -> str | None:
    """A web page for a sequence accession: UniProtKB, UniParc or NCBI Protein, if it looks like one of theirs.

    Args:
        accession: E.g. ``"P0DTD1"``, ``"UPI0002B796E0"`` or ``"YP_009725309.1"``.

    Returns:
        The URL, or ``None``.
    """
    if re.fullmatch(r"[A-Z]{2}_\d+(\.\d+)?|[A-Z]{3}\d{5}(\.\d+)?", accession):
        return f"https://www.ncbi.nlm.nih.gov/protein/{accession}"
    if re.fullmatch(r"UPI[0-9A-F]{10}", accession):
        return f"https://www.uniprot.org/uniparc/{accession}"
    if re.fullmatch(r"[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}", accession):
        return f"https://www.uniprot.org/uniprotkb/{accession}"
    return None


def fasta_records(paths: Sequence[str | Path]) -> list[dict]:
    """The records of FASTA files, named as by ``read_fasta``.

    Args:
        paths: FASTA files.

    Returns:
        ``{"name", "sequence", "id", "source"}`` per record (``id``: the
        accession, the part of a UniProt header between ``|``; ``source``:
        the file name without its extension, e.g. ``"SARS-CoV-2"``);
        repeated sequences are kept once.
    """
    from Bio import SeqIO

    seen, proteins = set(), []
    for path in paths:
        for record in SeqIO.parse(str(path), "fasta"):
            description = record.description
            if "OS=" in description:
                name = description[description.find(" "):description.find("OS=")].strip()
            else:
                name = description.split(" ")[1]
                brackets = re.search(r"\((.*?)\)", name)
                name = brackets.group(1) if brackets else name
            sequence = str(record.seq)
            if sequence not in seen:
                seen.add(sequence)
                parts = record.id.split("|")
                proteins.append({"name": name.replace("-", "_").replace(" ", "_"), "sequence": sequence,
                                 "id": parts[1] if len(parts) > 2 else record.id, "source": Path(path).stem})
    return proteins


class FastaMatch(Attribute):
    """Names entities after the reference sequence they match (an entity-level attribute).

    Each reference sequence is searched against the entities with RCSB
    sequence search (motif search below 25 residues). Protein entities with no
    hit get the name whose hits overlap most with the hits of the entity's
    own sequence; other polymers get their polymer type (e.g. ``rna``).

    Which reference sequences found each entity is kept in the database's
    cache, so the ``sequence`` step aligns an entity with the sequences that
    matched it (see ``reference_sequences``) without searching again.

    Args:
        paths: FASTA files with one sequence per protein.
        name: The attribute's name (default ``"protein"``).
        workers: Concurrent RCSB searches.
        evalue: E-value cutoff of the sequence search.
        chunk: Entities per search (the search is restricted to their IDs).
    """

    level = "entity"

    name = "protein"

    def __init__(self, paths: Sequence[str | Path], workers: int = 10, evalue: float = 1.0, chunk: int = 2000,
                 name: str = "protein"):
        self.name = name
        self.paths = [str(Path(p).resolve()) for p in ([paths] if isinstance(paths, (str, Path)) else paths)]
        self.records = fasta_records(self.paths)
        self.proteins = [(r["name"], r["sequence"]) for r in self.records]
        self.workers = workers
        self.evalue = evalue
        self.chunk = chunk
        digest = hashlib.sha1("\n".join(f"{n}:{q}" for n, q in self.proteins).encode()).hexdigest()[:12]
        # Different FASTA files give different matches, so each set has its own cache.
        self.namespace = f"fasta_match:{digest}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}({', '.join(f'{k}={v!r}' for k, v in self.settings().items())})"

    def settings(self) -> dict:
        """Arguments that recreate this attribute.

        Returns:
            The FASTA paths (absolute) and search options.
        """
        return {"paths": self.paths, "workers": self.workers, "evalue": self.evalue, "chunk": self.chunk,
                "name": self.name}

    def _search(self, sequence: str, ids: list[str]) -> set[str]:
        from rcsbapi.search import SeqMotifQuery, SeqSimilarityQuery
        from rcsbapi.search.search_query import AttributeQuery

        if not sequence:
            return set()
        query = (SeqSimilarityQuery(value=sequence, evalue_cutoff=self.evalue, sequence_type="protein")
                 if len(sequence) >= 25 else SeqMotifQuery(value=sequence))
        restrict = AttributeQuery(attribute="rcsb_polymer_entity_container_identifiers.rcsb_id",
                                  operator="in", value=[i.upper() for i in ids])
        for attempt in range(3):
            try:
                return {hit.lower() for hit in (query & restrict)("polymer_entity")}
            except Exception as exc:  # noqa: BLE001 - RCSB can time out under load
                if attempt == 2:
                    logger.warning("Sequence search failed: %s", exc)
        return set()

    def _hits(self, items: list[tuple[str, str]], ids: list[str], description: str) -> dict[str, set[str]]:
        hits: dict[str, set[str]] = {}
        with ThreadPoolExecutor(self.workers) as pool:
            found = pool.map(lambda item: self._search(item[1], ids), items)
            for (key, _), matched in tqdm(zip(items, found), total=len(items), desc=description, unit="search"):
                hits.setdefault(key, set()).update(matched)
        return hits

    def compute(self, id: list[str], rcsb=None, cache=None) -> list[str]:
        """Match entities against the reference sequences.

        Args:
            id: Entity IDs.
            rcsb: For the entities' sequences; default: a new ``RcsbClient``.
            cache: Where the matched sequences are kept for ``reference_sequences``.

        Returns:
            Per entity: protein name, polymer type or ``not_assigned``.
        """
        rcsb, cache = _services(rcsb, cache)
        polymers = rcsb.polymers(id)
        entities = [{"id": entity_id, **polymers.get(entity_id, {})} for entity_id in id]
        names = {}
        for start in range(0, len(entities), self.chunk):
            chunk_names, matched = self._compute_chunk(entities[start:start + self.chunk])
            names.update(chunk_names)
            cache.set(self.namespace, matched)
        return [names.get(entity_id, NOT_ASSIGNED) for entity_id in id]

    def _compute_chunk(self, entities: list[dict]) -> tuple[dict[str, str], dict[str, list[int]]]:
        ids = [e["id"] for e in entities]
        by_sequence = self._hits(list(enumerate(q for _, q in self.proteins)), ids, "Sequence search")
        matched: dict[str, list[int]] = {entity_id: [] for entity_id in ids}  # reference sequences that hit
        reference_hits: dict[str, set[str]] = {}
        for index, hits in by_sequence.items():
            reference_hits.setdefault(self.proteins[index][0], set()).update(hits)
            for entity_id in hits:
                matched.setdefault(entity_id, []).append(index)
        names = {}
        for name, hits in reference_hits.items():
            for entity_id in hits:
                names.setdefault(entity_id, name)
        rest = []
        for entity in entities:
            if entity["id"] in names:
                continue
            polymer_type = (entity.get("polymer_type") or "").lower()
            if polymer_type and polymer_type != "protein":
                names[entity["id"]] = polymer_type
            else:
                rest.append(entity)
        similar = self._hits([(e["id"], e.get("sequence") or "") for e in rest], ids, "Similar entities")
        for entity in rest:
            best, best_share = NOT_ASSIGNED, 0.0
            neighbours = similar.get(entity["id"], set())
            for name, hits in reference_hits.items():
                share = len(neighbours & hits) / len(neighbours) if neighbours else 0.0
                if share > best_share:
                    best, best_share = name, share
            names[entity["id"]] = best
        return names, matched

    def reference_sequences(self, records: list[dict], rcsb=None, cache=None) -> dict[str, list[dict]]:
        """The reference sequences behind entities' names.

        Args:
            records: ``{"id": entity_id, "value": name}`` per entity.
            rcsb: Not used.
            cache: Where ``compute`` kept the matched sequences.

        Returns:
            ``{entity_id: [{"name", "sequence", "start": 1, "id", "source", "url"}]}``: the
            sequences that found the entity in the search, as cached by
            ``compute``; for entities named by their neighbours' hits (or
            computed before the cache existed), every sequence of their name.
        """
        _, cache = _services(rcsb, cache, need_rcsb=False)
        cached = cache.get(self.namespace, [r["id"] for r in records])
        found = {}
        for record in records:
            indices = cached.get(record["id"]) or [i for i, (name, _) in enumerate(self.proteins)
                                                   if name == record["value"]]
            found[record["id"]] = [{"name": self.records[i]["name"], "sequence": self.records[i]["sequence"],
                                    "start": 1, "id": self.records[i]["id"], "source": self.records[i]["source"],
                                    "url": accession_url(self.records[i]["id"])} for i in indices]
        return found


# The database's cache -----------------------------------------------------------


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


def _services(rcsb, cache, need_rcsb: bool = True):
    """The services an attribute was given, or new ones when it runs without a database."""
    from tfvp.search.runner import MemoryCache

    if rcsb is None and need_rcsb:
        from tfvp.rcsb import RcsbClient

        rcsb = RcsbClient()
    return rcsb, (cache if cache is not None else MemoryCache())


# RCSB --------------------------------------------------------------------------------------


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
        rcsb, _ = _services(rcsb, None)
        found = rcsb.attributes(self.level, id, {"value": self.data_path}) if id else {}
        values = [found.get(i, {}).get("value", []) for i in id]
        return values if self.many else [v[0] if v else None for v in values]

    def __repr__(self) -> str:
        return f"RcsbAttribute({self.name!r}, {self.path!r})"


# UniProt -----------------------------------------------------------------------------------

UNIPROT = "https://rest.uniprot.org"

KMER = 5


@dataclass(frozen=True)
class Product:
    """A mature protein: a "Chain" feature of a UniProt entry (1-based, inclusive)."""

    name: str
    start: int
    end: int


@dataclass(frozen=True)
class Reference:
    """A UniProt entry and its mature products."""

    accession: str
    name: str
    sequence: str
    products: tuple[Product, ...]
    reviewed: bool = True

    @property
    def is_split(self) -> bool:
        """Whether the protein is cut into separate products (a polyprotein, or spike's S1 and S2)."""
        return any(a.end < b.start or b.end < a.start for a in self.products for b in self.products)

    def to_json(self) -> dict:
        return {"accession": self.accession, "name": self.name, "sequence": self.sequence,
                "products": [[p.name, p.start, p.end] for p in self.products], "reviewed": self.reviewed}

    @classmethod
    def from_json(cls, data: dict) -> Reference:
        return cls(data["accession"], data["name"], data["sequence"],
                   tuple(Product(*p) for p in data["products"]), data["reviewed"])


def fetch_uniprot(accessions: Sequence[str], timeout: float = 120) -> list[Reference]:
    """UniProt entries with their sequences and "Chain" features.

    Args:
        accessions: UniProt accessions.
        timeout: Seconds per request.

    Returns:
        One ``Reference`` per entry found: reviewed (Swiss-Prot) entries
        first, then longest sequence first. Entries without "Chain" features
        get one product covering the whole sequence.
    """
    import requests

    references = []
    accessions = sorted(set(accessions))
    for start in range(0, len(accessions), 100):
        response = requests.get(f"{UNIPROT}/uniprotkb/accessions", timeout=timeout, params={
            "accessions": ",".join(accessions[start:start + 100]), "format": "json",
            "fields": "accession,reviewed,protein_name,sequence,ft_chain"})
        response.raise_for_status()
        for record in response.json().get("results", []):
            description = record.get("proteinDescription") or {}
            names = description.get("recommendedName") or (description.get("submissionNames") or [{}])[0]
            name = (names.get("fullName") or {}).get("value") or record["primaryAccession"]
            sequence = record["sequence"]["value"]
            products = tuple(
                Product(feature.get("description") or name, feature["location"]["start"]["value"],
                        feature["location"]["end"]["value"])
                for feature in record.get("features", [])
                if feature.get("type") == "Chain" and isinstance(feature["location"]["start"].get("value"), int)
                and isinstance(feature["location"]["end"].get("value"), int))
            references.append(Reference(record["primaryAccession"], name, sequence,
                                        products or (Product(name, 1, len(sequence)),),
                                        reviewed="unreviewed" not in (record.get("entryType") or "").lower()))
    return sorted(references, key=lambda r: (not r.reviewed, -len(r.sequence), r.accession))


def consistent_names(references: Sequence[Reference]) -> list[Reference]:
    """Give products with the same sequence the same name.

    Polyproteins share products (SARS-CoV-2 pp1a and pp1ab both contain
    nsp1-nsp10) that UniProt may name differently; the name from the first
    entry wins.

    Args:
        references: Entries in order of preference.

    Returns:
        The entries with renamed products.
    """
    names: dict[str, str] = {}
    renamed = []
    for reference in references:
        products = []
        for product in reference.products:
            piece = reference.sequence[product.start - 1:product.end]
            products.append(Product(names.setdefault(piece, product.name), product.start, product.end))
        renamed.append(Reference(reference.accession, reference.name, reference.sequence, tuple(products),
                                 reference.reviewed))
    return renamed


def best_product(reference: Reference, start: int, end: int) -> Product | None:
    """The product of a split protein that best matches an aligned region (overlap divided by union).

    Args:
        reference: The UniProt entry.
        start: First aligned residue of its sequence (1-based).
        end: Last aligned residue.

    Returns:
        The product, or ``None`` if the protein is not split or no product overlaps the region.
    """
    if not reference.is_split:
        return None

    def overlap(product):
        return max(0, min(end, product.end) - max(start, product.start) + 1)

    best = max(reference.products, key=lambda p: (overlap(p) / (max(end, p.end) - min(start, p.start) + 1),
                                                  -(p.end - p.start)))
    return best if overlap(best) else None


def name_region(reference: Reference, start: int, end: int) -> list[str]:
    """Names for an aligned region of a UniProt entry.

    Proteins that are not cut into separate products are named after the
    entry ("Angiotensin-converting enzyme 2"). For split proteins the
    product that best matches the region (overlap divided by union) is
    chosen, so a full-length spike is "Spike glycoprotein" and its receptor
    binding domain "Spike protein S1". Products that do not overlap it but
    lie mostly inside the region are added, for constructs that fuse two
    products (e.g. nsp7-nsp8).

    Args:
        reference: The UniProt entry.
        start: First aligned residue of its sequence (1-based).
        end: Last aligned residue.

    Returns:
        Names, best first.
    """
    best = best_product(reference, start, end)
    if best is None:
        return [reference.name]

    def overlap(product):
        return max(0, min(end, product.end) - max(start, product.start) + 1)

    names = [best.name]
    for product in reference.products:
        separate = product.end < best.start or product.start > best.end
        if separate and overlap(product) >= 0.5 * (product.end - product.start + 1) and product.name not in names:
            names.append(product.name)
    return names


class UniProtMatch(Attribute):
    """Names entities after the UniProt proteins they come from.

    No setup needed: RCSB records which UniProt entry each entity comes from
    and which of its residues it covers. Only the UniProt entries the
    database's entities point to are downloaded, once, and kept in the
    database. Polyproteins are split into their mature products ("Chain"
    features), so SARS-CoV-2 nsp1 to nsp16 get their own names, such as
    "3C-like proteinase nsp5", although all come from ORF1ab. Other proteins
    get UniProt's protein name, e.g. "Angiotensin-converting enzyme 2".

    Entities RCSB has not mapped (yet) are aligned locally (BLOSUM62) with
    the UniProt entries already known to the database; the rest (antibodies,
    designed proteins) get ``unmatched``. Other polymers get their polymer
    type (``rna``, ``dna``).

    Names are UniProt's at the time an entry is first downloaded; later
    renames in UniProt do not move folders.

    Args:
        name: The attribute's name (default ``"protein"``).
        unmatched: Value for entities that match no UniProt entry; ``""``
            leaves them out, so an entry's folder is named after its other
            entities.
        rename: ``{UniProt name: your name}``, e.g.
            ``{"3C-like proteinase nsp5": "mpro"}``.
        min_identity: Smallest fraction of identical residues for a local
            alignment to count as a match.
    """

    name = "protein"
    level = "entity"
    many = True

    def __init__(self, *, name: str = "protein", unmatched: str = NOT_ASSIGNED,
                 rename: Mapping[str, str] = MappingProxyType({}), min_identity: float = 0.5):
        self.name = name
        self.unmatched = unmatched
        self.rename = dict(rename)
        self.min_identity = min_identity

    def __repr__(self) -> str:
        return f"{type(self).__name__}({', '.join(f'{k}={v!r}' for k, v in self.settings().items())})"

    def settings(self) -> dict:
        """Arguments that recreate this attribute.

        Returns:
            The options.
        """
        return {"name": self.name, "unmatched": self.unmatched, "rename": self.rename,
                "min_identity": self.min_identity}

    def references(self, accessions: Iterable[str], cache) -> dict[str, Reference]:
        """UniProt entries: the cached ones plus the given accessions, downloaded if new.

        Args:
            accessions: Accessions that are needed.
            cache: Where UniProt entries are kept.

        Returns:
            ``{accession: Reference}`` of everything known, oldest first.
        """
        known = {key: Reference.from_json(value) for key, value in cache.get("uniprot").items()}
        missing = sorted(set(accessions) - set(known))
        if missing:
            fetched = fetch_uniprot(missing)
            # Products shared with known entries keep the names already used.
            renamed = consistent_names([*known.values(), *fetched])[len(known):]
            cache.set("uniprot", {r.accession: r.to_json() for r in renamed})
            known.update({r.accession: r for r in renamed})
            for accession in set(missing) - {r.accession for r in fetched}:  # obsolete or merged in UniProt
                logger.warning("UniProt entry %s not found", accession)
        return known

    def compute(self, id: list[str], rcsb=None, cache=None) -> list[list[str]]:
        """Name entities.

        Args:
            id: Entity IDs.
            rcsb: For RCSB's UniProt mappings and the entities' sequences;
                default: a new ``RcsbClient``.
            cache: Where UniProt entries and mappings are kept.

        Returns:
            Per entity: names (several for fused constructs or chimeras), the
            polymer type, or ``unmatched``.
        """
        if not id:
            return []
        rcsb, cache = _services(rcsb, cache)
        polymers = rcsb.polymers(id)
        entities = [{"id": entity_id, **polymers.get(entity_id, {})} for entity_id in id]
        proteins = {e["id"] for e in entities if (e.get("polymer_type") or "protein").lower() == "protein"}
        mapped = rcsb.uniprot_alignments(sorted(proteins)) if proteins else {}
        cache.set("uniprot_alignment", {entity_id: mapped.get(entity_id, []) for entity_id in proteins})
        known = self.references({a["accession"] for found in mapped.values() for a in found}, cache)
        matcher = None
        values = {}
        for entity in tqdm(entities, desc="UniProt names", unit="entity", leave=False):
            if entity["id"] not in proteins:  # rna, dna, ...
                values[entity["id"]] = [entity["polymer_type"].lower()]
                continue
            names = []
            for alignment in mapped.get(entity["id"], []):
                if alignment["accession"] in known:
                    names += name_region(known[alignment["accession"]], alignment["start"], alignment["end"])
            if not names and known:
                matcher = matcher or _Matcher(list(known.values()), self.min_identity)
                names = matcher.names((entity.get("sequence") or "").upper())
            names = list(dict.fromkeys(self.rename.get(n, n) for n in names))
            values[entity["id"]] = names or ([self.unmatched] if self.unmatched else [])
        return [values[entity_id] for entity_id in id]


    def reference_sequences(self, records: list[dict], rcsb=None, cache=None) -> dict[str, list[dict]]:
        """The UniProt sequences entities were named after.

        Args:
            records: ``{"id": entity_id, "value": names}`` per entity.
            rcsb: For mappings ``compute`` did not keep; default: a new ``RcsbClient``.
            cache: Where ``compute`` kept UniProt entries and mappings.

        Returns:
            ``{entity_id: [{"name", "sequence", "start"}]}``: per UniProt
            entry RCSB maps the entity to, the mature product it covers (for
            split proteins such as polyproteins) or the whole sequence, in
            UniProt numbering. Entities without an RCSB mapping get none.
        """
        ids = [r["id"] for r in records]
        _, cache = _services(None, cache, need_rcsb=False)
        mapped = cache.get("uniprot_alignment", ids)
        missing = [i for i in ids if i not in mapped]
        if missing:  # named before the mappings were cached
            rcsb, _ = _services(rcsb, cache)
            fetched = rcsb.uniprot_alignments(missing)
            mapped.update({i: fetched.get(i, []) for i in missing})
            cache.set("uniprot_alignment", {i: mapped[i] for i in missing})
        known = self.references({a["accession"] for found in mapped.values() for a in found}, cache)
        found = {}
        for entity_id in ids:
            sequences = []
            for alignment in mapped.get(entity_id, []):
                reference = known.get(alignment["accession"])
                if reference is None:
                    continue
                product = best_product(reference, alignment["start"], alignment["end"])
                name, start, end = ((product.name, product.start, product.end) if product
                                    else (reference.name, 1, len(reference.sequence)))
                sequences.append({"name": self.rename.get(name, name), "sequence": reference.sequence[start - 1:end],
                                  "start": start, "id": reference.accession,
                                  "source": "UniProt" if start == 1 and end == len(reference.sequence)
                                  else f"UniProt, residues {start}-{end}",
                                  "url": f"https://www.uniprot.org/uniprotkb/{reference.accession}"})
            found[entity_id] = sequences
        return found


class _Matcher:
    """Local alignment of sequences against UniProt entries, pre-filtered by shared k-mers."""

    def __init__(self, references: Sequence[Reference], min_identity: float):
        from Bio.Align import PairwiseAligner, substitution_matrices

        self.references = list(references)
        self.min_identity = min_identity
        self.aligner = PairwiseAligner(mode="local", substitution_matrix=substitution_matrices.load("BLOSUM62"),
                                       open_gap_score=-10, extend_gap_score=-0.5)
        self.kmers: dict[str, set[int]] = {}
        for index, reference in enumerate(self.references):
            for i in range(len(reference.sequence) - KMER + 1):
                self.kmers.setdefault(reference.sequence[i:i + KMER], set()).add(index)
        self.found: dict[str, list[str]] = {}

    def candidates(self, sequence: str, keep: int = 3) -> list[int]:
        shared: dict[int, int] = {}
        for i in range(len(sequence) - KMER + 1):
            for index in self.kmers.get(sequence[i:i + KMER], ()):
                shared[index] = shared.get(index, 0) + 1
        return sorted(shared, key=lambda i: (-shared[i], i))[:keep]

    def names(self, sequence: str) -> list[str]:
        sequence = re.sub(r"[^A-Z]", "", sequence.replace("U", "C").replace("O", "K"))
        if sequence in self.found:
            return self.found[sequence]
        best = None
        for index in self.candidates(sequence):
            reference = self.references[index]
            alignment = self.aligner.align(sequence, reference.sequence)[0]
            blocks = list(zip(*alignment.aligned))
            aligned = sum(q_end - q_start for (q_start, q_end), _ in blocks)
            identical = sum(a == b for (q_start, q_end), (r_start, _) in blocks
                            for a, b in zip(sequence[q_start:q_end], reference.sequence[r_start:]))
            if not aligned or identical / aligned < self.min_identity or aligned < min(30, 0.5 * len(sequence)):
                continue
            if best is None or alignment.score > best[0]:
                best = (alignment.score, reference, blocks[0][1][0] + 1, blocks[-1][1][1])
        self.found[sequence] = name_region(*best[1:]) if best else []
        return self.found[sequence]


def describe(attribute) -> dict:
    """How an attribute is saved: its import path and settings.

    Args:
        attribute: An attribute object.

    Returns:
        ``{"class": "module:QualifiedName", "settings": {...}, "level", "many", "type"}``.
    """
    cls = type(attribute)
    settings = attribute.settings() if hasattr(attribute, "settings") else {}
    return {"class": f"{cls.__module__}:{cls.__qualname__}", "settings": settings, "level": attribute.level,
            "many": attribute.many, "type": column_type(attribute)}


def rebuild(description: dict):
    """Recreate an attribute saved with ``describe``.

    Args:
        description: ``{"class": ..., "settings": ...}``.

    Returns:
        The recreated object.

    Raises:
        ValueError: If the class cannot be imported or recreated.
    """
    try:
        return load_object(description["class"])(**description.get("settings", {}))
    except Exception as exc:  # noqa: BLE001 - explained to the user
        raise ValueError(f"cannot recreate {description['class']} ({exc})") from None


def load_object(spec: str) -> Callable:
    """Import ``"module.path:Name"`` (``Name`` may be dotted, e.g. a nested class).

    Args:
        spec: Module and attribute separated by a colon.

    Returns:
        The attribute.
    """
    module, _, name = spec.partition(":")
    if not name:
        raise ValueError(f"Expected 'module.path:Name', got {spec!r}")
    target = importlib.import_module(module)
    for part in name.split("."):
        target = getattr(target, part)
    return target
