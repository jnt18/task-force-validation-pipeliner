"""The steps that use diffraction data: xtriage, PDB-REDO, AUSPEX and the MTZ they read.

Failures guarded against:

- **R-free on the wrong reflections:** the deposited structure factors
  converted with a free set other than the one wwPDB annotates (6yb7), or
  with reflections left unflagged so that cctbx drops the free set and
  reports R-work as R-free (2duc).
- **Archives unpacked badly:** the task force's cleanup not applied, or
  members written outside the target folder.
- **Tool output misread:** AUSPEX's ice-ring and beamstop-outlier tables
  parsed into wrong numbers.
- **Steps run where they do not apply:** X-ray tools on NMR or cryo-EM
  entries, or joint X-ray/neutron and MicroED entries skipped.
- **Results that do not match the files:** paths in the result that are not
  where the step wrote, or output of a failed run left behind.
"""

import io
import json
import random
import urllib.error
import zipfile
from pathlib import Path

import pytest

from tfvp.validate.base import NoInput, NotApplicable, status_text
from tfvp.validate.data.auspex import Auspex
from tfvp.validate.data.xtriage import Xtriage
from tfvp.validate.fit import pdb_redo
from tfvp.validate.fit.pdb_redo import PDBRedo, extract_flat
from tfvp.validate.runner import EntryData, validate_step

AUSPEX_STDOUT = """\
_______________________________________________________________________________

                          QUANTITATIVE ICE RING SCORE

| resolution (Ang)   | score   |
|--------------------|---------|
| 3.95-3.81          | 0.01    |
| 1.723-1.171        | 0.04    |
_______________________________________________________________________________

                 Not-excluded Beamstop unMask Outliers (NEMOs)

| indices   | resolution (Ang)   | F/sigF   |
|-----------|--------------------|----------|
| 12-3      | 12.50              | 4.000    |
| 0010      | 11.20              | 5.000    |
_______________________________________________________________________________

                 Not-excluded Beamstop unMask Outliers (NEMOs)

| indices   | resolution (Ang)   | I/sigI   |
|-----------|--------------------|----------|
_______________________________________________________________________________

                                GENERATING PLOTS:
"""


def test_free_set_comes_from_the_wwpdb_status(tmp_path):
    """The MTZ free set is the one wwPDB marks (``_refln.status`` 'f'); every reflection gets a flag.

    Protects against R-free being computed on part of the work set (6yb7, whose
    free set is flag 1) or reported equal to R-work (2duc, where unflagged
    reflections made cctbx drop the free set). Example: rows marked ``f`` are the
    free set, rows marked ``o`` or ``h`` are work reflections."""
    import gemmi

    from tfvp.download.filetypes import sf_cif_to_mtz

    rows = []
    for i, (h, k, l) in enumerate((h, k, l) for h in range(1, 6) for k in range(0, 4) for l in range(0, 4)):
        status = "f" if i % 5 == 0 else ("h" if i % 7 == 0 else "o")
        flag = 1 if status == "f" else 0  # free set is flag 1 here, as in 6yb7
        rows.append(f"{h} {k} {l} {10 + i}.0 1.0 {status} {flag}")
    (tmp_path / "x-sf.cif").write_text(
        "data_rxsf\n_cell.length_a 50\n_cell.length_b 60\n_cell.length_c 70\n_cell.angle_alpha 90\n"
        "_cell.angle_beta 90\n_cell.angle_gamma 90\n_symmetry.space_group_name_H-M 'P 1'\n"
        "loop_\n_refln.index_h\n_refln.index_k\n_refln.index_l\n_refln.F_meas_au\n_refln.F_meas_sigma_au\n"
        "_refln.status\n_refln.pdbx_r_free_flag\n" + "\n".join(rows) + "\n")
    sf_cif_to_mtz(tmp_path / "x-sf.cif", tmp_path / "x.mtz")
    mtz = gemmi.read_mtz_file(str(tmp_path / "x.mtz"))
    flags = mtz.column_with_label("FreeR_flag").array
    free = sum(1 for i in range(len(rows)) if i % 5 == 0)
    assert len(flags) == len(rows) and not any(f != f for f in flags)  # every reflection has a flag
    assert sum(1 for f in flags if f == 0) == free  # 'f' rows are the free set (0), all others work


