"""The Phenix steps: the original task force pipeline's validations, run with Phenix itself.

Their default commands are those of the original scripts
(``utils/validate_pipline/run_xtriage.sh``, ``run_molprobity.sh``,
``run_cablam.sh``), and their output files have the original names, in
``validation/licensed/phenix/``:

    step               default command                                   output
    phenix_xtriage     phenix.xtriage {model} {mtz}                      Xtriage_output.log
    phenix_cablam      phenix.cablam {model} > cablam.out                molprobity/cablam.out
    phenix_clashscore  phenix.clashscore {model} > clashscore.txt        molprobity/clashscore.txt
    phenix_reduce      phenix.reduce -NOFLIP {model} > {id}.H.pdb        molprobity/{id}.H.pdb
    phenix_molprobity  phenix.molprobity {model}                         molprobity/molprobity.out
    phenix_charts      rama_chart_pdf {id}.H.pdb; multichart {id}.H.pdb  molprobity/{id}.H-rama.pdf, ...

Their metrics have the same names as those of the open-source steps
(``phenix_molprobity.clashscore`` next to ``molprobity.clashscore``).
``phenix.molprobity`` ran without reflection data in the original pipeline,
so its R values are those of the model's header; add ``{mtz}`` to the
command to recalculate them.
"""

from __future__ import annotations

import re
from pathlib import Path

from tfvp.validate.base import Entry, Metric
from tfvp.validate.licensed.base import LicensedStep
from tfvp.validate.geometry.cablam import CablamStep
from tfvp.validate.geometry.molprobity import MolprobityStep
from tfvp.validate.data.xtriage import XtriageStep


