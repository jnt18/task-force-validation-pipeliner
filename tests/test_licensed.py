"""Licensed steps: Phenix and the other licensed programs, run from the database's ``tools``.

The steps run a fake Phenix: small programs in a temporary folder that print
the original task force's Phenix outputs of 5rvt (``tests/data/phenix_5rvt``),
so the whole path from command line to stored numbers is tested without
Phenix.

Failures guarded against:

- **Ambiguous provenance:** a number that could come from either an
  open-source or a licensed program, because of a shared step name, a shared
  folder or a silent fallback when the licensed program is missing or fails.
- **Mixed versions:** results of one program version kept after the tool
  was changed to another version or another command line.
- **Tools that do not survive moving:** a database that loses its tool's
  version or commands when it is opened on another computer with a new path.
- **Commands that do not reach the program:** placeholders not filled in,
  the output redirection not written, a custom command ignored.
- **Outputs misread:** the original Phenix, CCP-EM and NetNGlyc files (and
  Privateer's summary) parsed into wrong numbers.
- **Wrong inputs:** CCP-EM's job written for the wrong model, map or
  settings; Privateer run on entries without data or sugars; NetNGlyc
  shown without its label, or run again for every README.
- **Setup found broken mid-run:** `check_tools` missing a wrong folder,
  version, program or failing command, or storing results while checking.
"""

import os
import sys
from pathlib import Path

import polars as pl
import pytest
from fakes import FILES, PLAIN

from tfvp import Database, SettingsChanged, Tool
from tfvp.validate.licensed.phenix import (
    parse_cablam,
    parse_clashscore,
    parse_molprobity_summary,
    parse_xtriage,
)
from tfvp.steps import CCP4, CCPEM, PHENIX
from tfvp.validate.registry import LICENSED, STEPS, check_names

ORIGINAL = Path(__file__).parent / "data" / "phenix_5rvt"
CCPEM_REPORT = Path(__file__).parent / "data" / "ccpem_6vsb" / "global_report.txt"
NETNGLYC_OUTPUT = Path(__file__).parent / "data" / "NetNGlyc_surface_glycoprotein"
STEPS_RUN = dict(search=False, download=False, validate=True, steps=PHENIX, readme=False)


def fake_phenix(folder: Path, version: str = "1.19.2", fail: tuple = ()) -> Path:
    """A fake Phenix installation whose programs print the original 5rvt outputs.

    Each program records its arguments in ``calls.log``; programs in ``fail``
    exit with an error.
    """
    bin_dir = folder / "build" / "bin"
    bin_dir.mkdir(parents=True)
    outputs = {
        "phenix.version": f"print('Version: {version}'); print('Release tag: 4158')",
        "phenix.xtriage": f"open('logfile.log', 'w').write(open({str(ORIGINAL / 'Xtriage_output.log')!r}).read())",
        "phenix.cablam": f"print(open({str(ORIGINAL / 'cablam.out')!r}).read())",
        "phenix.clashscore": f"print(open({str(ORIGINAL / 'clashscore.txt')!r}).read())",
        "phenix.reduce": "print('ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00  0.00           N')",
        "phenix.molprobity": f"open('molprobity.out', 'w').write(open({str(ORIGINAL / 'molprobity.out')!r}).read())",
        "rama_chart_pdf": "open(sys.argv[1].replace('.pdb', '-rama.pdf'), 'w').write('%PDF')",
        "multichart": "open(sys.argv[1].replace('.pdb', '-multichart.pdf'), 'w').write('%PDF')",
    }
    for name, body in outputs.items():
        script = bin_dir / name
        failing = f"sys.stderr.write('{name} failed'); sys.exit(1)" if name in fail else body
        script.write_text(f"#!{sys.executable}\nimport sys\n"
                          f"open({str(folder / 'calls.log')!r}, 'a').write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
                          f"{failing}\n")
        script.chmod(0o755)
    return folder


@pytest.fixture
def phenix_db(setup, tmp_path):
    """A database with one X-ray entry (model and an MTZ on disk) and the fake Phenix as its tool."""
    make, rcsb, _, root = setup
    rcsb.add("5rvt", "2026-01-10")
    phenix = fake_phenix(tmp_path / "phenix")
    db = make(tools={"phenix": str(phenix)})
    db.update("beginning", "2026-01-31", file_types=FILES, download=True)
    (root / "q/5rvt/5rvt.mtz").write_text("")
    return db, root, phenix


