"""CheckMyMetal validation of metal-binding sites (``validation/checkmymetal``).

CheckMyMetal (https://cmm.minorlab.org) checks the coordination of each
metal (and other ion) site: ligands, geometry, valence, vacancy and which
metals would fit better. The original repository holds CheckMyMetal output
for 594 entries, saved from the web server (an ``{id}.pdf`` of the results
page and plots such as ``MG--O.png``).

This step uses the same web server. Results of a job are kept in the
server's per-entry folder ``static/neighborhood_temp/{id}/`` for a while; if
that folder has no results, the step runs a job by submitting the PDB ID on
the server's front page (the job runs while the request waits, typically
under a minute). It then downloads ``json_data.json`` (the per-site table)
and the PNG plots. Differences from the original: the per-site table is kept
as JSON instead of a PDF, and the server analyses the current PDB entry, not
the local model file.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import requests

from tfvp.validate.base import Entry, Metric, ValidationStep

logger = logging.getLogger(__name__)

SERVER = "https://cmm.minorlab.org/"
RESULTS_URL = SERVER + "static/neighborhood_temp/{id}/"
SITES_FILE = "json_data.json"


class CheckMyMetalStep(ValidationStep):
    """Validate an entry's metal sites with the CheckMyMetal web server.

    Options: ``submit`` (default True: run a job when the server holds no
    results), ``timeout`` (seconds for a job, default 600).
    """

    name = "checkmymetal"
    metrics = {"metal_sites": Metric("Metal sites analysed", extract=lambda r: len(r.get("sites") or []))}

    def check_input(self, entry: Entry):
        return None if metal_elements(entry.model_path) else "not_applicable: no metal atoms in the model"

    def output_dir(self, entry: Entry) -> Path:
        return entry.validation_dir / "checkmymetal"

    def target(self, entry: Entry) -> Path:
        return self.output_dir(entry) / SITES_FILE

    def execute(self, entry: Entry) -> list[Path]:
        pdb_id = entry.pdb_id.lower()
        with requests.Session() as session:
            if not _has_results(session, pdb_id):
                if not self.options.get("submit", True):
                    raise RuntimeError(f"CheckMyMetal holds no results for {pdb_id} (submission disabled)")
                logger.info("Running a CheckMyMetal job for %s", pdb_id)
                submit_job(session, pdb_id, timeout=self.options.get("timeout", 600))
                if not _has_results(session, pdb_id):
                    raise RuntimeError(f"CheckMyMetal job for {pdb_id} produced no results")
            return download_results(session, pdb_id, self.output_dir(entry))

    def format_result(self, result: list[Path]) -> str:
        return f"done ({len(result)} files)"

    def summarize(self, entry: Entry, result: list[Path]) -> dict:
        sites = json.loads(self.target(entry).read_text()).get("sites", [])
        return {
            "directory": entry.rel(self.output_dir(entry)),
            "files": [entry.rel(path) for path in result if path.suffix == ".png"],
            "sites": sites,
        }


def metal_elements(model_path) -> set[str]:
    """Metal elements present in a model.

    Args:
        model_path: PDB or mmCIF model.

    Returns:
        Element symbols (e.g. ``{"Zn", "Mg"}``); empty if there are none.
    """
    import gemmi

    structure = gemmi.read_structure(str(model_path))
    return {atom.element.name for chain in structure[0] for residue in chain for atom in residue
            if atom.element.is_metal}


def submit_job(session: requests.Session, pdb_id: str, timeout: float = 600) -> None:
    """Run a CheckMyMetal job for a PDB entry on the web server.

    Submits the PDB-ID form of the front page, as a browser would; the
    server answers with the finished results page.

    Args:
        session: Session that keeps the server's CSRF cookie.
        pdb_id: PDB identifier (lower case).
        timeout: Seconds to wait for the job.

    Raises:
        requests.HTTPError: If the server rejects the submission.
        RuntimeError: If the form cannot be found on the front page.
    """
    front = session.get(SERVER, timeout=60)
    front.raise_for_status()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', front.text)
    if token is None:
        raise RuntimeError("CheckMyMetal front page has no submission form")
    response = session.post(SERVER, timeout=timeout, headers={"Referer": SERVER},
                            data={"csrfmiddlewaretoken": token.group(1), "pdbid": pdb_id,
                                  "example": "0", "submitbtn": "Search"})
    response.raise_for_status()


def download_results(session: requests.Session, pdb_id: str, out_dir: Path) -> list[Path]:
    """Download the per-site table and the plots of a finished job.

    Args:
        session: HTTP session.
        pdb_id: PDB identifier (lower case).
        out_dir: Folder to save the files in.

    Returns:
        Paths of ``json_data.json`` and the PNG plots.
    """
    url = RESULTS_URL.format(id=pdb_id)
    listing = session.get(url, timeout=60)
    listing.raise_for_status()
    names = sorted({Path(link).name for link in re.findall(r'href="([^"?/][^"]*\.png)"', listing.text, re.I)})
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in [SITES_FILE, *names]:
        response = session.get(url + name, timeout=60)
        response.raise_for_status()
        (out_dir / name).write_bytes(response.content)
        saved.append(out_dir / name)
    return saved


def _has_results(session: requests.Session, pdb_id: str) -> bool:
    response = session.get(RESULTS_URL.format(id=pdb_id) + SITES_FILE, timeout=60)
    return response.status_code == 200
