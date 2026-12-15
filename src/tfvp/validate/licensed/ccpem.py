"""The CCP-EM step: the cryo-EM model-map validation of the original pipeline, run with CCP-EM itself.

The task force ran CCP-EM's "model validation" task (CCP-EM 1.5, from its
graphical interface) and kept its outputs in ``validation/ccpem-validation``.
``ccpem_em_map_fit`` runs the same task, ``pipeliner.atomic_model_validation``
of CCP-EM 2 (the CCP-EM pipeliner), from the command line:

    pipeliner --new_project
    pipeliner --run_job job.star

in ``validation/licensed/ccpem/``, after writing ``job.star`` with the model,
the primary map, the resolution and the contour level (the EMDB recommended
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

from tfvp.validate.base import Entry, Metric
from tfvp.validate.fit.em_map_fit import EMMapFitStep, sigma_contour
from tfvp.validate.data.haruspex import find_map
from tfvp.validate.licensed.base import LicensedStep, original_layout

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
    """CCP-EM's atomic model validation: FSCavg, TEMPy scores and MolProbity for a cryo-EM entry (CCP-EM)."""

    name = "ccpem_em_map_fit"
    file_types = ("cif", "pdb", "em_map")  # the commands name no files: prepare_run writes job.star
    package = "ccpem"
    original_dir = "ccpem-validation"
    commands = ("pipeliner --new_project", "pipeliner --run_job job.star")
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

    def check_input(self, entry: Entry):
        if not entry.is_em:
            return f"not_applicable: exp_method is {entry.exp_method!r}"
        return None if find_map(entry.path) else "no_input: no .mrc/.map/.ccp4 file found"

    def prepare_run(self, entry: Entry, out_dir: Path, values: dict) -> None:
        helper = EMMapFitStep(**{k: v for k, v in self.options.items() if k == "resolution"})
        model, map_path = Path(entry.model_path).resolve(), Path(find_map(entry.path)).resolve()
        resolution, _ = helper._resolution_for(entry, model, map_path)
        contour = helper._recommended_contour(entry.path, map_path)
        if contour is None:
            contour = round(sigma_contour(map_path), 3)
        values.update(resolution=str(resolution), contour=str(contour))
        (out_dir / "job.star").write_text(jobstar({
            "input_model": str(model), "input_map": str(map_path), "resolution": str(resolution),
            "run_molprobity": "Yes", "run_fsc": "Yes", "run_glob": "Yes", "run_smoc": "Yes",
            "input_contour": "Yes", "contourlevel": str(contour)}))

    def existing_output(self, entry: Entry) -> Path | None:
        places = [self.output_dir(entry)]
        if original_layout(entry):
            places.append(entry.validation_dir / self.original_dir)
        return next((place for place in places if place.is_dir() and any(place.rglob("global_report.txt"))), None)

    def read(self, entry: Entry, out_dir: Path) -> dict:
        reports = sorted(out_dir.rglob("global_report.txt"), key=lambda p: p.stat().st_mtime)
        if not reports:
            raise RuntimeError(f"global_report.txt was not written in {out_dir}; a custom command must write it")
        return {"report": entry.rel(reports[-1]), **parse_ccpem_global_report(reports[-1].read_text(errors="replace"))}


CCPEM_STEPS = {CcpemEmMapFitStep.name: CcpemEmMapFitStep}