def test_licensed_step_names_say_which_package_they_run():
    """Every licensed step is named after its package; no open-source step starts with one.

    Protects against a step name that hides whether its numbers come from a
    licensed program. Example: ``phenix_molprobity`` runs Phenix, ``molprobity``
    is open source; a licensed step ``molprobity_phenix`` or an open-source
    step ``phenix_check`` is refused."""
    check_names()
    assert all(name.startswith("phenix_") for name in PHENIX) and not set(PHENIX) & set(STEPS)

    class Misnamed(LICENSED["phenix_molprobity"]):
        name = "molprobity_phenix"

    with pytest.raises(ValueError, match="named after its package"):
        check_names(open_source={}, licensed={"molprobity_phenix": Misnamed})
    with pytest.raises(ValueError, match="must not start"):
        check_names(open_source={"phenix_check": object}, licensed={})


def test_original_phenix_outputs_are_parsed():
    """The original Phenix outputs of 5rvt give the numbers its README showed.

    Protects against Phenix results read into wrong numbers. Example: MolProbity
    score 0.95, clashscore 1.89 with 5 clashes, 0.6 % CaBLAM outliers, data to
    1.26 Å with 88.3 % completeness."""
    molprobity = parse_molprobity_summary((ORIGINAL / "molprobity.out").read_text())
    assert molprobity == {"rama_outliers_percent": 0.0, "rama_favored_percent": 99.4, "rota_outliers_percent": 0.0,
                          "cbeta_outliers": 0.0, "clashscore": 1.89, "molprobity_score": 0.95, "r_work": 0.15,
                          "r_free": 0.17}
    assert parse_clashscore((ORIGINAL / "clashscore.txt").read_text()) == {"clashscore": 1.89, "clashes": 5}
    assert parse_cablam((ORIGINAL / "cablam.out").read_text()) == {
        "disfavored_percent": 4.9, "outliers_percent": 0.6, "ca_geom_outliers_percent": 0.61}
    xtriage = parse_xtriage((ORIGINAL / "Xtriage_output.log").read_text())
    assert xtriage["d_min"] == pytest.approx(1.26001) and xtriage["completeness"] == pytest.approx(88.3066)
    assert xtriage["i_over_sigma"] == 10.4


def test_phenix_steps_run_the_tool_and_record_what_made_their_numbers(phenix_db):
    """The Phenix steps run the database's Phenix, write under ``licensed/phenix`` and record program, version and commands.

    Protects against Phenix numbers that cannot be told from open-source ones.
    Example: ``phenix_molprobity.clashscore`` is 1.89 from ``molprobity.out`` in
    ``validation/licensed/phenix/molprobity/``, recorded as made by Phenix
    1.19.2-4158 with ``phenix.molprobity <model>``; the open-source
    ``molprobity`` did not run."""
    db, root, phenix = phenix_db
    counts = db.update(**STEPS_RUN)
    assert counts["errors"] == 0
    results = db.store.validations("5rvt")
    assert set(results) == set(PHENIX) and "molprobity" not in results
    folder = root / "q/5rvt/validation/licensed/phenix"
    assert (folder / "Xtriage_output.log").is_file() and (folder / "molprobity/molprobity.out").is_file()
    assert (folder / "molprobity/5rvt.H.pdb").is_file() and (folder / "molprobity/5rvt.H-rama.pdf").is_file()
    molprobity = results["phenix_molprobity"]["result"]
    assert molprobity["clashscore"] == 1.89 and molprobity["provenance"]["version"] == "1.19.2-4158"
    assert molprobity["provenance"]["run"] == [f"phenix.molprobity {(root / 'q/5rvt/5rvt.pdb').resolve()}"]
    metrics = db.metrics(["phenix_molprobity.clashscore", "phenix_cablam.outliers_percent", "phenix_xtriage.d_min"])
    assert metrics.row(0)[1:] == (1.89, 0.6, pytest.approx(1.26001))
    assert db.update(**STEPS_RUN)["validated"] == 0  # done, nothing to redo


