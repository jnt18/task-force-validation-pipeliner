"""The MolProbity charts step: Ramachandran page and per-residue strip chart.

Turns mmtbx's MolProbity results into plain chart data (``RamaPoint``,
``Residue``, ``Track``); ``plots`` draws them with matplotlib, which is only
imported when the step runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tfvp.validate.base import ValidationStep, chem_data_missing, require_all_atoms
from tfvp.validate.geometry import model_file

Key = Tuple[str, Any, str]  # (chain, resseq, insertion code)
NA, OK, WARN, OUTLIER = 0, 1, 2, 3  # strip-chart severity levels


@dataclass
class RamaPoint:
    """One residue on the Ramachandran page.

    Args:
        key: ``(chain, resseq, icode)``.
        resname: Residue name.
        phi: Phi angle in degrees.
        psi: Psi angle in degrees.
        res_type: ramalyze residue type (``RAMA_GENERAL`` ... ``RAMA_ILE_VAL``).
        status: ``"favored"``, ``"allowed"`` or ``"outlier"``.
    """

    key: Key
    resname: str
    phi: float
    psi: float
    res_type: int
    status: str  # "favored" | "allowed" | "outlier"


@dataclass
class Residue:
    """One residue column of the strip chart.

    Args:
        key: ``(chain, resseq, icode)``.
        resname: Residue name.
        b_mean: Mean B-factor of its atoms.
    """

    key: Key
    resname: str = ""
    b_mean: Optional[float] = None

    @property
    def label(self) -> str:
        """Residue number with insertion code, e.g. ``"52A"``."""
        return f"{self.key[1]}{self.key[2]}"


@dataclass
class Track:
    """One row of the per-residue strip chart."""

    name: str
    levels: Dict[Key, int] = field(default_factory=dict)
    default: int = NA

    def level(self, key: Key) -> int:
        """Severity of one residue on this track.

        Args:
            key: ``(chain, resseq, icode)``.

        Returns:
            ``NA``, ``OK``, ``WARN`` or ``OUTLIER``.
        """
        return self.levels.get(key, self.default)


class ChartsStep(ValidationStep):
    """Create Ramachandran and per-residue MolProbity charts.

    Parameters of ``run``: ``entry_id``, ``out_dir`` (``validation/molprobity``,
    where ``{entry_id}_rama.pdf`` and ``{entry_id}_multichart.pdf`` go), the
    model, ``pdb_path`` (preferred) or ``cif_path``, and ``cache``: the
    MolProbity and CaBLAM results the ``molprobity`` and ``cablam`` steps
    kept there are reused (so this step runs after them); those missing are
    computed here. Not applicable to Cα- or P-only models.
    """

    name = "charts"
    folder = "molprobity"
    after = ("molprobity", "cablam")

    @classmethod
    def missing_requirements(cls) -> str | None:
        return chem_data_missing()

    def run(self, entry_id: str, out_dir: Path, cif_path: Path | None = None, pdb_path: Path | None = None,
            cache: dict | None = None) -> dict:
        from iotbx.pdb import input as read_model

        from tfvp.validate.geometry.cablam import run_cablam
        from tfvp.validate.geometry.molprobity import run_molprobity
        from tfvp.validate.geometry.plots import plot_multichart, plot_ramachandran

        model_path = model_file(cif_path, pdb_path)
        require_all_atoms(model_path)
        cache = {} if cache is None else cache
        result = cache.get("molprobity")
        if result is None:  # without the molprobity step's result: compute MolProbity once
            result = cache["molprobity"] = run_molprobity(model_path)
        hierarchy = read_model(file_name=str(model_path)).construct_hierarchy()
        out_dir = Path(out_dir)
        points = rama_points(result.ramalyze)
        written = {"rama": plot_ramachandran(points, out_dir / f"{entry_id}_rama.pdf", entry_id)}
        cablam = cache.get("cablam")
        if cablam is None:  # without the cablam step's result
            cablam = cache["cablam"] = run_cablam(model_path)[0]
        tracks = [rama_track(points), rotamer_track(result.rotalyze), cbeta_track(result.cbetadev),
                  clash_track(result.clashes), cablam_track(cablam)]
        written["multichart"] = plot_multichart(
            residues_from_hierarchy(hierarchy), [t for t in tracks if t], out_dir / f"{entry_id}_multichart.pdf",
            entry_id,
        )
        return written


# --------------------------------------------------------------------------
# mmtbx results -> chart data
# --------------------------------------------------------------------------


def make_key(chain: Any, resseq: Any, icode: Any = "") -> Key:
    """Normalise residue identifiers so results from different modules line up.

    Args:
        chain: Chain ID.
        resseq: Residue number (int or string).
        icode: Insertion code.

    Returns:
        ``(chain, resseq, icode)`` with whitespace stripped and numeric
        residue numbers as int.
    """
    resseq = str(resseq).strip()
    return (str(chain).strip(), int(resseq) if resseq.lstrip("-").isdigit() else resseq,
            str(icode or "").strip())


def _key_of(result: Any) -> Key:
    return make_key(result.chain_id, result.resseq, getattr(result, "icode", ""))


def _results(obj: Any):
    return getattr(obj, "results", obj)


def rama_points(rama: Any) -> List[RamaPoint]:
    """Ramachandran points of the first model, as MolProbity's page shows.

    Args:
        rama: ``mmtbx.validation.ramalyze`` result.

    Returns:
        One ``RamaPoint`` per residue with phi and psi.
    """
    from mmtbx.validation.ramalyze import RAMALYZE_ALLOWED, RAMALYZE_OUTLIER

    results = [r for r in _results(rama) if r.phi is not None and r.psi is not None]
    first_model = results[0].model_id if results else None
    status = {RAMALYZE_OUTLIER: "outlier", RAMALYZE_ALLOWED: "allowed"}
    return [RamaPoint(_key_of(r), r.resname.strip(), float(r.phi), float(r.psi), int(r.res_type),
                      status.get(r.rama_type, "favored"))
            for r in results if r.model_id == first_model]


def residues_from_hierarchy(hierarchy: Any) -> List[Residue]:
    """Polymer residues (protein and nucleic acid) of the first model.

    Args:
        hierarchy: ``iotbx.pdb`` hierarchy.

    Returns:
        ``Residue`` objects in chain order, with mean B-factors.
    """
    residues = []
    for chain in hierarchy.models()[0].chains():
        if chain.is_protein() or chain.is_na():
            for group in chain.residue_groups():
                b = list(group.atoms().extract_b())
                residues.append(Residue(make_key(chain.id, group.resseq_as_int(), group.icode),
                                        group.unique_resnames()[0].strip(),
                                        sum(b) / len(b) if b else None))
    return residues


def rama_track(points: Sequence[RamaPoint]) -> Track:
    """Strip-chart track of Ramachandran results.

    Args:
        points: Output of ``rama_points``.

    Returns:
        The ``Track``.
    """
    level = {"favored": OK, "allowed": WARN, "outlier": OUTLIER}
    return Track("Rama", {p.key: level[p.status] for p in points})


def rotamer_track(rotalyze: Any) -> Optional[Track]:
    """Strip-chart track of rotamer results.

    Args:
        rotalyze: ``mmtbx.validation.rotalyze`` result, or ``None``.

    Returns:
        The ``Track``, or ``None`` without results.
    """
    if rotalyze is None:
        return None
    return Track("Rotamer", {_key_of(r): OUTLIER if r.is_outlier() else OK for r in _results(rotalyze)})


def cbeta_track(cbetadev: Any) -> Optional[Track]:
    """Strip-chart track of C-beta deviation results.

    Args:
        cbetadev: ``mmtbx.validation.cbetadev`` result, or ``None``.

    Returns:
        The ``Track``, or ``None`` without results.
    """
    if cbetadev is None:
        return None
    return Track("C-beta", {_key_of(r): OUTLIER if r.is_outlier() else OK for r in _results(cbetadev)})


def clash_track(clashes: Any) -> Optional[Track]:
    """Strip-chart track of clash results.

    Args:
        clashes: Clashscore result, or ``None``.

    Returns:
        The ``Track``, or ``None`` without results.
    """
    if clashes is None:
        return None
    return Track("Clash", {_key_of(a): OUTLIER for c in _results(clashes) for a in c.atoms_info},
                 default=OK)


def cablam_track(cablam: Any) -> Optional[Track]:
    """Strip-chart track of CaBLAM results.

    Args:
        cablam: ``mmtbx.validation.cablam`` result, or ``None``.

    Returns:
        The ``Track``, or ``None`` without results.
    """
    if cablam is None:
        return None
    levels = {}
    for r in _results(cablam):
        feedback = getattr(r, "feedback", r)
        if getattr(feedback, "cablam_outlier", False):
            levels[_key_of(r)] = OUTLIER
        elif getattr(feedback, "cablam_disfavored", False) or getattr(feedback, "c_alpha_geom_outlier", False):
            levels[_key_of(r)] = WARN
        else:
            levels[_key_of(r)] = OK
    return Track("CaBLAM", levels)
