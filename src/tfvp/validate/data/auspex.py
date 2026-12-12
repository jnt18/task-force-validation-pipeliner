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

from tfvp.validate.base import Entry, Metric, ValidationStep, packages_missing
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
    """Run AUSPEX on an entry's MTZ and keep its combined plots.

    Args:
        skip_existing: Skip entries whose plots already exist.
        service: Shared ``ContainerService`` for the AUSPEX image, or ``None``
            to start a container per entry.
        **options: ``timeout`` (seconds, default 1800) and ``extra_args``
            (additional AUSPEX arguments).
    """

    name = "auspex"
    file_types = ("mtz",)
    metrics = {
        "ice_ring_score_max": Metric("Highest ice-ring score", better="lower",
                                     extract=lambda r: max((s["score"] for s in r.get("ice_ring_scores") or []),
                                                           default=None)),
        "nemo_count": Metric("Beamstop-shadow outliers (NEMOs)", better="lower"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return packages_missing("PIL") or image_missing(AUSPEX_IMAGE, "tfvp.build_containers(auspex=True)")

    def __init__(self, *, skip_existing=True, service=None, **options):
        super().__init__(skip_existing=skip_existing, **options)
        self.service = service

    def check_input(self, entry: Entry):
        if not entry.is_diffraction:
            return f"not_applicable: AUSPEX needs diffraction data, method is {entry.exp_method!r}"
        return None if entry.files.get("mtz") else "no_input: no .mtz file found"

    def output_dir(self, entry: Entry) -> Path:
        return entry.auspex_dir

    def is_complete(self, entry: Entry) -> bool:
        return any((entry.auspex_dir / name).is_file() for name in FIGURES.values())

    def execute(self, entry: Entry) -> dict:
        mtz, out_dir = Path(entry.files["mtz"]).resolve(), entry.auspex_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        flag = out_dir / ICE_RING_FLAG
        flag.unlink(missing_ok=True)  # AUSPEX appends to it
        args = ["--directory", str(out_dir), *AUSPEX_ARGS, *(self.options.get("extra_args") or []), str(mtz)]
        process, written = run_tool(self.service, AUSPEX_IMAGE, AUSPEX_PLATFORM, args, out_dir, inputs=[mtz],
                                    timeout=self.options.get("timeout", 1800), ignore=set(FIGURES.values()))
        flag.unlink(missing_ok=True)
        plots = []
        for png in (p for p in written if p.name in FIGURES):
            plots.append(_to_jpeg(png, out_dir / FIGURES[png.name]))
        if not plots:
            raise RuntimeError(f"AUSPEX wrote no plots; stdout: {(process.stdout or '').strip()[-500:]}")
        return {"plots": sorted(plots), **parse_report(process.stdout or "")}

    def format_result(self, result: dict) -> str:
        return f"done ({len(result['plots'])} plots)"

    def summarize(self, entry: Entry, result: dict) -> dict:
        return {
            "directory": entry.rel(entry.auspex_dir),
            "plots": [entry.rel(p) for p in result["plots"]],
            "ice_ring_scores": result["ice_ring_scores"],
            "ice_ring_score_type": result["ice_ring_score_type"],
            "nemo_count": result["nemo_count"],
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