def test_licensed_steps_never_fall_back_to_open_source(setup, tmp_path, capsys):
    """Without the licensed program a licensed step is skipped; when the program fails the result is an error.

    Protects against an open-source number appearing under a licensed step's
    name. Example: without ``tools`` ``phenix_molprobity`` is skipped once with
    the reason; with a Phenix whose ``phenix.molprobity`` fails the result is
    ``error: phenix.molprobity exited with code 1``, and no other program ran."""
    make, rcsb, _, root = setup
    rcsb.add("5rvt", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, download=True)
    db.update(search=False, validate=True, steps=["phenix_molprobity"], readme=False)
    assert "never replaced by the open-source step" in capsys.readouterr().out
    assert db.store.validations("5rvt") == {}
    status = db.status(["phenix_molprobity"]).row(0, named=True)
    assert status["to_do"] == 1 and "no path for" in status["missing"]

    broken = fake_phenix(tmp_path / "broken", fail=("phenix.molprobity",))
    db = make(tools={"phenix": str(broken)})
    db.update(search=False, validate=True, steps=["phenix_molprobity"], readme=False)
    record = db.store.validations("5rvt")["phenix_molprobity"]
    assert record["status"].startswith("error: phenix.molprobity exited with code 1")
    assert set(db.store.validations("5rvt")) == {"phenix_molprobity"}
    assert not (root / "q/5rvt/validation/molprobity").exists()


def test_custom_commands_run_and_changing_them_redoes_the_step(phenix_db):
    """A step's own command replaces the default; changing it is a structural change that redoes the step.

    Protects against results of another command line being kept, and against
    custom commands being ignored. Example: ``phenix.clashscore {model}
    keep_hydrogens=True > clashscore.txt`` is run as given; changing it needs
    ``accept_changes=True`` and reruns only ``phenix_clashscore``."""
    db, root, phenix = phenix_db
    db.update(**STEPS_RUN)
    custom = "phenix.clashscore {model} keep_hydrogens=True > clashscore.txt"
    with pytest.raises(SettingsChanged, match="commands of tool 'phenix' changed"):
        Database.open(db.database_path, tools={"phenix": Tool(str(phenix), commands={"phenix_clashscore": custom})})
    db = Database.open(db.database_path, tools={"phenix": Tool(str(phenix), commands={"phenix_clashscore": custom})},
                       accept_changes=True)
    (phenix / "calls.log").write_text("")
    counts = db.update(**STEPS_RUN)
    assert counts["validated"] == 1
    calls = (phenix / "calls.log").read_text().splitlines()
    assert [c.split()[0] for c in calls] == ["phenix.clashscore"] and calls[0].endswith("keep_hydrogens=True")
    run = db.store.validations("5rvt")["phenix_clashscore"]["result"]["provenance"]["run"][0]
    assert run.endswith("keep_hydrogens=True > clashscore.txt")
    with pytest.raises(ValueError, match="not one of its steps"):
        Database.open(db.database_path, tools={"phenix": Tool(str(phenix), commands={"molprobity": custom})})


def test_tools_keep_their_version_and_commands_when_moved(phenix_db, tmp_path):
    """A tool's path may change (another computer); its version and commands stay, and another version is a change.

    Protects against a database that forgets its Phenix setup when moved, and
    against mixing Phenix versions in one database. Example: opening with the
    same Phenix in another folder keeps version 1.19.2-4158; a Phenix 1.21.2
    raises SettingsChanged, and with ``accept_changes`` every Phenix step is
    redone."""
    db, root, phenix = phenix_db
    db.update(**STEPS_RUN)
    db.close()
    moved = fake_phenix(tmp_path / "elsewhere")
    reopened = Database.open(root / "db.sqlite", tools={"phenix": str(moved)})
    assert reopened.tools["phenix"].path == str(moved.resolve()) and reopened.tools["phenix"].version == "1.19.2-4158"
    assert reopened.update(**STEPS_RUN)["validated"] == 0
    reopened.close()
    newer = fake_phenix(tmp_path / "newer", version="1.21.2")
    with pytest.raises(SettingsChanged, match="from version 1.19.2-4158 to 1.21.2-4158"):
        Database.open(root / "db.sqlite", tools={"phenix": str(newer)})
    db = Database.open(root / "db.sqlite", tools={"phenix": str(newer)}, accept_changes=True)
    assert db.update(**STEPS_RUN)["validated"] == 1
    assert db.store.validations("5rvt")["phenix_molprobity"]["result"]["provenance"]["version"] == "1.21.2-4158"
    assert db.config()["tools"]["phenix"].version == "1.21.2-4158"


