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

from tfvp.methods import DIFFRACTION_METHODS
from tfvp.validate.base import (
    Metric,
    NoInput,
    NotApplicable,
    ValidationStep,
    is_diffraction,
)

logger = logging.getLogger(__name__)
PDB_REDO_URL = "https://pdb-redo.eu/db/{entry}/zipped"
# Files removed by the original pdbredo_cleanup.py (top level of the folder).
CLEANUP_PATTERNS = ("wc/*", "*.dssp", "*.gz", "*.bz2", "*_final.py", "*_final.scm", "*_final_tot.pdb",
                    "data.txt", "index.html", "pdbe.json", "versions.txt")


class PDBRedoStep(ValidationStep):
    """Download and unpack an entry's PDB-REDO databank archive (``validation/pdb-redo``).

    PDB-REDO re-refines entries with diffraction data (X-ray, and also
    neutron and electron crystallography); entries it has not processed get
    ``no_input``. The R values before and after re-refinement, from the
    archive's ``data.json``, become metrics, as the task force's
    ``redo_improvement.py`` compared them. The step downloads its own files,
    so it reads none of the entry's.

    Parameters of ``run``:

        entry_id: The entry's PDB ID.
        method: The entry's experimental method(s); diffraction only.
        out_dir: ``validation/pdb-redo``.

    Options: ``timeout`` (seconds for the download, default 120).
    """

    name = "pdb_redo"
    applies_to = DIFFRACTION_METHODS
    folder = "pdb-redo"
    version = 2  # 2: R values before and after re-refinement
    metrics = {
        "r_free_deposited": Metric("R-free in the deposited header", better="lower"),
        "r_free_recalculated": Metric("R-free of the deposited model, recalculated by PDB-REDO", better="lower"),
        "r_free_final": Metric("R-free after PDB-REDO re-refinement", better="lower"),
        "r_work_final": Metric("R-work after PDB-REDO re-refinement", better="lower"),
    }

    def run(self, entry_id: str, method: str, out_dir: Path) -> dict:
        if not is_diffraction(method):
            raise NotApplicable(f"PDB-REDO needs diffraction data, method is {method!r}")
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        timeout = self.options.get("timeout", 120)
        archive = out_dir / f"{entry_id.lower()}.zip"
        url = PDB_REDO_URL.format(entry=entry_id.lower())
        logger.info("Downloading PDB-REDO for %s from %s", entry_id, url)
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response, archive.open("wb") as handle:
                shutil.copyfileobj(response, handle)
        except urllib.error.HTTPError as exc:
            body = exc.read(2000).decode("utf-8", "replace") if exc.fp else ""
            # Entries PDB-REDO has not processed answer 500 with {"error":"Not Found"}.
            if exc.code == 404 or '"Not Found"' in body:
                archive.unlink(missing_ok=True)
                reason = missing_reason(entry_id, timeout)
                raise NoInput("not in the PDB-REDO databank" + (f" ({reason})" if reason else "")) from None
            raise
        try:
            extract_flat(archive, out_dir)
        finally:
            archive.unlink(missing_ok=True)
        return read_result(out_dir)

    def existing_output(self, entry_dir: Path, entry_id: str) -> Path | None:
        out_dir = self.output_dir(entry_dir)
        return out_dir if (out_dir / "data.json").is_file() else None

    def recover(self, out_dir: Path, entry_dir: Path, entry_id: str) -> dict:
        return {**read_result(out_dir), "provenance": {"recovered": Path(out_dir)}}


def read_result(out_dir: Path) -> dict:
    """The step's result from an unpacked archive: its folder and the R values in ``data.json``."""
    out_dir = Path(out_dir)
    result = {"directory": out_dir}
    try:
        properties = json.loads((out_dir / "data.json").read_text(encoding="utf-8")).get("properties", {})
    except (OSError, ValueError):
        return result
    # data.json: RFACT/RFREE as deposited, RCAL/RFCAL recalculated, RFIN/RFFIN after re-refinement.
    for name, key in (("r_work_deposited", "RFACT"), ("r_free_deposited", "RFREE"),
                      ("r_work_recalculated", "RCAL"), ("r_free_recalculated", "RFCAL"),
                      ("r_work_final", "RFIN"), ("r_free_final", "RFFIN")):
        if isinstance(properties.get(key), (int, float)):
            result[name] = properties[key]
    return result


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