def test_pdb_redo_archive_is_unpacked_flat_without_cleanup_files(tmp_path):
    """A PDB-REDO archive is unpacked without its top folder and without the files the task force deleted.

    Protects against folders full of Coot scripts, DSSP files and HTML.
    Example: of ``1abc/data.json``, ``1abc/1abc_final.py``, ``1abc/wc/...`` and
    ``1abc/wf/pdbout.txt`` only ``data.json``, the model and ``wf/pdbout.txt`` stay."""
    archive = tmp_path / "1abc.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for name in ("1abc/data.json", "1abc/1abc_final.pdb", "1abc/1abc_final.py", "1abc/index.html",
                     "1abc/wc/pdbout.txt", "1abc/wf/pdbout.txt", "1abc/1abc_final.dssp"):
            zipped.writestr(name, "x")
    extract_flat(archive, tmp_path / "out")
    files = sorted(p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*") if p.is_file())
    assert files == ["1abc_final.pdb", "data.json", "wf/pdbout.txt"]


def test_unsafe_archive_paths_are_rejected(tmp_path):
    """Archive members that would be written outside the target folder are refused.

    Protects against a malicious or broken archive overwriting files elsewhere
    ("zip slip"). Example: ``1abc/../../escape.txt`` raises ValueError."""
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("1abc/../../escape.txt", "x")
    with pytest.raises(ValueError):
        extract_flat(archive, tmp_path / "out")


def test_auspex_parse_report():
    """AUSPEX's printed ice-ring scores and beamstop outliers (NEMOs) are read from its output.

    Protects against README numbers that do not match AUSPEX's tables. Example:
    two ice-ring rows give scores 0.01 and 0.04; two NEMO rows give a count of 2,
    and NEMO indices such as ``12-3`` are not read as resolution ranges."""
    from tfvp.validate.data.auspex import parse_report

    report = parse_report(AUSPEX_STDOUT)
    assert report["ice_ring_score_type"] == "helcaraxe"
    assert report["ice_ring_scores"] == [{"resolution": "3.95-3.81", "score": 0.01},
                                         {"resolution": "1.723-1.171", "score": 0.04}]
    assert report["nemo_count"] == 2  # NEMO indices like "12-3" are not read as ice-ring ranges
    assert parse_report("") == {"ice_ring_scores": [], "ice_ring_score_type": None, "nemo_count": None}


def write_sf_cif(path: Path, rows: list[str], columns: str) -> None:
    """A P1 structure-factor mmCIF with the given ``_refln`` columns (after the indices) and rows."""
    path.write_text(
        "data_rxsf\n_cell.length_a 30\n_cell.length_b 30\n_cell.length_c 30\n_cell.angle_alpha 90\n"
        "_cell.angle_beta 90\n_cell.angle_gamma 90\n_symmetry.space_group_name_H-M 'P 1'\n"
        "loop_\n_refln.index_h\n_refln.index_k\n_refln.index_l\n"
        + "".join(f"_refln.{c}\n" for c in columns.split()) + "\n".join(rows) + "\n")


@pytest.mark.parametrize("step", [Xtriage(), Auspex(), PDBRedo()], ids=lambda s: s.name)
def test_xray_steps_do_not_apply_to_nmr_or_em(step, tmp_path):
    """X-ray steps are not applicable to NMR and cryo-EM entries, whatever files they have.

    Protects against X-ray tools running on (or failing for) entries without
    diffraction data. Example: ``"SOLUTION NMR"`` and ``"ELECTRON MICROSCOPY"``
    raise ``NotApplicable`` before any file is read."""
    inputs = {"entry_id": "1abc", "mtz_path": tmp_path / "x.mtz", "entry_dir": tmp_path, "out_dir": tmp_path / "o"}
    wanted = {name: inputs[name] for name in step.parameters() if name in inputs}
    for method in ("SOLUTION NMR", "ELECTRON MICROSCOPY"):
        with pytest.raises(NotApplicable):
            step.run(method=method, **wanted)
    assert not (tmp_path / "o").exists()


def test_xtriage_analyses_the_merged_intensities(tmp_path):
    """xtriage picks the merged intensities, writes ``validation/Xtriage_output.log`` and reports the data's extent.

    Protects against the log moving (existing data roots point to it), the
    wrong array being analysed, and joint X-ray/neutron entries being skipped.
    Example: synthetic P1 intensities to 2 Å give ``observed_array``
    ``IMEAN,SIGIMEAN``, d_max 30 Å, d_min about 2 Å; a model refined
    at 2.5 Å (``REMARK 2``) gives ``d_min_refinement`` 2.5."""
    pytest.importorskip("mmtbx", reason="needs cctbx")
    from tfvp.download.filetypes import sf_cif_to_mtz

    random.seed(0)
    rows = []
    for h in range(9):
        for k in range(-9, 10):
            for l in range(-9, 10):
                if h == 0 and (k, l) <= (0, 0):
                    continue
                intensity = random.expovariate(1 / 100)
                rows.append(f"{h} {k} {l} {intensity:.1f} {max(1.0, intensity ** 0.5):.1f} o")
    write_sf_cif(tmp_path / "1abc-sf.cif", rows, "intensity_meas intensity_sigma status")
    sf_cif_to_mtz(tmp_path / "1abc-sf.cif", tmp_path / "1abc.mtz")
    (tmp_path / "1abc.pdb").write_text(
        "REMARK   2 RESOLUTION.    2.50 ANGSTROMS.\n"
        "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 10.00           C\nEND\n")

    data = EntryData.from_folder("1abc", tmp_path, "NEUTRON DIFFRACTION; X-RAY DIFFRACTION")
    outcome = validate_step(Xtriage(), data)
    status, result = status_text(outcome), outcome["result"]
    assert status == "done", status
    assert result["log"] == "validation/Xtriage_output.log"
    log = (tmp_path / "validation/Xtriage_output.log").read_text()
    assert log.startswith("Xtriage observed data: IMEAN,SIGIMEAN")
    assert result["observed_array"] == "IMEAN,SIGIMEAN" and result["space_group"] == "P 1"
    assert result["d_max"] == pytest.approx(30.0) and result["d_min"] == pytest.approx(2.0, abs=0.05)
    assert 0 < result["completeness"] <= 100 and result["i_over_sigma"] > 0
    assert result["d_min_refinement"] == 2.5
    assert not list((tmp_path / "validation").glob("*.partial"))


def test_xtriage_needs_an_mtz(tmp_path):
    """Without an MTZ, xtriage is not run and the status says what is missing.

    Protects against an error (or a crash) for diffraction entries without
    deposited structure factors. Example: a folder with only ``1abc.cif`` gives
    ``no_input: needs mtz_path``."""
    (tmp_path / "1abc.cif").write_text("data_1abc\n")
    outcome = validate_step(Xtriage(), EntryData.from_folder("1abc", tmp_path, "X-RAY DIFFRACTION"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "no_input: needs mtz_path" and result is None


def pdb_redo_archive(entry_id: str) -> bytes:
    """A PDB-REDO databank archive as the server sends it: ``data.json``, a model, a file the cleanup drops."""
    properties = {"RFACT": 0.18, "RFREE": 0.22, "RCAL": 0.185, "RFCAL": 0.225, "RFIN": 0.17, "RFFIN": 0.2}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr(f"{entry_id}/data.json", json.dumps({"properties": properties}))
        zipped.writestr(f"{entry_id}/{entry_id}_final.pdb", "END\n")
        zipped.writestr(f"{entry_id}/index.html", "<html/>")
    return buffer.getvalue()


def test_pdb_redo_unpacks_the_archive_and_reads_the_r_values(tmp_path, monkeypatch):
    """PDB-REDO's archive is unpacked into ``validation/pdb-redo``; R values before and after become the result.

    Protects against the folder moving (existing data roots point to it), R
    values lost or swapped, MicroED entries being skipped, and output that
    cannot be read back from an existing folder. Example: ``RFREE`` 0.22 is
    ``r_free_deposited``, ``RFFIN`` 0.2 is ``r_free_final``; the downloaded
    zip is removed; ``recover`` gives the same values."""
    requested = []

    def urlopen(url, timeout):
        requested.append(url)
        return io.BytesIO(pdb_redo_archive("1abc"))

    monkeypatch.setattr(pdb_redo.urllib.request, "urlopen", urlopen)
    step = PDBRedo()
    outcome = validate_step(step, EntryData("1ABC", tmp_path, "ELECTRON CRYSTALLOGRAPHY"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "done", status
    assert requested == ["https://pdb-redo.eu/db/1abc/zipped"]
    out_dir = tmp_path / "validation/pdb-redo"
    assert sorted(p.name for p in out_dir.iterdir()) == ["1abc_final.pdb", "data.json"]
    assert result == {"directory": "validation/pdb-redo", "r_work_deposited": 0.18, "r_free_deposited": 0.22,
                      "r_work_recalculated": 0.185, "r_free_recalculated": 0.225, "r_work_final": 0.17,
                      "r_free_final": 0.2}
    assert step.existing_output(tmp_path, "1ABC") == out_dir
    recovered = step.recover(out_dir, tmp_path, "1ABC")
    assert recovered["r_free_final"] == 0.2 and recovered["provenance"] == {"recovered": out_dir}


def test_pdb_redo_entry_not_in_the_databank_is_no_input(tmp_path, monkeypatch):
    """An entry PDB-REDO has not processed gives ``no_input`` with PDB-REDO's reason, and no folder.

    Protects against an error status (or an empty folder) for the many
    entries PDB-REDO skips. Example: the databank answers 500 with
    ``{"error":"Not Found"}`` and its page says "No reflection data available":
    the status is ``no_input: not in the PDB-REDO databank (No reflection data
    available)``."""
    def urlopen(url, timeout):
        if url.endswith("/zipped"):
            raise urllib.error.HTTPError(url, 500, "error", {}, io.BytesIO(b'{"error":"Not Found"}'))
        return io.BytesIO(b"<p>The reason is <b>No reflection data available</b>.</p>")

    monkeypatch.setattr(pdb_redo.urllib.request, "urlopen", urlopen)
    with pytest.raises(NoInput, match="No reflection data available"):
        PDBRedo().run(entry_id="1abc", method="X-RAY DIFFRACTION", out_dir=tmp_path / "direct")
    outcome = validate_step(PDBRedo(), EntryData("1abc", tmp_path, "X-RAY DIFFRACTION"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "no_input: not in the PDB-REDO databank (No reflection data available)"
    assert result is None and not (tmp_path / "validation/pdb-redo").exists()
    assert PDBRedo().existing_output(tmp_path, "1abc") is None


def test_auspex_keeps_jpeg_plots_and_its_report(tmp_path, monkeypatch):
    """AUSPEX's PNG plots are kept as JPEG in ``validation/auspex`` with its ice-ring and NEMO numbers.

    Protects against plots in the wrong place or format, the ice-ring marker
    file left behind, and the report's numbers lost. Example: AUSPEX writes
    ``amplitudes.png`` and the marker; the result lists
    ``validation/auspex/amplitudes.jpg`` and 2 NEMOs, and the marker is gone."""
    pytest.importorskip("PIL", reason="needs Pillow")
    from PIL import Image

    from tfvp.validate.data import auspex

    calls = []

    def run_tool(service, image, platform, args, workdir, **kwargs):
        calls.append(args)
        Image.new("RGB", (4, 4)).save(workdir / "amplitudes.png")
        (workdir / auspex.ICE_RING_FLAG).write_text("x")
        return type("Process", (), {"stdout": AUSPEX_STDOUT})(), [workdir / "amplitudes.png"]

    monkeypatch.setattr(auspex, "run_tool", run_tool)
    (tmp_path / "1abc.mtz").write_bytes(b"")
    outcome = validate_step(Auspex(), EntryData.from_folder("1abc", tmp_path, "X-RAY DIFFRACTION"))
    status, result = status_text(outcome), outcome["result"]
    assert status == "done", status
    assert calls[0][-1] == str((tmp_path / "1abc.mtz").resolve()) and "--single-figure" in calls[0]
    assert result["directory"] == "validation/auspex"
    assert result["plots"] == ["validation/auspex/amplitudes.jpg"]
    assert result["nemo_count"] == 2 and result["ice_ring_score_type"] == "helcaraxe"
    assert sorted(p.name for p in (tmp_path / "validation/auspex").iterdir()) == ["amplitudes.jpg"]
