"""Hydrogenated model (``{id}.H.pdb``) for one structure.

Replaces ``phenix.reduce -NOFLIP $c.pdb`` from the original
``run_molprobity.sh`` with Reduce2, run in-process. Hydrogens are rebuilt,
each histidine's protonation state is chosen and Asn/Gln/His are not flipped.
Reduce2's documented ``-noflip`` setting (``preference_magnitude=9999``) is
used because it reproduces the histidine forms of the original files (5rvt:
identical); it also keeps rotatable groups near their preferred angles, so a
few other hydrogens sit differently than legacy reduce would place them.
"""

from __future__ import annotations

from pathlib import Path

from tfvp.validate.base import ValidationStep, chem_data_missing, require_all_atoms
from tfvp.validate.geometry import model_file
from tfvp.validate.geometry.clashscore import add_hydrogens

NOFLIP_PREFERENCE_MAGNITUDE = 9999.0


class ReduceStep(ValidationStep):
    """Write the model with hydrogens added, like ``reduce -NOFLIP``.

    Parameters of ``run``: ``entry_id``, ``out_dir`` (``validation/molprobity``)
    and the model, ``pdb_path`` (preferred) or ``cif_path``. Writes
    ``{entry_id}.H.pdb``, or ``{entry_id}.H.cif`` for models PDB format
    cannot hold. Not applicable to Cα- or P-only models.
    """

    name = "reduce"
    folder = "molprobity"

    @classmethod
    def missing_requirements(cls) -> str | None:
        return chem_data_missing()

    def run(self, entry_id: str, out_dir: Path, cif_path: Path | None = None,
            pdb_path: Path | None = None) -> dict:
        from iotbx.data_manager import DataManager

        model_path = model_file(cif_path, pdb_path)
        require_all_atoms(model_path)
        data_manager = DataManager()
        data_manager.process_model_file(str(model_path))
        model = add_hydrogens(data_manager.get_model(), preference_magnitude=NOFLIP_PREFERENCE_MAGNITUDE)
        # PDB format cannot hold chain IDs over two characters or five-character
        # residue names, and cctbx then returns "" instead of failing; such
        # models are written as {id}.H.cif instead.
        path = Path(out_dir) / f"{entry_id}.H.pdb"
        if model.can_be_output_as_pdb():
            path.write_text(model.model_as_pdb())
        else:
            path = path.with_suffix(".cif")
            path.write_text(model.model_as_mmcif())
        return {"model": path}
