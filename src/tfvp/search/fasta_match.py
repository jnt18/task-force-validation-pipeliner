"""``FastaMatch``: the reference sequence each entity matches, from FASTA files.

As the original task force pipeline did with its curated FASTA files
(``tfvp/fasta/``).
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tqdm.auto import tqdm

from tfvp.search.base import NOT_ASSIGNED, Attribute, services

logger = logging.getLogger("tfvp.search.fasta_match")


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
        rcsb, cache = services(rcsb, cache)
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
        _, cache = services(rcsb, cache, need_rcsb=False)
        cached = cache.get(self.namespace, [r["id"] for r in records])
        found = {}
        for record in records:
            indices = cached.get(record["id"]) or [i for i, (name, _) in enumerate(self.proteins)
                                                   if name == record["value"]]
            found[record["id"]] = [{"name": self.records[i]["name"], "sequence": self.records[i]["sequence"],
                                    "start": 1, "id": self.records[i]["id"], "source": self.records[i]["source"],
                                    "url": accession_url(self.records[i]["id"])} for i in indices]
        return found
