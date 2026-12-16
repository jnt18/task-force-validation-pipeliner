"""Runs of ``search``, ``download``, ``validate`` and ``update``: resuming, and what is done again.

Every run can be interrupted and continued, and files and results are only
redone when something changed: a revision, a step's version, a new step or
file type. This is what makes weekly runs over thousands of entries
affordable, and it is where silent mistakes are easiest.

Failures guarded against:

- **Wasted work:** files downloaded again, steps run again, searches
  repeated, although nothing changed; files left by a crash downloaded
  instead of adopted.
- **Skipped work:** a new step or file type that never reaches the entries
  that need it (also when inputs were deleted with ``keep_files=False``), a
  revised entry not validated again, a step whose version rose not rerun.
- **Stale results:** a failing rerun after a revision leaving the old
  revision's numbers in the README.
- **Fragile runs:** one unreadable model or README aborting the whole run;
  a missing tool reported as an error for every entry; a flaky server
  failing a run that a retry would have saved.
- **Lost data:** inputs deleted that the run did not download, results or
  superseded entries dropped (rebuilding a database from its folders is in
  ``test_existing.py``).
- **Method-dependent downloads:** structure factors never fetched for
  MicroED or neutron entries.
"""

import json

import pytest
from fakes import FILES, VALIDATE, FakeValidator, Flaky, NeedsPdb, NeedsTool

from tfvp.database import search
from tfvp.database.frames import records
from tfvp.validate.base import Validator, status_text


def test_update_can_search_first_and_download_later(setup):
    """A search assigns folders without downloading; a later run downloads without searching again.

    Protects against downloading before the user has looked at what was found.
    Example: ``search(start="beginning")`` finds 1abc at ``q/1abc`` with no file
    on disk; ``download()`` then fetches 2 files."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    assert db.search(start="beginning", end="2026-01-31") == ["1abc"]  # the IDs of the entries found
    assert db.entries()["path"].to_list() == ["q/1abc"] and downloader.calls == []
    assert not (root / "q/1abc").exists()
    counts = db.download(file_types=FILES)
    assert counts["files"]["ok"] == 2 and rcsb.searches == [(None, "2026-01-31")]  # no second search


def test_update_can_only_download_or_only_validate(setup):
    """``search``, ``download`` and ``validate`` each do only their stage; ``update`` refuses runs that make no sense.

    Protects against a validation run downloading or searching when asked not
    to, and against a run deleting what it just downloaded. Example: ``validate``
    uses the files present; ``update`` without steps or file types raises, and
    ``update`` with file types, no steps and ``keep_files=False`` raises "would delete"."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.validate(**VALIDATE)
    assert counts == {"validated": 0, "errors": 0, "up_to_date": 0, "waiting_for_files": 0, "files_deleted": 0}
    assert rcsb.searches == []
    counts = db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert counts["files"] == {"ok": 2, "unavailable": 0, "error": 0} and FakeValidator.calls == []
    downloader.calls.clear()
    assert db.validate(**VALIDATE)["validated"] == 1
    assert downloader.calls == [] and rcsb.searches == [(None, "2026-01-31")]  # no search either
    assert db.update(end="2026-01-31", file_types=FILES, **VALIDATE)["up_to_date"] == 1
    with pytest.raises(ValueError, match="Name the validation steps to run.*or the file_types"):
        db.update(end="2026-01-31")
    with pytest.raises(ValueError, match="would delete"):
        db.update(file_types=("cif", "pdb", "mtz", "em_map"), keep_files=False)