def test_a_tool_without_a_readable_version_must_be_given_one(tmp_path):
    """A tool whose version cannot be read must be given one explicitly.

    Protects against results without a known program version. Example: a folder
    without ``phenix.version`` raises "Could not read the Phenix version";
    ``Tool(path, version="1.21.2")`` is accepted; an unknown package is refused."""
    empty = tmp_path / "phenix"
    empty.mkdir()
    with pytest.raises(ValueError, match="Could not read the Phenix version"):
        Database(queries={}, tools={"phenix": str(empty)}, **PLAIN)
    db = Database(queries={}, tools={"phenix": Tool(str(empty), version="1.21.2")}, **PLAIN)
    assert db.tools["phenix"].version == "1.21.2"
    with pytest.raises(ValueError, match="Unknown tool"):
        Database(queries={}, tools={"coot": str(empty)}, **PLAIN)


def test_readme_labels_licensed_results_with_program_and_commands(phenix_db):
    """The README lists licensed results in their own section, with program, version and commands.

    Protects against Phenix numbers being read as the open-source ones of the
    Data Summary. Example: "Phenix 1.19.2-4158" with ``phenix_molprobity``'s
    "MolProbity score 0.95" and the command ``phenix.molprobity 5rvt.pdb``."""
    from tfvp.database.readme import Readme
    from tfvp.validate.registry import STEPS as OPEN_SOURCE

    db, root, _ = phenix_db
    db.update(**STEPS_RUN)
    Readme({**OPEN_SOURCE, **LICENSED}, check_links=False).write(db, db._entries(["5rvt"])[0])
    text = (root / "q/5rvt/README.md").read_text()
    section = text[text.index("## Results from licensed software"):]
    assert "**Phenix 1.19.2-4158**" in section and "MolProbity score 0.95" in section
    assert "`phenix.molprobity 5rvt.pdb`" in section and "Liebschner et al. (2019)" in text
    assert os.sep + "q" + os.sep not in section  # entry files by name, not full paths



def _by_check(report) -> dict:
    """``check_tools`` rows by ``(step, check)``."""
    return {(row["step"], row["check"]): row for row in report.iter_rows(named=True)}


def test_check_tools_runs_each_step_once_without_storing_anything(phenix_db):
    """``check_tools`` checks requirements and version and runs each step on a copy of one entry, storing nothing.

    Protects against finding a broken setup only in the middle of a long run,
    and against a check that changes results. Example: with a working Phenix
    every check passes and ``phenix_clashscore`` reports
    ``5rvt: clashscore=1.89, clashes=5``; the database has no results and the
    entry no ``licensed`` folder afterwards; ``keep=True`` keeps the copy."""
    db, root, phenix = phenix_db
    report = db.check_tools(PHENIX)
    assert report["ok"].all() and set(report["step"]) == {"", *PHENIX}
    rows = _by_check(report)
    assert rows[("", "version")]["program"] == "Phenix 1.19.2-4158"
    assert rows[("phenix_clashscore", "run")]["details"] == "5rvt: clashes=5, clashscore=1.89"
    assert rows[("phenix_charts", "run")]["details"] == "5rvt: outputs written"
    assert db.store.validations("5rvt") == {} and not (root / "q/5rvt/validation/licensed").exists()
    assert not (root / ".tfvp-check").exists()
    db.check_tools(["phenix_molprobity"], keep=True)
    assert (root / ".tfvp-check/5rvt/validation/licensed/phenix/molprobity/molprobity.out").is_file()


