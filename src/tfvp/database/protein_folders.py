"""Protein folders: a page, the reference sequences and the glycosylation sites of each protein's folder.

The original repository described each protein folder (``pdb/<protein>``)
with a ``README.md``, ``sequence_info.fasta``, ``proteome_information.txt``
from NCBI and NetNGlyc predictions of N-glycosylation sites. Here
``Database.write_protein_folders`` writes, from the database:

- ``sequence_info.fasta``: the reference sequences the folder's entities
  were named after (``FastaMatch``'s FASTA records or ``UniProtMatch``'s
  UniProt sequences, cut to the mature product);
- ``glycosylation.csv``: per reference sequence, every N-glycosylation
  sequon (N-X-S/T, X not P) and every asparagine with a glycan, with how
  many of the folder's structures model a glycan there;
- ``README.md``: the references with links and their sequence identity, the
  glycosylation table, the folder's structures per query, the RMSD heatmaps
  and the related folders (other folders with one of the same proteins).
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path, PurePosixPath

from tfvp.database.layout import fields

FASTA_NAME = "sequence_info.fasta"
GLYCOSYLATION_NAME = "glycosylation.csv"
README_NAME = "README.md"
SEQUON = re.compile(r"(?=(N[^P][ST]))")


def sequons(sequence: str, start: int = 1) -> dict[int, str]:
    """N-glycosylation sequons: N-X-S/T with X not P.

    Args:
        sequence: One-letter sequence.
        start: Number of its first residue.

    Returns:
        ``{position of the N: the sequon with the residue after it}``, e.g. ``{61: "NVTW"}``.
    """
    return {start + m.start(): sequence[m.start():m.start() + 4] for m in SEQUON.finditer(sequence.upper())}


def folder_template(layout: str, by: str) -> str:
    """The part of a layout up to the folder named after an attribute.

    Args:
        layout: E.g. ``"pdb/{protein}/{query}/{entry}"``.
        by: Attribute, e.g. ``"protein"``.

    Returns:
        E.g. ``"pdb/{protein}"``.

    Raises:
        ValueError: If no folder of the layout uses the attribute.
    """
    parts = PurePosixPath(layout).parts
    for index, part in enumerate(parts[:-1]):
        if re.search(r"\{" + re.escape(by) + r"[}\[.!:]", part):
            return "/".join(parts[:index + 1])
    raise ValueError(f"No folder of the layout {layout!r} is named after {by!r} (e.g. 'pdb/{{{by}}}/{{entry}}')")


class ProteinFoldersMixin:
    """``write_protein_folders``."""

    def protein_folders(self, by: str = "protein") -> dict[str, list[dict]]:
        """The folders named after an attribute, with their entries.

        Args:
            by: The attribute the folders are named after.

        Returns:
            ``{folder relative to the data root: [entries]}``.
        """
        template = folder_template(self.layout_template, by)
        grouped: dict[str, list[dict]] = defaultdict(list)
        for entry in self._entries():
            if entry["path"]:
                grouped[PurePosixPath(template.format(**fields(entry))).as_posix()].append(entry)
        return dict(sorted(grouped.items()))

    def write_protein_folders(self, by: str = "protein", folders="all") -> list[Path]:
        """Describe each protein's folder: ``README.md``, ``sequence_info.fasta`` and ``glycosylation.csv``.

        The folders are those the layout names after ``by`` (with
        ``"pdb/{protein}/{query}/{entry}"``: ``pdb/<protein>``); only
        folders that exist in the data root are written. Reference sequences
        come from the attribute (``FastaMatch`` or ``UniProtMatch``), the
        glycans modelled in each structure from the ``sequence`` step.
        ``validate`` and ``update`` write the folders of the entries they
        validated, ``write_readmes`` all of them.

        Args:
            by: The attribute the folders are named after.
            folders: Folders (relative to the data root) to write, or ``"all"``.

        Returns:
            The README files written.

        Raises:
            ValueError: If the layout has no folder named after ``by``.
        """
        from tfvp.database.context import StepContext

        context = StepContext(self)
        grouped = self.protein_folders(by)
        values = {folder: {v for e in entries for v in e["attributes"].get(by, [])}
                  for folder, entries in grouped.items()}
        written = []
        for folder, entries in grouped.items():
            if folders != "all" and folder not in folders:
                continue
            directory = self.data_root / folder
            if not directory.is_dir():
                continue
            references = _references(context, entries, by)
            glycosylation = _glycosylation(self, entries, references)
            related = sorted(other for other, names in values.items() if other != folder and names & values[folder])
            (directory / FASTA_NAME).write_text(_fasta(references), encoding="utf-8")
            (directory / GLYCOSYLATION_NAME).write_text(_csv(glycosylation), encoding="utf-8")
            netnglyc = self._netnglyc(directory) if references else None
            readme = directory / README_NAME
            readme.write_text(_readme(self, folder, entries, references, glycosylation, related, netnglyc),
                              encoding="utf-8")
            written.append(readme)
        return written


    def _netnglyc(self, directory: Path) -> dict | None:
        """NetNGlyc's predictions for a protein folder, if the database has NetNGlyc (``{"error"}`` if it failed)."""
        import logging

        from tfvp.validate.licensed.netnglyc import predict

        tool = self.tools.get("netnglyc")
        if tool is None:
            return None
        try:
            return predict(tool, directory / FASTA_NAME, directory / "licensed" / "netnglyc")
        except Exception as exc:  # noqa: BLE001 - the folder is still described, with the error
            logging.getLogger(__name__).warning("NetNGlyc failed for %s: %s", directory, exc)
            return {"error": str(exc)}


