"""The CCP-EM step: the cryo-EM model-map validation of the original pipeline, run with CCP-EM itself.

The task force ran CCP-EM's "model validation" task (CCP-EM 1.5, from its
graphical interface) and kept its outputs in ``validation/ccpem-validation``.
``ccpem_em_map_fit`` runs the same task, ``pipeliner.atomic_model_validation``
of CCP-EM 2 (the CCP-EM pipeliner), from the command line:

    pipeliner --new_project
    pipeliner --run_job job.star

in ``validation/licensed/ccpem/``, after writing ``job.star`` with the model,
the primary map, the resolution (from the model, else the EMDB header,
else the ``resolution`` option) and the contour level (the EMDB recommended
level, else 1.5 sigma above the background peak, as in the open-source
``em_map_fit``), with MolProbity, FSC, TEMPy global scores and SMOC switched
on. It reads ``global_report.txt`` (from wherever the job wrote it), in the
CCP-EM 1.5 format of the original outputs or the tab-separated one of the
pipeliner. The placeholders ``{resolution}`` and ``{contour}`` are available
to custom commands.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import MappingProxyType

from tfvp.methods import EM_METHOD
from tfvp.validate.base import Metric, NoInput, NotApplicable, is_em
from tfvp.validate.fit.em_map_fit import (
    EMMapFitStep,
    contour_for,
    emdb_header,
    resolution_for,
)
from tfvp.validate.licensed.base import LicensedStep

#: ``global_report.txt`` names (both formats, lower case) and the step's metric names.
_GLOBAL_FIELDS = {
    "fscavg": "fsc_avg", "fscavg_masked_mapres": "fsc_avg",
    "correlation": "ccc", "local_correlation": "ccc_mask", "local_mi": "mi_mask",
    "overlap_map": "overlap_map", "overlap_model": "overlap_model",
    "molprobity score": "molprobity_score", "clashscore": "clashscore",
    "ramachandran outliers": "rama_outliers_percent", "ramachandran favored": "rama_favored_percent",
    "rotamer outliers": "rota_outliers_percent",
    "cablam outlier": "cablam_outliers_percent", "cablam outliers": "cablam_outliers_percent",
}


def _key(name: str) -> str:
    return " ".join(name.strip().lower().replace("_", " ").split())


_GLOBAL_FIELDS = {_key(name): metric for name, metric in _GLOBAL_FIELDS.items()}


def parse_ccpem_global_report(text: str) -> dict:
    """The numbers of a CCP-EM model validation ``global_report.txt``.

    Reads both the CCP-EM 1.5 format (``-FSCavg: 0.4248``) and the
    pipeliner's tab-separated tables (``FSCavg_masked_mapres<TAB>0.718``).

    Returns:
        ``fsc_avg``, ``ccc``, ``ccc_mask``, ``mi_mask``, ``overlap_map``,
        ``overlap_model``, ``molprobity_score``, ``clashscore``,
        ``rama_outliers_percent``, ``rama_favored_percent``,
        ``rota_outliers_percent`` and ``cablam_outliers_percent`` where present.
    """
    found = {}
    for line in text.splitlines():
        match = (re.match(r"\s*-\s*([^:\[]+?)\s*:\s*(-?[\d.]+)", line)
                 or re.match(r"\s*([A-Za-z][\w .-]*?)\s*\t\s*(-?[\d.]+)", line))
        if not match:
            continue
        name = _GLOBAL_FIELDS.get(_key(match.group(1)))
        if name and name not in found:
            found[name] = float(match.group(2))
    return found


def jobstar(options: dict[str, str]) -> str:
    """A pipeliner ``job.star`` for the atomic model validation job with ``options``."""
    rows = "\n".join(f"{key} {_star_value(value)}" for key, value in options.items())
    return ("\ndata_job\n\n_rlnJobTypeLabel pipeliner.atomic_model_validation\n_rlnJobIsContinue 0\n"
            "_rlnJobIsTomo 0\n\n\ndata_joboptions_values\n\nloop_\n_rlnJobOptionVariable #1\n"
            f"_rlnJobOptionValue #2\n{rows}\n\n")


def _star_value(value: str) -> str:
    return f'"{value}"' if not value or any(c.isspace() for c in value) else value


class CcpemEmMapFitStep(LicensedStep):
    """CCP-EM's atomic model validation: FSCavg, TEMPy scores and MolProbity for a cryo-EM entry (CCP-EM).

    Reads ``cif_path`` (the model), ``em_map_path`` (the primary map) and,
    if there is one, ``em_header_path`` (the EMDB header: resolution and
    recommended contour level). Options: ``resolution`` (Å), used when
    neither the model nor the header has one.
    """

    name = "ccpem_em_map_fit"
    applies_to = (EM_METHOD,)
    package = "ccpem"
    original_dir = "ccpem-validation"
    commands = ("pipeliner --new_project", "pipeliner --run_job job.star")
    # The commands name no files: prepare_run writes job.star with these.
    inputs = MappingProxyType({"cif_path": True, "em_map_path": False, "em_header_path": False})
    provides = ("resolution", "contour")
    fresh = True  # a pipeliner project folder cannot be started twice
    metrics = {
        "fsc_avg": EMMapFitStep.metrics["fsc_avg"],
        "ccc_mask": EMMapFitStep.metrics["ccc_mask"],
        "mi_mask": EMMapFitStep.metrics["mi_mask"],
        "molprobity_score": Metric("MolProbity score", better="lower"),
        "clashscore": Metric("Clashscore", better="lower"),
        "rama_outliers_percent": Metric("Ramachandran outliers", better="lower", unit="%"),
        "cablam_outliers_percent": Metric("CaBLAM outliers", better="lower", unit="%"),
    }

    def check(self, inputs: dict) -> None:
        if not is_em(inputs.get("method")):
            raise NotApplicable(f"exp_method is {inputs.get('method')!r}")
        if inputs.get("em_map_path") is None:
            raise NoInput("no .mrc/.map/.ccp4 file found")

    def prepare_run(self, inputs: dict, values: dict, out_dir: Path) -> None:
        model, map_path = Path(inputs["cif_path"]).resolve(), Path(inputs["em_map_path"]).resolve()
        header = emdb_header(map_path, inputs.get("em_header_path"))
        resolution, _ = resolution_for(model, header, self.options.get("resolution"))
        contour, _ = contour_for(map_path, header)
        values.update(resolution=str(resolution), contour=str(contour))
        (out_dir / "job.star").write_text(jobstar({
            "input_model": str(model), "input_map": str(map_path), "resolution": str(resolution),
            "run_molprobity": "Yes", "run_fsc": "Yes", "run_glob": "Yes", "run_smoc": "Yes",
            "input_contour": "Yes", "contourlevel": str(contour)}))

    def existing_output(self, entry_dir: Path, entry_id: str) -> Path | None:
        return next((place for place in self._places(entry_dir)
                     if place.is_dir() and any(place.rglob("global_report.txt"))), None)

    def read(self, out_dir: Path, entry_id: str) -> dict:
        reports = sorted(out_dir.rglob("global_report.txt"), key=lambda p: p.stat().st_mtime)
        if not reports:
            raise RuntimeError(f"global_report.txt was not written in {out_dir}; a custom command must write it")
        return {"report": reports[-1], **parse_ccpem_global_report(reports[-1].read_text(errors="replace"))}


CCPEM_STEPS = {CcpemEmMapFitStep.name: CcpemEmMapFitStep}