def test_check_tools_names_what_is_wrong(phenix_db, tmp_path):
    """``check_tools`` reports a missing folder, another version, a missing program and a failing command.

    Protects against setup errors that only show as a skipped step or an error
    deep in a run. Example: a Phenix reporting 1.21.2 is "the database was
    defined with 1.19.2-4158"; a custom command for ``phenix.clashscor`` is
    "not found"; a failing ``phenix.molprobity`` is "exited with code 1";
    ``run=False`` executes nothing but the version command."""
    db, root, phenix = phenix_db
    broken = fake_phenix(tmp_path / "broken", version="1.21.2", fail=("phenix.molprobity",))
    db.tools["phenix"] = Tool(str(broken), "1.19.2-4158", {"phenix_clashscore": "phenix.clashscor {model}"})
    rows = _by_check(db.check_tools(PHENIX))
    assert rows[("", "version")]["ok"] is False and "defined with 1.19.2-4158" in rows[("", "version")]["details"]
    assert rows[("phenix_clashscore", "requirements")]["details"] == f"phenix.clashscor not found in {broken} (Phenix)"
    assert rows[("phenix_clashscore", "run")]["ok"] is None
    assert "exited with code 1" in rows[("phenix_molprobity", "run")]["details"]
    assert rows[("phenix_molprobity", "run")]["ok"] is False and rows[("phenix_cablam", "run")]["ok"]
    (broken / "calls.log").unlink()
    db.check_tools(PHENIX, run=False)
    assert (broken / "calls.log").read_text().split() == ["phenix.version"]
    db.tools["phenix"] = Tool(str(tmp_path / "nowhere"), "1.19.2-4158")
    report = db.check_tools(PHENIX)
    assert "does not exist" in _by_check(report)[("phenix_molprobity", "requirements")]["details"]
    assert report.filter(report["check"] == "run")["ok"].null_count() == len(PHENIX)


def test_check_tools_covers_open_source_steps_and_unconfigured_packages(setup):
    """``check_tools`` also checks open-source steps, and licensed steps whose package has no path.

    Protects against open-source steps that need outside setup (Docker images,
    the monomer library) failing only during a run. Example: a step whose tool
    is missing reports its install hint and is not run; ``fake`` runs on a copy
    of 1abc and reports ``value=42``; ``phenix_molprobity`` without ``tools``
    says how to give the path."""
    from fakes import NeedsToolStep

    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, download=True)
    rows = _by_check(db.check_tools(["fake", NeedsToolStep, "phenix_molprobity"]))
    assert rows[("needs_tool", "requirements")] == {"step": "needs_tool", "program": "open source",
                                                    "check": "requirements", "ok": False,
                                                    "details": "the tool is not installed; install it with X"}
    assert rows[("fake", "run")]["ok"] and rows[("fake", "run")]["details"] == "1abc: value=42"
    assert "tools={'phenix'" in rows[("phenix_molprobity", "requirements")]["details"]
    assert db.store.validations("1abc") == {}


def fake_programs(folder: Path, programs: dict[str, str]) -> Path:
    """A fake package: ``{name: Python body}`` programs in ``folder/bin`` that log their calls to ``calls.log``."""
    bin_dir = folder / "bin"
    bin_dir.mkdir(parents=True)
    for name, body in programs.items():
        script = bin_dir / name
        script.write_text(f"#!{sys.executable}\nimport sys, os, shutil\n"
                          f"open({str(folder / 'calls.log')!r}, 'a').write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
                          f"{body}\n")
        script.chmod(0o755)
    return folder


#: A fake CCP-EM pipeliner: ``--run_job`` writes the original 6vsb global report in a job folder.
PIPELINER = {"pipeliner": f"""
if sys.argv[1] == '--run_job':
    os.makedirs('AtomicModelValidation/job001')
    shutil.copy(sys.argv[2], 'AtomicModelValidation/job001/job.star')
    shutil.copy({str(CCPEM_REPORT)!r}, 'AtomicModelValidation/job001/global_report.txt')
"""}

#: A fake Privateer printing its summary.
PRIVATEER = {"privateer": "print('SUMMARY:\\n\\n   Wrong anomer: 0\\n   Wrong configuration: 1\\n'"
                          "      '   Unphysical puckering amplitude: 0\\n   In higher-energy conformations: 2')"}


