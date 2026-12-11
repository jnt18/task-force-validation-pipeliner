"""CaBLAM backbone validation (``cablam.out``) for one model.

Replaces ``phenix.cablam`` from the original ``run_cablam.sh`` with cctbx's
``mmtbx.validation.cablam``. The report is cctbx's own ``phenix.cablam``
text (every residue, then the SUMMARY lines); for 5rvt it is byte-identical
to the original ``cablam.out``.
"""

from __future__ import annotations

import io
from pathlib import Path

from tfvp.validate.base import Entry, chem_data_missing, Metric, ValidationStep


class CablamStep(ValidationStep):
    """Run CaBLAM for one model and save the ``phenix.cablam`` text report."""

    name = "cablam"

    @classmethod
    def missing_requirements(cls) -> str | None:
        return chem_data_missing()
    metrics = {
        "outliers_percent": Metric("CaBLAM outliers", better="lower", unit="%"),
        "disfavored_percent": Metric("CaBLAM disfavoured", better="lower", unit="%"),
        "ca_geom_outliers_percent": Metric("CA geometry outliers", better="lower", unit="%"),
    }

    def output_dir(self, entry: Entry) -> Path:
        return entry.molprobity_dir

    def target(self, entry: Entry) -> Path:
        return entry.molprobity_dir / "cablam.out"

    def execute(self, entry: Entry):
        from iotbx.pdb import input as read_model
        from mmtbx.validation.cablam import cablamalyze

        hierarchy = read_model(file_name=str(entry.model_path)).construct_hierarchy()
        hierarchy.atoms().reset_i_seq()
        report = io.StringIO()
        result = cablamalyze(pdb_hierarchy=hierarchy, out=report, outliers_only=False, quiet=True)
        result.as_text(outliers_only=False)  # writes the table and SUMMARY to `report`
        self.target(entry).write_text(report.getvalue())
        entry.results[self.name] = result
        return result

    def summarize(self, entry: Entry, result) -> dict:
        stats = result.summary_stats
        residues = stats["residue_count"]

        def percent(key):
            return 100.0 * stats[key] / residues if residues else 0.0

        return {
            "report": entry.rel(self.target(entry)),
            "residue_count": int(residues),
            "outliers_percent": percent("cablam_outliers"),
            "disfavored_percent": percent("cablam_disfavored"),
            "ca_geom_outliers_percent": percent("ca_geom_outliers"),
        }
