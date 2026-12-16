"""Sequence alignment: the deposited sequence against its reference, and against what was modelled.

The original pipeline's ``align.py`` appended to one
``structure_sequence_alignment.txt`` per protein folder. Here each entry gets
its own ``validation/sequence_alignment.txt``, rewritten when the entry is
validated again, and per polymer entity of the mmCIF model:

- **Reference vs deposited**: the entity's sequence aligned with the
  reference sequence of its name (from the attribute that named it, see
  ``SequenceAlignment``): identity, and the residues that differ, in the
  reference's numbering (e.g. ``N501Y``).
- **Deposited vs modelled**: per chain, the deposited residues without
  coordinates, as ranges of the entity's sequence numbering.
- **Glycans**: the asparagines with an N-linked glycan in the model, in the
  reference's numbering where the entity aligns with a reference (used by
  the protein folders' pages, see ``tfvp.Database.write_protein_folders``).

Chains come from the model itself (each residue's entity), not from entity
numbers turned into chain letters as before.
"""

from __future__ import annotations

from pathlib import Path

from tfvp.validate.base import Metric, Validator

REPORT_NAME = "sequence_alignment.txt"
NOT_ASSIGNED = ("not_assigned", "")


def _first(entities: list[dict], key: str, pick):
    values = [e[key] for e in entities if e.get(key) is not None]
    return pick(values) if values else None


class SequenceAlignment(Validator):
    """Align each polymer entity with its reference sequence and with its modelled residues.

    Reference sequences come from the attribute named by ``reference``
    (``FastaMatch`` and ``UniProtMatch`` give them, from what they cached
    while naming the entities). Where an entity has several candidates (a
    FASTA file with several strains of a protein), the best-scoring alignment
    is kept. Alignments are global with free end gaps (BLOSUM62), so
    constructs covering part of a protein align with that part.

    Needs the mmCIF model; runs on any entry. A comparison step: it takes
    ``db``, so the database runs it after the other steps, in the main
    process; from ``db`` it reads the entities a query matched and their
    reference sequences. Called without ``db`` (``db=None``), only the
    deposited and modelled residues are compared.

    Options:
        reference: Attribute whose values name the reference sequences
            (default ``"protein"``); ``""`` for no reference alignment.

    Output: ``validation/sequence_alignment.txt``.
    """

    name = "sequence"
    version = 3  # 2: glycosylated asparagines; 3: tags at construct ends are not mutations
    metrics = {
        "identity": Metric("Lowest sequence identity of an entity to its reference", better="higher", unit="%"),
        "mutations": Metric("Residues that differ from the reference sequences"),
        "unmodelled": Metric("Deposited polymer residues without coordinates", better="lower", unit="%"),
    }

    def run(self, entry_id: str, cif_path: Path, entry_dir: Path, db=None) -> dict:
        """Align the entry's polymer entities and write ``validation/sequence_alignment.txt``.

        Args:
            entry_id: The entry.
            cif_path: Its mmCIF model.
            entry_dir: Its folder.
            db: The database (``tfvp.database.context.StepContext``), for
                reference sequences; ``None`` for none.

        Returns:
            ``{"report", "entities", "identity", "mutations", "unmodelled"}``.
        """
        import gemmi

        structure = gemmi.read_structure(str(cif_path))
        if not structure.entities:
            structure.setup_entities()
        chains: dict[str, list[tuple[str, set[int]]]] = {}
        for chain in structure[0]:
            polymer = chain.get_polymer()
            if len(polymer):
                modelled = {residue.label_seq for residue in polymer if residue.label_seq is not None}
                chains.setdefault(polymer[0].entity_id, []).append((chain.name, modelled))
        entities = [e for e in structure.entities
                    if e.entity_type == gemmi.EntityType.Polymer and e.full_sequence]
        references = self._references(db, entry_id.lower(), [e.name for e in entities])
        glycans = glycosylated(structure)
        results = []
        for entity in entities:
            deposited = _one_letter(entity.full_sequence)
            result = {"entity": entity.name, "chains": [name for name, _ in chains.get(entity.name, [])],
                      "length": len(deposited), "unmodelled": {}}
            for name, modelled in chains.get(entity.name, []):
                result["unmodelled"][name] = sorted(set(range(1, len(deposited) + 1)) - modelled)
            candidates = references.get(f"{entry_id.lower()}_{entity.name}", [])
            if candidates and entity.polymer_type in (gemmi.PolymerType.PeptideL, gemmi.PolymerType.PeptideD):
                result.update(align_reference(deposited, candidates))
            positions = sorted(glycans.get(entity.name, set()))
            if positions:
                result["glycans_deposited"] = positions
                if "mapping" in result:
                    result["glycans"] = sorted({result["mapping"][p] for p in positions if p in result["mapping"]})
            result["deposited"] = deposited
            results.append(result)
        report = Path(entry_dir) / "validation" / REPORT_NAME
        report.parent.mkdir(parents=True, exist_ok=True)
        temporary = report.with_suffix(".tmp")
        temporary.write_text(render_report(entry_id, results), encoding="utf-8")
        temporary.replace(report)
        return summarize(results, report)

    def _references(self, db, entry_id: str, entity_names: list[str]) -> dict[str, list[dict]]:
        attribute = self.options.get("reference", "protein")
        if db is None or not attribute:
            return {}
        known = db.entities(entry_id)
        values = {f"{entry_id}_{name}": known[f"{entry_id}_{name}"].get(attribute)
                  for name in entity_names if f"{entry_id}_{name}" in known}
        return db.references(values, attribute)


