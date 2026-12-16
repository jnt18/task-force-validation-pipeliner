"""``UniProtMatch``: the UniProt proteins each entity comes from (the default ``protein`` attribute).

As mapped by RCSB, with polyproteins split into their mature products, so
SARS-CoV-2 nsp1-nsp16 get their own names although they all come from
ORF1ab.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from tqdm.auto import tqdm

from tfvp.search.base import NOT_ASSIGNED, Attribute, services

logger = logging.getLogger("tfvp.search.uniprot_match")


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
        rcsb, cache = services(rcsb, cache)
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
        _, cache = services(None, cache, need_rcsb=False)
        mapped = cache.get("uniprot_alignment", ids)
        missing = [i for i in ids if i not in mapped]
        if missing:  # named before the mappings were cached
            rcsb, _ = services(rcsb, cache)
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
