"""The steps that use diffraction data: PDB-REDO, AUSPEX and the MTZ they read.

Failures guarded against:

- **R-free on the wrong reflections:** the deposited structure factors
  converted with a free set other than the one wwPDB annotates (6yb7), or
  with reflections left unflagged so that cctbx drops the free set and
  reports R-work as R-free (2duc).
- **Archives unpacked badly:** the task force's cleanup not applied, or
  members written outside the target folder.
- **Tool output misread:** AUSPEX's ice-ring and beamstop-outlier tables
  parsed into wrong numbers.
"""

import zipfile

import pytest

from tfvp.validate.fit.pdb_redo import extract_flat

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

    from tfvp.fetch import sf_cif_to_mtz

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