def test_interrupted_download_resumes_without_repeating(setup):
    """Failed downloads are retried on the next run; finished and unavailable ones are not.

    Protects against re-downloading gigabytes after a lost connection, and
    against retrying files the PDB does not have. Example: 2def.pdb failed and
    1abc.pdb does not exist; the next run fetches only ``2def.pdb.gz``."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-11")
    downloader.fail = {"2def.pdb"}
    downloader.missing = {"1abc.pdb"}  # e.g. too large for the PDB format
    db = make()
    assert db.update(start="beginning", end="2026-01-31", file_types=FILES)["files"] == \
        {"ok": 2, "unavailable": 1, "error": 1}
    downloader.calls.clear()
    downloader.fail = set()
    db.update(end="2026-01-31", file_types=FILES)
    assert [c.rsplit("/", 1)[-1] for c in downloader.calls] == ["2def.pdb.gz"]
    assert (root / "q/2def/2def.pdb").is_file()


def test_downloads_are_retried_after_connection_failures(tmp_path, monkeypatch):
    """Downloads are retried after connection failures, but a missing file (404) is final.

    Protects against EMDB's FTP host, which refuses connections now and then,
    failing whole runs. Example: two refused connections then success return the
    file after 3 attempts; a 404 is tried once."""
    import asyncio

    import aiohttp

    import tfvp.download.downloader as fetch

    monkeypatch.setattr(fetch, "RETRY_WAITS", (0.0, 0.0))
    calls = []

    async def flaky(self, url, dest, gunzip):
        calls.append(url)
        if len(calls) < 3:
            raise aiohttp.ClientConnectionError("refused")
        return 7

    async def missing(self, url, dest, gunzip):
        calls.append(url)
        raise fetch.NotAvailable(url)

    async def run():
        async with fetch.Downloader() as downloader:
            return await downloader.get("https://x/y", tmp_path / "y", False)

    monkeypatch.setattr(fetch.Downloader, "_get_once", flaky)
    assert asyncio.run(run()) == 7 and len(calls) == 3
    calls.clear()
    monkeypatch.setattr(fetch.Downloader, "_get_once", missing)
    try:
        asyncio.run(run())
    except fetch.NotAvailable:
        pass
    assert len(calls) == 1  # a 404 is final


def test_files_left_by_an_interrupted_download_are_used(setup, capsys):
    """Complete files found in an entry folder without a record are adopted instead of downloaded again.

    Protects against re-downloading after a crash between writing a file and
    recording it. Example: 1abc.cif on disk is recorded as downloaded and
    validated; 2def, whose file is missing, waits and is fetched next time."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-11")
    db = make()
    db.select("beginning", "2026-01-31")
    db.layout()
    for pdb_id in ("1abc", "2def"):  # what an interrupted run leaves: complete files, no records
        folder = root / "q" / pdb_id
        folder.mkdir(parents=True)
        (folder / f"{pdb_id}.cif").write_text("model")
    (root / "q/2def/2def.cif").unlink()
    counts = db.validate(entries=["1abc", "2def"], **VALIDATE)
    assert counts["validated"] == 1 and counts["waiting_for_files"] == 1
    assert "1 entries have no finished downloads (2def)" in capsys.readouterr().out
    assert db.store.files("1abc")["1abc.cif"]["status"] == "ok"
    db.update(end="2026-01-31", file_types=["cif"])
    assert [c.rsplit("/", 1)[-1] for c in downloader.calls] == ["2def.cif.gz"]  # 1abc's file was adopted


def test_structure_factors_are_fetched_for_every_diffraction_method():
    """Structure factors are downloaded for every method with diffraction data, including MicroED.

    Protects against MicroED and neutron entries never getting their data
    (the method name of MicroED, "ELECTRON CRYSTALLOGRAPHY", has no
    "DIFFRACTION" in it). Example: an NMR entry gets only its model."""
    from tfvp.download.filetypes import BUILT_IN

    def names(method):
        asked = []

        def fetch(url, file_name, gunzip=None):  # records what a file type asks for; the server has nothing
            asked.append(file_name)

        BUILT_IN["cif"].download(id="1abc", fetch=fetch)
        BUILT_IN["mtz"].download(id="1abc", method=method, has_experimental_data=1, fetch=fetch)
        return asked

    assert "1abc-sf.cif" in names("ELECTRON CRYSTALLOGRAPHY")  # MicroED
    assert "1abc-sf.cif" in names("NEUTRON DIFFRACTION; X-RAY DIFFRACTION")
    assert names("SOLUTION NMR") == ["1abc.cif"]


