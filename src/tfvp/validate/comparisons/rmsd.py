"""Structure comparison: Cα/P RMSD to the other entries in the same folder.

The original pipeline's ``RMSD.py`` compared each week's new entries with the
older ones of the same protein and appended to ``RMSD.csv`` and
``heatmap.png`` in the protein folder. Here the comparisons are stored in the
database (table ``rmsd_pair``), so each pair of entries is superposed once
per pair of models (major versions):

- each entry is compared with the other entries in the folder its own
  folder is in (``depth=0``), or in the folder ``depth`` levels above;
- per pair of entries, every pair of chains of matching entities (sharing a
  value of the ``match`` attribute, e.g. the same protein) is superposed on
  its Cα (protein) or P (nucleic acid) atoms with gemmi, and the lowest RMSD
  is kept (the original kept the highest, although it meant the best);
- each entry's comparisons go to ``validation/rmsd.csv``, and its lowest and
  median RMSD become metrics;
- after a run, ``heatmap.png`` of every folder compared in is redrawn there.
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path

from tfvp.rcsb import same_model
from tfvp.validate.base import Metric, ValidationStep

logger = logging.getLogger(__name__)
CSV_NAME = "rmsd.csv"
HEATMAP_NAME = "heatmap.png"
NOT_ASSIGNED = {"not_assigned", "unmatched", ""}


def _median(values: list[float]) -> float | None:
    values = sorted(values)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def summarize_pairs(entry_id: str, pairs: list[dict]) -> dict:
    """An entry's numbers from its comparisons.

    Args:
        entry_id: The entry.
        pairs: ``rmsd_pair`` rows involving it.

    Returns:
        ``{"compared", "rmsd_min", "closest", "rmsd_median"}`` (RMSD in Å).
    """
    values = sorted((row["rmsd"], row["entry_2"] if row["entry_1"] == entry_id else row["entry_1"])
                    for row in pairs if row["rmsd"] is not None)
    return {"compared": len(values), "rmsd_min": values[0][0] if values else None,
            "closest": values[0][1] if values else None,
            "rmsd_median": round(_median([v for v, _ in values]), 3) if values else None}


class RmsdStep(ValidationStep):
    """Compare an entry with the other entries in its folder (Cα/P RMSD after superposition).

    A comparison step: it takes ``db``, so the database runs it after the
    other steps, in the main process. From ``db`` it reads the entry's
    folder and version, the other entries under the compared folder, their
    models (only on disk, so not with ``keep_files=False``), the entities a
    query matched and the comparisons already stored; it stores new
    comparisons with ``db.set_pairs``. Only chains of entities a query
    matched are compared.

    Options:
        depth: 0 (default) compares with the entries in the folder the
            entry's folder is in; 1 with those one folder above, and so on.
            With the layout ``"pdb/{protein}/{query}/{entry}"``, 0 compares
            within a protein and query, 1 within a protein across queries.
        match: Entity-level attribute whose values must be shared for two
            chains to be compared (default ``"protein"``); ``""`` compares all
            chains of the entities a query matched.
        min_coverage: Fraction of the shorter chain's residues that must be
            superposed for an RMSD to count (default 0.5), so that chains
            sharing a short stretch are not taken for the closest.
        heatmap: Draw ``heatmap.png`` in each folder compared in (default
            ``True``; needs matplotlib).

    Output: ``validation/rmsd.csv`` and ``heatmap.png`` in the compared folder.
    """

    name = "rmsd"
    metrics = {
        "rmsd_min": Metric("Lowest Cα/P RMSD to another entry in the folder", unit="Å"),
        "rmsd_median": Metric("Median Cα/P RMSD to the other entries in the folder", unit="Å"),
        "compared": Metric("Entries compared with"),
    }

    def __init__(self, **options):
        super().__init__(**options)
        self.depth = int(options.get("depth", 0))
        self.match = options.get("match", "protein")
        self.min_coverage = float(options.get("min_coverage", 0.5))
        self.heatmap = bool(options.get("heatmap", True))
        self.settings = {"match": self.match, "min_coverage": self.min_coverage}
        # Per run, not per entry: the folders compared in (for ``finish``) and the models read.
        self.folders: set[str] = set()
        self._models: dict[tuple[str, str], list] = {}

    def run(self, entry_id: str, cif_path: Path, entry_dir: Path, db) -> dict:
        """Compare the entry's model with those of the other entries in its folder.

        Args:
            entry_id: The entry.
            cif_path: Its mmCIF model.
            entry_dir: Its folder; the CSV goes to ``validation/rmsd.csv`` in it.
            db: The database (``tfvp.database.context.StepContext``).

        Returns:
            ``{"compared", "rmsd_min", "closest", "rmsd_median", "folder",
            "unavailable", "report", "heatmap"}``.
        """
        from tfvp.database.context import folder_above

        entry_id = entry_id.lower()
        me = db.entry(entry_id)
        if me is None or not me["path"]:
            raise RuntimeError(f"{entry_id} is not in the database, so it cannot be compared with other entries")
        folder = folder_above(me["path"], self.depth)
        others = [e for e in db.entries_under(folder) if e["id"] != entry_id]
        known = db.pairs(entry_id)
        mine = self._model(db, entry_id, me["version"], Path(cif_path))
        rows, unavailable = [], 0
        for other in others:
            stored = known.get(other["id"])
            if (stored and same_model(stored["version"], me["version"])
                    and same_model(stored["other_version"], other["version"])
                    and stored["settings"] == self.settings):
                continue
            theirs = self._model(db, other["id"], other["version"])
            if theirs is None:
                unavailable += 1
                continue
            best = compare(mine, theirs, self.min_coverage)
            rows.append({"entry": entry_id, "other": other["id"], "version": me["version"],
                         "other_version": other["version"], "settings": self.settings, **best})
        db.set_pairs(rows)
        self.folders.add(folder)
        pairs = db.current_pairs([entry_id, *(o["id"] for o in others)])
        mine_pairs = [row for row in pairs if entry_id in (row["entry_1"], row["entry_2"])]
        report = Path(entry_dir) / "validation" / CSV_NAME
        write_csv(report, entry_id, mine_pairs)
        heatmap = db.data_root / folder / HEATMAP_NAME
        return {**summarize_pairs(entry_id, mine_pairs), "folder": folder or ".", "unavailable": unavailable,
                "report": report,
                "heatmap": Path(os.path.relpath(heatmap, entry_dir)).as_posix() if self.heatmap else None}

    def finish(self, db) -> None:
        """Update the other entries of each folder compared in: their CSV, their numbers and the heatmap."""
        done = db.succeeded(self.name)
        for folder in sorted(self.folders):
            entries = db.entries_under(folder)
            pairs = db.current_pairs(e["id"] for e in entries)
            for entry in entries:
                if entry["id"] not in done:
                    continue
                mine = [row for row in pairs if entry["id"] in (row["entry_1"], row["entry_2"])]
                summary = summarize_pairs(entry["id"], mine)
                db.update_result(entry["id"], self.name, summary)
                db.set_metrics(entry["id"], self.name, {name: spec.value(name, summary)
                                                        for name, spec in self.metrics.items()})
                directory = db.data_root / entry["path"] / "validation"
                if directory.is_dir():
                    write_csv(directory / CSV_NAME, entry["id"], mine)
            if self.heatmap and len({e for row in pairs if row["rmsd"] is not None
                                     for e in (row["entry_1"], row["entry_2"])}) > 1:
                try:
                    draw_heatmap(pairs, db.data_root / folder / HEATMAP_NAME, title=folder or "all entries")
                except ImportError:
                    logger.warning("matplotlib is not installed, so no heatmap was drawn; install tfvp[validate]")
        self.folders.clear()
        self._models.clear()

    def _model(self, db, entry_id: str, version: str, path: Path | None = None) -> list | None:
        """An entry's chains to compare, loaded once per run (``None`` if its model is not on disk)."""
        key = (entry_id, version)
        if key not in self._models:  # a model that is missing now may be downloaded later in the run
            if path is None:  # another entry: only its model of this revision counts
                path = db.model_file(entry_id, version)
            if path is None:
                return None
            self._models[key] = load_chains(path, entry_id, db.entities(entry_id), self.match)
        return self._models[key]


