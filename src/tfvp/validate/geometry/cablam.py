"""CaBLAM backbone validation (``cablam.out``) for one model.

Replaces ``phenix.cablam`` from the original ``run_cablam.sh`` with cctbx's
``mmtbx.validation.cablam``. The report is cctbx's own ``phenix.cablam``
text (every residue, then the SUMMARY lines); for 5rvt it is byte-identical
to the original ``cablam.out``.
"""

from __future__ import annotations

import io
from pathlib import Path

from tfvp.validate.base import Metric, ValidationStep, chem_data_missing
from tfvp.validate.geometry import model_file


class CablamStep(ValidationStep):
    """Run CaBLAM for one model and save the ``phenix.cablam`` text report.

    Parameters of ``run``: ``out_dir`` (``validation/molprobity``, where
    ``cablam.out`` goes), the model, ``pdb_path`` (preferred) or
    ``cif_path``, and ``cache``, where the cctbx result is kept under
    ``"cablam"`` for the charts. Runs on Cα-only models too.
    """

    name = "cablam"
    folder = "molprobity"
    metrics = {
        "outliers_percent": Metric("CaBLAM outliers", better="lower", unit="%"),
        "disfavored_percent": Metric("CaBLAM disfavoured", better="lower", unit="%"),
        "ca_geom_outliers_percent": Metric("CA geometry outliers", better="lower", unit="%"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return chem_data_missing()

    def run(self, out_dir: Path, cif_path: Path | None = None, pdb_path: Path | None = None,
            cache: dict | None = None) -> dict:
        result, report = run_cablam(model_file(cif_path, pdb_path))
        target = Path(out_dir) / "cablam.out"
        target.write_text(report)
        if cache is not None:
            cache[self.name] = result
        stats = result.summary_stats
        residues = stats["residue_count"]

        def percent(key):
            return 100.0 * stats[key] / residues if residues else 0.0

        return {
            "report": target,
            "residue_count": int(residues),
            "outliers_percent": percent("cablam_outliers"),
            "disfavored_percent": percent("cablam_disfavored"),
            "ca_geom_outliers_percent": percent("ca_geom_outliers"),
        }


def run_cablam(model_path) -> tuple:
    """Run cctbx's CaBLAM on a model.

    Args:
        model_path: PDB or mmCIF model.

    Returns:
        ``(result, report)``: the ``mmtbx.validation.cablam`` result and its
        ``phenix.cablam`` text (every residue, then the SUMMARY lines).
    """
    from iotbx.pdb import input as read_model
    from mmtbx.validation.cablam import cablamalyze

    hierarchy = read_model(file_name=str(model_path)).construct_hierarchy()
    hierarchy.atoms().reset_i_seq()
    report = io.StringIO()
    result = cablamalyze(pdb_hierarchy=hierarchy, out=report, outliers_only=False, quiet=True)
    result.as_text(outliers_only=False)  # writes the table and SUMMARY to `report`
    return result, report.getvalue()