def test_validation_runs_once_and_again_after_revision_or_new_step_version(setup):
    """A step runs once per entry, and again when the entry's model is revised or the step's version rises.

    Protects against redoing hours of validation every week, and against stale
    results after a revision or a changed step. Example: the second run reports
    1 up to date; minor revision 1.1 (same coordinates) changes nothing; major
    revision 2.0 re-downloads both files and reruns the step; ``version = 2``
    reruns it once more."""
    make, rcsb, downloader, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert db.validate(**VALIDATE)["validated"] == 1
    assert db.validate(**VALIDATE) == {"validated": 0, "errors": 0, "up_to_date": 1,
                                                          "waiting_for_files": 0, "files_deleted": 0}
    assert db.store.validations("1abc")["fake"]["result"] == {"value": 42}

    rcsb.add("1abc", "2026-01-10", revision="2026-02-01", version="1.1")
    downloader.calls.clear()
    db.update(file_types=FILES, end="2026-02-02")
    assert downloader.calls == [] and FakeValidator.calls == ["1abc"]  # a minor revision: same model
    rcsb.add("1abc", "2026-01-10", revision="2026-02-05", version="2.0")
    db.update(file_types=FILES)
    assert len(downloader.calls) == 2  # both files belong to the old model
    db.validate(**VALIDATE)
    assert FakeValidator.calls == ["1abc", "1abc"]

    FakeValidator.version = 2
    db.validate(**VALIDATE)
    assert FakeValidator.calls == ["1abc", "1abc", "1abc"]
    assert db.status(["fake"])["done"][0] == 1


def test_a_failed_rerun_after_a_revision_drops_the_old_result(setup, monkeypatch):
    """After a revision, a failing step no longer leaves the old revision's result in the README.

    Protects against a README showing numbers of a model that no longer exists
    (a failure never replaces a success, so the old result used to stay).
    Example: revision 1.0 validates, revision 2.0 makes the step fail; the
    summary then holds the error, not 1.0's value 42."""
    from tfvp.validate import registry as built_in
    monkeypatch.setitem(built_in.STEPS, "fake", Flaky)
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(steps=["fake"], start="beginning", end="2026-01-31", file_types=FILES, readme=False)
    rcsb.add("1abc", "2026-01-10", revision="2026-02-05", version="2.0")
    Flaky.fail = True
    db.update(steps=["fake"], end="2026-02-28", file_types=FILES, readme=False)
    assert db.store.validations("1abc")["fake"]["status"].startswith("error")
    summary = json.loads((root / "q/1abc/validation/validation_summary.json").read_text())
    # Was: summary (and so README) still presents revision 1.0's result as the entry's result
    assert summary["fake"]["status"].startswith("error"), summary


def test_steps_and_file_types_can_be_added_later(setup):
    """Adding a step runs only that step; adding a file type lets a step that lacked it run.

    Protects against rerunning every step to add one, and against a step that
    had no input never running. Example: ``needs_pdb`` first records
    ``no_input``; once ``.pdb`` files are downloaded it runs, while ``fake`` is
    not repeated."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=["cif"])
    db.validate(steps=["fake"], readme=False)
    db.validate(steps=["fake", "needs_pdb"], readme=False)  # only the new step runs
    assert FakeValidator.calls == ["1abc"] and NeedsPdb.calls == []
    assert db.store.validations("1abc")["needs_pdb"]["status"].startswith("no_input")

    db.update(end="2026-01-31", file_types=["cif", "pdb"])  # the missing file arrives
    db.validate(steps=["fake", "needs_pdb"], readme=False)
    assert FakeValidator.calls == ["1abc"] and NeedsPdb.calls == ["1abc"]


def test_an_added_file_type_is_validated_in_the_same_run(setup):
    """Files of a newly added type are validated in the same run that downloads them.

    Protects against needing a second run before new inputs are used. Example:
    adding ``"pdb"`` to the file types runs ``needs_pdb`` in that same
    ``update()``."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    kw = dict(steps=["fake", "needs_pdb"], readme=False)
    db.update(start="beginning", end="2026-01-31", file_types=["cif"], **kw)
    db.update(end="2026-01-31", file_types=["cif", "pdb"], **kw)
    assert NeedsPdb.calls == ["1abc"], NeedsPdb.calls


