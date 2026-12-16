"""The Phenix steps: the original task force pipeline's validations, run with Phenix itself.

Their default commands are those of the original scripts
(``utils/validate_pipline/run_xtriage.sh``, ``run_molprobity.sh``,
``run_cablam.sh``), and their output files have the original names, in
``validation/licensed/phenix/``:

    step               default command                                    output
    phenix_xtriage     phenix.xtriage {cif_path} {mtz_path}               Xtriage_output.log
    phenix_cablam      phenix.cablam {cif_path} > cablam.out              molprobity/cablam.out
    phenix_clashscore  phenix.clashscore {cif_path} > clashscore.txt      molprobity/clashscore.txt
    phenix_reduce      phenix.reduce -NOFLIP {pdb_path} > {id}.H.pdb      molprobity/{id}.H.pdb
    phenix_molprobity  phenix.molprobity {cif_path}                       molprobity/molprobity.out
    phenix_charts      rama_chart_pdf {id}.H.pdb; multichart {id}.H.pdb   molprobity/{id}.H-rama.pdf, ...

The original scripts gave the programs the ``.pdb`` model; the commands take
the mmCIF model, which every entry has, except ``phenix.reduce``, which
reads only PDB format (entries too large for it are ``no_input: needs
pdb_path``). ``phenix_charts`` runs after ``phenix_reduce``, whose model it
draws.

Their metrics have the same names as those of the open-source steps
(``phenix_molprobity.clashscore`` next to ``molprobity.clashscore``).
``phenix.molprobity`` ran without reflection data in the original pipeline,
so its R values are those of the model's header; add ``{mtz_path}`` to the
command to recalculate them.
"""

from __future__ import annotations

import re
from pathlib import Path

from tfvp.methods import DIFFRACTION_METHODS
from tfvp.validate.base import Metric, NoInput, NotApplicable, is_diffraction
from tfvp.validate.data.xtriage import XtriageStep
from tfvp.validate.geometry.cablam import CablamStep
from tfvp.validate.geometry.molprobity import MolprobityStep
from tfvp.validate.licensed.base import LicensedStep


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
    applies_to = DIFFRACTION_METHODS
    package = "phenix"
    output_name = "Xtriage_output.log"
    original_dir = ""
    commands = ("phenix.xtriage {cif_path} {mtz_path}",)
    metrics = XtriageStep.metrics

    def check(self, inputs: dict) -> None:
        if not is_diffraction(inputs.get("method")):
            raise NotApplicable(f"xtriage needs diffraction data, method is {inputs.get('method')!r}")

    def read(self, out_dir: Path, entry_id: str) -> dict:
        log = out_dir / "logfile.log"
        if log.is_file():  # phenix.xtriage writes logfile.log; the original kept it under this name
            log.replace(out_dir / "Xtriage_output.log")
        log = self.expect(out_dir, "Xtriage_output.log")
        return {"log": log, **parse_xtriage(log.read_text(errors="replace"))}


class PhenixCablamStep(LicensedStep):
    """``phenix.cablam``: backbone conformation (Phenix)."""

    name = "phenix_cablam"
    package = "phenix"
    output_name = "cablam.out"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.cablam {cif_path} > cablam.out",)
    metrics = CablamStep.metrics

    def read(self, out_dir: Path, entry_id: str) -> dict:
        report = self.expect(out_dir, "cablam.out")
        return {"report": report, **parse_cablam(report.read_text(errors="replace"))}


class PhenixClashscoreStep(LicensedStep):
    """``phenix.clashscore``: all-atom contacts (Phenix, legacy reduce and probe)."""

    name = "phenix_clashscore"
    package = "phenix"
    output_name = "clashscore.txt"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.clashscore {cif_path} > clashscore.txt",)
    metrics = {"clashscore": Metric("Clashscore", better="lower")}

    def read(self, out_dir: Path, entry_id: str) -> dict:
        report = self.expect(out_dir, "clashscore.txt")
        return {"report": report, **parse_clashscore(report.read_text(errors="replace"))}


class PhenixReduceStep(LicensedStep):
    """``phenix.reduce -NOFLIP``: the model with hydrogens (Phenix)."""

    name = "phenix_reduce"
    package = "phenix"
    output_name = "{id}.H.pdb"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.reduce -NOFLIP {pdb_path} > {id}.H.pdb",)

    def read(self, out_dir: Path, entry_id: str) -> dict:
        return {"model": self.expect(out_dir, f"{entry_id}.H.pdb")}


class PhenixMolprobityStep(LicensedStep):
    """``phenix.molprobity``: the MolProbity summary (Phenix)."""

    name = "phenix_molprobity"
    package = "phenix"
    output_name = "molprobity.out"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("phenix.molprobity {cif_path}",)
    metrics = MolprobityStep.metrics

    def read(self, out_dir: Path, entry_id: str) -> dict:
        report = self.expect(out_dir, "molprobity.out")
        return {"report": report, **parse_molprobity_summary(report.read_text(errors="replace"))}


class PhenixChartsStep(LicensedStep):
    """``rama_chart_pdf`` and ``multichart`` on the hydrogenated model of ``phenix_reduce`` (Phenix)."""

    name = "phenix_charts"
    package = "phenix"
    output_name = "{id}.H-rama.pdf"
    original_dir = "molprobity"
    folder = "molprobity"
    commands = ("rama_chart_pdf {id}.H.pdb", "multichart {id}.H.pdb")
    after = ("phenix_reduce",)

    def check(self, inputs: dict) -> None:
        if not (Path(inputs["out_dir"]) / f"{inputs['entry_id']}.H.pdb").is_file():
            raise NoInput("run phenix_reduce first (it writes the model the charts use)")

    def read(self, out_dir: Path, entry_id: str) -> dict:
        charts = sorted(p for p in out_dir.iterdir() if p.suffix.lower() in (".pdf", ".png") and p.is_file())
        if not charts:
            raise RuntimeError(f"no chart was written in {out_dir}")
        return {"charts": charts}


#: The Phenix steps in run order (charts use phenix_reduce's model).
PHENIX_STEPS = {cls.name: cls for cls in (PhenixXtriageStep, PhenixCablamStep, PhenixClashscoreStep,
                                          PhenixReduceStep, PhenixMolprobityStep, PhenixChartsStep)}