def _references(context, entries: list[dict], by: str) -> list[dict]:
    """The reference sequences of a folder's entities, each once, with the entries that use it.

    Where the ``sequence`` step aligned an entity, only the reference it chose
    counts (a search may match an entity with the same protein of related
    organisms too); otherwise every candidate does.
    """
    from tfvp.validate.base import succeeded

    found: dict[tuple, dict] = {}
    for entry in entries:
        entities = context.entities(entry["id"])
        values = {entity_id: attributes.get(by) for entity_id, attributes in entities.items()}
        record = context.validation(entry["id"], "sequence")
        chosen = {}
        if record and succeeded(record["status"]) and record["result"]:
            chosen = {f"{entry['id']}_{e['entity']}": e.get("reference_id")
                      for e in record["result"].get("entities", []) if e.get("reference")}
        for entity_id, candidates in context.references(values, by).items():
            if entity_id in chosen:
                candidates = [c for c in candidates if c.get("id") == chosen[entity_id]] or candidates
            for reference in candidates:
                key = (reference["name"], reference.get("id"), reference["sequence"])
                found.setdefault(key, {**reference, "entries": set()})["entries"].add(entry["id"])
    return sorted(found.values(), key=lambda r: (r["name"], r.get("source") or "", r.get("id") or ""))


def _glycosylation(db, entries: list[dict], references: list[dict]) -> list[dict]:
    """Per reference: sequons and modelled glycans, with counts over the folder's structures."""
    from tfvp.validate.base import succeeded

    results = []
    for entry in entries:
        record = db.store.validations(entry["id"]).get("sequence")
        if record and succeeded(record["status"]) and record["result"]:
            results.append((entry["id"], record["result"].get("entities", [])))
    rows = []
    for reference in references:
        aligned, glycans = set(), defaultdict(set)
        for entry_id, entities in results:
            for entity in entities:
                if entity.get("reference") == reference["name"] and entity.get("reference_id") == reference.get("id"):
                    aligned.add(entry_id)
                    for position in entity.get("glycans", []):
                        glycans[position].add(entry_id)
        motifs = sequons(reference["sequence"], reference.get("start", 1))
        offset = reference.get("start", 1)
        for position in sorted(set(motifs) | set(glycans)):
            index = position - offset
            residue = reference["sequence"][index] if 0 <= index < len(reference["sequence"]) else "?"
            rows.append({"protein": reference["name"], "reference": reference.get("id") or "", "position": position,
                         "residue": residue, "sequon": motifs.get(position, ""), "glycan_in": len(glycans[position]),
                         "structures": len(aligned), "entries": sorted(glycans[position])})
    return rows


def _fasta(references: list[dict]) -> str:
    lines = []
    for reference in references:
        source = f" [{reference['source']}]" if reference.get("source") else ""
        lines.append(f">{reference.get('id') or reference['name']} {reference['name']}{source}")
        sequence = reference["sequence"]
        lines += [sequence[i:i + 60] for i in range(0, len(sequence), 60)]
    return "\n".join(lines) + "\n" if lines else ""


def _csv(rows: list[dict]) -> str:
    lines = ["protein,reference,position,residue,sequon,structures_with_glycan,structures_aligned,entries_with_glycan"]
    lines += [f"{r['protein']},{r['reference']},{r['position']},{r['residue']},{r['sequon']},{r['glycan_in']},"
              f"{r['structures']},{' '.join(r['entries'])}" for r in rows]
    return "\n".join(lines) + "\n"


def _identity(first: str, second: str) -> float | None:
    from tfvp.validate.comparisons.sequence import align_reference

    return align_reference(second.upper(), [{"name": "", "sequence": first, "start": 1}]).get("identity")