def test_an_added_file_type_reaches_steps_that_lacked_it_with_keep_files_false(setup):
    """A file type added later reaches the steps that lacked it, even with ``keep_files=False``.

    Protects against a step stuck on ``no_input`` forever because its inputs had
    been deleted. Example: ``needs_pdb`` had no ``.pdb``; adding ``"pdb"`` to the
    file types downloads it (and the deleted model again) and runs the step."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    kw = dict(keep_files=False, steps=["fake", "needs_pdb"], readme=False)
    db.update(start="beginning", end="2026-01-31", file_types=["cif"], **kw)
    assert db.store.validations("1abc")["needs_pdb"]["status"].startswith("no_input")
    db.update(end="2026-01-31", file_types=["cif", "pdb"], **kw)   # add the file type the step lacked
    # Was: pdb never downloaded, needs_pdb never run
    assert NeedsPdb.calls == ["1abc"], (NeedsPdb.calls, downloader.calls)


def test_update_deletes_inputs_and_keeps_results(setup):
    """With ``keep_files=False`` the downloaded inputs are deleted after validation; results stay.

    Protects against filling the disk with input files, and against downloading
    them again for steps that are done. Example: 4 files are deleted, the
    validation summary stays, and the next run downloads nothing."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-12")
    db = make()
    counts = db.update(start="beginning", end="2026-01-31", file_types=FILES, keep_files=False, **VALIDATE)
    assert counts["validated"] == 2 and counts["files_deleted"] == 4
    assert not (root / "q/1abc/1abc.cif").exists()
    assert (root / "q/1abc/validation/validation_summary.json").is_file()
    assert {r["status"] for r in db.store.files("1abc").values()} == {"deleted"}
    downloader.calls.clear()
    assert db.update(end="2026-01-31", file_types=FILES, keep_files=False, **VALIDATE)["validated"] == 0
    assert downloader.calls == []


def test_delete_files_keeps_files_downloaded_earlier(setup):
    """``keep_files=False`` only deletes files that run itself downloaded.

    Protects against deleting files a user downloaded on purpose earlier.
    Example: 1abc's model from a previous run is still there after a
    ``keep_files=False`` validation."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    db.update(end="2026-01-31", file_types=FILES, keep_files=False, **VALIDATE)
    assert (root / "q/1abc/1abc.cif").is_file()
    assert FakeValidator.calls == ["1abc"]


def test_superseded_entries_are_kept_and_excluded(setup):
    """Entries replaced by newer ones are marked, kept with their files, and left out of the views.

    Protects against losing results that may have been cited, and against
    counting obsolete entries. Example: 2def supersedes 1abc; ``entries()`` lists
    only 2def, ``entries(include_superseded=True)`` shows 1abc → 2def, and 1abc's
    files stay."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    rcsb.add("2def", "2026-02-10")
    rcsb.replacements = {"1abc": "2def"}
    db.update(end="2026-02-28", file_types=FILES)
    frame = db.entries(include_superseded=True)
    assert frame.loc[frame["id"] == "1abc", "superseded_by"].to_list() == ["2def"]
    assert db.entries()["id"].to_list() == ["2def"]
    assert (root / "q/1abc/1abc.cif").is_file()