def summarize(results: list[dict], report: Path) -> dict:
    """The step's result from its per-entity alignments.

    Args:
        results: Per polymer entity, as ``SequenceAlignment.run`` computes them
            (with ``deposited``, ``alignment`` and ``mapping``, left out here).
        report: The alignment report written.

    Returns:
        ``{"report", "entities", "identity", "mutations", "unmodelled"}``:
        unmodelled residues per chain as ranges, the lowest identity, the
        number of mutations (``None`` without reference alignments) and the
        % of deposited residues without coordinates.
    """
    entities = [{key: value for key, value in e.items() if key not in ("deposited", "alignment", "mapping")}
                for e in results]
    for e in entities:
        e["unmodelled"] = {chain: ranges(missing) for chain, missing in e["unmodelled"].items()}
    residues = sum(e["length"] * len(e["unmodelled"]) for e in entities)
    unmodelled = sum(len(missing) for e in results for missing in e["unmodelled"].values())
    return {
        "report": report,
        "entities": entities,
        "identity": _first(entities, "identity", min),
        "mutations": sum(len(e.get("mutations", [])) for e in entities) if any(
            "mutations" in e for e in entities) else None,
        "unmodelled": round(100 * unmodelled / residues, 2) if residues else None,
    }


def glycosylated(structure) -> dict[str, set[int]]:
    """Asparagines with an N-linked glycan in a model.

    Args:
        structure: A gemmi structure read from mmCIF.

    Returns:
        ``{entity name: {residue number in the deposited sequence}}``: the
        asparagines whose ND2 is covalently linked to a residue that is not
        an amino acid, in any chain.
    """
    import gemmi

    found: dict[str, set[int]] = {}
    for connection in structure.connections:
        if connection.type != gemmi.ConnectionType.Covale:
            continue
        for asparagine, other in ((connection.partner1, connection.partner2),
                                  (connection.partner2, connection.partner1)):
            if asparagine.res_id.name != "ASN" or asparagine.atom_name != "ND2":
                continue
            info = gemmi.find_tabulated_residue(other.res_id.name)
            if info is not None and (info.is_amino_acid() or info.is_water()):
                continue
            residue = structure[0].find_cra(asparagine).residue
            if residue is not None and residue.label_seq is not None:
                found.setdefault(residue.entity_id, set()).add(residue.label_seq)
    return found


