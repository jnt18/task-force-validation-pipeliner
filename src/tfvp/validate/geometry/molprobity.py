"""Aggregate MolProbity validation (``molprobity.out``) for one model.

Replaces ``phenix.molprobity $c.pdb`` from the original
``run_molprobity.sh``. Differences from the original approach:

* With an MTZ, MolProbity scores the model against the reflection data, so
  R-work/R-free are recalculated. The original ran without reflection data,
  so its R values are the deposited ones from the model header.
* The legacy ``reduce``/``probe`` programs MolProbity calls are not part of
  current cctbx. Two hooks are patched while MolProbity runs: the clashscore
  uses this package's Reduce2/Probe2 clashscore (phenix defaults, see
  ``clashscore.py``), and the Asn/Gln/His flip check uses Reduce2 with flips
  allowed, the equivalent of legacy ``reduce -BUILD``.
* Reduce2 reports some Asn/Gln flips that legacy reduce did not (for example
  5rvt: five here, none originally), and lists a residue once per alternate
  conformation. Only the flip list in ``molprobity.out`` is affected.
"""

from __future__ import annotations

import io
import sys
from contextlib import contextmanager
from pathlib import Path

from tfvp.validate.base import Metric, ValidationStep, chem_data_missing, require_all_atoms
from tfvp.validate.geometry import model_file
from tfvp.validate.geometry.clashscore import add_hydrogens, run_clashscore


