"""A database reading what its data root already holds: entry folders, files and results.

Covers ``read_existing`` (``tfvp.database.existing``): a lost database
rebuilt from its folders, the question asked before reading, local model
files that are no RCSB entry, and the task force's original repository
(its layout, folder names that are no query, results only in the programs'
output files).

What would go wrong without these tests:

- **Lost work:** a rebuilt database revalidating everything, or treating
  results of an older step version or revision as current.
- **Surprises:** folders read in without asking, read in again on every
  open, or moved by the layout.
- **Local files:** looked up at RCSB, downloaded, or their attributes
  fetched for IDs RCSB does not have.
- **The original repository:** folders that name no query dropped, the
  programs' output files ignored.
"""

import builtins
import shutil
from pathlib import Path

import pytest
from fakes import FILES, VALIDATE, FakeValidator, mmcif
from fakes import row as fakes_row

from tfvp.search.rcsb_attribute import RcsbAttribute

ORIGINAL = Path(__file__).parent / "data" / "phenix_5rvt"


def model(entry, version="1.0", method="X-RAY DIFFRACTION", title="A structure"):
    """A small mmCIF with a title, a method and a revision history."""
    major, minor = version.split(".")
    header = (f"_struct.title '{title}'\n_exptl.entry_id {entry}\n_exptl.method '{method}'\n"
              "loop_\n_pdbx_audit_revision_history.ordinal\n_pdbx_audit_revision_history.major_revision\n"
              "_pdbx_audit_revision_history.minor_revision\n_pdbx_audit_revision_history.revision_date\n"
              f"1 1 0 2026-01-10\n2 {major} {minor} 2026-01-10\n")
    body = mmcif(entry, [("AAAA", {"A": [1, 2, 3, 4]})])
    first, rest = body.split("\n", 1)
    return f"{first}\n{header}{rest}"


def never_ask(monkeypatch):
    monkeypatch.setattr(builtins, "input", lambda prompt="": pytest.fail("asked: " + prompt))


def test_lost_database_is_rebuilt_from_its_folders(setup, tmp_path, monkeypatch):
    """A new database over the folders of a lost one reads its entries, files and results.

    Protects against having to search, download and validate everything
    again after losing the database file. Example: a fresh database with
    ``read_existing=True`` over the same data root has 1abc (query ``q``),
    its 2 files and the ``fake`` result; the next validation has nothing to
    do, and opening it again reads nothing more."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    db.validate(**VALIDATE)
    db.close()

    fresh = make(database=tmp_path / "fresh.sqlite", read_existing=True)
    assert fresh.entries()["id"].to_list() == ["1abc"] and fresh.entries()["queries"].to_list() == [["q"]]
    assert fresh.entries()["path"].to_list() == ["q/1abc"] and set(fresh.store.files("1abc")) == {"1abc.cif",
                                                                                                   "1abc.pdb"}
    assert fresh.store.validations("1abc")["fake"]["result"] == {"value": 42}
    assert fresh.metrics(["fake.value"])["fake.value"].to_list() == [42.0]
    assert fresh.validate(**VALIDATE)["up_to_date"] == 1 and FakeValidator.calls == ["1abc"]  # nothing ran again
    fresh.close()
    never_ask(monkeypatch)
    assert make(database=tmp_path / "fresh.sqlite").entries()["id"].to_list() == ["1abc"]  # no second reading


def test_reading_asks_first_and_can_be_declined(setup, tmp_path, monkeypatch, capsys):
    """Before reading, the database lists what the data root holds and asks; no answer possible is an error.

    Protects against folders being read in unasked, and against a script
    hanging on a question. Example: "n" leaves the database empty; without
    interactive input it raises, naming ``read_existing``; "y" reads 1abc."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    make().update(steps=["fake"], start="beginning", end="2026-01-31", readme=False)

    monkeypatch.setattr(builtins, "input", lambda prompt="": "n")
    declined = make(database=tmp_path / "a.sqlite")
    printed = capsys.readouterr().out
    assert "1 entry folders: 1 follow the layout '{query}/{entry}'" in printed and "fake 1" in printed
    assert "Not read" in printed and declined.entries().empty

    def no_input(prompt=""):
        raise OSError("reading from stdin while output is captured")

    monkeypatch.setattr(builtins, "input", no_input)
    with pytest.raises(RuntimeError, match="read_existing=True"):
        make(database=tmp_path / "b.sqlite")
    monkeypatch.setattr(builtins, "input", lambda prompt="": "y")
    assert make(database=tmp_path / "c.sqlite").entries()["id"].to_list() == ["1abc"]
    never_ask(monkeypatch)
    assert make(database=tmp_path / "d.sqlite", read_existing=False).entries().empty


