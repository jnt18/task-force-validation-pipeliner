"""AUSPEX reflection-data diagnostics (``validation/auspex``).

AUSPEX plots the deposited amplitudes and/or intensities, their sigmas and
their ratio against resolution, and flags ice rings and other pathologies.
Like the original pipeline, AUSPEX is run with ``--single-figure``, which
gives one three-panel image per data type: ``amplitudes.jpg`` and, where
intensities were deposited, ``intensities.jpg``. The input is the same as in
the original: the deposited structure factors (``-sf.cif``) converted to MTZ.

Differences from the original:

* AUSPEX runs from a Docker image (see ``docker_service.py``).
* The MTZ is not copied into the AUSPEX folder (the original kept a copy as
  ``{id}-sf.mtz``); it stays in the entry folder.
* Panel titles do not repeat the input file path.
* AUSPEX's printed ice-ring scores and its count of beamstop-shadow
  outliers (NEMOs) are recorded in the validation summary. AUSPEX's own
  ``mtz_with_ice_rings.txt`` marker is removed: it is written whenever any
  range scores 0.02 or more, which nearly every data set does.
* The original's ``{id}_auspex_comments.txt`` files were written by hand
  after looking at the plots and are not produced.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from tfvp.methods import DIFFRACTION_METHODS
from tfvp.validate.base import (
    Metric,
    NotApplicable,
    ValidationStep,
    is_diffraction,
    packages_missing,
)
from tfvp.validate.docker_service import image_missing, run_tool

logger = logging.getLogger(__name__)
AUSPEX_IMAGE = os.environ.get("AUSPEX_IMAGE", "auspex:amd64")
AUSPEX_PLATFORM = os.environ.get("AUSPEX_PLATFORM", "linux/amd64")
# AUSPEX --single-figure output -> kept as; "backgrounds" only exists for unmerged data.
FIGURES = {"amplitudes.png": "amplitudes.jpg", "intensities.png": "intensities.jpg",
           "backgrounds.png": "backgrounds.jpg"}
ICE_RING_FLAG = "mtz_with_ice_rings.txt"
AUSPEX_ARGS = ["--single-figure", "--no-individual", "--no-filename-in-title"]


class AuspexStep(ValidationStep):
    """Run AUSPEX on an entry's MTZ and keep its combined plots (``validation/auspex``).

    Parameters of ``run``:

        method: The entry's experimental method(s); diffraction only.
        mtz_path: The reflection data (converted from the deposited ``-sf.cif``).
        out_dir: ``validation/auspex``.

    Args:
        service: Shared ``ContainerService`` for the AUSPEX image, or ``None``
            to start a container per entry.
        **options: ``timeout`` (seconds, default 1800) and ``extra_args``
            (additional AUSPEX arguments).
    """

    name = "auspex"
    applies_to = DIFFRACTION_METHODS
    metrics = {
        "ice_ring_score_max": Metric("Highest ice-ring score", better="lower",
                                     extract=lambda r: max((s["score"] for s in r.get("ice_ring_scores") or []),
                                                           default=None)),
        "nemo_count": Metric("Beamstop-shadow outliers (NEMOs)", better="lower"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return packages_missing("PIL") or image_missing(AUSPEX_IMAGE, "tfvp.build_containers(auspex=True)")

    def __init__(self, *, service=None, **options):
        super().__init__(**options)
        self.service = service

    def run(self, method: str, mtz_path: Path, out_dir: Path) -> dict:
        if not is_diffraction(method):
            raise NotApplicable(f"AUSPEX needs diffraction data, method is {method!r}")
        mtz, work_dir = Path(mtz_path).resolve(), Path(out_dir).resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        flag = work_dir / ICE_RING_FLAG
        flag.unlink(missing_ok=True)  # AUSPEX appends to it
        args = ["--directory", str(work_dir), *AUSPEX_ARGS, *(self.options.get("extra_args") or []), str(mtz)]
        process, written = run_tool(self.service, AUSPEX_IMAGE, AUSPEX_PLATFORM, args, work_dir, inputs=[mtz],
                                    timeout=self.options.get("timeout", 1800), ignore=set(FIGURES.values()))
        flag.unlink(missing_ok=True)
        plots = [_to_jpeg(png, work_dir / FIGURES[png.name]) for png in written if png.name in FIGURES]
        if not plots:
            raise RuntimeError(f"AUSPEX wrote no plots; stdout: {(process.stdout or '').strip()[-500:]}")
        report = parse_report(process.stdout or "")
        return {
            "directory": Path(out_dir),
            "plots": sorted(plots),
            "ice_ring_scores": report["ice_ring_scores"],
            "ice_ring_score_type": report["ice_ring_score_type"],
            "nemo_count": report["nemo_count"],
        }


def parse_report(stdout: str) -> dict:
    """Read the ice-ring score and NEMO tables from AUSPEX's printed report.

    Args:
        stdout: AUSPEX's standard output.

    Returns:
        ``{"ice_ring_scores": [...], "ice_ring_score_type": ..., "nemo_count": ...}``,
        each score as ``{"resolution": "3.95-3.81", "score": 0.01}``. The score type is
        ``"helcaraxe"`` (0 = no ice ring, 1 = significant ice ring),
        ``"icefinder"`` (unbounded; used when Helcaraxe is disabled) or
        ``None``; ``nemo_count`` is ``None`` if NEMO detection did not run.
    """
    sections = stdout.split("_" * 40)  # AUSPEX separates its report sections with lines of "_"
    score_type, scores, nemo_count = None, [], None
    for section in sections:
        if "QUANTITATIVE ICE RING SCORE" in section or "NORMALIZED ICE FINDER SCORE" in section:
            score_type = "helcaraxe" if "QUANTITATIVE" in section else "icefinder"
            scores = [{"resolution": d, "score": float(v)} for d, v in
                      re.findall(r"^\|\s*(\d[\d.]*-\d[\d.]*)\s*\|\s*(-?[\d.]+(?:e-?\d+)?)\s*\|", section, re.M)]
        elif "(NEMOs)" in section:  # one table each for amplitudes and intensities
            rows = [line for line in section.splitlines() if line.startswith("|") and not line.startswith("|-")]
            nemo_count = (nemo_count or 0) + max(len(rows) - 1, 0)  # minus the header row
    return {"ice_ring_scores": scores, "ice_ring_score_type": score_type, "nemo_count": nemo_count}


def _to_jpeg(source: Path, destination: Path) -> Path:
    """Convert AUSPEX's PNG to JPEG (a third of the size) and remove the PNG."""
    from PIL import Image

    with Image.open(source) as image:
        image.convert("RGB").save(destination, "JPEG", quality=90)
    source.unlink()
    return destination