def load_chains(path: Path, entry_id: str, entities: dict[str, dict], match: str) -> list:
    """The chains of an mmCIF model that a comparison uses, reduced to their Cα and P atoms.

    Args:
        path: The mmCIF file.
        entry_id: The entry.
        entities: ``{entity_id: {attribute: value}}`` of the entities a
            query matched (``StepContext.entities``); other chains are left out.
        match: Attribute whose values chains must share to be compared; ``""``: none.

    Returns:
        ``[(chain name, values, polymer, polymer type, structure)]``; the
        structure is kept so the polymer stays valid.
    """
    import gemmi

    structure = gemmi.read_structure(str(path))
    if not structure.entities:
        structure.setup_entities()
    while len(structure) > 1:
        del structure[1]
    structure.remove_hydrogens()
    structure.remove_ligands_and_waters()
    for chain in structure[0]:
        for residue in chain:
            for index in reversed(range(len(residue))):
                if residue[index].name not in ("CA", "P"):
                    del residue[index]
    chains = []
    for chain in structure[0]:
        polymer = chain.get_polymer()
        if not len(polymer):
            continue
        entity = entities.get(f"{entry_id}_{polymer[0].entity_id}")
        if entity is None:
            continue
        value = entity.get(match) if match else "*"
        values = {str(v) for v in (value if isinstance(value, list) else [value]) if v is not None} - NOT_ASSIGNED
        if values:
            chains.append((chain.name, values, polymer, polymer.check_polymer_type(), structure))
    return chains