def _readme(db, folder: str, entries: list[dict], references: list[dict], glycosylation: list[dict],
            related: list[str], netnglyc: dict | None = None) -> str:
    directory = db.data_root / folder
    name = PurePosixPath(folder).name
    by_query: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        for query in entry["queries"] or ["no_query"]:
            by_query[query].append(entry)
    counts = ", ".join(f"{query}: {len(found)}" for query, found in sorted(by_query.items()))
    lines = [f"# {name}", "", f"{len(entries)} structures ({counts}).", ""]

    if references:
        lines += ["## Sequence information", "", "| Protein | Reference | Source | Residues | Structures |",
                  "|---|---|---|---|---|"]
        for r in references:
            accession = f"[{r['id']}]({r['url']})" if r.get("url") else (r.get("id") or "–")
            start = r.get("start", 1)
            lines.append(f"| {r['name']} | {accession} | {r.get('source') or '–'} | "
                         f"{start}-{start + len(r['sequence']) - 1} | {len(r['entries'])} |")
        pairs = []
        for i, first in enumerate(references):
            for second in references[i + 1:]:
                if first["name"] == second["name"]:
                    identity = _identity(first["sequence"], second["sequence"])
                    if identity is not None:
                        pairs.append(f"- {first['name']}: {first.get('id')} ({first.get('source')}) and "
                                     f"{second.get('id')} ({second.get('source')}): {identity:.1f} % identical")
        if pairs:
            lines += ["", "Sequence identity between the references:", "", *pairs]
        lines += ["", f"All reference sequences: [{FASTA_NAME}]({FASTA_NAME})", ""]

    if glycosylation:
        lines += ["## N-glycosylation", "",
                  "N-glycosylation sequons (N-X-S/T, X not P) in the reference sequences, and asparagines with "
                  "an N-linked glycan in the structures of this folder (from the `sequence` step). A sequon is "
                  "where a glycan can be attached; the original task force scored them with the NetNGlyc 1.0 "
                  "server" + (", whose predictions are in the next section." if netnglyc else
                              ", which is licensed and not run here."), "",
                  "| Protein | Reference | Position | Sequon | Glycan modelled in |", "|---|---|---|---|---|"]
        for r in glycosylation:
            modelled = f"{r['glycan_in']} of {r['structures']}" if r["structures"] else "–"
            lines.append(f"| {r['protein']} | {r['reference'] or '–'} | {r['residue']}{r['position']} | "
                         f"{r['sequon'] or 'no sequon'} | {modelled} |")
        lines += ["", f"As a table: [{GLYCOSYLATION_NAME}]({GLYCOSYLATION_NAME})", ""]

    if netnglyc:
        lines += _netnglyc_section(netnglyc)

    lines += ["## Structures", ""]
    for query, found in sorted(by_query.items()):
        links = ", ".join(f"[{e['id']}]({PurePosixPath(e['path']).relative_to(folder).as_posix()})"
                          for e in sorted(found, key=lambda e: e["id"]))
        lines += [f"**{query}**: {links}", ""]
    heatmaps = sorted({(directory / PurePosixPath(e["path"]).relative_to(folder)).parent / "heatmap.png"
                       for e in entries} | {directory / "heatmap.png"})
    heatmaps = [h for h in heatmaps if h.is_file()]
    if heatmaps:
        lines += ["RMSD heatmaps: " + ", ".join(
            f"[{h.parent.relative_to(directory).as_posix() if h.parent != directory else name}]"
            f"({h.relative_to(directory).as_posix()})" for h in heatmaps), ""]

    if related:
        lines += ["## Related folders", "", "Other folders with one of these proteins: " + ", ".join(
            f"[{PurePosixPath(other).name}]({_relative(folder, other)})" for other in related), ""]
    return "\n".join(lines).rstrip() + "\n"


def _netnglyc_section(record: dict) -> list[str]:
    """README lines for NetNGlyc's predictions, labelled as licensed software."""
    lines = ["## N-glycosylation predicted by NetNGlyc (licensed software)", ""]
    if "error" in record:
        return [*lines, f"NetNGlyc failed: {record['error']}", ""]
    provenance = record["provenance"]
    program = f"{provenance['program']} {provenance.get('version') or ''}".strip()
    lines += [f"Predicted with {program} on the validating computer (`{'; '.join(record['run'])}`), not with "
              "open-source software. Potential above 0.5: likely site; `+` to `++++` rate the potential and the "
              "jury agreement. Files: [licensed/netnglyc](licensed/netnglyc). Please cite Gupta & Brunak (2002) "
              "Pac. Symp. Biocomput. 310–322.", ""]
    if not record["sites"]:
        return [*lines, "No sites predicted.", ""]
    lines += ["| Sequence | Position | Sequon | Potential | Jury | Result |", "|---|---|---|---|---|---|"]
    lines += [f"| {s['sequence']} | {s['position']} | {s['sequon']} | {s['potential']:.4f} | {s['jury']} | "
              f"{s['result']} |" for s in record["sites"]]
    return [*lines, ""]


def _relative(start: str, target: str) -> str:
    import os

    return PurePosixPath(os.path.relpath(target, start)).as_posix()