def test_original_ccpem_and_netnglyc_outputs_are_parsed():
    """The original CCP-EM report of 6vsb, the pipeliner's report format and the original NetNGlyc table are read.

    Protects against CCP-EM or NetNGlyc results read into wrong numbers.
    Example: 6vsb's FSCavg 0.4248, CCC in the mask 0.843, MolProbity score 2.01;
    ``FSCavg_masked_mapres<TAB>0.718`` of CCP-EM 2; 45 NetNGlyc sites, the
    first N29 NYTQ with potential 0.7751, jury 9/9, ``+++``."""
    from tfvp.validate.licensed.ccp4 import parse_privateer
    from tfvp.validate.licensed.ccpem import parse_ccpem_global_report
    from tfvp.validate.licensed.netnglyc import parse_netnglyc

    report = parse_ccpem_global_report(CCPEM_REPORT.read_text())
    assert {k: report[k] for k in ("fsc_avg", "ccc_mask", "mi_mask", "molprobity_score", "clashscore",
                                   "cablam_outliers_percent")} == {
        "fsc_avg": 0.4248, "ccc_mask": 0.843, "mi_mask": 0.764, "molprobity_score": 2.01, "clashscore": 13.62,
        "cablam_outliers_percent": 2.667}
    assert parse_ccpem_global_report("#Metric                  \tScore  \nFSCavg_masked_mapres     \t0.718  \n"
                                     "FSCavg_masked            \t0.6    \n") == {"fsc_avg": 0.718}
    sites = parse_netnglyc(NETNGLYC_OUTPUT.read_text())
    assert len(sites) == 45 and sites[0] == {"sequence": "NP_828851.1", "position": 29, "sequon": "NYTQ",
                                             "potential": 0.7751, "jury": "9/9", "result": "+++"}
    assert parse_privateer("Wrong anomer: 1\nIn higher-energy conformations: 2") == {
        "wrong_anomer": 1, "higher_energy_conformations": 2, "issues": 3}
    with pytest.raises(RuntimeError, match="summary"):
        parse_privateer("Privateer could not read the file")


def test_ccpem_step_writes_a_job_and_reads_its_report(setup, tmp_path, monkeypatch):
    """``ccpem_em_map_fit`` writes a pipeliner job for the entry's model and map, runs it and reads its report.

    Protects against CCP-EM run on the wrong files or settings, and its numbers
    not reaching the database. Example: for a cryo-EM entry with
    ``emd_1234.map`` at 3.5 Å, ``job.star`` names the model, the map,
    resolution 3.5 and contour 0.1; ``ccpem_em_map_fit.fsc_avg`` is 0.4248;
    an X-ray entry is not applicable."""
    from tfvp.validate.fit.em_map_fit import EMMapFitStep

    monkeypatch.setattr(EMMapFitStep, "_resolution", staticmethod(lambda model: 3.5))
    monkeypatch.setattr(EMMapFitStep, "_recommended_contour", classmethod(lambda cls, path, map_path: 0.1))
    make, rcsb, _, root = setup
    rcsb.add("6vsb", "2026-01-10", method="ELECTRON MICROSCOPY")
    rcsb.add("5rvt", "2026-01-10")
    ccpem = fake_programs(tmp_path / "ccpem", PIPELINER)
    db = make(tools={"ccpem": Tool(str(ccpem), version="1.6.1")})
    db.update("beginning", "2026-01-31", file_types=FILES, download=True)
    (root / "q/6vsb/emd_1234.map").write_bytes(b"")
    db.update(search=False, validate=True, steps=CCPEM, readme=False)
    record = db.store.validations("6vsb")["ccpem_em_map_fit"]
    assert record["status"] == "done" and record["result"]["fsc_avg"] == 0.4248
    assert record["result"]["provenance"]["run"] == ["pipeliner --new_project", "pipeliner --run_job job.star"]
    job = (root / "q/6vsb/validation/licensed/ccpem/AtomicModelValidation/job001/job.star").read_text()
    assert "_rlnJobTypeLabel pipeliner.atomic_model_validation" in job and "resolution 3.5" in job
    assert f"input_map {(root / 'q/6vsb/emd_1234.map').resolve()}" in job and "contourlevel 0.1" in job
    assert db.store.validations("5rvt")["ccpem_em_map_fit"]["status"].startswith("not_applicable")
    assert db.metrics(["ccpem_em_map_fit.fsc_avg"]).filter(pl.col("id") == "6vsb").row(0)[1] == 0.4248