def test_results_of_an_older_step_version_are_redone(setup, tmp_path):
    """Results read from the folders keep the step version that made them, so newer versions still rerun.

    Protects against a rebuilt database treating old results as current.
    Example: results from version 1 are read while the step is at version 2;
    the next validation reruns the step."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    make().update(steps=["fake"], start="beginning", end="2026-01-31", file_types=FILES, readme=False)
    FakeValidator.version = 2
    fresh = make(database=tmp_path / "fresh.sqlite", read_existing=True)
    fresh.validate(steps=["fake"], readme=False)
    assert FakeValidator.calls == ["1abc", "1abc"]


def test_local_model_files_are_validated_without_rcsb(setup, tmp_path, capsys):
    """Folders of model files that are no RCSB entry become local entries, never downloaded.

    Protects against validating your own models needing a search, and against
    local IDs sent to RCSB. Example: ``models/mine/mine.cif`` is read with
    its title and method from the file and validated; a folder holding two
    models is left out with the reason; ``download`` fetches nothing."""
    _, rcsb, downloader, _ = setup
    from tfvp import Database

    models = tmp_path / "models"
    (models / "mine").mkdir(parents=True)
    (models / "mine" / "mine.cif").write_text(model("mine", title="My model"))
    (models / "two").mkdir()
    (models / "two" / "a.cif").write_text(model("a"))
    (models / "two" / "b.cif").write_text(model("b"))
    db = Database(data_root=models, attributes=[], layout="{entry}", read_existing=True, rcsb=lambda: rcsb,
                  downloader=lambda connections: downloader)
    assert "two: models of several entries (a, b)" in capsys.readouterr().out
    row = fakes_row(db.entries(), named=True)
    assert (row["id"], row["title"], row["method"], row["version"]) == ("mine", "My model", "X-RAY DIFFRACTION", "1.0")
    assert db.entities()["id"].to_list() == ["mine_1"] and db.sql("SELECT origin FROM entry")["origin"][0] == "local"
    assert db.download(file_types=FILES)["files"] == {"ok": 0, "unavailable": 0, "error": 0}
    assert downloader.calls == [] and rcsb.requests == []  # neither looked up nor downloaded
    db.validate(**VALIDATE)
    assert FakeValidator.calls == ["mine"]


def test_original_repository_folders_and_outputs(setup, tmp_path):
    """The task force's repository: the layout gives queries, other folder names labels, outputs results.

    Protects against losing the original results or the folders that name
    no query. Example: ``pdb/nsp3/q/1abc`` is linked to query ``q``,
    ``pdb/nsp3/ACE2/2def`` to the label ``ACE2``; 1abc's MolProbity,
    clashscore, CaBLAM and xtriage numbers come from the original output
    files and are kept, although RCSB is at 1.1 (a minor revision, same
    coordinates); 2def's model is of 1.0 while RCSB is at 2.0, so its files
    are downloaded again and its results redone; ``layout()`` moves nothing."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10", version="1.1", description="nsp3")
    rcsb.add("2def", "2026-01-10", version="2.0", description="nsp3")
    root = tmp_path / "repository"
    for entry, query in (("1abc", "q"), ("2def", "ACE2")):
        folder = root / "pdb" / "nsp3" / query / entry
        (folder / "validation" / "molprobity").mkdir(parents=True)
        (folder / f"{entry}.cif").write_text(model(entry))
        shutil.copy(ORIGINAL / "Xtriage_output.log", folder / "validation")
        for name in ("molprobity.out", "clashscore.txt", "cablam.out"):
            shutil.copy(ORIGINAL / name, folder / "validation" / "molprobity")
    db = make(database=tmp_path / "covid.sqlite", data_root=root, read_existing=True,
              layout="pdb/{protein}/{query}/{entry}",
              attributes=[RcsbAttribute("protein", "rcsb_polymer_entity.pdbx_description")])

    assert db.entities()["queries"].to_list() == [["q"], ["ACE2"]] and db.store.labels() == ["ACE2"]
    assert db.entries()["protein"].to_list() == [["nsp3"], ["nsp3"]]
    numbers = db.metrics(["phenix_molprobity.molprobity_score", "phenix_clashscore.clashscore",
                          "phenix_xtriage.completeness"])
    assert fakes_row(numbers)[1:3] == (0.95, 1.89) and fakes_row(numbers)[3] is not None
    result = db.store.validations("1abc")["phenix_molprobity"]
    assert result["result"]["provenance"] == {"recovered": "validation/molprobity"}
    assert result["entry_version"] == "1.0" and db.validate(steps=["phenix_molprobity"], entries=["1abc"],
                                                            readme=False)["up_to_date"] == 1
    stale = db.store.validations("2def")["phenix_molprobity"]["entry_version"]
    assert (stale, db.entries()["version"][1]) == ("1.0", "2.0")  # made for another model: redone
    assert db.store.files("2def")["2def.cif"]["revision"] == "1.0"  # downloaded again for 2.0
    assert db.layout() == 0 and db.entries()["path"].to_list() == ["pdb/nsp3/q/1abc", "pdb/nsp3/ACE2/2def"]
    assert db.remove(queries="ACE2")["entries"] == 1 and db.store.labels() == []


def test_open_source_output_is_not_read_as_a_licensed_programs(setup, tmp_path):
    """In folders tfvp validated, files where the original repository kept Phenix's output are not Phenix's.

    Protects against the open-source ``cablam`` step's ``validation/molprobity/cablam.out``
    becoming a ``phenix_cablam`` result when the folders are read again.
    Example: a folder with ``validation_summary.json`` and that file gives the
    summary's ``fake`` result only."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    make().update(steps=["fake"], start="beginning", end="2026-01-31", readme=False)
    (root / "q/1abc/validation/molprobity").mkdir()
    shutil.copy(ORIGINAL / "cablam.out", root / "q/1abc/validation/molprobity")
    fresh = make(database=tmp_path / "fresh.sqlite", read_existing=True)
    assert list(fresh.store.validations("1abc")) == ["fake"]