def test_steps_with_missing_tools_are_skipped_once(setup, capsys):
    """A step whose tool is not installed is reported once and left out, not failed for every entry.

    Protects against thousands of identical errors when, say, Docker is not
    running. Example: "Skipping needs_tool: the tool is not installed" is printed
    once, no error is recorded, and ``status()`` says what is missing."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    counts = db.validate(steps=["fake", NeedsTool], readme=False)
    assert counts["errors"] == 0 and "needs_tool" not in db.store.validations("1abc")
    assert capsys.readouterr().out.count("Skipping needs_tool: the tool is not installed") == 1
    status = {row["step"]: row for row in records(db.status(["fake", NeedsTool]))}
    assert status["needs_tool"]["to_do"] == 1 and "install it with X" in status["needs_tool"]["missing"]
    with pytest.raises(TypeError, match="Validator subclass"):
        db.validate(steps=[object])


def test_an_unreadable_model_is_an_error_not_a_crash(tmp_path):
    """A step failing on an unreadable model records an error instead of raising.

    Protects against one corrupt file aborting the whole run (``validate_step``
    promises never to raise). Example: CheckMyMetal on a ``.cif`` that is not
    mmCIF returns ``error: ...``."""
    from tfvp.validate.geometry.checkmymetal import CheckMyMetal
    from tfvp.validate.runner import EntryData, validate_step
    (tmp_path / "1abc.cif").write_text("not a cif")
    outcome = validate_step(CheckMyMetal(), EntryData.from_folder("1abc", tmp_path, "X-RAY DIFFRACTION"))
    status, _ = status_text(outcome), outcome["result"]
    assert status.startswith("error")


def test_a_failing_readme_does_not_lose_the_results(setup):
    """A README that cannot be written does not abort the run or lose the step results.

    Protects against results that exist in the entry folder but not in the
    database, recomputed (and failing again) every run. Example: a model gemmi
    cannot read breaks the README; the step's result is still recorded."""
    make, rcsb, downloader, root = setup   # fake downloader writes the URL as file content: unparseable model
    rcsb.add("1abc", "2026-01-10")
    db = make()
    try:
        db.update(steps=["fake"], start="beginning", end="2026-01-31", file_types=["cif"], readme=True)
    except Exception as exc:
        print("update raised", type(exc).__name__)
    summary = json.loads((root / "q/1abc/validation/validation_summary.json").read_text())
    assert db.store.validations("1abc") != {} , ("summary has", list(summary), "db has nothing")


def test_update_downloads_only_what_the_steps_read(setup, monkeypatch):
    """``update`` downloads the file types its steps read, unless given ``file_types``.

    Protects against downloading maps and structure factors nobody asked for.
    Example: a step reading only the mmCIF model gets ``1abc.cif`` and no PDB
    file; ``file_types=FILES`` downloads all of them."""
    from tfvp.validate import registry

    class CifOnly(FakeValidator):
        name = "cif_only"
        file_types = ("cif",)
        calls: list = []

    monkeypatch.setitem(registry.STEPS, "cif_only", CifOnly)
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.update(steps=["cif_only"], start="beginning", end="2026-01-31", readme=False)
    assert counts["files"]["ok"] == 1 and CifOnly.calls == ["1abc"]
    assert [url.rsplit("/", 1)[-1] for url in downloader.calls] == ["1abc.cif.gz"]
    assert db.update(steps=["cif_only"], file_types=FILES, end="2026-01-31", readme=False)["files"]["ok"] == 1