class MolprobityStep(ValidationStep):
    """Run aggregate MolProbity validation and save its report.

    Parameters of ``run``: ``out_dir`` (``validation/molprobity``, where
    ``molprobity.out`` goes), the model, ``pdb_path`` (preferred) or
    ``cif_path``, optionally ``mtz_path`` (to recalculate R-work and R-free
    against the data) and ``sf_cif_path`` (with an MTZ, the free set is taken
    from it afresh), and ``cache``, where the cctbx result is kept under
    ``"molprobity"`` for the charts. Not applicable to Cα- or P-only models.
    """

    name = "molprobity"
    folder = "molprobity"
    version = 2  # 2: free set from _refln.status; no protein numbers without protein
    metrics = {
        "molprobity_score": Metric("MolProbity score", better="lower"),
        "clashscore": Metric("Clashscore", better="lower"),
        "rama_favored_percent": Metric("Ramachandran favoured", better="higher", unit="%"),
        "rama_outliers_percent": Metric("Ramachandran outliers", better="lower", unit="%"),
        "rota_outliers_percent": Metric("Rotamer outliers", better="lower", unit="%"),
        "cbeta_outliers": Metric("C-beta deviations", better="lower"),
        "r_work": Metric("R-work, recalculated against the data", better="lower"),
        "r_free": Metric("R-free, recalculated against the data", better="lower"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return chem_data_missing()

    def run(self, out_dir: Path, cif_path: Path | None = None, pdb_path: Path | None = None,
            mtz_path: Path | None = None, sf_cif_path: Path | None = None, cache: dict | None = None) -> dict:
        model_path = model_file(cif_path, pdb_path)
        require_all_atoms(model_path)
        mtz = mtz_path
        converted = None
        if mtz is not None and sf_cif_path is not None and Path(sf_cif_path).is_file():
            # Converted afresh, so the free set is the one wwPDB annotates even
            # for MTZs made before tfvp took it from _refln.status.
            from tfvp.download.filetypes import sf_cif_to_mtz

            mtz = converted = Path(out_dir) / "free_set.mtz"
            mtz.parent.mkdir(parents=True, exist_ok=True)
            sf_cif_to_mtz(sf_cif_path, mtz)
        try:
            fmodel = build_fmodel(model_path, mtz) if mtz is not None else None
        finally:
            if converted is not None:
                converted.unlink(missing_ok=True)
        mp = run_molprobity(model_path, fmodel=fmodel)
        report = io.StringIO()
        mp.show(out=report, outliers_only=False, suppress_summary=False)
        target = Path(out_dir) / "molprobity.out"
        target.write_text(report.getvalue() + "\n")
        if cache is not None:
            cache[self.name] = mp
        return _summary(mp, fmodel, target)


def _summary(mp, fmodel, report: Path) -> dict:
    """The step's result from a MolProbity result and the fmodel it was scored against (or ``None``)."""
    # cctbx reports 0 % favoured (and a score from it) when nothing was
    # assessed: no protein (DNA/RNA only) or no side chains (CA-only).
    has_rama = _assessed(mp, "ramalyze")
    has_rota = _assessed(mp, "rotalyze")
    summary = {
        "report": report,
        "molprobity_score": _number(mp.molprobity_score) if has_rama else None,
        "clashscore": _number(mp.clashscore),
        "rama_favored_percent": _number(mp.rama_favored) if has_rama else None,
        "rama_outliers_percent": _number(mp.rama_outliers) if has_rama else None,
        "rota_outliers_percent": _number(mp.rota_outliers) if has_rota else None,
        "cbeta_outliers": _number(mp.cbeta_outliers) if has_rama else None,
        "with_experimental_data": fmodel is not None,
    }
    # Only R values computed against the data; r_work()/r_free() would
    # otherwise fall back to the values quoted in the model header.
    stats = getattr(mp, "data_stats", None) if fmodel is not None else None
    if stats is not None:
        summary.update(r_work=_number(lambda: stats.r_work), r_free=_number(lambda: stats.r_free),
                       d_min=_number(lambda: stats.d_min))
        flags = fmodel.r_free_flags()
        if flags is None or flags.data().count(True) == 0:  # without a free set cctbx reports R-work as R-free
            summary["r_free"] = None
    return summary


def _assessed(mp, name: str) -> bool:
    """Whether a MolProbity validation (``ramalyze``, ``rotalyze``) assessed any residue."""
    validation = getattr(mp, name, None)
    results = getattr(validation, "results", None) if validation is not None else None
    try:
        return bool(results) and len(results) > 0
    except TypeError:
        return results is not None


def build_fmodel(model_path, mtz_path):
    """Create a scaled fmodel (model structure factors vs. observed data).

    Args:
        model_path: PDB or mmCIF model.
        mtz_path: MTZ with the observed reflection data.

    Returns:
        An ``mmtbx.f_model.manager`` with all scales updated.

    Raises:
        RuntimeError: If cctbx cannot build an fmodel from the inputs.
    """
    from mmtbx.command_line import generate_master_phil_with_inputs, load_model_and_data

    from tfvp.validate.data.xtriage import XtriageStep

    try:
        # MTZs converted from deposited data often hold several observed arrays
        # (intensities and amplitudes), which cctbx refuses to choose between.
        label, _ = XtriageStep.choose_observed_array(str(mtz_path))
        inputs = load_model_and_data(
            args=[str(model_path), str(mtz_path), f"xray_data.labels={label}"],
            master_phil=generate_master_phil_with_inputs(phil_string="", enable_twin_law=True),
            process_pdb_file=False, require_data=True, create_fmodel=True, out=sys.stderr,
        )
    except Exception as exc:
        raise RuntimeError(f"Could not build fmodel from {model_path} + {mtz_path}: {exc}") from exc
    if inputs.fmodel is None:
        raise RuntimeError(f"No fmodel could be built from {model_path} + {mtz_path}")
    inputs.fmodel.update_all_scales()
    return inputs.fmodel


def run_molprobity(model_path, fmodel=None, keep_hydrogens=False):
    """Run cctbx's MolProbity validation with Reduce2/Probe2 in place of reduce/probe.

    Args:
        model_path: PDB or mmCIF model.
        fmodel: Optional fmodel (see ``build_fmodel``) for data-dependent statistics.
        keep_hydrogens: Keep the model's hydrogens instead of rebuilding them.

    Returns:
        The ``mmtbx.validation.molprobity.molprobity`` result.
    """
    from iotbx.pdb import input as read_model
    from mmtbx.model import manager as model_manager
    from mmtbx.validation.molprobity import molprobity

    model = model_manager(model_input=read_model(file_name=str(model_path)))
    # Ligands missing from cctbx's restraint library (e.g. five-character
    # codes, absent from chem_data 2025.11) get no geometry restraints instead
    # of stopping the whole validation.
    model.set_stop_for_unknowns(False)
    with _reduce2_and_probe2():
        return molprobity(model=model, fmodel=fmodel, keep_hydrogens=keep_hydrogens,
                                           nuclear=False, save_probe_unformatted_file=None)


@contextmanager
def _reduce2_and_probe2():
    """Temporarily point MolProbity's clash and flip hooks at Reduce2/Probe2."""
    from mmtbx.model import statistics as model_statistics
    from mmtbx.validation import clashscore as legacy_clashscore

    saved = legacy_clashscore.nqh_flips, model_statistics.geometry.clash
    legacy_clashscore.nqh_flips, model_statistics.geometry.clash = _Reduce2NqhFlips, _probe2_clash
    try:
        yield
    finally:
        legacy_clashscore.nqh_flips, model_statistics.geometry.clash = saved


def _model_from_mmcif(text: str):
    """A model manager from mmCIF text.

    Passed as a list of lines: iotbx recognises mmCIF by ``data_`` only in a
    list, and may read one long string as an empty PDB file (21dh: "Empty
    xray_structure").
    """
    from iotbx.pdb import input as read_model
    from mmtbx.model import manager as model_manager

    return model_manager(model_input=read_model(source_info=None, lines=text.splitlines()))


def _probe2_clash(self):
    """Replacement for ``mmtbx.model.statistics.geometry.clash`` (a method)."""
    from iotbx.data_manager import DataManager
    from libtbx import group_args

    if self.cached_clash is None:
        data_manager = DataManager()
        # mmCIF, not PDB format: PDB format cannot hold five-character residue names.
        data_manager.add_model("molprobity_model.cif", _model_from_mmcif(
            self.pdb_hierarchy.as_mmcif_string(crystal_symmetry=self.model.crystal_symmetry())))
        self.cached_clash = run_clashscore(data_manager, keep_hydrogens=self.use_hydrogens,
                                           nuclear=self.model.is_neutron(), fast=self.fast_clash,
                                           condensed_probe=self.condensed_probe)
    return group_args(score=self.cached_clash.get_clashscore(), clashes=self.cached_clash)


class _Reduce2NqhFlips:
    """Stand-in for ``mmtbx.validation.clashscore.nqh_flips`` using Reduce2."""

    def __init__(self, pdb_hierarchy):
        from iotbx.data_manager import DataManager
        from mmtbx.validation.clashscore import nqh_flip

        data_manager = DataManager()
        data_manager.add_model("molprobity_model.cif", _model_from_mmcif(pdb_hierarchy.as_mmcif_string()))
        _, report = add_hydrogens(data_manager.get_model(), do_flips=True, with_report=True)
        self.results = [
            nqh_flip(chain_id=chain, segid=None, resseq=resseq, icode=icode,
                                       altloc=altloc, resname=resname, outlier=True)
            for chain, resname, resseq, icode, altloc in _flipped_residues(report)
        ]
        self.n_outliers = len(self.results)

    def show(self, out=sys.stdout, prefix=""):
        for result in self.results:
            print(prefix + result.as_string(), file=out)


def _flipped_residues(report: str):
    """Yield (chain, resname, resseq, icode, altloc) for flipped movers in a Reduce2 report."""
    altloc = ""
    for line in report.splitlines():
        words = line.split()
        if words[:2] == ["BEGIN", "REPORT:"]:
            altloc = words[5].replace("'", "").replace(":", "")
        elif words and words[0] in ("AmideFlip", "HisFlip") and len(words) > 14 and words[14] == "Flipped":
            resid = words[5]
            digits = resid.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
            yield words[3], words[4], digits, resid[len(digits):], altloc


def _number(getter):
    """Call a result accessor; return a float, or None when unavailable."""
    try:
        value = getter()
        return None if value is None else float(value)
    except Exception:  # noqa: BLE001 - accessors raise when their inputs are absent
        return None
