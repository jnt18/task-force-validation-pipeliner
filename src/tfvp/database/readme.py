"""``README.md`` in each entry folder, from its validation results and the database.

``validate`` and ``update`` write it for every validated entry, and
``write_readmes`` for any: ``Readme`` writes it, ``render_readme`` makes
its text.

All validation figures come from ``validation/validation_summary.json``,
which holds each step's result; tool output is
never parsed here. The only other sources are the model mmCIF (for the
description), the entry's file layout, and external links, each of which is
checked before it is written.

Differences from the original READMEs: their Data Summary showed values
from the mmCIF header (``_refine.ls_d_res_high``,
``_refine.ls_percent_reflns_obs``, ``_reflns.pdbx_netI_over_sigmaI`` and the
deposited R values). Here every value is measured by a validation step,
steps that did not run are listed, and links to the repository are relative.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping

import requests

from tfvp.validate.base import is_em, succeeded

logger = logging.getLogger(__name__)

README_NAME = "README.md"


class ReadmeEntry:
    """What the README needs to know about an entry: its ID, folder, method and files.

    Args:
        entry_id: The entry's ID.
        path: The entry folder.
        method: Its experimental method(s).
        files: ``{kind: path}`` of its primary files (see ``tfvp.download.filetypes.find_files``);
            found in the folder if not given.
    """

    def __init__(self, entry_id: str, path, method: str | None = None, files: Mapping | None = None):
        from tfvp.download.filetypes import find_files

        self.pdb_id = entry_id
        self.path = Path(path)
        self.method = method
        found = find_files(self.path, entry_id)
        #: Kinds of the files in the folder (also those the README does not show).
        self.all_files = set(found)
        self.files = dict(files) if files is not None else {kind: paths[0] for kind, paths in found.items()}
        self.molprobity_dir = self.path / "validation" / "molprobity"

    @property
    def is_em(self) -> bool:
        return is_em(self.method)

    def rel(self, path) -> str:
        """A path relative to the entry folder (POSIX), or ``str(path)`` if it lies outside."""
        try:
            return Path(path).resolve().relative_to(self.path.resolve()).as_posix()
        except ValueError:
            return str(path)
WATER_IDS = {"HOH", "DOD", "WAT"}

STEP_LABELS = {
    "pdb_redo": "PDB-REDO",
    "auspex": "AUSPEX",
    "haruspex": "HARUSPEX",
    "em_map_fit": "EM model-map fit",
    "xtriage": "XTRIAGE",
    "cablam": "CaBLAM",
    "clashscore": "Clashscore",
    "reduce": "Reduce",
    "molprobity": "MOLPROBITY",
    "charts": "MolProbity charts",
    "checkmymetal": "CheckMyMetal",
    "sequence": "Sequence alignment",
    "rmsd": "RMSD",
}
# Steps whose output all lives in validation/molprobity.
MOLPROBITY_FAMILY = ("molprobity", "cablam", "clashscore", "reduce", "charts")

# Web pages to link, each with an API URL that answers 404 for unknown IDs
# (the pages themselves return 200 for any ID, so they cannot be checked).
RCSB_PAGE = "https://www.rcsb.org/structure/{id}"
RCSB_PROBE = "https://data.rcsb.org/rest/v1/core/entry/{id}"
PDBE_PAGE = "https://www.ebi.ac.uk/pdbe/entry/pdb/{id}"
PDBE_PROBE = "https://www.ebi.ac.uk/pdbe/api/pdb/entry/summary/{id}"
LIGAND_PAGE = "https://www.rcsb.org/ligand/{id}"
LIGAND_PROBE = "https://data.rcsb.org/rest/v1/core/chemcomp/{id}"
EMDB_PAGE = "https://www.ebi.ac.uk/emdb/{emd}"
EMDB_MAP_DIR = "https://files.wwpdb.org/pub/emdb/structures/{emd}/map/"


class LinkChecker:
    """Cache-backed check that a URL (or its probe URL) resolves."""

    def __init__(self, timeout: float = 20, get: Callable = requests.get):
        self.timeout = timeout
        self._get = get
        self._cache: dict[str, bool] = {}

    def exists(self, url: str, probe: str | None = None) -> bool:
        """Whether a link target exists (answers are cached per URL).

        Args:
            url: The page to link.
            probe: URL to request instead, for pages that answer 200 for any
                ID (e.g. a data API answering 404 for unknown entries).

        Returns:
            True if the request succeeded with a status below 400. Network
            errors return False and are not cached.
        """
        target = probe or url
        if target not in self._cache:
            try:
                response = self._get(target, timeout=self.timeout, stream=True)
                response.close()
                self._cache[target] = response.status_code < 400
            except requests.RequestException as exc:
                logger.warning("Could not verify %s: %s", target, exc)
                return False  # not cached: a later entry may succeed
            if not self._cache[target]:
                logger.info("Link target missing, not linking: %s", target)
        return self._cache[target]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_readme(entry, summary, step_classes, links: LinkChecker,
                  overview: Mapping[str, str] = MappingProxyType({})) -> str:
    """Build the README.md text for one entry.

    Args:
        entry: The entry (``ReadmeEntry``).
        summary: Its ``validation_summary.json`` content.
        step_classes: ``{name: Validator class}`` of the steps to report on.
        links: Link checker used before writing any external link.
        overview: ``{label: text}`` for the Overview section (``overview``
            fills it from the database). Empty: the protein and organism are
            taken from the folder names (``pdb/<protein>/<organism>/<id>``).

    Returns:
        The Markdown text.
    """
    done = {
        name: record.get("data", {})
        for name, record in summary.items()
        if succeeded(record.get("status", ""))
    }
    sections = [
        "# PDB {}".format(entry.pdb_id.lower()),
        _overview(entry, overview),
        _description(entry, links),
        _basefolder(entry),
        _subfolders(entry, done),
        _maps(entry, links),
        _data_summary(entry, done),
        _haruspex(entry, done.get("haruspex")),
        _checkmymetal(entry, done.get("checkmymetal")),
        _licensed(entry, done),
        _sequence(entry, done.get("sequence")),
        _rmsd(entry, done.get("rmsd")),
        _not_performed(entry, summary, step_classes),
        _external_links(entry, links),
        _credits(done),
    ]
    return "\n\n".join(section for section in sections if section) + "\n"


def _overview(entry, overview: Mapping[str, str]) -> str:
    if overview:
        return "## Overview\n\n" + "\n\n".join(f"**{label}**: {text}" for label, text in overview.items())
    # Entries live at pdb/<protein>/<organism>/<pdb_id>.
    protein = entry.path.parent.parent.name.replace("_", " ")
    organism = entry.path.parent.name
    return "## Overview\n\n**Protein name**: {}\n\n**Organism**: {}".format(
        protein, organism
    )


def _description(entry, links) -> str:
    """Part of {group title}. {group description} The potential binding ligand(s): ..."""
    cif = _model_cif(entry)
    if cif is None:
        return ""
    try:
        import gemmi

        block = gemmi.cif.read(str(cif)).sole_block()
    except Exception as exc:  # noqa: BLE001 - a broken cif only loses the description
        logger.warning("Could not read %s for the description: %s", cif, exc)
        return ""

    def values(tag):
        return [gemmi.cif.as_string(v).strip() for v in block.find_values(tag)]

    titles = [v for v in values("_pdbx_deposit_group.group_title") if v]
    descriptions = [v for v in values("_pdbx_deposit_group.group_description") if v]
    ligands = sorted(
        {v for v in values("_pdbx_entity_nonpoly.comp_id") if v and v not in WATER_IDS}
    )

    parts = []
    if titles:
        parts.append("Part of {}.".format(titles[0].rstrip(".")))
    if descriptions:
        description = " ".join(descriptions[0].split())
        parts.append(description if description.endswith(".") else description + ".")
    if ligands:
        parts.append(
            "The potential binding ligand(s): {}.".format(
                ", ".join(
                    _link(code, LIGAND_PAGE.format(id=code), LIGAND_PROBE.format(id=code), links)
                    for code in ligands
                )
            )
        )
    return "## Description\n\n" + " ".join(parts) if parts else ""


def _basefolder(entry) -> str:
    lines = []
    models = [p for p in (entry.files.get("pdb"), _model_cif(entry)) if p]
    if models:
        lines.append(
            "{} - the coordinates of the three-dimensional molecular model".format(
                " and ".join(p.name for p in models)
            )
        )
    for path in sorted(entry.path.glob("*-sf.cif")):
        lines.append("{} - deposited diffraction data for this PDB entry".format(path.name))
    if entry.files.get("mtz"):
        lines.append(
            "{} - deposited structure factors converted to MTZ".format(entry.files["mtz"].name)
        )
    return "## Basefolder\n\n" + "\n\n".join(lines) if lines else ""


def _subfolders(entry, done) -> str:
    lines = []
    isolde = entry.path / "isolde"
    if isolde.is_dir():
        info = isolde / "directory_info.txt"
        lines.append(
            "**isolde** - contains manual re-refinements from ISOLDE in ChimeraX. "
            "See details [here]({})".format(entry.rel(info if info.is_file() else isolde))
        )
    if (entry.path / "old").is_dir():
        lines.append("**old** - contains files from historical revisions")
    tools = _validation_links(entry, done)
    if tools:
        lines.append(
            "**validation** - contains validation reports. This structure has been "
            "analyzed by <br>" + " ".join(tools)
        )
    return "## Subfolders\n\n" + "\n\n".join(lines) if lines else ""


def _validation_links(entry, done) -> list[str]:
    targets = []
    if "pdb_redo" in done:
        targets.append(("PDB-REDO", done["pdb_redo"].get("directory")))
    if "auspex" in done:
        auspex = done["auspex"]
        plot = auspex.get("plot")  # summaries written before the combined plots
        targets.append(("AUSPEX", auspex.get("directory") or (str(Path(plot).parent) if plot else None)))
    if "haruspex" in done:
        targets.append(("HARUSPEX", done["haruspex"].get("directory")))
    if "em_map_fit" in done:
        targets.append(("EM MODEL-MAP FIT", done["em_map_fit"].get("report")))
    if any(name in done for name in MOLPROBITY_FAMILY):
        targets.append(("MOLPROBITY", entry.rel(entry.molprobity_dir)))
    if "xtriage" in done:
        targets.append(("XTRIAGE", done["xtriage"].get("log")))
    if "sequence" in done:
        targets.append(("SEQUENCE ALIGNMENT", done["sequence"].get("report")))
    if "rmsd" in done:
        targets.append(("RMSD", done["rmsd"].get("report")))
    if done.get("checkmymetal", {}).get("sites"):
        targets.append(("CHECKMYMETAL", done["checkmymetal"].get("directory")))
    return [
        "[**{}**]({})".format(label, path)
        for label, path in targets
        if path and (entry.path / path).exists()
    ]


def _maps(entry, links) -> str:
    if not entry.is_em:
        return ""
    primary = entry.files.get("em_map")
    if primary is None:
        return ""
    text = "Primary map {} available.".format(primary.name)
    match = re.search(r"emd[_-](\d+)", primary.name, re.IGNORECASE)
    if match:
        emd = "EMD-{}".format(match.group(1))
        if links.exists(EMDB_MAP_DIR.format(emd=emd)):
            text += " **Click** [here]({})".format(EMDB_MAP_DIR.format(emd=emd))
        if links.exists(EMDB_PAGE.format(emd=emd)):
            text += "\n\n**EMDB**: {}".format(EMDB_PAGE.format(emd=emd))
    return "## Maps\n\n" + text


def _data_summary(entry, done) -> str:
    blocks = []
    xtriage = done.get("xtriage")
    if xtriage:
        blocks.append(
            "**Diffraction Data Quality** (xtriage)\n\n"
            + _table(
                ["Resolution", "Completeness", "I/sigma"],
                [
                    _resolution_text(xtriage),
                    _fmt(xtriage.get("completeness"), "{:.1f} %"),
                    _fmt(xtriage.get("i_over_sigma"), "{:.2f}"),
                ],
            )
        )
    auspex = done.get("auspex", {})
    if auspex.get("plots"):
        facts = []
        scores = auspex.get("ice_ring_scores") or []
        if scores:
            worst = max(scores, key=lambda row: row["score"])
            scale = (" (Helcaraxe; 0 = no ice ring, 1 = significant ice ring)"
                     if auspex.get("ice_ring_score_type") == "helcaraxe" else " (IceFinder score)")
            facts.append("highest ice-ring score {:.2f} at {} Å{}".format(
                worst["score"], worst["resolution"].replace("-", "–"), scale))
        if auspex.get("nemo_count") is not None:
            facts.append("{} beamstop-shadow outlier(s) (NEMOs)".format(auspex["nemo_count"]))
        blocks.append("**AUSPEX** ([plots]({})){}".format(
            auspex.get("directory"), ": " + "; ".join(facts) + "." if facts else ""))
    molprobity = done.get("molprobity", {})
    if molprobity.get("r_work") is not None or molprobity.get("r_free") is not None:
        blocks.append(
            "**Discrepancy between model and data** (MolProbity; the lower, the better)\n\n"
            + _table(
                ["R-work", "R-free"],
                [_fmt(molprobity.get("r_work"), "{:.4f}"), _fmt(molprobity.get("r_free"), "{:.4f}")],
            )
        )
    redo = done.get("pdb_redo", {})
    if redo.get("r_free_final") is not None:
        rows = ["|   | Deposited | Recalculated | After PDB-REDO |", "|---|---:|---:|---:|"]
        for label, key in (("R-work", "r_work"), ("R-free", "r_free")):
            rows.append("| {} | {} |".format(label, " | ".join(
                _fmt(redo.get(f"{key}_{stage}"), "{:.4f}") for stage in ("deposited", "recalculated", "final"))))
        blocks.append("**PDB-REDO** (re-refinement; the lower, the better)\n\n" + "\n".join(rows))
    em = done.get("em_map_fit")
    if em and "programs" in em:
        blocks.append(
            "**Model-map fit** ({}, settings of the CCP-EM atomic model validation job)\n\n".format(
                em["programs"]
            )
            + _table(
                ["Resolution used", "FSCavg", "CCC (mask)", "MI (mask)", "SMOC outliers"],
                [
                    "{} ({})".format(
                        _fmt(em.get("resolution"), "{:.2f} Å"), em.get("resolution_source", "")
                    ),
                    _fmt(em.get("fsc_avg"), "{:.3f}"),
                    _fmt(em.get("ccc_mask"), "{:.3f}"),
                    _fmt(em.get("mi_mask"), "{:.3f}"),
                    _fmt(em.get("smoc_outlier_percent"), "{:.1f} %"),
                ],
            )
            + "\n\nFSCavg: servalcat model-masked FSC averaged up to the resolution used. "
            "CCC and MI: TEMPy, within the map contoured at {} ({}). SMOC outliers: "
            "residues with a SMOC Z-score below {} relative to residues within 12 Å.".format(
                _fmt(em.get("contour"), "{:.4g}"),
                em.get("contour_source", ""),
                em.get("smoc_outlier_z", "–"),
            )
        )
    cablam = done.get("cablam", {})
    clashscore = molprobity.get("clashscore")
    if clashscore is None:
        clashscore = done.get("clashscore", {}).get("clashscore")
    geometry = [
        _fmt(molprobity.get("molprobity_score"), "{:.2f}"),
        _fmt(clashscore, "{:.2f}"),
        _fmt(molprobity.get("rama_outliers_percent"), "{:.2f} %"),
        _fmt(cablam.get("outliers_percent"), "{:.1f} %"),
        _fmt(cablam.get("ca_geom_outliers_percent"), "{:.2f} %"),
    ]
    if any(value != "–" for value in geometry):
        blocks.append(
            "**Geometry validation (the lower, the better)**\n\n"
            + _table(
                [
                    "MolProbity<br>score",
                    "Clashscore",
                    "Ramachandran<br>outliers",
                    "CaBLAM<br>Conformation outliers",
                    "CaBLAM<br>CA outliers",
                ],
                geometry,
            )
        )
    if not blocks:
        return ""
    note = ("Computed with open-source programs (cctbx, servalcat, TEMPy, AUSPEX); results of licensed "
            "programs, where there are any, are in their own section below.")
    return "## Data Summary\n\n" + note + "\n\n" + "\n\n".join(blocks)


def _resolution_text(xtriage) -> str:
    """The refinement resolution, with the data's extent where the deposited data go further."""
    data, refined = xtriage.get("d_min"), xtriage.get("d_min_refinement")
    if refined is None or data is None or abs(refined - data) < 0.01:
        return _fmt(data if refined is None else refined, "{:.2f} Å")
    return "{:.2f} Å (data to {:.2f} Å)".format(refined, data)