def test_search_returns_the_ids_that_scope_the_other_methods(setup):
    """``search`` returns the entries it found; passing them on limits every other method to them.

    Protects against ``download``/``validate`` after a second search also
    working on entries from an earlier one, and against the views showing
    more than asked for. Example: a search up to January finds 1abc; a search
    of February finds 2def; ``download(entries=found)``, ``validate`` and the
    views then cover 2def only (IDs in any case), while ``"all"`` still means
    every entry that needs it."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-02-10")
    db = make()
    assert db.search(start="beginning", end="2026-01-31") == ["1abc"]
    found = db.search(start="2026-02-01", end="2026-02-28")
    assert found == ["2def"]
    assert db.entries(found)["id"].to_list() == ["2def"] and db.entities(["2DEF"])["id"].to_list() == ["2def_1"]
    assert db.entries("1abc")["id"].to_list() == ["1abc"] and db.entries()["id"].to_list() == ["1abc", "2def"]

    assert db.download(file_types=FILES, entries=found)["files"]["ok"] == 2
    assert not list((root / "q/1abc").glob("*.*")) and (root / "q/2def").is_dir()
    db.validate(steps=["fake"], entries=found, readme=False)
    assert db.metrics(entries=found)["id"].to_list() == ["2def"]
    assert db.sql("SELECT entry_id FROM validation")["entry_id"].to_list() == ["2def"]
    assert db.download(file_types=FILES)["files"]["ok"] == 2  # "all": 1abc, still missing its files


def test_workers_validate_entries_in_other_processes(setup):
    """With ``workers=2`` entries are validated in worker processes, and recorded as with one.

    Protects against parallel runs losing or mixing up results. Example:
    three entries are validated by processes other than this one, each
    result stored under its own entry, the summary files written."""
    import os

    from fakes import WhichProcess

    from tfvp.validate.base import load_summary

    make, rcsb, _, root = setup
    for entry_id in ("1abc", "2def", "3ghi"):
        rcsb.add(entry_id, "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", file_types=["cif"])
    counts = db.validate(steps=[WhichProcess], workers=2)
    assert counts["validated"] == 3 and counts["errors"] == 0
    pids = {e: db.store.validations(e)["which_process"]["result"]["pid"] for e in ("1abc", "2def", "3ghi")}
    assert os.getpid() not in pids.values()
    for entry in search.entry_records(db):
        assert load_summary(root / entry["path"])["which_process"]["status"] == "done"


class ReadsColumns(Validator):
    """Takes columns of the entries table: a built-in one, ``queries`` and an attribute."""
    name = "reads_columns"

    def run(self, title: str, queries: list, protein: list) -> dict:
        return {"title": title, "queries": queries, "protein": protein}


def test_steps_take_any_column_of_the_entries_table(setup):
    """A step's parameter named after a column of ``db.entries()`` gets the entry's value there.

    Protects against custom steps having to read the database for values it
    already has. Example: ``title``, ``queries`` and the entity-level
    attribute ``protein`` arrive as they are in ``db.entries()``."""
    from fakes import DESCRIPTION_PATH

    from tfvp.search.rcsb_attribute import RcsbAttribute

    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make(attributes=[RcsbAttribute("protein", DESCRIPTION_PATH)])
    db.update(start="beginning", end="2026-01-31", file_types=["cif"])
    assert db.validate(steps=[ReadsColumns], readme=False)["errors"] == 0
    row = records(db.entries())[0]
    result = db.store.validations("1abc")["reads_columns"]["result"]
    assert result == {"title": row["title"], "queries": row["queries"], "protein": row["protein"]}


def test_unknown_or_superseded_entry_ids_are_an_error(setup):
    """``entries=`` naming an ID the database does not have is an error, not a run that does nothing.

    Protects against ``db.download(entries=["5rvt"])`` silently downloading
    nothing because 5rvt was never searched. Example: 9zzz is unknown and
    named in the error, which points to ``search`` and ``FileType.download``;
    1abc, superseded by 2def, is named with its replacement."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.search(start="beginning", end="2026-01-31")
    with pytest.raises(ValueError, match=r"not in the database: 9zzz.*db\.search\(\).*download\("):
        db.download(file_types=["cif"], entries=["1abc", "9zzz"])
    with pytest.raises(ValueError, match="9zzz"):
        db.validate(steps=["fake"], entries=["9zzz"])
    db.store.mark_superseded({"1abc": "2def"})
    with pytest.raises(ValueError, match=r"superseded: 1abc \(superseded by 2def\)"):
        db.download(file_types=["cif"], entries=["1abc"])