def _number(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def parse_molprobity_summary(text: str) -> dict:
    """The numbers of a ``molprobity.out`` summary (``phenix.molprobity``, also cctbx's).

    Args:
        text: The file's text.

    Returns:
        ``molprobity_score``, ``clashscore``, ``rama_favored_percent``,
        ``rama_outliers_percent``, ``rota_outliers_percent``,
        ``cbeta_outliers``, ``r_work`` and ``r_free`` where present.
    """
    summary = text[text.rfind("Summary"):] if "Summary" in text else text
    fields = {"rama_outliers_percent": r"Ramachandran outliers\s*=\s*([-\d.]+)",
              "rama_favored_percent": r"favored\s*=\s*([-\d.]+)",
              "rota_outliers_percent": r"Rotamer outliers\s*=\s*([-\d.]+)",
              "cbeta_outliers": r"C-beta deviations\s*=\s*([-\d.]+)",
              "clashscore": r"Clashscore\s*=\s*([-\d.]+)",
              "molprobity_score": r"MolProbity score\s*=\s*([-\d.]+)",
              "r_work": r"R-work\s*=\s*([-\d.]+)",
              "r_free": r"R-free\s*=\s*([-\d.]+)"}
    found = {}
    for name, pattern in fields.items():
        match = re.search(pattern, summary)
        if match:
            found[name] = _number(match.group(1))
    return found


def parse_clashscore(text: str) -> dict:
    """``{"clashscore", "clashes"}`` from ``phenix.clashscore`` output."""
    match = re.search(r"clashscore\s*=\s*([-\d.]+)", text)
    clashes = len(re.findall(r":-?\d+\.\d+\s*$", text, re.M))
    return {"clashscore": _number(match.group(1)) if match else None, "clashes": clashes}


def parse_cablam(text: str) -> dict:
    """The percentages of the ``SUMMARY`` lines of ``phenix.cablam`` output."""
    found = {}
    for name, pattern in (("disfavored_percent", r"\(([\d.]+)%\) have disfavored"),
                          ("outliers_percent", r"\(([\d.]+)%\) have outlier"),
                          ("ca_geom_outliers_percent", r"\(([\d.]+)%\) have severe CA geometry")):
        match = re.search(r"SUMMARY:.*" + pattern, text)
        if match:
            found[name] = _number(match.group(1))
    return found


def parse_xtriage(text: str) -> dict:
    """Resolution, completeness (%) and mean I/sigma from an xtriage log."""
    found = {}
    match = re.search(r"Resolution range:\s*([\d.]+)\s+([\d.]+)", text)
    if match:
        found["d_max"], found["d_min"] = _number(match.group(1)), _number(match.group(2))
    match = re.search(r"Completeness in resolution range:\s*([\d.]+)", text)
    if match:
        found["completeness"] = 100 * float(match.group(1))
    match = re.search(r"Overall <I/sigma> for this dataset is\s*([\d.]+)", text)
    if match:
        found["i_over_sigma"] = _number(match.group(1))
    return found


class PhenixXtriageStep(LicensedStep):
    """``phenix.xtriage``: analysis of the diffraction data (Phenix). See ``tfvp.validate.licensed.phenix``."""

    name = "phenix_xtriage"
    package = "phenix"
    output_name = "Xtriage_output.log"
    original_dir = ""
    commands = ("phenix.xtriage {model} {mtz}",)
    metrics = XtriageStep.metrics

    def check_input(self, entry: Entry):
        if not entry.is_diffraction:
            return f"not_applicable: xtriage needs diffraction data, method is {entry.exp_method!r}"
        return None if entry.files.get("mtz") else "no_input: no .mtz file found"

    def read(self, entry: Entry, out_dir: Path) -> dict:
        log = out_dir / "logfile.log"
        if log.is_file():  # phenix.xtriage writes logfile.log; the original kept it under this name
            log.replace(out_dir / "Xtriage_output.log")
        log = self.expect(out_dir, "Xtriage_output.log")
        return {"log": entry.rel(log), **parse_xtriage(log.read_text(errors="replace"))}


class PhenixCablamStep(LicensedStep):
    """``phenix.cablam``: backbone conformation (Phenix)."""

    name = "phenix_cablam"
    package = "phenix"
    output_name = "cablam.out"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.cablam {model} > cablam.out",)
    metrics = CablamStep.metrics

    def read(self, entry: Entry, out_dir: Path) -> dict:
        report = self.expect(out_dir, "cablam.out")
        return {"report": entry.rel(report), **parse_cablam(report.read_text(errors="replace"))}


class PhenixClashscoreStep(LicensedStep):
    """``phenix.clashscore``: all-atom contacts (Phenix, legacy reduce and probe)."""

    name = "phenix_clashscore"
    package = "phenix"
    output_name = "clashscore.txt"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.clashscore {model} > clashscore.txt",)
    metrics = {"clashscore": Metric("Clashscore", better="lower")}

    def read(self, entry: Entry, out_dir: Path) -> dict:
        report = self.expect(out_dir, "clashscore.txt")
        return {"report": entry.rel(report), **parse_clashscore(report.read_text(errors="replace"))}


class PhenixReduceStep(LicensedStep):
    """``phenix.reduce -NOFLIP``: the model with hydrogens (Phenix)."""

    name = "phenix_reduce"
    package = "phenix"
    output_name = "{id}.H.pdb"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.reduce -NOFLIP {model} > {id}.H.pdb",)

    def read(self, entry: Entry, out_dir: Path) -> dict:
        return {"model": entry.rel(self.expect(out_dir, f"{entry.pdb_id}.H.pdb"))}


class PhenixMolprobityStep(LicensedStep):
    """``phenix.molprobity``: the MolProbity summary (Phenix)."""

    name = "phenix_molprobity"
    package = "phenix"
    output_name = "molprobity.out"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.molprobity {model}",)
    metrics = MolprobityStep.metrics

    def read(self, entry: Entry, out_dir: Path) -> dict:
        report = self.expect(out_dir, "molprobity.out")
        return {"report": entry.rel(report), **parse_molprobity_summary(report.read_text(errors="replace"))}


class PhenixChartsStep(LicensedStep):
    """``rama_chart_pdf`` and ``multichart`` on the hydrogenated model of ``phenix_reduce`` (Phenix)."""

    name = "phenix_charts"
    package = "phenix"
    output_name = "{id}.H-rama.pdf"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("rama_chart_pdf {id}.H.pdb", "multichart {id}.H.pdb")

    def check_input(self, entry: Entry):
        model = self.output_dir(entry) / f"{entry.pdb_id}.H.pdb"
        return None if model.is_file() else "no_input: run phenix_reduce first (it writes the model the charts use)"

    def read(self, entry: Entry, out_dir: Path) -> dict:
        charts = sorted(p for p in out_dir.iterdir() if p.suffix.lower() in (".pdf", ".png") and p.is_file())
        if not charts:
            raise RuntimeError(f"no chart was written in {out_dir}")
        return {"charts": [entry.rel(p) for p in charts]}


#: The Phenix steps in run order (charts use phenix_reduce's model).
PHENIX_STEPS = {cls.name: cls for cls in (PhenixXtriageStep, PhenixCablamStep, PhenixClashscoreStep,
                                          PhenixReduceStep, PhenixMolprobityStep, PhenixChartsStep)}
