"""Structure comparisons of the ``rmsd`` step: ``rmsd`` and ``rmsd_heatmap``."""

from __future__ import annotations

from pathlib import Path


def rmsd(db, folder: str = ""):
    """``Database.rmsd``."""
    from tfvp.database.frames import frame

    ids = [e["id"] for e in db.store.entries_under(folder)]
    rows = [(r["entry_1"], r["chain_1"], r["entry_2"], r["chain_2"], r["rmsd"], r["aligned_atoms"])
            for r in db.store.current_pairs(ids)]
    return frame(rows, {"entry_1": "str", "chain_1": "str", "entry_2": "str", "chain_2": "str",
                        "rmsd": "float", "aligned_atoms": "int"})


def rmsd_heatmap(db, folder: str = "", path: str | Path | None = None) -> Path:
    """``Database.rmsd_heatmap``."""
    from tfvp.validate.comparisons.rmsd import HEATMAP_NAME, draw_heatmap

    ids = [e["id"] for e in db.store.entries_under(folder)]
    target = Path(path) if path else db.data_root / folder / HEATMAP_NAME
    return draw_heatmap(db.store.current_pairs(ids), target, title=folder or "all entries")
