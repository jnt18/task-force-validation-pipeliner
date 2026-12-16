"""Cryo-EM steps: the model-map fit (FSCavg, SMOC Z-scores, TEMPy's scores, resolution and contour) and Haruspex.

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
- **The wrong map metadata:** the contour level or resolution of another
  EMDB entry's header.
- **Results that do not match the files:** a report or map path in the
  result other than the step's, steps run on entries without a map.
"""

from pathlib import Path

import pytest

from tfvp.validate.base import NoInput, NotApplicable, status_text
from tfvp.validate.data import haruspex
from tfvp.validate.data.haruspex import Haruspex
from tfvp.validate.fit import em_map_fit as eb
from tfvp.validate.runner import EntryData, validate_step

HEADER = """<emd emdb_id="EMD-1234"><map><contour_list><contour primary="true"><level>0.25</level></contour>
</contour_list></map><structure_determination_list><structure_determination><image_processing>
<final_reconstruction><resolution res_type="BY AUTHOR">3.2</resolution></final_reconstruction>
</image_processing></structure_determination></structure_determination_list></emd>"""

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
    ``EMMapFit(resolution=3.5)`` keeps 3.5."""
    assert eb.EMMapFit(resolution=3.5).options["resolution"] == 3.5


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
    model = tmp_path / "m.cif"
    model.write_text("data_m\n_refine.ls_d_res_high .\n_em_3d_reconstruction.resolution 3.1\n")
    assert eb.model_resolution(model) == 3.1
    model.write_text("data_m\n_refine.ls_d_res_high .\n_em_3d_reconstruction.resolution ?\n")
    assert eb.model_resolution(model) is None  # falls back to the EMDB header instead of failing


def test_resolution_and_contour_come_from_the_maps_own_header(tmp_path):
    """Resolution and contour come from the model, else the map's EMDB header, else the fallback.

    Protects against scoring with another EMDB entry's contour level, and
    against a missing resolution stopping the step when a fallback is set.
    Example: ``emd-1234.xml`` gives 3.2 Å and contour 0.25 for ``emd_1234.map``,
    nothing for ``emd_5678.map``; without a header the option ``resolution=4``
    is used."""
    header_path = tmp_path / "emd-1234.xml"
    header_path.write_text(HEADER)
    model = tmp_path / "m.cif"
    model.write_text("data_m\n_refine.ls_d_res_high .\n")

    header = eb.emdb_header(tmp_path / "emd_1234.map", header_path)
    assert eb.resolution_for(model, header) == (3.2, "EMDB header")
    assert eb.contour_for(tmp_path / "emd_1234.map", header) == (0.25, "EMDB recommended")
    assert eb.emdb_header(tmp_path / "emd_5678.map", header_path) is None
    assert eb.emdb_header(tmp_path / "emd_1234.map", None) is None
    assert eb.resolution_for(model, None, fallback=4) == (4.0, "configured fallback")
    with pytest.raises(RuntimeError, match="pass resolution="):
        eb.resolution_for(model, None)
    model.write_text("data_m\n_em_3d_reconstruction.resolution 2.9\n")
    assert eb.resolution_for(model, header) == (2.9, "model metadata")


def test_em_map_fit_writes_its_report_in_em_validation(tmp_path, monkeypatch):
    """The fit's report goes to ``validation/em_validation/model_map_validation.json``; the result names it and the map.

    Protects against the folder moving (existing data roots point to it), the
    model or header not reaching the scoring, and steps run without a model
    or on non-EM entries. Example: an entry with ``1abc.pdb``, ``emd_1234.map``
    and ``emd-1234.xml`` is scored with the PDB model at 3.2 Å, contour 0.25."""
    scored = []

    def score(self, model, map_path, resolution, contour, out_dir):
        scored.append((model.name, map_path.name, resolution, contour, out_dir))
        return {"fsc_avg": 0.7}

    monkeypatch.setattr(eb.EMMapFit, "_score", score)
    monkeypatch.setattr(eb, "version", lambda package: "1.0")
    for name in ("1abc.pdb", "1abc.cif", "emd_1234.map", "emd_1234_half_map_1.map"):
        (tmp_path / name).write_text("")
    (tmp_path / "emd-1234.xml").write_text(HEADER)

    outcome = validate_step(eb.EMMapFit(), EntryData.from_folder("1abc", tmp_path, "ELECTRON MICROSCOPY"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "done", status
    out_dir = tmp_path / "validation/em_validation"
    assert scored == [("1abc.pdb", "emd_1234.map", 3.2, 0.25, out_dir / "tool_output")]
    assert result["report"] == "validation/em_validation/model_map_validation.json"
    assert result["map"] == "emd_1234.map" and result["fsc_avg"] == 0.7
    assert result["resolution_source"] == "EMDB header" and result["contour_source"] == "EMDB recommended"
    assert "summary_version" not in result
    assert eb.json.loads((out_dir / "model_map_validation.json").read_text())["fsc_avg"] == 0.7

    step = eb.EMMapFit()
    with pytest.raises(NotApplicable):
        step.run(method="X-RAY DIFFRACTION", em_map_path=tmp_path / "emd_1234.map", out_dir=out_dir)
    with pytest.raises(NoInput, match="no model"):
        step.run(method="ELECTRON MICROSCOPY", em_map_path=tmp_path / "emd_1234.map", out_dir=out_dir)
    (tmp_path / "emd_1234.map").unlink()
    (tmp_path / "emd_1234_half_map_1.map").unlink()
    outcome = validate_step(step, EntryData.from_folder("1abc", tmp_path, "ELECTRON MICROSCOPY"))
    status, _ = status_text(outcome), outcome["result"]
    assert status == "no_input: needs em_map_path"


def test_haruspex_runs_on_the_full_map(tmp_path, monkeypatch):
    """Haruspex reads the full map (not a half map) and its maps are listed in ``validation/haruspex``.

    Protects against Haruspex run on a half map or mask, its logs listed as
    results, and the step running on X-ray entries. Example: of
    ``emd_1234.map`` and ``emd_1234_half_map_1.map`` the first is used; the
    result lists ``helix.mrc``, not the logs."""
    calls = []

    def run_tool(service, image, platform, args, workdir, **kwargs):
        calls.append(args)
        (workdir / "helix.mrc").write_bytes(b"")
        return type("Process", (), {"stdout": "ok", "stderr": ""})(), [workdir / "helix.mrc"]

    monkeypatch.setattr(haruspex, "run_tool", run_tool)
    for name in ("emd_1234_half_map_1.map", "emd_1234.map"):
        (tmp_path / name).write_bytes(b"")

    outcome = validate_step(Haruspex(render=False), EntryData.from_folder("1abc", tmp_path,
                                                                               "ELECTRON MICROSCOPY"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "done", status
    assert calls[0][2] == str((tmp_path / "emd_1234.map").resolve())
    assert result == {"directory": "validation/haruspex", "map": "emd_1234.map",
                      "files": ["validation/haruspex/helix.mrc"], "render": None}
    assert (tmp_path / "validation/haruspex/haruspex_stdout.log").read_text() == "ok"
    with pytest.raises(NotApplicable):
        Haruspex().run(method="X-RAY DIFFRACTION", em_map_path=Path("x.map"), out_dir=tmp_path / "x")
