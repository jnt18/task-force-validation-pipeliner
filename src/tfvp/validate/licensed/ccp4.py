"""The CCP4 step: glycan validation with Privateer, as in the original pipeline.

The task force ran ``Privateer -pdbin <id>.pdb -mtzin <id>.mtz`` in
``validation/privateer`` of every entry with reflection data
(``utils/validate_pipline/run_privateer.sh``). ``ccp4_privateer`` runs

    privateer -pdbin {model} -mtzin {mtz} > privateer.log

in ``validation/licensed/ccp4/privateer/`` for entries with reflection data
and at least one sugar in the model, and reads the counts of Privateer's
summary (wrong anomer, wrong configuration, unphysical puckering amplitude,
higher-energy ring conformations). No original Privateer output was kept to
check the parser against; it follows the summary Privateer prints.
"""

from __future__ import annotations

import re
from pathlib import Path

from tfvp.validate.base import Entry, Metric
from tfvp.validate.licensed.base import LicensedStep

#: Residue names of common sugars (enough to tell whether a model has glycans).
SUGARS = frozenset({"NAG", "NDG", "MAN", "BMA", "FUC", "FUL", "GAL", "GLA", "GLC", "BGC", "SIA", "NGA", "A2G",
                    "XYP", "XYS", "FRU", "GCU", "IDR", "SGN", "BDP"})

_SUMMARY = {"wrong_anomer": r"Wrong anomer:\s*(\d+)",
            "wrong_configuration": r"Wrong configuration:\s*(\d+)",
            "unphysical_puckering": r"Unphysical puckering amplitude:\s*(\d+)",
            "higher_energy_conformations": r"In higher-energy conformations:\s*(\d+)"}


def parse_privateer(text: str) -> dict:
    """The counts of Privateer's summary, and ``issues``, their sum.

    Raises:
        RuntimeError: If the log has no summary.
    """
    found = {}
    for name, pattern in _SUMMARY.items():
        match = re.search(pattern, text)
        if match:
            found[name] = int(match.group(1))
    if not found:
        raise RuntimeError("Privateer's summary (Wrong anomer: ..., ...) is not in its output")
    found["issues"] = sum(found.values())
    return found


def has_sugars(model: Path) -> bool:
    """Whether a model has a residue named like a common sugar."""
    import gemmi

    structure = gemmi.read_structure(str(model))
    return any(residue.name in SUGARS for chain in structure[0] for residue in chain)


class Ccp4PrivateerStep(LicensedStep):
    """Privateer: conformation and stereochemistry of carbohydrates (CCP4)."""

    name = "ccp4_privateer"
    package = "ccp4"
    folder = "privateer"
    output_name = "privateer.log"
    commands = ("privateer -pdbin {model} -mtzin {mtz} > privateer.log",)
    metrics = {
        "issues": Metric("Sugars with an issue (Privateer)", better="lower"),
        "higher_energy_conformations": Metric("Sugars in higher-energy conformations", better="lower"),
    }

    def check_input(self, entry: Entry):
        if not entry.files.get("mtz"):
            return "no_input: no .mtz file found (Privateer ran with reflection data in the original)"
        return None if has_sugars(Path(entry.model_path)) else "not_applicable: no sugars in the model"

    def read(self, entry: Entry, out_dir: Path) -> dict:
        log = self.expect(out_dir, "privateer.log")
        return {"log": entry.rel(log), **parse_privateer(log.read_text(errors="replace"))}


CCP4_STEPS = {Ccp4PrivateerStep.name: Ccp4PrivateerStep}