def _haruspex(entry, haruspex) -> str:
    if not haruspex:
        return ""
    text = (
        "Available. This separates the deposited map into individual maps for "
        "alpha-helical, beta sheet and RNA/DNA."
    )
    files = [f for f in haruspex.get("files", []) if (entry.path / f).is_file()]
    if files:
        text += " Maps: " + ", ".join("[{}]({})".format(Path(f).name, f) for f in files)
    render = haruspex.get("render")
    if render and (entry.path / render).is_file():
        text += "\n\n![Haruspex annotation]({})".format(render)
    return "## HARUSPEX results\n\n" + text


def _checkmymetal(entry, checkmymetal) -> str:
    """Site table and plot links from CheckMyMetal."""
    checkmymetal = checkmymetal or {}
    sites = checkmymetal.get("sites", [])
    if not sites:
        return ""
    columns = ["ID", "Metal", "Ligands", "Geometry", "gRMSD", "Valence", "Vacancy", "Proposed Metals"]
    lines = ["## CheckMyMetal results", "",
             "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(str(site.get(c, "")) or "–" for c in columns) + " |" for site in sites]
    plots = [f for f in checkmymetal.get("files", []) if (entry.path / f).is_file()]
    if plots:
        lines += ["", "Plots: " + ", ".join(f"[{Path(f).name}]({f})" for f in plots)]
    return "\n".join(lines)


def _sequence(entry, sequence) -> str:
    """Per entity: reference, identity, mutations and unmodelled residues."""
    entities = (sequence or {}).get("entities") or []
    if not entities:
        return ""
    lines = ["## Sequence", "", "| Entity | Chains | Reference | Identity | Mutations | Unmodelled |",
             "|---|---|---|---|---|---|"]
    for entity in entities:
        mutations = entity.get("mutations")
        unmodelled = "; ".join(f"{chain}: {ranges}" for chain, ranges in entity.get("unmodelled", {}).items()
                               if ranges)
        lines.append("| {} | {} | {} | {} | {} | {} |".format(
            entity["entity"], ", ".join(entity.get("chains", [])) or "–", entity.get("reference") or "–",
            _fmt(entity.get("identity"), "{:.1f} %"),
            ("–" if mutations is None else ", ".join(mutations) or "none"), unmodelled or "none"))
    report = sequence.get("report")
    if report and (entry.path / report).is_file():
        lines += ["", "Alignments: [{}]({})".format(Path(report).name, report)]
    return "\n".join(lines)


def _rmsd(entry, rmsd) -> str:
    """The closest and median RMSD to the other entries of the folder."""
    if not rmsd or not rmsd.get("compared"):
        return ""
    text = ("Compared with {} other entries in {}: lowest Cα/P RMSD {:.2f} Å ({}), median {:.2f} Å.".format(
        rmsd["compared"], rmsd.get("folder"), rmsd["rmsd_min"], rmsd["closest"], rmsd["rmsd_median"]))
    report = rmsd.get("report")
    if report and (entry.path / report).is_file():
        text += " All comparisons: [{}]({}).".format(Path(report).name, report)
    heatmap = rmsd.get("heatmap")
    if heatmap and (entry.path / heatmap).is_file():
        text += "\n\n![RMSD heatmap]({})".format(heatmap)
    return "## RMSD\n\n" + text


def _licensed(entry, done) -> str:
    """Results of licensed programs, per program, with the version and the commands as run."""
    from tfvp.validate.registry import LICENSED

    groups: dict[str, list[str]] = {}
    for name, data in done.items():
        cls = LICENSED.get(name)
        provenance = data.get("provenance") if isinstance(data, dict) else None
        if cls is None or not provenance:
            continue
        program = "{} {}".format(provenance.get("program", ""), provenance.get("version") or "").strip()
        values = ["{} {}".format(metric.description, _fmt(data.get(key), "{:.2f}" + (" " + metric.unit
                                                                                     if metric.unit else "")))
                  for key, metric in cls.metrics.items() if data.get(key) is not None]
        root = str(entry.path.resolve()) + "/"  # the entry's files by name; the summary keeps full paths
        commands = "; ".join("`{}`".format(command.replace(root, "")) for command in provenance.get("run", []))
        groups.setdefault(program, []).append("| {} | {} | {} |".format(
            name, "; ".join(values) or "–", commands or "–"))
    if not groups:
        return ""
    lines = ["## Results from licensed software", "",
             "Computed with licensed programs on the validating computer, not with the open-source programs "
             "of the sections above."]
    for program, rows in groups.items():
        folder = "validation/licensed/" + program.split()[0].lower().replace("-", "")
        link = " ([files]({}))".format(folder) if (entry.path / folder).is_dir() else ""
        lines += ["", "**{}**{}".format(program, link), "", "| Step | Results | Commands |", "|---|---|---|",
                  *rows]
    return "\n".join(lines)


def _has_inputs(entry, step_class) -> bool:
    """Whether an entry has every file a step requires (its ``<kind>_path(s)`` parameters without default)."""
    from tfvp.validate.runner import file_kind, not_applicable

    try:
        step = step_class()
        parameters = step.parameters()
    except Exception:  # noqa: BLE001 - a custom step needing options: assume it applies
        return True
    if not_applicable(step, entry.method):
        return False
    for name, parameter in parameters.items():
        kind = file_kind(name)
        if kind and parameter.default is parameter.empty and kind[0] not in entry.all_files:
            return False
    return True


def _not_performed(entry, summary, step_classes) -> str:
    """List steps without results: not run yet, missing input, or failed."""
    lines = []
    for name, step_class in step_classes.items():
        record = summary.get(name)
        status = record.get("status", "") if record else None
        if status is not None and succeeded(status):
            continue
        if status is None:
            # Never attempted: listed only if the entry has the files the step needs
            # (a step for maps is not missing from a crystal structure's README)
            if not _has_inputs(entry, step_class):
                continue
            status = "not_run"
        if status.startswith("not_applicable"):
            continue
        lines.append("- **{}**: {}".format(STEP_LABELS.get(name, name), _reason(status)))
    if not lines:
        return ""
    return "## Validation not performed\n\n" + "\n".join(lines)


def _reason(status: str) -> str:
    kind, _, detail = status.partition(":")
    detail = re.sub(r"\x1b\[[0-9;]*m", "", detail)  # drop ANSI colours
    detail = " ".join(detail.split())
    if len(detail) > 200:
        detail = detail[:197] + "..."
    if kind == "not_run":
        return "not run yet"
    if kind == "no_input":
        return "skipped, missing input ({})".format(detail)
    if kind == "error":
        return "failed ({})".format(detail) if detail else "failed"
    return status


# What each step's results in an entry folder should credit: (program, citation, link).
CREDITS = {
    "pdb_redo": [("PDB-REDO", "Joosten et al. (2012) Acta Cryst. D68, 484–496; data used under the "
                  "PDB-REDO usage policy, https://pdb-redo.eu/license", "https://doi.org/10.1107/S0907444911054515")],
    "auspex": [("AUSPEX", "Thorn et al. (2017) Acta Cryst. D73, 729–737", "https://doi.org/10.1107/S205979831700969X")],
    "haruspex": [("Haruspex", "Mostosi et al. (2020) Angew. Chem. Int. Ed. 59, 14788–14795",
                  "https://doi.org/10.1002/anie.202000421")],
    "em_map_fit": [("Servalcat", "Yamashita et al. (2021) Acta Cryst. D77, 1282–1291",
                    "https://doi.org/10.1107/S2059798321009475"),
                   ("TEMPy", "Cragnolini et al. (2021) Acta Cryst. D77, 41–47",
                    "https://doi.org/10.1107/S2059798320014928")],
    "xtriage": [("xtriage (cctbx)", "Zwart et al. (2005) CCP4 Newsletter 43, contribution 7", "")],
    "molprobity": [("MolProbity (cctbx)", "Williams et al. (2018) Protein Sci. 27, 293–315",
                    "https://doi.org/10.1002/pro.3330")],
    "clashscore": [("MolProbity (cctbx)", "Williams et al. (2018) Protein Sci. 27, 293–315",
                    "https://doi.org/10.1002/pro.3330")],
    "reduce": [("Reduce (cctbx)", "Word et al. (1999) J. Mol. Biol. 285, 1735–1747",
                "https://doi.org/10.1006/jmbi.1998.2401")],
    "cablam": [("CaBLAM (cctbx)", "Prisant et al. (2020) Protein Sci. 29, 315–329",
                "https://doi.org/10.1002/pro.3786")],
    "charts": [("MolProbity (cctbx)", "Williams et al. (2018) Protein Sci. 27, 293–315",
                "https://doi.org/10.1002/pro.3330")],
    "checkmymetal": [("CheckMyMetal", "Gucwa et al. (2024) IUCrJ 11, 871–877",
                      "https://doi.org/10.1107/S2052252524007073")],
    "sequence": [("Biopython", "Cock et al. (2009) Bioinformatics 25, 1422–1423",
                  "https://doi.org/10.1093/bioinformatics/btp163")],
    "rmsd": [("GEMMI", "Wojdyr (2022) J. Open Source Softw. 7, 4200", "https://doi.org/10.21105/joss.04200")],
    **{name: [("Phenix (licensed)", "Liebschner et al. (2019) Acta Cryst. D75, 861–877",
                "https://doi.org/10.1107/S2059798319011471")]
       for name in ("phenix_xtriage", "phenix_cablam", "phenix_clashscore", "phenix_reduce", "phenix_molprobity",
                    "phenix_charts")},
    "ccpem_em_map_fit": [("CCP-EM (licensed)", "Burnley et al. (2017) Acta Cryst. D73, 469–477",
                          "https://doi.org/10.1107/S2059798317007859")],
    "ccp4_privateer": [("Privateer (CCP4, licensed)", "Agirre et al. (2015) Nat. Struct. Mol. Biol. 22, 833–834",
                        "https://doi.org/10.1038/nsmb.3115"),
                       ("CCP4", "Agirre et al. (2023) Acta Cryst. D79, 449–461",
                        "https://doi.org/10.1107/S2059798323003595")],
}
CCTBX = ("cctbx", "Grosse-Kunstleve et al. (2002) J. Appl. Cryst. 35, 126–136",
         "https://doi.org/10.1107/S0021889801017824")


def _credits(done) -> str:
    """Who to credit for the results in this folder, as their licences and usage policies ask."""
    found = []
    for name in done:
        found += CREDITS.get(name, [])
    if any("(cctbx)" in program for program, _, _ in found):
        found.append(CCTBX)
    lines = []
    for program, citation, url in dict.fromkeys(found):
        lines.append("- **{}**: {}{}".format(program, citation, " ({})".format(url) if url else ""))
    lines.append("- **Structure data**: wwPDB, https://www.wwpdb.org; validated with tfvp following the "
                 "Coronavirus Structural Task Force, Croll et al. (2021) Nat. Struct. Mol. Biol. 28, 404–408 "
                 "(https://doi.org/10.1038/s41594-021-00593-7)")
    return "## Credits\n\n" + "\n".join(lines)


def _external_links(entry, links) -> str:
    pdb_id = entry.pdb_id.lower()
    lines = []
    for label, page, probe in (
        ("PDBe", PDBE_PAGE, PDBE_PROBE),
        ("PDBr", RCSB_PAGE, RCSB_PROBE),
    ):
        url = page.format(id=pdb_id)
        if links.exists(url, probe.format(id=pdb_id)):
            lines.append("**{}**: {}".format(label, url))
    return "## Other relevant links\n\n" + "\n\n".join(lines) if lines else ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _model_cif(entry) -> Path | None:
    cif = entry.files.get("cif")
    return cif if cif and not cif.name.lower().endswith("-sf.cif") else None


def _link(text, url, probe, links) -> str:
    return "[{}]({})".format(text, url) if links.exists(url, probe) else text


def _fmt(value, pattern, missing="–") -> str:
    return missing if value is None else pattern.format(value)


def _table(headers, row) -> str:
    return "\n".join(
        [
            "|   | " + " | ".join(headers) + " |",
            "|---|" + "|".join("-------------:" for _ in headers) + "|",
            "|   | " + " | ".join(row) + " |",
        ]
    )


# Writing it for a database entry ------------------------------------------------------


class Readme:
    """Writes an entry's ``README.md`` from its validation results and the database.

    The Overview section lists the entry's attributes and queries; the rest
    comes from ``validation/validation_summary.json`` (``render_readme``).

    Args:
        step_classes: ``{name: Validator class}`` of the steps the README
            reports on (missing ones are listed as not performed).
        check_links: Check external links before writing them (needs network).
    """

    def __init__(self, step_classes: Mapping[str, type], check_links: bool = True):
        self.step_classes = dict(step_classes)
        self.links = LinkChecker() if check_links else _NoLinks()

    def write(self, db, entry: dict) -> Path | None:
        """Write one entry's README.

        Args:
            db: The database.
            entry: The entry, as ``tfvp.database.search.entry_records`` returns it.

        Returns:
            The README path, or None if the entry has no folder.
        """
        from tfvp.validate.base import load_summary

        if not entry["path"] or not (db.data_root / entry["path"]).is_dir():
            return None
        directory = db.data_root / entry["path"]
        target = ReadmeEntry(entry["id"], directory, entry["method"])
        text = render_readme(target, load_summary(directory), self.step_classes, self.links,
                             overview=overview(entry))
        readme = directory / README_NAME
        temporary = readme.with_suffix(".md.tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(readme)
        return readme


def overview(entry: dict) -> dict[str, str]:
    """The README's Overview lines for an entry: its title, attributes and queries.

    Args:
        entry: An entry with ``attributes`` (lists of text) and ``queries``.

    Returns:
        ``{label: text}``; ``protein`` is labelled "Protein name" as in the original READMEs.
    """
    lines = {"Title": entry["title"] or "none"}
    for name, values in entry["attributes"].items():
        label = "Protein name" if name == "protein" else name.replace("_", " ").capitalize()
        lines[label] = ", ".join(values) or "none"
    lines["Query" if len(entry["queries"]) == 1 else "Queries"] = ", ".join(entry["queries"])
    return lines


class _NoLinks:
    def exists(self, url: str, probe: str = "") -> bool:
        return False