def test_a_file_type_downloads_one_entry_without_a_database(tmp_path, monkeypatch):
    """``FileType.download``, the method a file type writes, also downloads on its own; again, nothing is fetched.

    Protects against the quick, database-free download differing from
    ``db.download``: the MTZ made from the structure factors, an EM map not
    asked for for an X-ray entry, a file two types need fetched twice.
    Example: ``Mtz().download(id=..., folder=...)`` downloads ``1abc-sf.cif``
    and makes ``1abc.mtz``; a second call downloads nothing;
    ``download_entry`` with ``sf_cif`` and ``mtz`` fetches the ``-sf.cif`` once."""
    from fakes import FakeDownloader

    import tfvp.download.downloader
    from tfvp.download.filetypes import EmdbMap, Model, Mtz, StructureFactors
    from tfvp.download.runner import download_entry

    downloader = FakeDownloader()
    monkeypatch.setattr(tfvp.download.downloader, "Downloader", lambda connections: downloader)
    monkeypatch.setattr("tfvp.download.filetypes.sf_cif_to_mtz", lambda cif, mtz: mtz.write_text("mtz") or 3)
    folder = tmp_path / "1abc"
    assert Model("cif").download(id="1abc", folder=folder) == [folder / "1abc.cif"]
    assert Mtz().download(id="1abc", method="X-RAY DIFFRACTION", folder=folder) == [folder / "1abc.mtz"]
    assert (folder / "1abc-sf.cif").is_file()
    assert EmdbMap().download(method="X-RAY DIFFRACTION", emdb_ids=[], folder=folder) == []
    calls = len(downloader.calls)
    assert Mtz().download(id="1abc", method="X-RAY DIFFRACTION", folder=folder) == [folder / "1abc.mtz"]
    assert len(downloader.calls) == calls

    row = {"id": "2abc", "method": "X-RAY DIFFRACTION", "emdb_ids": []}
    found = download_entry([StructureFactors(), "mtz", EmdbMap()], row, tmp_path / "2abc")
    assert found.to_dict("records") == [
        {"file_type": "sf_cif", "status": "ok", "reason": None, "result": [tmp_path / "2abc/2abc-sf.cif"]},
        {"file_type": "mtz", "status": "ok", "reason": None, "result": [tmp_path / "2abc/2abc.mtz"]},
        {"file_type": "em_map", "status": "not_applicable", "reason": None, "result": []}]
    assert sum(c.endswith("2abc-sf.cif.gz") for c in downloader.calls) == 1


def test_run_entry_computes_downloads_and_validates_one_entry(tmp_path, monkeypatch):
    """``tfvp.run_entry`` runs the three stages for one entry, each reading what the one before gave.

    Protects against a setup that can only be tried in a database, and
    against a stage not seeing the one before. Example: for 1abc, ``kind``
    is computed from the description, the model is downloaded because the
    step reads ``cif_path``, and the step sees both."""
    from fakes import DESCRIPTION, Antibody, FakeDownloader, FakeRcsb

    import tfvp
    import tfvp.download.downloader

    rcsb = FakeRcsb()
    rcsb.add("1abc", "2026-01-10", description="Fab light chain")
    monkeypatch.setattr("tfvp.rcsb.RcsbClient", lambda: rcsb)
    downloader = FakeDownloader()
    monkeypatch.setattr(tfvp.download.downloader, "Downloader", lambda connections: downloader)

    class Reads(Validator):
        name = "reads"

        def run(self, cif_path, kind: list) -> dict:
            return {"model": cif_path.name, "kind": kind}

    found = tfvp.run_entry("1ABC", tmp_path / "1abc", attributes=[*DESCRIPTION, Antibody()], steps=[Reads()])
    assert found["attributes"].to_dict("records") == [
        {"id": "1abc_1", "entry_id": "1abc", "description": "Fab light chain", "kind": "antibody"}]
    assert found["file_types"].to_dict("records") == [
        {"file_type": "cif", "status": "ok", "reason": None, "result": [tmp_path / "1abc/1abc.cif"]}]
    assert found["steps"].to_dict("records") == [
        {"step": "reads", "status": "done", "reason": None, "result": {"model": "1abc.cif", "kind": ["antibody"]}}]
    by_name = tfvp.run_entry("1abc", tmp_path / "1abc", file_types=["cif"], steps=["clashscore"])
    assert list(by_name["file_types"]["file_type"]) == ["cif"] and list(by_name["steps"]["step"]) == ["clashscore"]
    with pytest.raises(ValueError, match="Unknown step"):
        tfvp.run_entry("1abc", tmp_path / "1abc", steps=["nonsense"])

    class Unknown(Validator):
        name = "unknown"

        def run(self, mine_path) -> dict:
            return {}

    with pytest.raises(ValueError, match="No built-in file type 'mine'; pass yours in file_types"):
        tfvp.run_entry("1abc", tmp_path / "1abc", steps=[Unknown()])


