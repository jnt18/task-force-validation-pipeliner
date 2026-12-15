"""PDB-REDO re-refinement results (``validation/pdb-redo``).

Replaces the original ``get_pdb_redo.sh`` plus ``pdbredo_cleanup.py``: the
entry's archive is downloaded from the PDB-REDO databank and unpacked flat
into ``validation/pdb-redo``, leaving out the files the original cleanup
deleted (Coot scripts, DSSP, compressed copies, HTML, ``wc/`` and other
duplicates).

The databank keeps only the latest PDB-REDO run of each entry, so the files
differ from the original ones wherever an entry was reprocessed: for 5rvt the
original came from PDB-REDO 7.33 and today's from 8.1 (final R-free 0.1894
then, 0.1905 now), and newer archives contain files such as ``*_0cyc.*`` and
``*_besttls.*``. PDB-REDO covers X-ray structures only.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from tfvp.validate.base import Entry, Metric, ValidationStep

logger = logging.getLogger(__name__)
PDB_REDO_URL = "https://pdb-redo.eu/db/{entry}/zipped"
# Files removed by the original pdbredo_cleanup.py (top level of the folder).
CLEANUP_PATTERNS = ("wc/*", "*.dssp", "*.gz", "*.bz2", "*_final.py", "*_final.scm", "*_final_tot.pdb",
                    "data.txt", "index.html", "pdbe.json", "versions.txt")


class PDBRedoStep(ValidationStep):
    """Download and unpack an entry's PDB-REDO databank archive.

    PDB-REDO re-refines entries with diffraction data (X-ray, and also
    neutron and electron crystallography); entries it has not processed get
    ``no_input``. The R values before and after re-refinement, from the
    archive's ``data.json``, become metrics, as the task force's
    ``redo_improvement.py`` compared them.

    Options: ``timeout`` (seconds for the download, default 120).
    """

    name = "pdb_redo"
    file_types = ()  # downloads from PDB-REDO itself
    version = 2  # 2: R values before and after re-refinement
    metrics = {
        "r_free_deposited": Metric("R-free in the deposited header", better="lower"),
        "r_free_recalculated": Metric("R-free of the deposited model, recalculated by PDB-REDO", better="lower"),
        "r_free_final": Metric("R-free after PDB-REDO re-refinement", better="lower"),
        "r_work_final": Metric("R-work after PDB-REDO re-refinement", better="lower"),
    }

    def check_input(self, entry: Entry):
        if not entry.is_diffraction:
            return f"not_applicable: PDB-REDO needs diffraction data, method is {entry.exp_method!r}"
        return None

    def output_dir(self, entry: Entry) -> Path:
        return entry.validation_dir / "pdb-redo"

    def is_complete(self, entry: Entry) -> bool:
        return (self.output_dir(entry) / "data.json").is_file()

    def existing_output(self, entry: Entry) -> Path | None:
        return self.output_dir(entry) if self.is_complete(entry) else None

    def recover(self, entry: Entry, out_dir: Path) -> dict:
        return {**self.summarize(entry, out_dir), "provenance": {"recovered": entry.rel(out_dir)}}

    def execute(self, entry: Entry) -> Path:
        out_dir = self.output_dir(entry)
        archive = out_dir / f"{entry.pdb_id.lower()}.zip"
        url = PDB_REDO_URL.format(entry=entry.pdb_id.lower())
        logger.info("Downloading PDB-REDO for %s from %s", entry.pdb_id, url)
        try:
            with urllib.request.urlopen(url, timeout=self.options.get("timeout", 120)) as response, \
                    archive.open("wb") as handle:
                shutil.copyfileobj(response, handle)
        except urllib.error.HTTPError as exc:
            body = exc.read(2000).decode("utf-8", "replace") if exc.fp else ""
            # Entries PDB-REDO has not processed answer 500 with {"error":"Not Found"}.
            if exc.code == 404 or '"Not Found"' in body:
                archive.unlink(missing_ok=True)
                if out_dir.is_dir() and not any(out_dir.iterdir()):
                    out_dir.rmdir()
                self.missing_reason = missing_reason(entry.pdb_id, self.options.get("timeout", 120))
                return None
            raise
        try:
            extract_flat(archive, out_dir)
        finally:
            archive.unlink(missing_ok=True)
        return out_dir

    def format_result(self, result) -> str:
        if result is not None:
            return "done"
        reason = getattr(self, "missing_reason", None)
        return "no_input: not in the PDB-REDO databank" + (f" ({reason})" if reason else "")

    def summarize(self, entry: Entry, result: Path) -> dict:
        summary = {"directory": entry.rel(result)}
        try:
            properties = json.loads((result / "data.json").read_text(encoding="utf-8")).get("properties", {})
        except (OSError, ValueError):
            return summary
        # data.json: RFACT/RFREE as deposited, RCAL/RFCAL recalculated, RFIN/RFFIN after re-refinement.
        for name, key in (("r_work_deposited", "RFACT"), ("r_free_deposited", "RFREE"),
                          ("r_work_recalculated", "RCAL"), ("r_free_recalculated", "RFCAL"),
                          ("r_work_final", "RFIN"), ("r_free_final", "RFFIN")):
            if isinstance(properties.get(key), (int, float)):
                summary[name] = properties[key]
        return summary


def missing_reason(pdb_id: str, timeout: float = 30) -> str | None:
    """Why PDB-REDO has no entry, from its page (e.g. "No reflection data available"), if it says."""
    import re

    try:
        with urllib.request.urlopen(f"https://pdb-redo.eu/db/{pdb_id.lower()}", timeout=timeout) as response:
            text = response.read(200_000).decode("utf-8", "replace")
    except OSError:
        return None
    match = re.search(r"The reason is\s*(?:<[^>]+>\s*)*([^<]+?)\s*(?:<|\.)", text)
    return " ".join(match.group(1).split()) if match else None


def extract_flat(archive: Path, destination: Path) -> None:
    """Unpack a PDB-REDO archive without its top folder and cleanup files.

    Args:
        archive: The downloaded ``.zip``.
        destination: Folder to unpack into.

    Raises:
        ValueError: If a member would be written outside ``destination``.
    """
    destination = destination.resolve()
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            name = member.filename.split("/", 1)[1] if "/" in member.filename else member.filename
            if member.is_dir() or not name or any(fnmatch.fnmatch(name, p) for p in CLEANUP_PATTERNS):
                continue
            target = (destination / name).resolve()
            if not target.is_relative_to(destination):
                raise ValueError(f"Unsafe path in PDB-REDO archive: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zipped.read(member))