def test_privateer_runs_on_entries_with_data_and_sugars(setup, tmp_path):
    """``ccp4_privateer`` runs on entries with reflection data and sugars, as in the original, and reads the summary.

    Protects against Privateer results for entries it cannot validate, and its
    counts misread. Example: 1abc (a NAG on N3, an MTZ) has 3 sugar issues,
    2 of them higher-energy conformations; 2abc without sugars is not
    applicable; a version is required, since CCP4 has no version command."""
    from fakes import GLYCOPROTEIN, database

    chain = [(GLYCOPROTEIN, {"A": range(1, 21)})]
    db, root = database(setup, {"1abc": (chain, 0.0, [("A", 3)]), "2abc": (chain, 0.0)}, {"1abc": "x", "2abc": "x"})
    ccp4 = fake_programs(tmp_path / "ccp4", PRIVATEER)
    with pytest.raises(ValueError, match="Could not read the CCP4 version"):
        Database.open(db.database_path, tools={"ccp4": str(ccp4)})
    db = Database.open(db.database_path, tools={"ccp4": Tool(str(ccp4), version="9.0")})
    for entry in db._entries():
        (root / entry["path"] / f"{entry['id']}.mtz").write_text("")
    db.update(search=False, validate=True, steps=CCP4, readme=False)
    result = db.store.validations("1abc")["ccp4_privateer"]["result"]
    assert (result["issues"], result["higher_energy_conformations"], result["wrong_configuration"]) == (3, 2, 1)
    assert result["provenance"]["run"][0].startswith("privateer -pdbin ") and "-mtzin" in result["provenance"]["run"][0]
    assert db.store.validations("2abc")["ccp4_privateer"]["status"] == "not_applicable: no sugars in the model"
    with pytest.raises(ValueError, match="write_protein_folders"):
        db.update(search=False, validate=True, steps=["netnglyc"])


def test_netnglyc_predictions_are_listed_in_protein_folders(setup, tmp_path, monkeypatch):
    """With NetNGlyc in ``tools``, each protein folder lists its predictions, labelled, and reruns only when needed.

    Protects against NetNGlyc predictions shown as open-source results, run
    again for every README, or a failure hiding the folder. Example: the README
    has "N-glycosylation predicted by NetNGlyc (licensed software)" with
    NetNGlyc 1.0d and the site table; writing it again does not run NetNGlyc;
    the same NetNGlyc in another folder keeps them; a failing NetNGlyc gives
    "NetNGlyc failed: ..." in the README."""
    from fakes import GLYCOPROTEIN, database

    from tfvp.attributes import FastaMatch

    (tmp_path / "VirusA.fasta").write_text(f">AA_000001.1 (prot)\n{GLYCOPROTEIN}\n")
    monkeypatch.setattr(FastaMatch, "_search", lambda self, sequence, ids: set(ids))
    chain = [(GLYCOPROTEIN, {"A": range(1, 21)})]
    db, root = database(setup, {"1abc": (chain, 0.0)}, {"1abc": "x"}, layout="pdb/{protein}/{query}/{entry}",
                        protein=FastaMatch([tmp_path / "VirusA.fasta"]))
    db.update(search=False, validate=True, steps=["sequence"], readme=False)
    netnglyc = fake_programs(tmp_path / "netnglyc", {"netNglyc": f"print(open({str(NETNGLYC_OUTPUT)!r}).read())"})
    db.tools["netnglyc"] = Tool(str(netnglyc), "1.0d")
    db.write_protein_folders()
    readme = (root / "pdb/prot/README.md").read_text()
    section = readme[readme.index("## N-glycosylation predicted by NetNGlyc (licensed software)"):]
    assert "Predicted with NetNGlyc 1.0d" in section and "`netNglyc sequence_info.fasta > netnglyc.out`" in section
    assert "| YP_009724390.1 | 61 | NVTW | 0.7820 | 9/9 | +++ |" in section
    assert "whose predictions are in the next section" in readme
    assert (root / "pdb/prot/licensed/netnglyc/netnglyc.json").is_file()
    db.write_protein_folders()
    assert (netnglyc / "calls.log").read_text().count("netNglyc") == 1
    broken = fake_programs(tmp_path / "broken", {"netNglyc": "sys.exit(2)"})
    db.tools["netnglyc"] = Tool(str(broken), "1.0d")
    db.write_protein_folders()  # same version and command elsewhere: the predictions stand
    assert "| YP_009724390.1 | 61 |" in (root / "pdb/prot/README.md").read_text()
    (root / "pdb/prot/licensed/netnglyc/netnglyc.json").unlink()
    db.write_protein_folders()
    assert "NetNGlyc failed: netNglyc exited with code 2" in (root / "pdb/prot/README.md").read_text()
    report = _by_check(db.check_tools(["netnglyc"]))
    assert report[("netnglyc", "run")]["ok"] is False
    db.tools["netnglyc"] = Tool(str(netnglyc), "1.0d")
    assert _by_check(db.check_tools(["netnglyc"]))[("netnglyc", "run")]["details"].startswith("test sequence: NYTQ29")
