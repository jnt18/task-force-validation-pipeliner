"""Structure comparisons of the ``rmsd`` step: ``rmsd`` and ``rmsd_heatmap``."""

from __future__ import annotations

from pathlib import Path


class CompareMixin:
    """Reading the comparisons the ``rmsd`` step stored."""

    def rmsd(self, folder: str = ""):
        """The comparisons among the entries in a folder, one row per pair of entries.

        Each row is the closest pair of chains, at the entries' current
        versions (see the ``rmsd`` step). For a matrix:
        ``db.rmsd(folder).pivot(on="entry_2", index="entry_1", values="rmsd")``.

        Args:
            folder: Folder relative to the data root, e.g.
                ``"pdb/Neuraminidase/H1N1"``; ``""`` (the default) for all entries.

        Returns:
            A polars DataFrame with ``entry_1``, ``chain_1``, ``entry_2``,
            ``chain_2``, ``rmsd`` (Å; null where no chains matched) and ``aligned_atoms``.
        """
        import polars as pl

        ids = [e["id"] for e in self.store.entries_under(folder)]
        rows = [(r["entry_1"], r["chain_1"], r["entry_2"], r["chain_2"], r["rmsd"], r["aligned_atoms"])
                for r in self.store.current_pairs(ids)]
        return pl.DataFrame(rows, orient="row", schema={
            "entry_1": pl.String, "chain_1": pl.String, "entry_2": pl.String, "chain_2": pl.String,
            "rmsd": pl.Float64, "aligned_atoms": pl.Int64})

    def rmsd_heatmap(self, folder: str = "", path: str | Path | None = None) -> Path:
        """Draw the RMSD matrix of the entries in a folder (needs matplotlib).

        The ``rmsd`` step draws it after each run; this draws it for any
        folder, e.g. a wider one than the step compared in.

        Args:
            folder: Folder relative to the data root; ``""`` for all entries.
            path: The PNG to write; default ``heatmap.png`` in that folder.

        Returns:
            The path written.
        """
        from tfvp.validate.comparisons.rmsd import HEATMAP_NAME, draw_heatmap

        ids = [e["id"] for e in self.store.entries_under(folder)]
        target = Path(path) if path else self.data_root / folder / HEATMAP_NAME
        return draw_heatmap(self.store.current_pairs(ids), target, title=folder or "all entries")