def _one_letter(residues) -> str:
    """One-letter sequence of an entity's residue names.

    Modified residues count as their parent (selenomethionine MSE as M,
    phosphoserine SEP as S: gemmi gives them lower-case codes); with
    microheterogeneity (``"ALA,GLY"``) the first residue counts; anything
    else unknown is ``X``.
    """
    import gemmi

    letters = []
    for name in residues:
        residue = gemmi.find_tabulated_residue(name.split(",")[0])
        code = residue.one_letter_code if residue is not None else " "
        letters.append(code.upper() if code.isalpha() else "X")
    return "".join(letters)


def _aligner():
    from Bio.Align import PairwiseAligner, substitution_matrices

    return PairwiseAligner(mode="global", substitution_matrix=substitution_matrices.load("BLOSUM62"),
                           open_gap_score=-10, extend_gap_score=-0.5, end_gap_score=0)


def align_reference(sequence: str, candidates: list[dict]) -> dict:
    """Align a sequence with the best of its candidate reference sequences.

    Args:
        sequence: One-letter sequence (``X`` for unknown residues).
        candidates: ``[{"name", "sequence", "start"}]``.

    Returns:
        ``{"reference", "reference_id", "reference_start", "reference_end",
        "identity", "aligned", "mutations", "alignment", "mapping"}``:
        identity in % of the aligned residues, mutations as ``"N501Y"`` in
        the reference's numbering (unknown residues are not counted), the
        alignment as text, and ``{position in sequence: position in
        reference}`` (both 1-based, reference numbering) for aligned residues.
        Only the part between the first and last run of ``ANCHOR``
        identical residues counts (see ``_anchored``); differences outside
        it, usually expression tags, are ``terminal_differences``.
    """
    aligner = _aligner()
    best = None
    for candidate in candidates:
        reference = candidate["sequence"].upper()
        if not reference:
            continue
        alignment = aligner.align(reference, sequence)[0]
        if best is None or alignment.score > best[0].score:
            best = (alignment, candidate, reference)
    if best is None:
        return {}
    alignment, candidate, reference = best
    # Aligned columns: (position in sequence, position in reference, reference letter, sequence letter).
    columns = []
    for (r_start, r_end), (s_start, _) in zip(*alignment.aligned):
        r_start, r_end, s_start = int(r_start), int(r_end), int(s_start)
        for offset in range(r_end - r_start):
            columns.append((s_start + offset + 1, candidate["start"] + r_start + offset,
                            reference[r_start + offset], sequence[s_start + offset]))
    first, last = _anchored(columns)
    core = columns[first:last + 1]
    terminal = [c for c in columns[:first] + columns[last + 1:] if c[2] != c[3] and "X" not in (c[2], c[3])]
    identical = sum(c[2] == c[3] for c in core)
    return {
        "reference": candidate["name"],
        "reference_id": candidate.get("id"),
        "reference_start": core[0][1] if core else None,
        "reference_end": core[-1][1] if core else None,
        "identity": round(100 * identical / len(core), 2) if core else None,
        "aligned": len(core),
        "mutations": [f"{ours}{position}{theirs}" for _, position, ours, theirs in core
                      if ours != theirs and "X" not in (ours, theirs)],
        "terminal_differences": [f"{ours}{position}{theirs}" for _, position, ours, theirs in terminal],
        "alignment": format(alignment),
        "mapping": {seq_position: ref_position for seq_position, ref_position, _, _ in core},
    }


ANCHOR = 5  # identical residues in a row that mark where the construct starts and ends matching the reference


