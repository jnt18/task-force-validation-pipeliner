"""Model geometry: MolProbity's flips, models without side chains, and metal sites.

The Probe2 label tests (``test_clashscore_labels``) and the chart tests
(``test_charts``) cover the rest of the geometry steps.

Failures guarded against:

- **Flips misreported:** residues listed as flipped that Reduce2 kept.
- **Models the all-atom checks cannot handle:** Cα-only models crashing
  hydrogen placement or giving meaningless clashscores.
- **Metal sites missed or invented**, so that CheckMyMetal is asked about
  models without metals, or not asked about models with them.
"""


from tfvp.validate.geometry.checkmymetal import metal_elements
from tfvp.validate.geometry.molprobity import _flipped_residues

PDB = """\
ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N
HETATM    2 ZN    ZN A 101      10.000   5.000  -5.000  1.00  0.00          ZN
END
"""


def test_flipped_residues_from_reduce2_report():
    # Report rows: type, model, alt, chain, resname, resid, ..., word 14 = flip state.
    """The Asn/Gln/His flips are read from Reduce2's report.

    Protects against MolProbity listing residues that were not flipped. Example:
    of an ``AmideFlip ... Flipped`` row and a ``HisFlip ... Unflipped`` row only
    ASN 52A is listed."""
    flipped = "AmideFlip 0 B A ASN 52A " + " ".join(["v"] * 8) + " Flipped AnglesAdjusted"
    kept = "HisFlip 0 B A HIS 41 " + " ".join(["v"] * 8) + " Unflipped AnglesNotAdjusted"
    report = "\n".join(["BEGIN REPORT: Model 0 Alt 'B':", flipped, kept, "END REPORT"])
    assert list(_flipped_residues(report)) == [("A", "ASN", "52", "A", "B")]


def test_all_atom_steps_skip_ca_only_models(tmp_path):
    """All-atom geometry checks are not applicable to Cα-only models; CaBLAM still runs.

    Protects against crashes (no hydrogens can be added) and meaningless
    clashscores on models with one atom per residue. Example: a five-residue
    CA-only model is "not applicable" for clashscore and fine for CaBLAM."""
    from tfvp.validate.base import Entry
    from tfvp.validate.geometry.cablam import CablamStep
    from tfvp.validate.geometry.clashscore import ClashscoreStep

    lines = [f"ATOM  {i:5d}  CA  ALA A{i:4d}    {i * 3.8:8.3f}   0.000   0.000  1.00 10.00           C" for i in range(1, 6)]
    (tmp_path / "ca.pdb").write_text("\n".join(lines) + "\nEND\n")
    entry = Entry("9cao", tmp_path, exp_method="X-RAY DIFFRACTION", files={"pdb": tmp_path / "ca.pdb"})
    assert ClashscoreStep().check_input(entry).startswith("not_applicable")
    assert CablamStep().check_input(entry) is None  # CaBLAM is made for such models


def test_metal_elements(tmp_path):
    """Metal atoms in a model are found, so CheckMyMetal runs only where there are metals.

    Protects against submitting jobs for metal-free models. Example: a model with
    a zinc ion gives ``{"Zn"}``."""
    model = tmp_path / "1abc.pdb"
    model.write_text(PDB)
    assert metal_elements(model) == {"Zn"}


def test_missing_rotarama_cache_is_reported(tmp_path, monkeypatch):
    """A chem_data without the pickled rotamer/Ramachandran tables is reported before the steps run.

    Protects against molprobity and charts failing on every entry with cctbx's
    ``rotarama_data/*.pickle files are missing or out of date`` error, as they
    did after a fresh ``install_chem_data`` (which built only CaBLAM's cache).
    Example: a folder holding ``rota8000-arg.data`` but no ``.pickle``."""
    import pytest

    pytest.importorskip("mmtbx")
    import mmtbx.rotamer.rotamer_eval as rotamer_eval

    from tfvp.validate.base import _rotarama_cache_missing

    (tmp_path / "rota8000-arg.data").write_text("# table\n")
    monkeypatch.setattr(rotamer_eval, "find_rotarama_data_dir", lambda optional=False: str(tmp_path))
    assert "run tfvp.install_chem_data()" in _rotarama_cache_missing()
    (tmp_path / "NO_UPDATE").touch()  # cctbx's own switch to skip the check
    assert _rotarama_cache_missing() is None
