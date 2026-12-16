"""Open-source steps that check the model's geometry: ``reduce``, ``clashscore``, ``cablam``, ``molprobity``, ``charts``, ``checkmymetal``.

All but ``checkmymetal`` (the CheckMyMetal web server) redo the Phenix
validations of the original pipeline; the licensed ``phenix_*`` steps run
Phenix itself.

The original ``run_xtriage.sh``, ``run_molprobity.sh`` and ``run_cablam.sh``
called ``phenix.xtriage``, ``phenix.molprobity``, ``phenix.clashscore``,
``phenix.reduce``, ``phenix.cablam``, ``rama_chart_pdf`` and ``multichart``.
``data/xtriage.py`` and these modules do the same with the open-source cctbx (``mmtbx``) installed
with this package, using Reduce2/Probe2 where Phenix used the legacy
``reduce``/``probe`` programs. How the numbers compare is documented in
``docs/source/validation/differences.md and each step page``.
"""

from __future__ import annotations

from pathlib import Path

from tfvp.validate.base import NoInput


def model_file(cif_path: Path | None, pdb_path: Path | None) -> Path:
    """The model the geometry steps read: the PDB file if there is one, else the mmCIF.

    PDB is preferred as in the original pipeline, whose reports were made
    from the PDB files.

    Raises:
        NoInput: Neither file is given.
    """
    if pdb_path is not None:
        return Path(pdb_path)
    if cif_path is not None:
        return Path(cif_path)
    raise NoInput("needs cif_path or pdb_path")
