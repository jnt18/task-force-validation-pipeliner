"""Score an electron-microscopy model against its experimental map.

Reproduces CCP-EM's "Atomic model validation" job
(``pipeliner.atomic_model_validation`` in ccpem-pipeliner 1.6.1) with the same
open-source programs and settings, run from this package's environment:

* FSC: ``servalcat fsc --model M --map MAP --mask_soft_edge 6`` (model mask);
  FSCavg = mean FSC weighted by Fourier coefficients per shell, up to the map
  resolution (also stored: all shells, and up to FSC = 0.5).
* Global fit: ``TEMPy.scores -r RES --contour-level C`` (CCC, MI, overlap).
* Local fit: ``TEMPy.smoc -r RES --smoc-window 1``; Z-score of each residue
  against the SMOC of residues whose representative atom (CA; P/C3'/C1' for
  nucleotides; else the centre) lies within 12 A (itself included, only if
  more than 2 such residues); outlier if Z < -2.0 (the value the
  pipeliner code applies; its labels say -1.5).
* Contour: the author-recommended level from the EMDB header, otherwise
  1.5 x the spread of map values above the background peak.

On PDB 6nur this matched every number of the CCP-EM job, per residue for
SMOC. See docs/source/validation/fit/em_map_fit.md (Differences from the licensed step).

Differences from the original: the Task Force ran CCP-EM 1.5 in 2021, which
computed FSCavg with REFMAC and used an older TEMPy. Per-residue SMOC values
are the same as in that run; FSCavg (0.718 here with CCP-EM 2's soft mask,
0.740 then with a hard mask), CCC, MI and the SMOC Z-scores are not
comparable, so the paper's thresholds do not carry over directly. The
original needed a CCP-EM installation; here servalcat and BioTEMPy are
dependencies of this package.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from importlib.metadata import version
from pathlib import Path

from tfvp.validate.base import Entry, Metric, ValidationStep, packages_missing
from tfvp.validate.data.haruspex import find_map

SUMMARY_NAME = "model_map_validation.json"
SUMMARY_VERSION = 3  # bump when the summary's meaning changes, to rescore
SERVALCAT_MASK_SOFT_EDGE = 6
SMOC_WINDOW = 1
SMOC_NEIGHBOUR_RADIUS = 12.0
SMOC_OUTLIER_Z = -2.0
CONTOUR_SIGMA_FACTOR = 1.5


class EMMapFitStep(ValidationStep):
    """Model-map FSCavg, TEMPy global scores and SMOC outliers for an EM entry.

    Options: ``resolution`` (fallback in A when neither the model nor the EMDB
    header gives one) and ``timeout`` (seconds per program, default 3600).
    """

    name = "em_map_fit"
    file_types = ("cif", "pdb", "em_map")
    metrics = {
        "resolution": Metric("Resolution used", better="lower", unit="Å"),
        "fsc_avg": Metric("FSCavg (model vs map)", better="higher"),
        "ccc_mask": Metric("CCC within the contoured map", better="higher"),
        "mi_mask": Metric("MI within the contoured map", better="higher"),
        "smoc_outlier_percent": Metric("SMOC outliers", better="lower", unit="%"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return packages_missing("servalcat", "TEMPy", "mrcfile", "numpy", "scipy")

    def __init__(self, *, skip_existing=True, **options):
        super().__init__(skip_existing=skip_existing, **options)
        self.map_path = None

    def check_input(self, entry: Entry):
        if not entry.is_em:
            return f"not_applicable: exp_method is {entry.exp_method!r}"
        if not entry.model_path:
            return "no_input: no model file found"
        self.map_path = find_map(entry.path)
        return None if self.map_path else "no_input: no .mrc/.map/.ccp4 file found"

    def output_dir(self, entry: Entry) -> Path:
        return entry.em_validation_dir

    def target(self, entry: Entry) -> Path:
        return self.output_dir(entry) / SUMMARY_NAME

    def is_complete(self, entry: Entry) -> bool:
        try:
            summary = json.loads(self.target(entry).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return summary.get("summary_version") == SUMMARY_VERSION

    def execute(self, entry: Entry) -> dict:
        model = Path(entry.model_path).resolve()
        map_path = Path(self.map_path).resolve()
        resolution, resolution_source = self._resolution_for(entry, model, map_path)
        contour = self._recommended_contour(entry.path, map_path)
        contour_source = "EMDB recommended"
        if contour is None:
            contour = round(sigma_contour(map_path), 3)
            contour_source = "1.5 sigma above background peak"
        out_dir = self.output_dir(entry) / "tool_output"
        shutil.rmtree(out_dir, ignore_errors=True)  # never read a stale output
        out_dir.mkdir(parents=True)
        summary = {
            "summary_version": SUMMARY_VERSION,
            "programs": "servalcat {}, BioTEMPy {}".format(
                version("servalcat"), version("biotempy")
            ),
            "resolution": resolution,
            "resolution_source": resolution_source,
            "contour": contour,
            "contour_source": contour_source,
            **self._score(model, map_path, resolution, contour, out_dir),
        }
        self.target(entry).write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    def summarize(self, entry: Entry, result: dict) -> dict:
        return {
            "report": entry.rel(self.target(entry)),
            "map": entry.rel(self.map_path),
            **{k: v for k, v in result.items() if k != "summary_version"},
        }

    def _score(self, model, map_path, resolution, contour, out_dir: Path) -> dict:
        timeout = self.options.get("timeout", 3600)
        python = sys.executable
        fsc_file = out_dir / "masked_fsc.dat"
        _run(
            [python, "-m", "servalcat", "fsc", "--model", str(servalcat_model(model, map_path, out_dir)),
             "--map", str(map_path),
             "--mask_soft_edge", str(SERVALCAT_MASK_SOFT_EDGE), "-o", str(fsc_file)],
            out_dir, timeout, "servalcat fsc",
        )
        tempy = "from TEMPy.script.{} import main; main()"
        _run(
            [python, "-c", tempy.format("scores"), "-m", str(map_path), "-p", str(model),
             "-r", str(resolution), "--contour-level", str(contour),
             "--output-prefix", "globscores", "--output-format", "csv"],
            out_dir, timeout, "TEMPy.scores",
        )
        _run(
            [python, "-c", tempy.format("smoc"), "-m", str(map_path), "-p", str(model),
             "-r", str(resolution), "--smoc-window", str(SMOC_WINDOW),
             "--output-format", "json", "--output-prefix", "smoc"],
            out_dir, timeout, "TEMPy.smoc",
        )
        smoc = {
            str(chain): {str(r): float(v) for r, v in residues.items()}
            for chain, residues in json.loads((out_dir / "smoc.json").read_text())["chains"].items()
        }
        zscores = smoc_zscores(smoc, ca_positions(model))
        with (out_dir / "smoc_per_residue.tsv").open("w") as out:
            out.write("chain\tresidue\tsmoc\tz\n")
            for chain, residues in smoc.items():
                for residue, value in residues.items():
                    z = zscores.get((chain, residue))
                    out.write("{}\t{}\t{:.4f}\t{}\n".format(
                        chain, residue, value, "" if z is None else "{:.3f}".format(z)))
        tempy_scores = read_tempy_scores(out_dir / "globscores.csv")
        return {
            **fsc_averages(read_servalcat_fsc(fsc_file), resolution),
            **{key: tempy_scores.get(key) for key in ("ccc", "ccc_mask", "mi", "mi_mask", "overlap")},
            **smoc_summary(zscores),
        }

    def _resolution_for(self, entry, model, map_path):
        resolution = self._resolution(model)
        if resolution is not None:
            return resolution, "model metadata"
        resolution = self._emdb_resolution(entry.path, map_path)
        if resolution is not None:
            return resolution, "EMDB header"
        if "resolution" in self.options:
            return float(self.options["resolution"]), "configured fallback"
        raise RuntimeError(
            "No resolution in the model or EMDB header; pass resolution= to the step"
        )

    @staticmethod
    def _emdb_header(entry_path: Path, map_path: Path):
        match = re.search(r"emd[_-](\d+)", Path(map_path).name, re.IGNORECASE)
        if not match:
            return None
        try:
            return ET.parse(Path(entry_path) / "emd-{}.xml".format(match.group(1))).getroot()
        except (OSError, ET.ParseError):
            return None

    @classmethod
    def _emdb_resolution(cls, entry_path: Path, map_path: Path):
        root = cls._emdb_header(entry_path, map_path)
        node = root.find(".//final_reconstruction/resolution") if root is not None else None
        try:
            return float(node.text) if node is not None else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _recommended_contour(cls, entry_path: Path, map_path: Path):
        """Author-recommended contour of the primary map from the EMDB header."""
        root = cls._emdb_header(entry_path, map_path)
        level = root.find("map/contour_list/contour/level") if root is not None else None
        try:
            return float(level.text) if level is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _resolution(model_path: Path):
        """Read a nominal resolution from common PDB/mmCIF metadata fields."""
        try:
            text = Path(model_path).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        patterns = (
            r"(?im)^REMARK\s+2\s+RESOLUTION\.\s*([0-9.]+)\s+ANGSTROMS",
            r"(?im)^\s*_em_3d_reconstruction\.resolution\s+['\"]?([0-9.]+)",
            r"(?im)^\s*_refine\.ls_d_res_high\s+['\"]?([0-9.]+)",
        )
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                try:
                    value = float(match.group(1))
                except ValueError:  # mmCIF null "." (e.g. _refine.ls_d_res_high of EM entries)
                    continue
                if value > 0:
                    return value
        return None


# ---------------------------------------------------------------------------
# Result handling
# ---------------------------------------------------------------------------


def read_servalcat_fsc(path) -> list[dict]:
    """Read the shells of a servalcat ``fsc.dat``.

    Args:
        path: The ``fsc.dat`` written by ``servalcat fsc``.

    Returns:
        One dict per shell (low to high resolution), keyed by column name
        (``d_min``, ``d_max``, ``ncoeffs``, ``fsc_FC_full``, ...).

    Raises:
        RuntimeError: If the file has no shells.
    """
    header, shells = None, []
    for line in Path(path).read_text().splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        if fields[0] == "d_min":
            header = fields
            continue
        if header:
            shells.append({key: float(value) for key, value in zip(header, fields)})
    if not shells:
        raise RuntimeError("No FSC shells found in {}".format(path))
    return shells


def fsc_averages(shells: list[dict], resolution: float | None) -> dict:
    """FSCavg over all shells, up to the map resolution, and up to FSC = 0.5.

    Follows CCP-EM's ``validation_results.py``: shells are placed at the
    midpoint of ``d_min``/``d_max``, and each average is weighted by the
    number of Fourier coefficients per shell.

    Args:
        shells: Output of ``read_servalcat_fsc``.
        resolution: Map resolution in A, or ``None``.

    Returns:
        ``{"fsc_avg", "fsc_avg_all_shells", "fsc_avg_to_fsc_0_5"}``; a value
        is ``None`` when its cutoff is never reached.
    """

    def average(upto):
        selected = shells[:upto]
        weight = sum(s["ncoeffs"] for s in selected)
        if not selected or not weight:
            return None
        return sum(s["fsc_FC_full"] * s["ncoeffs"] for s in selected) / weight

    def last_index(condition):
        for index in range(len(shells) - 1, -1, -1):
            if condition(shells[index]):
                return index + 1
        return None

    to_resolution = (
        last_index(lambda s: (s["d_min"] + s["d_max"]) / 2.0 >= resolution)
        if resolution
        else None
    )
    to_half = last_index(lambda s: s["fsc_FC_full"] >= 0.5)
    return {
        "fsc_avg": average(to_resolution) if to_resolution else None,
        "fsc_avg_all_shells": average(len(shells)),
        "fsc_avg_to_fsc_0_5": average(to_half) if to_half else None,
    }


def servalcat_model(model, map_path, out_dir):
    """The model to give servalcat, which drops a map's MRC ORIGIN (TEMPy keeps it).

    Maps that store their offset in ORIGIN rather than NSTART would otherwise
    be misaligned with the model for the FSC only.

    Returns:
        ``model`` itself, or a copy translated by -ORIGIN so map and model stay aligned.
    """
    import gemmi
    import mrcfile

    with mrcfile.open(str(map_path), permissive=True, header_only=True) as mrc:
        origin = [float(mrc.header.origin[axis]) for axis in ("x", "y", "z")]
    if not any(origin):
        return model
    structure = gemmi.read_structure(str(model))
    shift = gemmi.Transform(gemmi.Mat33(), gemmi.Vec3(*(-v for v in origin)))
    for item in structure:
        item.transform_pos_and_adp(shift)
    shifted = Path(out_dir) / "model_for_servalcat.cif"
    structure.make_mmcif_document().write_file(str(shifted))
    return shifted


def ca_positions(model_path) -> dict[tuple[str, str], tuple[float, float, float]]:
    """One representative position per residue of a model's first model.

    As CCP-EM's ``one_per_residue`` (ccpem_utils): CA for amino acids, the
    last of P/C3'/C1' (in atom order) for the nucleotides A/T/C/G/U, otherwise
    the residue's centre, so nucleotides and ligands get SMOC Z-scores too.
    Of a residue number with insertion codes (27, 27A) the last one counts,
    as in CCP-EM.

    Args:
        model_path: PDB or mmCIF model.

    Returns:
        ``{(chain, residue number as str): (x, y, z)}``.
    """
    import gemmi

    structure = gemmi.read_structure(str(model_path))
    positions = {}
    for chain in structure[0]:
        for residue in chain:
            if residue.name in ("A", "T", "C", "G", "U"):
                atom = next((a for a in reversed(residue) if a.name in ("P", "C3'", "C1'")), None)
            else:
                atom = residue.find_atom("CA", "*")
            if atom is not None:
                position = tuple(atom.pos.tolist())
            elif len(residue):
                points = [a.pos.tolist() for a in residue]
                position = tuple(sum(p[i] for p in points) / len(points) for i in range(3))
            else:
                continue
            positions[(chain.name, str(residue.seqid.num))] = position
    return positions


def smoc_zscores(smoc: dict[str, dict[str, float]], positions) -> dict:
    """Local SMOC Z-scores, as computed by CCP-EM's ``get_smoc_results.py``.

    Each residue is compared with the residues whose CA lies within 12 A
    (itself included); with fewer than three such residues its Z is 0.

    Args:
        smoc: ``{chain: {residue: SMOC}}`` from ``TEMPy.smoc``.
        positions: Output of ``ca_positions``.

    Returns:
        ``{(chain, residue): Z}`` for residues with a CA position.
    """
    import numpy as np
    from scipy.spatial import cKDTree

    keys = list(positions)
    if not keys:
        return {}
    tree = cKDTree(np.array([positions[k] for k in keys], dtype=float))
    zscores = {}
    for chain, residues in smoc.items():
        for residue, value in residues.items():
            if (chain, residue) not in positions:
                continue
            neighbours = tree.query_ball_point(positions[(chain, residue)], SMOC_NEIGHBOUR_RADIUS)
            values = [
                smoc[keys[n][0]][keys[n][1]]
                for n in neighbours
                if keys[n][1] in smoc.get(keys[n][0], {})
            ]
            spread = float(np.std(values)) if len(values) > 2 else 0.0
            zscores[(chain, residue)] = (
                (value - float(np.mean(values))) / spread if spread > 0 else 0.0
            )
    return zscores


def smoc_summary(zscores: dict) -> dict:
    """Share of SMOC outliers (Z < -2.0).

    Args:
        zscores: Output of ``smoc_zscores``.

    Returns:
        ``{"n_smoc_residues", "smoc_outlier_z", "smoc_outlier_percent"}``.
    """
    outliers = sum(1 for z in zscores.values() if z < SMOC_OUTLIER_Z)
    return {
        "n_smoc_residues": len(zscores),
        "smoc_outlier_z": SMOC_OUTLIER_Z,
        "smoc_outlier_percent": 100.0 * outliers / len(zscores) if zscores else None,
    }


def read_tempy_scores(path) -> dict:
    """Read a ``TEMPy.scores`` CSV.

    Args:
        path: CSV with ``metric,value`` rows.

    Returns:
        ``{metric: value}`` for the numeric rows (``ccc``, ``mi``, ...).
    """
    scores = {}
    for line in Path(path).read_text().splitlines():
        name, _, value = line.partition(",")
        try:
            scores[name.strip()] = float(value)
        except ValueError:
            continue
    return scores


def sigma_contour(map_path, sigma_factor=CONTOUR_SIGMA_FACTOR) -> float:
    """CCP-EM's default contour: sigma_factor x spread above the background peak.

    The background peak is the most populated bin of the density histogram
    (refined once within that bin); the spread is the RMS deviation from the
    peak of all values at or above it.

    Args:
        map_path: Density map (MRC/CCP4).
        sigma_factor: Multiple of the spread to use.

    Returns:
        The contour level.
    """
    import mrcfile
    import numpy as np

    with mrcfile.open(str(map_path), permissive=True) as mrc:
        data = np.asarray(mrc.data, dtype=np.float64).ravel()
    mean, std = data.mean(), data.std()
    low, high, peak = data.min(), data.max(), None
    for _ in range(2):
        sample = data[(data >= low) & (data <= high)]
        counts, edges = np.histogram(sample, 100)
        best = None
        for i in np.flatnonzero(counts == counts.max()):
            centre = (edges[i] + edges[i + 1]) / 2.0
            if centre < mean + std:
                best = (centre, edges[i], edges[i + 1])
        if best is None:
            break
        peak, low, high = best
    if peak is None:
        peak = mean
    above = data[data >= peak]
    return float(sigma_factor * np.sqrt(np.mean(np.square(above - peak))))


def _run(command, cwd, timeout, what):
    env = {**os.environ, "MPLBACKEND": "Agg"}  # headless; Jupyter sets its own
    try:
        process = subprocess.run(
            command, cwd=str(cwd), capture_output=True, text=True,
            timeout=timeout, env=env, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("{} exceeded the {} s timeout".format(what, timeout)) from exc
    if process.returncode != 0:
        detail = (process.stderr or process.stdout or "").strip()[-2000:]
        raise RuntimeError("{} failed: {}".format(what, detail))
    return process
