"""Matplotlib replacements for Phenix's ``rama_chart_pdf`` and ``multichart``.

* ``plot_ramachandran``: MolProbity's Ramachandran page. Six panels with the
  Top8000 contours, labelled outliers, and the statistics and outlier list
  below them; continuation pages only for long outlier lists.
* ``plot_multichart``: per-residue strip chart, one row per criterion
  (Rama, rotamer, C-beta, clash, CaBLAM) plus a mean-B track.

Only the object-oriented matplotlib API is used (no pyplot), so the module
needs no backend configuration.

Compared with the original ``{id}.H-rama.pdf`` (5rvt, 6ezp) the Ramachandran
page shows the same panels, contours, points and statistics; the panels are
slightly larger and the subtitle names the entry rather than the ``.H.pdb``
file. The original repository contains no multichart output, so the strip
chart has no reference.
"""

from __future__ import annotations

import gzip
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.cm import ScalarMappable
from matplotlib.colors import BoundaryNorm, ListedColormap, Normalize
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MultipleLocator

from tfvp.validate.geometry.charts import NA, OK, OUTLIER, WARN, RamaPoint, Residue, Track

log = logging.getLogger(__name__)

# Indexed by mmtbx.validation.ramalyze res_type (RAMA_GENERAL .. RAMA_ILE_VAL).
RAMA_TYPES = ["general", "glycine", "cis-proline", "trans-proline", "pre-proline", "isoleucine / valine"]
_REF_FILES = ["general-noGPIVpreP", "gly-sym", "cispro", "transpro", "prepro-noGP", "ileval-nopreP"]
# (allowed, favored) cutoffs, as mmtbx.validation.ramalyze.evalScore classifies.
_CONTOUR_LEVELS = [(0.0005, 0.02), (0.001, 0.02), (0.002, 0.02), (0.001, 0.02), (0.001, 0.02), (0.001, 0.02)]
_CONTOUR_COLORS = ("#6a5df2", "#4a9be8")  # allowed (outer), favored (inner)
# Panel order on the page, row by row: (res_type, title).
_PANELS = [(0, "General case"), (5, "Isoleucine and valine"), (4, "Pre-proline"),
           (1, "Glycine"), (3, r"$\mathit{Trans}$ proline"), (2, r"$\mathit{Cis}$ proline")]
_OUTLIER_COLORS = {0: "#d02fd0", 5: "#e8261b", 1: "#1fc46a", 4: "#ff8c00", 3: "#8b5a2b", 2: "#00a6b8"}

# Page geometry in figure fractions, measured from MolProbity's page.
_AX_W, _AX_H = 0.269, 0.2077
_COL_LEFT = (0.175, 0.569)
_ROW_TOP = (0.9155, 0.6632, 0.4109)
_TEXT_X0 = 0.0647  # left edge of the footer sentences
_ITEM_X = (0.077, 0.223, 0.369)  # x of the three outlier-list columns
_NUM_DX, _NAME_DX = 0.0265, 0.0306  # residue-number / name offsets in a row
_LINE_H = 0.01023
_FOOT_Y0 = 0.1727
_CREDITS = ("http://kinemage.biochem.duke.edu", "Lovell, Davis, et al. Proteins 50:437 (2003)")

_LEVEL_COLORS = ["#e4e4e4", "#cfe8cf", "#f2c94c", "#d62728"]
_CMAP = ListedColormap(_LEVEL_COLORS)
_NORM = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], _CMAP.N)


def _pick_font(candidates: Sequence[str]) -> str:
    """First installed family from ``candidates`` (avoids findfont warnings)."""
    have = {f.name for f in font_manager.fontManager.ttflist}
    return next((c for c in candidates if c in have), candidates[-1])


_SANS = _pick_font(["Helvetica", "Arial", "Liberation Sans", "DejaVu Sans"])
_SERIF = _pick_font(["Times New Roman", "Liberation Serif", "DejaVu Serif"])


# --------------------------------------------------------------------------
# Ramachandran page
# --------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _load_reference() -> Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Top8000 probability grids {res_type: (phis, psis, grid[psi, phi])}."""
    import libtbx.load_env  # noqa: F401 -- defines libtbx.env

    import libtbx

    directory = libtbx.env.find_in_repositories(relative_path="chem_data/rotarama_data", optional=True)
    if directory is None:
        log.warning("chem_data/rotarama_data not found; Ramachandran contours are left out")
        return {}
    return {t: _parse_grid(Path(directory) / f"rama8000-{name}.data") for t, name in enumerate(_REF_FILES)}