def compare(mine: list, theirs: list, min_coverage: float) -> dict:
    """The closest pair of matching chains of two models.

    Args:
        mine: Chains from ``load_chains``.
        theirs: Chains from ``load_chains``.
        min_coverage: Fraction of the shorter chain that must be superposed.

    Returns:
        ``{"chain", "other_chain", "rmsd", "aligned_atoms"}``; all ``None``
        if no chains match.
    """
    import gemmi

    best = {"chain": None, "other_chain": None, "rmsd": None, "aligned_atoms": None}
    for name, values, polymer, kind, _ in mine:
        for other_name, other_values, other_polymer, other_kind, _ in theirs:
            if kind != other_kind or not values & other_values:
                continue
            result = gemmi.calculate_superposition(polymer, other_polymer, kind, gemmi.SupSelect.CaP)
            if math.isnan(result.rmsd) or result.count < min_coverage * min(len(polymer), len(other_polymer)):
                continue
            if best["rmsd"] is None or result.rmsd < best["rmsd"]:
                best = {"chain": name, "other_chain": other_name, "rmsd": round(result.rmsd, 3),
                        "aligned_atoms": result.count}
    return best


def write_csv(path: Path, entry_id: str, pairs: list[dict]) -> None:
    """Write an entry's comparisons, closest first.

    Args:
        path: The CSV file.
        entry_id: The entry.
        pairs: ``rmsd_pair`` rows involving it.
    """
    lines = ["entry,chain,other_entry,other_chain,rmsd,aligned_atoms"]
    rows = []
    for row in pairs:
        mine, theirs = ("1", "2") if row["entry_1"] == entry_id else ("2", "1")
        rows.append((row["rmsd"] if row["rmsd"] is not None else math.inf, row[f"entry_{theirs}"],
                     row[f"chain_{mine}"], row[f"chain_{theirs}"], row["aligned_atoms"]))
    for rmsd, other, chain, other_chain, atoms in sorted(rows):
        lines.append(",".join("" if v is None or v == math.inf else str(v)
                              for v in (entry_id, chain, other, other_chain, rmsd, atoms)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def rmsd_matrix(pairs: list[dict]) -> tuple[list[str], list[list[float]]]:
    """A symmetric RMSD matrix from comparisons.

    Args:
        pairs: ``rmsd_pair`` rows.

    Returns:
        ``(entry IDs, rows)``: 0 on the diagonal, NaN where there is no value.
    """
    ids = sorted({e for row in pairs if row["rmsd"] is not None for e in (row["entry_1"], row["entry_2"])})
    index = {entry_id: i for i, entry_id in enumerate(ids)}
    matrix = [[0.0 if i == j else math.nan for j in range(len(ids))] for i in range(len(ids))]
    for row in pairs:
        if row["rmsd"] is not None:
            i, j = index[row["entry_1"]], index[row["entry_2"]]
            matrix[i][j] = matrix[j][i] = row["rmsd"]
    return ids, matrix


def draw_heatmap(pairs: list[dict], path: Path, title: str = "") -> Path:
    """Draw the RMSD matrix of comparisons as a heatmap.

    Args:
        pairs: ``rmsd_pair`` rows.
        path: The PNG file to write.
        title: Text above the plot.

    Returns:
        ``path``.

    Raises:
        ImportError: If matplotlib is not installed.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    ids, matrix = rmsd_matrix(pairs)
    size = min(max(4.0, 0.22 * len(ids) + 2), 60.0)
    figure, axes = plt.subplots(figsize=(size + 1, size))
    image = axes.imshow(np.ma.masked_invalid(np.array(matrix, dtype=float)), cmap="viridis")
    figure.colorbar(image, ax=axes, label="Cα/P RMSD [Å]")
    if len(ids) <= 250:
        axes.set_xticks(range(len(ids)), ids, rotation=90, fontsize=6)
        axes.set_yticks(range(len(ids)), ids, fontsize=6)
    axes.set_title(f"{title}: lowest RMSD per pair of entries" if title else "Lowest RMSD per pair of entries")
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150)
    plt.close(figure)
    return path
