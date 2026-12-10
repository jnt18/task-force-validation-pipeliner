"""MolProbity's charts: the Ramachandran page and the per-residue chart.

Drawn from synthetic data, so no cctbx validation run is needed; needs
matplotlib (the validate extra).

Failures guarded against:

- **Pages that break:** no outliers, or more outliers than fit on a page.
- **Outliers at the wrong place:** residue identifiers from different tools
  (``" A"`` and ``"A"``, ``"  12"`` and 12) not matched, so problems are drawn
  at the wrong residue or twice.
- **Empty, misleading charts** written instead of refused.
"""

import re

import pytest

pytest.importorskip("matplotlib", reason="needs tfvp[validate]")

from tfvp.validate.phenix_replication import charts, plots  # noqa: E402


def _points(n_favored, n_outliers):
    points = [charts.RamaPoint(("A", i, ""), "ALA", -60.0, -45.0, 0, "favored") for i in range(n_favored)]
    points += [charts.RamaPoint(("B", i, ""), "GLY", 60.0, -150.0, 1, "outlier") for i in range(n_outliers)]
    return points


def test_ramachandran_page_without_outliers(tmp_path):
    """The Ramachandran page is drawn when there are no outliers.

    Protects against an empty outlier list breaking the page layout. Example: 50
    favoured residues give a PDF."""
    out = plots.plot_ramachandran(_points(50, 0), tmp_path / "rama.pdf", "1abc")
    assert out.is_file() and out.stat().st_size > 10_000


def test_long_outlier_list_continues_on_extra_pages(tmp_path):
    # 28 outliers fit on page 1, 240 on each continuation page.
    """A long outlier list continues on extra pages.

    Protects against outliers being cut off. Example: 300 outliers give three
    pages (28 on the first, 240 on each further one)."""
    out = plots.plot_ramachandran(_points(10, 300), tmp_path / "rama.pdf", "1abc")
    pages = len(re.findall(rb"/Type\s*/Page\b", out.read_bytes()))
    assert pages == 3


def test_multichart_marks_outliers(tmp_path):
    """The per-residue chart marks outliers at their residue.

    Protects against problems appearing at the wrong position along the chain.
    Example: a clash at A7 is an outlier, A8 is fine."""
    residues = [charts.Residue(("A", i, ""), "ALA", float(i)) for i in range(1, 151)]
    track = charts.Track("Clash", {("A", 7, ""): charts.OUTLIER}, default=charts.OK)
    out = plots.plot_multichart(residues, [track], tmp_path / "multi.pdf", "1abc")
    assert out.is_file()
    assert track.level(("A", 7, "")) == charts.OUTLIER and track.level(("A", 8, "")) == charts.OK


def test_make_key_normalises_identifiers():
    """Residue keys are normalised, so results from different tools match up.

    Protects against the same residue appearing twice in the chart (``" A"`` vs
    ``"A"``, ``"  12"`` vs 12). Example: ``(" A", "  12", None)`` becomes
    ``("A", 12, "")``."""
    assert charts.make_key(" A", "  12", None) == ("A", 12, "")
    assert charts.make_key("B", "-3", "A") == ("B", -3, "A")
    assert charts.make_key("C", "12A") == ("C", "12A", "")


def test_multichart_needs_tracks(tmp_path):
    """A per-residue chart without any track is refused.

    Protects against writing an empty, misleading PDF. Example: no tracks raise
    ValueError."""
    with pytest.raises(ValueError):
        plots.plot_multichart([charts.Residue(("A", 1, ""))], [], tmp_path / "x.pdf")