def _anchored(columns: list[tuple]) -> tuple[int, int]:
    """First and last aligned column of the part that really matches the reference.

    With free end gaps, tags and linkers at a construct's ends (``GSHM``,
    His tags) are aligned with whatever reference residues lie next to the
    construct and would show up as mutations. The matching part starts at
    the first run of ``ANCHOR`` identical residues and ends at the last,
    extended outwards over isolated differences (a real mutation near an
    end) but not over a stretch of them (a tag); differences outside it are
    reported apart, as terminal differences.
    Sequences without such a run (very short or very different ones) keep
    all columns.
    """
    same = [c[2] == c[3] for c in columns]

    def adjacent(i, j):  # consecutive in both sequences: no gap between the two columns
        return columns[j][0] - columns[i][0] == 1 and columns[j][1] - columns[i][1] == 1

    runs = [i for i in range(len(same) - ANCHOR + 1)
            if all(same[i:i + ANCHOR]) and all(adjacent(j, j + 1) for j in range(i, i + ANCHOR - 1))]
    if not runs:
        return 0, len(columns) - 1
    first, last = runs[0], runs[-1] + ANCHOR - 1
    # Extend outwards over isolated differences: a column stays in while the
    # window of ANCHOR columns starting (or ending) at it is mostly identical.
    # A difference is only taken in if the residue beyond it matches again (or
    # it is the very end): the edge of a tag is followed by more differences.
    while (first > 0 and adjacent(first - 1, first) and sum(same[first - 1:first - 1 + ANCHOR]) >= ANCHOR - 1
           and (same[first - 1] or first < 2 or same[first - 2])):
        first -= 1
    while (last < len(same) - 1 and adjacent(last, last + 1) and sum(same[last + 2 - ANCHOR:last + 2]) >= ANCHOR - 1
           and (same[last + 1] or last > len(same) - 3 or same[last + 2])):
        last += 1
    return first, last


def ranges(numbers: list[int]) -> str:
    """Numbers as ranges, e.g. ``[1, 2, 3, 7]`` → ``"1-3, 7"``."""
    parts, start, previous = [], None, None
    for number in sorted(numbers):
        if start is None:
            start = previous = number
        elif number == previous + 1:
            previous = number
        else:
            parts.append(f"{start}-{previous}" if previous > start else str(start))
            start = previous = number
    if start is not None:
        parts.append(f"{start}-{previous}" if previous > start else str(start))
    return ", ".join(parts)


def render_report(pdb_id: str, entities: list[dict]) -> str:
    """The text of ``sequence_alignment.txt``.

    Args:
        pdb_id: The entry.
        entities: Per polymer entity, as ``SequenceAlignment.run`` computes them.

    Returns:
        The report.
    """
    lines = [f"Sequence alignment of {pdb_id.lower()}, written by tfvp.",
             "Reference vs deposited: Biopython global alignment (BLOSUM62, free end gaps); target = reference, "
             "query = deposited sequence.",
             "Deposited vs modelled: residues of the deposited sequence without coordinates in the model "
             "(numbered from 1 along the deposited sequence).", ""]
    for entity in entities:
        chains = ", ".join(entity["chains"]) or "none modelled"
        if entity.get("reference"):
            lines += [f">Entity {entity['entity']} (chains {chains}) vs reference {entity['reference']} "
                      f"(residues {entity['reference_start']}-{entity['reference_end']})",
                      f"Identity: {entity['identity']} % of {entity['aligned']} aligned residues",
                      "Mutations (reference numbering): " + (", ".join(entity["mutations"]) or "none"),
                      "Terminal differences, outside the matching part (usually tags): "
                      + (", ".join(entity.get("terminal_differences", [])) or "none"),
                      entity["alignment"].rstrip(), ""]
        else:
            lines += [f">Entity {entity['entity']} (chains {chains}): no reference sequence", entity["deposited"], ""]
        if entity.get("glycans_deposited"):
            numbered = (", ".join(f"N{p}" for p in entity["glycans"]) + " (reference numbering)"
                        if "glycans" in entity else ", ".join(f"N{p}" for p in entity["glycans_deposited"]))
            lines.append(f"N-linked glycans modelled at: {numbered}")
        for chain, missing in entity["unmodelled"].items():
            lines.append(f">Entity {entity['entity']}, chain {chain}: deposited vs modelled")
            lines.append(f"Unmodelled: {ranges(missing) or 'none'} ({len(missing)} of {entity['length']} residues)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
