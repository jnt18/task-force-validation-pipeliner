"""NetNGlyc: predicted N-glycosylation sites of each protein folder's reference sequences.

The original repository had a ``NetNGlyc_<protein>`` file in each protein
folder, made with the NetNGlyc 1.0 server. With ``tools={"netnglyc": ...}``
(the standalone NetNGlyc), ``Database.write_protein_folders`` runs

    netNglyc {fasta} > netnglyc.out

on the folder's ``sequence_info.fasta`` in ``<protein folder>/licensed/netnglyc/``
and lists the predictions in the folder's README, labelled with NetNGlyc's
version, next to the open-source sequon table. It runs again only when the
sequences, the version or the command change. ``netnglyc`` is not run per
entry by ``validate``.
"""

from __future__ import annotations

import re

from tfvp.validate.licensed.base import LicensedStep

_SITE = re.compile(r"^\s*(\S+)\s+(\d+)\s+([A-Z]{4})\s+([\d.]+)\s+\((\d+)/(\d+)\)\s+(\S+)", re.M)


def parse_netnglyc(text: str) -> list[dict]:
    """The sites of NetNGlyc output (standalone or the server's table).

    Returns:
        ``[{"sequence", "position", "sequon", "potential", "jury", "result"}]``,
        e.g. ``{"sequence": "YP_009724390.1", "position": 61, "sequon": "NVTW",
        "potential": 0.782, "jury": "9/9", "result": "+++"}``.
    """
    return [{"sequence": m.group(1), "position": int(m.group(2)), "sequon": m.group(3),
             "potential": float(m.group(4)), "jury": f"{m.group(5)}/{m.group(6)}", "result": m.group(7)}
            for m in _SITE.finditer(text)]


class NetNGlycStep(LicensedStep):
    """NetNGlyc on a protein folder's reference sequences (run by ``write_protein_folders``)."""

    name = "netnglyc"
    package = "netnglyc"
    commands = ("netNglyc {fasta} > netnglyc.out",)
    provides = ("fasta",)  # filled by predict, which runs it (not run per entry)
    per_protein = True


NETNGLYC_STEPS = {NetNGlycStep.name: NetNGlycStep}


RECORD_NAME = "netnglyc.json"


def predict(tool, fasta, out_dir, timeout: float = 3600) -> dict:
    """NetNGlyc's sites for a FASTA file, run in ``out_dir`` unless its record there is current.

    Args:
        tool: The ``netnglyc`` tool of the database.
        fasta: The sequences (a protein folder's ``sequence_info.fasta``).
        out_dir: ``<protein folder>/licensed/netnglyc``.
        timeout: Seconds before NetNGlyc is stopped.

    Returns:
        ``{"provenance", "run", "fasta_sha256", "sites"}``, also written to
        ``netnglyc.json``; an existing record is reused if the sequences,
        version and command are the same.

    Raises:
        RuntimeError: If NetNGlyc is not found or fails.
    """
    import hashlib
    import json
    from pathlib import Path

    from tfvp.tools import run

    fasta, out_dir = Path(fasta).resolve(), Path(out_dir)
    digest = hashlib.sha256(fasta.read_bytes()).hexdigest()
    provenance = NetNGlycStep.provenance(tool)
    record_path = out_dir / RECORD_NAME
    if record_path.is_file():
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if record.get("fasta_sha256") == digest and record.get("provenance") == provenance:
            return record
    out_dir.mkdir(parents=True, exist_ok=True)
    ran = [run(tool, template, {"fasta": str(fasta)}, out_dir, timeout) for template in NetNGlycStep.templates(tool)]
    output = out_dir / "netnglyc.out"
    if not output.is_file():
        raise RuntimeError(f"netnglyc.out was not written in {out_dir}; a custom command must write it")
    record = {"provenance": provenance, "run": [" ".join(c).replace(str(fasta), fasta.name) for c in ran],
              "fasta_sha256": digest, "sites": parse_netnglyc(output.read_text(errors="replace"))}
    record_path.write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record
