"""Cryo-EM model-map fit: FSCavg, SMOC Z-scores, TEMPy's scores and the resolution used.

The numbers were checked against CCP-EM's ``pipeliner.atomic_model_validation``
job (ccpem-pipeliner 1.6.1) on PDB 6nur: FSCavg, the SMOC outlier percentage,
every per-residue SMOC Z-score and the default contour agreed. These tests pin
the logic with small synthetic inputs.

Failures guarded against:

- **Scores that differ from CCP-EM's:** FSC shells averaged with other
  weights or cut-offs, Z-scores computed over other neighbours.
- **Residues left out of the local fit:** nucleotides and ligands without a
  CA atom getting no Z-score (an RNA-only model then reports no outliers).
- **Metadata that stops the step:** mmCIF null values (``.``, ``?``) where a
  resolution is expected.
- **Outputs misread or options ignored:** TEMPy's CSV, a fallback resolution.
"""

import pytest

from tfvp.validate.fit import em_map_fit as eb

FSC_DAT = """\
# FC from model.cif
     d_min      d_max  ncoeffs  power_FP_mask     power_FC  fsc_FC_full
 8.000000  20.000000       10   1.0   1.0     0.90
 4.000000   8.000000       30   1.0   1.0     0.70
 3.000000   4.000000       60   1.0   1.0     0.40
 2.000000   3.000000      100   1.0   1.0     0.10
"""


def test_fsc_averages_follow_ccpem_cutoffs(tmp_path):
    """FSCavg is averaged as CCP-EM does: weighted by coefficients, up to the resolution.

    Protects against model-map FSC averages that differ from CCP-EM's job.
    Example: with shells at 14, 6, 3.5 and 2.5 Å and resolution 3.1 Å, the first
    three count: (9 + 21 + 24) / 100."""
    path = tmp_path / "masked_fsc.dat"
    path.write_text(FSC_DAT)
    shells = eb.read_servalcat_fsc(path)
    assert [s["ncoeffs"] for s in shells] == [10, 30, 60, 100]

    result = eb.fsc_averages(shells, resolution=3.1)
    # Shell midpoints 14, 6, 3.5, 2.5 A: up to 3.1 A keeps the first three.
    assert result["fsc_avg"] == pytest.approx((9 + 21 + 24) / 100)
    assert result["fsc_avg_all_shells"] == pytest.approx((9 + 21 + 24 + 10) / 200)
    # Highest-resolution shell with FSC >= 0.5 is the second one.
    assert result["fsc_avg_to_fsc_0_5"] == pytest.approx((9 + 21) / 40)


def test_smoc_zscores_use_neighbours_within_12_angstrom():
    """SMOC Z-scores compare each residue with the residues within 12 Å, as CCP-EM does.

    Protects against outlier counts that differ from CCP-EM's. Example: A3's
    score 0.2 among neighbours of 0.8 gives Z ≈ −1.73 (not an outlier); an
    isolated residue gets Z 0."""
    pytest.importorskip("scipy", reason="needs tfvp[validate]")
    positions = {("A", str(i)): (3.8 * i, 0.0, 0.0) for i in range(1, 5)}
    positions[("B", "1")] = (500.0, 0.0, 0.0)  # isolated: fewer than 3 neighbours
    smoc = {"A": {"1": 0.8, "2": 0.8, "3": 0.2, "4": 0.8}, "B": {"1": 0.1}}

    z = eb.smoc_zscores(smoc, positions)

    # Residue A3 sees all four A residues (itself included) within 12 A.
    values = [0.8, 0.8, 0.2, 0.8]
    mean = sum(values) / 4
    std = (sum((v - mean) ** 2 for v in values) / 4) ** 0.5
    assert z[("A", "3")] == pytest.approx((0.2 - mean) / std)
    assert z[("B", "1")] == 0.0
    summary = eb.smoc_summary(z)
    assert summary["n_smoc_residues"] == 5
    assert summary["smoc_outlier_percent"] == pytest.approx(0.0)  # -1.73 > -2.0


def test_read_tempy_scores(tmp_path):
    """TEMPy's global scores are read from its CSV output.

    Protects against CCC, MI and overlap being lost or mixed up. Example:
    ``ccc,0.324`` gives ``{"ccc": 0.324, ...}``."""
    path = tmp_path / "globscores.csv"
    path.write_text("ccc,0.324\nmi_mask,0.016\noverlap,0.252\n")
    assert eb.read_tempy_scores(path) == {"ccc": 0.324, "mi_mask": 0.016, "overlap": 0.252}


def test_step_options_reach_the_step():
    """Options given in ``step_options`` reach the step.

    Protects against a fallback resolution being ignored. Example:
    ``EMMapFitStep(resolution=3.5)`` keeps 3.5."""
    assert eb.EMMapFitStep(resolution=3.5).options["resolution"] == 3.5


def test_representative_positions_include_nucleotides_and_ligands(tmp_path):
    """Each residue gets a position for SMOC neighbours: CA, P/C3'/C1' for nucleotides, else its centre.

    Protects against RNA and ligands being left out of the SMOC Z-scores, which
    made RNA-only models report no outliers at all. Example: a uridine is placed
    at its C1' (the last of P/C3'/C1'), a two-atom ligand at its midpoint."""
    from tfvp.validate.fit.em_map_fit import ca_positions

    model = tmp_path / "m.pdb"
    model.write_text(
        "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 10.00           C\n"
        "ATOM      2  P     U B   1       4.000   5.000   6.000  1.00 10.00           P\n"
        "ATOM      3  C1'   U B   1       7.000   8.000   9.000  1.00 10.00           C\n"
        "HETATM    4  C1  LIG C   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "HETATM    5  C2  LIG C   1       2.000   2.000   2.000  1.00 10.00           C\n"
        "END\n")
    positions = ca_positions(model)
    assert positions[("A", "1")] == (1.0, 2.0, 3.0)
    assert positions[("B", "1")] == (7.0, 8.0, 9.0)  # the last of P/C3'/C1', as CCP-EM
    assert positions[("C", "1")] == (1.0, 1.0, 1.0)  # a ligand's centre


def test_em_resolution_skips_mmcif_null_values(tmp_path):
    """mmCIF null values (``.``, ``?``) are skipped when reading the resolution.

    Protects against ``float('.')`` stopping the step for mmCIF-only EM entries,
    whose ``_refine.ls_d_res_high`` is ``.``. Example: the EM reconstruction's
    3.1 Å is used; with ``?`` there too, the EMDB header is the fallback."""
    from tfvp.validate.fit.em_map_fit import EMMapFitStep

    model = tmp_path / "m.cif"
    model.write_text("data_m\n_refine.ls_d_res_high .\n_em_3d_reconstruction.resolution 3.1\n")
    assert EMMapFitStep()._resolution(model) == 3.1
    model.write_text("data_m\n_refine.ls_d_res_high .\n_em_3d_reconstruction.resolution ?\n")
    assert EMMapFitStep()._resolution(model) is None  # falls back to the EMDB header instead of failing