def _parse_grid(path: Path) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rebuild the full lattice described by the file header.

    The files list (phi, psi, ..., value) rows, but only the non-zero cells for
    the proline, pre-Pro and Ile/Val tables; unlisted cells are zero.
    """
    opener = gzip.open if path.suffix == ".gz" else open
    axes, rows = {}, []
    with opener(path, "rt") as handle:
        for line in handle:
            header = re.match(r"#\s*x([12]):\s*(\S+)\s+(\S+)\s+(\d+)", line)
            if header:
                axes[int(header.group(1))] = (float(header.group(2)), float(header.group(3)),
                                              int(header.group(4)))
            elif not line.startswith("#") and len(line.split()) >= 3:
                fields = line.split()
                rows.append((float(fields[0]), float(fields[1]), float(fields[-1])))
    values = np.asarray(rows)
    centres, indices = [], []
    for column, (lower, upper, bins) in ((0, axes[1]), (1, axes[2])):
        step = (upper - lower) / bins
        offset = float(np.median(((values[:, column] - lower) / step) % 1.0))
        offset = 0.0 if offset > 0.999 else offset
        indices.append(np.round((values[:, column] - lower) / step - offset).astype(int) % bins)
        centres.append(lower + (np.arange(bins) + offset) * step)
    grid = np.zeros((axes[2][2], axes[1][2]))
    grid[indices[1], indices[0]] = values[:, 2]
    return centres[0], centres[1], grid


def _new_page(size=(8.5, 11)) -> Figure:
    figure = Figure(figsize=size)
    FigureCanvasAgg(figure)
    return figure


def _draw_rama_panel(ax, res_type: int, title: str, points: Sequence[RamaPoint], grid) -> None:
    ticks = list(range(-180, 181, 60))
    labels = ["-180", "", "", "0", "", "", "180"]
    ax.set(xlim=(-180, 180), ylim=(-180, 180), xticks=ticks, yticks=ticks, aspect="equal")
    ax.set_xticklabels(labels, fontsize=7, family=_SANS)
    ax.set_yticklabels(labels, fontsize=7, family=_SANS)
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_minor_locator(MultipleLocator(10))
    ax.tick_params(which="major", length=4, width=0.5, pad=4)
    ax.tick_params(which="minor", length=2, width=0.4)
    for spine in ax.spines.values():
        spine.set_linewidth(0.5)
    ax.grid(True, which="major", color="#555555", lw=0.5)
    ax.set_axisbelow(True)
    if grid is not None:
        phis, psis, values = grid
        ax.contour(phis, psis, values, levels=list(_CONTOUR_LEVELS[res_type]),
                   colors=list(_CONTOUR_COLORS), linewidths=1.1, zorder=2)
    for outlier, size, color, width, zorder in ((False, 6, "black", 0.45, 3),
                                                (True, 9, _OUTLIER_COLORS[res_type], 0.8, 4)):
        selected = [p for p in points if (p.status == "outlier") == outlier]
        if selected:
            ax.scatter([p.phi for p in selected], [p.psi for p in selected], s=size,
                       facecolors="none", edgecolors=color, linewidths=width, zorder=zorder)
    for p in points:
        if p.status == "outlier":
            ax.annotate(f"{p.key[0]}  {p.key[1]}{p.key[2]} {p.resname.title()}", (p.phi, p.psi),
                        xytext=(4, 0), textcoords="offset points", fontsize=5.5, family=_SERIF,
                        va="center", ha="left", annotation_clip=False, zorder=5)
    ax.set_title(title, fontsize=7, family=_SANS, pad=5)
    # "Psi"/"Phi" sit in the tick-label row/column, about 3/4 along each axis.
    ax.annotate("Psi", xy=(0, 90), xycoords=ax.get_yaxis_transform(), xytext=(-8, 0),
                textcoords="offset points", ha="right", va="center", fontsize=7, family=_SANS)
    ax.annotate("Phi", xy=(90, 0), xycoords=ax.get_xaxis_transform(), xytext=(0, -8),
                textcoords="offset points", ha="center", va="top", fontsize=7, family=_SANS)


def _draw_outlier_list(fig, outliers: Sequence[RamaPoint], columns, y0: float) -> None:
    """Fill (x, first_row, capacity) columns with 'A  59 Ala (phi, psi)' rows."""
    remaining = iter(outliers)
    style = dict(fontsize=6, family=_SERIF, va="center")
    for x, first_row, capacity in columns:
        for row in range(first_row, first_row + capacity):
            p = next(remaining, None)
            if p is None:
                return
            y = y0 - row * _LINE_H
            fig.text(x, y, p.key[0], ha="left", **style)
            fig.text(x + _NUM_DX, y, f"{p.key[1]}{p.key[2]}", ha="right", **style)
            fig.text(x + _NAME_DX, y, f"{p.resname.title()} ({p.phi:.1f}, {p.psi:.1f})", ha="left", **style)


def _draw_credits(fig) -> None:
    url, citation = _CREDITS
    link = fig.text(0.053, 0.045, url, ha="left", va="center", fontsize=10.5, family=_SANS, color="#0000ee")
    link.set_url(url)
    box = link.get_window_extent(fig.canvas.get_renderer()).transformed(fig.transFigure.inverted())
    fig.add_artist(Line2D([box.x0, box.x1], [box.y0 - 0.001] * 2, transform=fig.transFigure,
                          color="#0000ee", lw=0.8))  # underline
    fig.text(0.944, 0.045, citation, ha="right", va="center", fontsize=10.5, family=_SANS)


def plot_ramachandran(points: Sequence[RamaPoint], out_pdf, pdb_id: str = "") -> Path:
    """Ramachandran report, laid out like MolProbity's ``rama_chart_pdf``.

    Args:
        points: Output of ``rama_points``.
        out_pdf: PDF to write.
        pdb_id: Entry ID for the subtitle.

    Returns:
        ``out_pdf`` as a Path. Long outlier lists continue on extra pages.
    """
    title, subtitle = "MolProbity Ramachandran analysis", f"{pdb_id}, model 1" if pdb_id else ""
    reference = _load_reference()
    n = len(points)
    n_favored = sum(p.status == "favored" for p in points)
    n_allowed = n_favored + sum(p.status == "allowed" for p in points)
    outliers = sorted((p for p in points if p.status == "outlier"),
                      key=lambda p: (p.key[0], p.key[1] if isinstance(p.key[1], int) else 0, p.key[2]))

    fig = _new_page()
    fig.text(0.5, 0.9645, title, ha="center", va="center", fontsize=16.5, family=_SANS)
    if subtitle:
        fig.text(0.5, 0.937, subtitle, ha="center", va="center", fontsize=9.5, family=_SERIF, color="#444444")
    for slot, (res_type, panel_title) in enumerate(_PANELS):
        row, col = divmod(slot, 2)
        ax = fig.add_axes((_COL_LEFT[col], _ROW_TOP[row] - _AX_H, _AX_W, _AX_H))
        _draw_rama_panel(ax, res_type, panel_title, [p for p in points if p.res_type == res_type],
                         reference.get(res_type))
    style = dict(fontsize=6, family=_SERIF, va="center", ha="left")
    for row, text in (
        (0, f"{100.0 * n_favored / max(n, 1):.1f}% ({n_favored}/{n}) of all residues were in favored (98%) regions."),
        (1, f"{100.0 * n_allowed / max(n, 1):.1f}% ({n_allowed}/{n}) of all residues were in allowed (>99.8%) regions."),
        (3, f"There were {len(outliers)} outliers (phi, psi):" if outliers else "There were no outliers."),
    ):
        fig.text(_TEXT_X0, _FOOT_Y0 - row * _LINE_H, text, **style)
    first_columns = [(_ITEM_X[0], 4, 8), (_ITEM_X[1], 4, 8), (_ITEM_X[2], 0, 12)]
    _draw_outlier_list(fig, outliers, first_columns, _FOOT_Y0)
    _draw_credits(fig)
    pages = [fig]

    rest = outliers[sum(capacity for _, _, capacity in first_columns):]
    while rest:  # continuation pages for long outlier lists
        fig = _new_page()
        fig.text(0.5, 0.965, f"{title} (continued)", ha="center", va="center", fontsize=12, family=_SANS)
        fig.text(_TEXT_X0, 0.935, f"Outliers (phi, psi), {subtitle}", **style)
        _draw_outlier_list(fig, rest, [(x, 0, 80) for x in _ITEM_X], 0.91)
        _draw_credits(fig)
        pages.append(fig)
        rest = rest[240:]
    return _save(pages, out_pdf)


# --------------------------------------------------------------------------
# Per-residue strip chart
# --------------------------------------------------------------------------


def plot_multichart(residues: Sequence[Residue], tracks: Sequence[Track], out_pdf, pdb_id: str = "",
                    residues_per_row: int = 100, rows_per_page: int = 6) -> Path:
    """Per-residue strip chart, one row per track plus a mean-B row.

    Args:
        residues: Residues in chain order (see ``residues_from_hierarchy``).
        tracks: Tracks to draw.
        out_pdf: PDF to write.
        pdb_id: Entry ID for the title.
        residues_per_row: Residues per chart row.
        rows_per_page: Chart rows per page.

    Returns:
        ``out_pdf`` as a Path.

    Raises:
        ValueError: Without residues or tracks.
    """
    by_chain: Dict[str, List[Residue]] = {}
    for residue in residues:
        by_chain.setdefault(residue.key[0], []).append(residue)
    segments = [(chain, chain_residues[i:i + residues_per_row])
                for chain, chain_residues in by_chain.items()
                for i in range(0, len(chain_residues), residues_per_row)]
    if not segments or not tracks:
        raise ValueError("multichart needs residues and at least one track")
    b_values = [r.b_mean for r in residues if r.b_mean is not None]
    b_norm = Normalize(min(b_values), max(b_values)) if b_values else None
    counts = "   ".join(f"{t.name}: {sum(t.level(r.key) == OUTLIER for r in residues)}" for t in tracks)
    legend = [Patch(color=_LEVEL_COLORS[level], label=label) for level, label in
              ((NA, "not assessed"), (OK, "ok"), (WARN, "warning / allowed"), (OUTLIER, "outlier"))]

    pages = []
    for start in range(0, len(segments), rows_per_page):
        fig = Figure(figsize=(11, 8.5))
        grid = GridSpec(rows_per_page, 1, figure=fig, left=0.08, right=0.98, top=0.90, bottom=0.10, hspace=0.75)
        for slot, (chain, segment) in enumerate(segments[start:start + rows_per_page]):
            _draw_segment(fig, grid[slot], chain, segment, tracks, residues_per_row, b_norm)
        fig.suptitle(f"{pdb_id}  per-residue validation", fontsize=11, y=0.975)
        fig.text(0.5, 0.935, f"outlier counts -- {counts}", ha="center", fontsize=7, color="0.3")
        fig.legend(handles=legend, loc="lower left", ncol=4, fontsize=7, frameon=False, bbox_to_anchor=(0.06, 0.005))
        if b_norm is not None:
            bar = fig.colorbar(ScalarMappable(b_norm, "viridis"), cax=fig.add_axes((0.72, 0.05, 0.22, 0.012)),
                               orientation="horizontal")
            bar.set_label("mean B (A^2)", fontsize=6)
            bar.ax.tick_params(labelsize=6)
        pages.append(fig)
    return _save(pages, out_pdf)


def _draw_segment(fig, spec, chain, segment, tracks, width, b_norm) -> None:
    sub = GridSpecFromSubplotSpec(2, 1, subplot_spec=spec, height_ratios=[len(tracks), 1.1], hspace=0.06)
    ax = fig.add_subplot(sub[0])
    ax_b = fig.add_subplot(sub[1], sharex=ax)
    levels = np.array([[t.level(r.key) for r in segment] for t in tracks])
    ax.imshow(levels, cmap=_CMAP, norm=_NORM, aspect="auto", interpolation="nearest")
    ax.set_xlim(-0.5, width - 0.5)
    ax.set_yticks(range(len(tracks)))
    ax.set_yticklabels([t.name for t in tracks], fontsize=6)
    ax.tick_params(axis="x", labelbottom=False, length=0)
    ax.set_xticks(np.arange(-0.5, width, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(tracks), 1), minor=True)
    ax.grid(which="minor", color="white", lw=0.5)
    ax.tick_params(which="minor", length=0)
    ax.set_title(f"chain {chain}   {segment[0].label} - {segment[-1].label}", fontsize=7, loc="left", pad=2)
    if b_norm is not None:
        b = np.array([[np.nan if r.b_mean is None else r.b_mean for r in segment]])
        ax_b.imshow(b, cmap="viridis", norm=b_norm, aspect="auto", interpolation="nearest")
    ax_b.set_xlim(-0.5, width - 0.5)
    ax_b.set_yticks([0])
    ax_b.set_yticklabels(["B"], fontsize=6)
    ticks = list(range(0, len(segment), 10))
    ax_b.set_xticks(ticks)
    ax_b.set_xticklabels([segment[i].label for i in ticks], fontsize=5, rotation=90)
    ax_b.tick_params(axis="x", length=2)


def _save(pages: Sequence[Figure], out_pdf) -> Path:
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(out_pdf) as pdf:
        for page in pages:
            pdf.savefig(page)
    return out_pdf