def test_the_database_records_each_file_type_and_fetches_a_shared_file_once(setup, monkeypatch):
    """``db.download`` runs each file type's ``download``; the ``download`` table says which are done.

    Protects against downloading the same file twice in one run, against
    downloading everything again every run, and against a file deleted by
    hand never coming back. Example: ``sf_cif`` and ``mtz`` fetch
    ``1abc-sf.cif`` once and ``1abc.mtz`` is made from it; ``em_map`` does not
    apply to an X-ray entry; the next run fetches nothing; after deleting the
    MTZ, only ``mtz`` runs again."""
    make, rcsb, downloader, root = setup
    monkeypatch.setattr("tfvp.download.filetypes.sf_cif_to_mtz", lambda cif, mtz: mtz.write_text("mtz") or 3)
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.search(start="beginning", end="2026-01-31")
    assert db.download(file_types=["cif", "sf_cif", "mtz", "em_map"]) == \
        {"files": {"ok": 3, "unavailable": 0, "error": 0}}  # cif, -sf.cif, mtz
    assert sum(c.endswith("1abc-sf.cif.gz") for c in downloader.calls) == 1
    assert {name: r["kind"] for name, r in db.store.files("1abc").items()} == \
        {"1abc.cif": "cif", "1abc-sf.cif": "sf_cif", "1abc.mtz": "mtz"}
    statuses = {name: (r["status"], r["files"]) for name, r in db.store.downloads("1abc").items()}
    assert statuses == {"cif": ("ok", ["1abc.cif"]), "sf_cif": ("ok", ["1abc-sf.cif"]),
                        "mtz": ("ok", ["1abc.mtz"]), "em_map": ("not_applicable", [])}
    calls = len(downloader.calls)
    assert db.download(file_types=["cif", "sf_cif", "mtz", "em_map"])["files"]["ok"] == 0
    assert len(downloader.calls) == calls
    folder = root / db.entries()["path"][0]
    (folder / "1abc.mtz").unlink()
    assert db.download(file_types=["cif", "sf_cif", "mtz", "em_map"])["files"]["ok"] == 1  # the MTZ, made again
    assert len(downloader.calls) == calls and (folder / "1abc.mtz").is_file()

def test_own_file_types_are_named_by_their_name_attribute(setup):
    """A database's own file types are a list; each is known by its ``name``, as a validator is.

    Protects against a file type stored under one name and read under
    another, and against two types silently sharing a name. Example:
    ``UrlFile("assembly", ...)`` is downloaded as ``file_types=["assembly"]``
    into ``1abc-assembly1.cif`` and survives reopening; two types named
    ``assembly``, or one named ``my-assembly``, are refused."""
    from fakes import FILES, reopen

    from tfvp.download.filetypes import UrlFile

    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    assembly = UrlFile("assembly", "https://example.org/{id}-assembly1.cif.gz", file_name="{id}-assembly1.cif")
    db = make(file_types=[assembly])
    db.update(start="beginning", end="2026-01-31", file_types=[*FILES, "assembly"])
    assert [p.name for p in root.rglob("*-assembly1.cif")] == ["1abc-assembly1.cif"]
    assert db.config()["file_types"] == [assembly]
    db.close()
    reopened = reopen(root, rcsb)
    assert reopened.file_types["assembly"].settings() == assembly.settings()
    reopened.close()

    with pytest.raises(ValueError, match="Two file types are named 'assembly'"):
        make(file_types=[assembly, assembly])
    with pytest.raises(ValueError, match="must be a Python identifier"):
        make(file_types=[UrlFile("my-assembly", "https://example.org/{id}.cif")])

    from tfvp.download.base import FileType

    class Typo(FileType):
        name = "typo"

        def download(self, emdb_id, fetch):  # emdb_ids
            return []

    with pytest.raises(ValueError, match="download takes 'emdb_id', which the database cannot give"):
        make(file_types=[Typo()])
