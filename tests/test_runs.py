"""Runs of ``update``: downloading and validating, resuming, and what is done again.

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
  superseded entries dropped, records lost when the database is rebuilt
  (``reindex``).
- **Method-dependent downloads:** structure factors never fetched for
  MicroED or neutron entries.
"""

import json

import pytest
from fakes import FILES, PLAIN, VALIDATE, FakeStep, Flaky, NeedsPdbStep, NeedsToolStep

from tfvp import Database


def test_update_can_search_first_and_download_later(setup):
    """A search assigns folders without downloading; a later run downloads without searching again.

    Protects against downloading before the user has looked at what was found.
    Example: ``update(start="beginning")`` finds 1abc at ``q/1abc`` with no file
    on disk; ``update(search=False, download=True)`` then fetches 2 files."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.update("beginning", "2026-01-31", download=False, validate=False)
    assert counts["select"]["entries"] == 1 and set(counts) == {"select", "attributes", "moved"}
    assert db.entries()["path"].to_list() == ["q/1abc"] and downloader.calls == []
    assert not (root / "q/1abc").exists()
    counts = db.update(search=False, file_types=FILES, validate=False, download=True)
    assert counts["files"]["ok"] == 2 and rcsb.searches == [(None, "2026-01-31")]  # no second search


def test_update_can_only_download_or_only_validate(setup):
    """``update`` can search, download and validate separately, and refuses runs that make no sense.

    Protects against a validation run downloading or searching when asked not
    to, and against a run deleting what it just downloaded. Example: validating
    without downloads uses the files present; ``download=True, validate=False,
    keep_files=False`` raises "would delete"."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.update("beginning", "2026-01-31", file_types=FILES, search=False, download=False, **VALIDATE, validate=True)
    assert counts == {"validated": 0, "errors": 0, "up_to_date": 0, "waiting_for_files": 0, "files_deleted": 0}
    assert rcsb.searches == []
    counts = db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    assert counts["files"] == {"ok": 2, "unavailable": 0, "error": 0} and FakeStep.calls == []
    downloader.calls.clear()
    assert db.update(file_types=FILES, search=False, download=False, **VALIDATE, validate=True)["validated"] == 1
    assert downloader.calls == [] and rcsb.searches == [(None, "2026-01-31")]  # no search either
    assert db.update(end="2026-01-31", file_types=FILES, **VALIDATE, download=True, validate=True)["up_to_date"] == 1
    with pytest.raises(ValueError, match="Nothing to do"):
        db.update(search=False, download=False, validate=False)
    with pytest.raises(ValueError, match="would delete"):
        db.update(validate=False, keep_files=False, download=True)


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
    assert db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)["files"] == \
        {"ok": 2, "unavailable": 1, "error": 1}
    downloader.calls.clear()
    downloader.fail = set()
    db.update(end="2026-01-31", file_types=FILES, validate=False, download=True)
    assert [c.rsplit("/", 1)[-1] for c in downloader.calls] == ["2def.pdb.gz"]
    assert (root / "q/2def/2def.pdb").is_file()


def test_downloads_are_retried_after_connection_failures(tmp_path, monkeypatch):
    """Downloads are retried after connection failures, but a missing file (404) is final.

    Protects against EMDB's FTP host, which refuses connections now and then,
    failing whole runs. Example: two refused connections then success return the
    file after 3 attempts; a 404 is tried once."""
    import asyncio

    import aiohttp

    import tfvp.fetch as fetch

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
    counts = db.update(search=False, download=False, entries=["1abc", "2def"], **VALIDATE, validate=True)
    assert counts["validated"] == 1 and counts["waiting_for_files"] == 1
    assert "1 entries have no finished downloads (2def)" in capsys.readouterr().out
    assert db.store.files("1abc")["1abc.cif"]["status"] == "ok"
    db.update(end="2026-01-31", file_types=["cif"], validate=False, download=True)
    assert [c.rsplit("/", 1)[-1] for c in downloader.calls] == ["2def.cif.gz"]  # 1abc's file was adopted


def test_structure_factors_are_fetched_for_every_diffraction_method():
    """Structure factors are downloaded for every method with diffraction data, including MicroED.

    Protects against MicroED and neutron entries never getting their data
    (the method name of MicroED, "ELECTRON CRYSTALLOGRAPHY", has no
    "DIFFRACTION" in it). Example: an NMR entry gets only its model."""
    from tfvp.fetch import plan_files

    def names(method):
        return [s.name for s in plan_files({"id": "1abc", "method": method, "emdb_ids": [], "has_experimental_data": 1},
                                           ["cif", "mtz"])]

    assert "1abc-sf.cif" in names("ELECTRON CRYSTALLOGRAPHY")  # MicroED
    assert "1abc-sf.cif" in names("NEUTRON DIFFRACTION; X-RAY DIFFRACTION")
    assert names("SOLUTION NMR") == ["1abc.cif"]


def test_validation_runs_once_and_again_after_revision_or_new_step_version(setup):
    """A step runs once per entry, and again when the entry is revised or the step's version rises.

    Protects against redoing hours of validation every week, and against stale
    results after a revision or a changed step. Example: the second run reports
    1 up to date; revision 1.1 re-downloads both files and reruns the step;
    ``version = 2`` reruns it once more."""
    make, rcsb, downloader, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    assert db.update(search=False, download=False, **VALIDATE, validate=True)["validated"] == 1
    assert db.update(search=False, download=False, **VALIDATE, validate=True) == {"validated": 0, "errors": 0, "up_to_date": 1,
                                                          "waiting_for_files": 0, "files_deleted": 0}
    assert db.store.validations("1abc")["fake"]["result"] == {"value": 42}

    rcsb.add("1abc", "2026-01-10", revision="2026-02-05", version="1.1")
    downloader.calls.clear()
    db.update(file_types=FILES, validate=False, download=True)
    assert len(downloader.calls) == 2  # both files belong to the old revision
    db.update(search=False, download=False, **VALIDATE, validate=True)
    assert FakeStep.calls == ["1abc", "1abc"]

    FakeStep.version = 2
    db.update(search=False, download=False, **VALIDATE, validate=True)
    assert FakeStep.calls == ["1abc", "1abc", "1abc"]
    assert db.status(["fake"]).row(0, named=True)["done"] == 1


def test_a_failed_rerun_after_a_revision_drops_the_old_result(setup, monkeypatch):
    """After a revision, a failing step no longer leaves the old revision's result in the README.

    Protects against a README showing numbers of a model that no longer exists
    (a failure never replaces a success, so the old result used to stay).
    Example: revision 1.0 validates, revision 1.1 makes the step fail; the
    summary then holds the error, not 1.0's value 42."""
    from tfvp.validate import registry as built_in
    monkeypatch.setitem(built_in.STEPS, "fake", Flaky)
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, download=True, validate=True, steps=["fake"], readme=False)
    rcsb.add("1abc", "2026-01-10", revision="2026-02-05", version="1.1")
    Flaky.fail = True
    db.update(end="2026-02-28", file_types=FILES, download=True, validate=True, steps=["fake"], readme=False)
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
    db.update("beginning", "2026-01-31", file_types=["cif"], validate=False, download=True)
    db.update(search=False, download=False, steps=["fake"], readme=False, validate=True)
    db.update(search=False, download=False, steps=["fake", "needs_pdb"], readme=False, validate=True)  # only the new step runs
    assert FakeStep.calls == ["1abc"] and NeedsPdbStep.calls == []
    assert db.store.validations("1abc")["needs_pdb"]["status"].startswith("no_input")

    db.update(end="2026-01-31", file_types=["cif", "pdb"], validate=False, download=True)  # the missing file arrives
    db.update(search=False, download=False, steps=["fake", "needs_pdb"], readme=False, validate=True)
    assert FakeStep.calls == ["1abc"] and NeedsPdbStep.calls == ["1abc"]


def test_an_added_file_type_is_validated_in_the_same_run(setup):
    """Files of a newly added type are validated in the same run that downloads them.

    Protects against needing a second run before new inputs are used. Example:
    adding ``"pdb"`` to the file types runs ``needs_pdb`` in that same
    ``update()``."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    kw = dict(download=True, validate=True, steps=["fake", "needs_pdb"], readme=False)
    db.update("beginning", "2026-01-31", file_types=["cif"], **kw)
    db.update(end="2026-01-31", file_types=["cif", "pdb"], **kw)
    assert NeedsPdbStep.calls == ["1abc"], NeedsPdbStep.calls


def test_an_added_file_type_reaches_steps_that_lacked_it_with_keep_files_false(setup):
    """A file type added later reaches the steps that lacked it, even with ``keep_files=False``.

    Protects against a step stuck on ``no_input`` forever because its inputs had
    been deleted. Example: ``needs_pdb`` had no ``.pdb``; adding ``"pdb"`` to the
    file types downloads it (and the deleted model again) and runs the step."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    kw = dict(keep_files=False, download=True, validate=True, steps=["fake", "needs_pdb"], readme=False)
    db.update("beginning", "2026-01-31", file_types=["cif"], **kw)
    assert db.store.validations("1abc")["needs_pdb"]["status"].startswith("no_input")
    db.update(end="2026-01-31", file_types=["cif", "pdb"], **kw)   # add the file type the step lacked
    # Was: pdb never downloaded, needs_pdb never run
    assert NeedsPdbStep.calls == ["1abc"], (NeedsPdbStep.calls, downloader.calls)


def test_update_deletes_inputs_and_keeps_results(setup):
    """With ``keep_files=False`` the downloaded inputs are deleted after validation; results stay.

    Protects against filling the disk with input files, and against downloading
    them again for steps that are done. Example: 4 files are deleted, the
    validation summary stays, and the next run downloads nothing."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-12")
    db = make()
    counts = db.update("beginning", "2026-01-31", file_types=FILES, keep_files=False, **VALIDATE, download=True, validate=True)
    assert counts["validated"] == 2 and counts["files_deleted"] == 4
    assert not (root / "q/1abc/1abc.cif").exists()
    assert (root / "q/1abc/validation/validation_summary.json").is_file()
    assert {r["status"] for r in db.store.files("1abc").values()} == {"deleted"}
    downloader.calls.clear()
    assert db.update(end="2026-01-31", file_types=FILES, keep_files=False, **VALIDATE, download=True, validate=True)["validated"] == 0
    assert downloader.calls == []


def test_delete_files_keeps_files_downloaded_earlier(setup):
    """``keep_files=False`` only deletes files that run itself downloaded.

    Protects against deleting files a user downloaded on purpose earlier.
    Example: 1abc's model from a previous run is still there after a
    ``keep_files=False`` validation."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    db.update(end="2026-01-31", file_types=FILES, keep_files=False, **VALIDATE, download=True, validate=True)
    assert (root / "q/1abc/1abc.cif").is_file()
    assert FakeStep.calls == ["1abc"]


def test_superseded_entries_are_kept_and_excluded(setup):
    """Entries replaced by newer ones are marked, kept with their files, and left out of the views.

    Protects against losing results that may have been cited, and against
    counting obsolete entries. Example: 2def supersedes 1abc; ``entries()`` lists
    only 2def, ``entries(include_superseded=True)`` shows 1abc → 2def, and 1abc's
    files stay."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    rcsb.add("2def", "2026-02-10")
    rcsb.replacements = {"1abc": "2def"}
    db.update(end="2026-02-28", file_types=FILES, validate=False, download=True)
    frame = db.entries(include_superseded=True)
    assert frame.filter(frame["id"] == "1abc")["superseded_by"].to_list() == ["2def"]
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
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    counts = db.update(search=False, download=False, steps=["fake", NeedsToolStep], readme=False, validate=True)
    assert counts["errors"] == 0 and "needs_tool" not in db.store.validations("1abc")
    assert capsys.readouterr().out.count("Skipping needs_tool: the tool is not installed") == 1
    status = {row["step"]: row for row in db.status(["fake", NeedsToolStep]).iter_rows(named=True)}
    assert status["needs_tool"]["to_do"] == 1 and "install it with X" in status["needs_tool"]["missing"]
    with pytest.raises(TypeError, match="ValidationStep subclass"):
        db.update(search=False, download=False, steps=[object], validate=True)


def test_an_unreadable_model_is_an_error_not_a_crash(tmp_path):
    """A step whose input check fails on an unreadable model records an error instead of raising.

    Protects against one corrupt file aborting the whole run (``run`` promises
    never to raise). Example: CheckMyMetal's check of a ``.cif`` that is not
    mmCIF returns ``error: ...``."""
    from tfvp.validate.base import Entry, find_structure_files
    from tfvp.validate.geometry.checkmymetal import CheckMyMetalStep
    (tmp_path / "1abc.cif").write_text("not a cif")
    entry = Entry("1abc", tmp_path, "X-RAY DIFFRACTION", files=find_structure_files(tmp_path))
    status = CheckMyMetalStep().run(entry)   # documented: "Never raises"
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
        db.update("beginning", "2026-01-31", file_types=["cif"], download=True, validate=True, steps=["fake"], readme=True)
    except Exception as exc:
        print("update raised", type(exc).__name__)
    summary = json.loads((root / "q/1abc/validation/validation_summary.json").read_text())
    assert db.store.validations("1abc") != {} , ("summary has", list(summary), "db has nothing")


def test_reindex_rebuilds_records_from_the_folders(setup, tmp_path):
    """``reindex`` rebuilds file and validation records from the entry folders.

    Protects against having to revalidate everything after the database was lost
    or rebuilt. Example: a fresh database over the same folders finds 2 files and
    1 result, and the next run has nothing to do."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    db.update(search=False, download=False, **VALIDATE, validate=True)
    db.close()

    fresh = Database(tmp_path / "fresh.sqlite", data_root=root,
                    queries={"q": tmp_path / "q.json"}, rcsb=lambda: rcsb, downloader=lambda connections: None,
                    **PLAIN)
    fresh.select("beginning", "2026-01-31")
    fresh.layout()
    assert fresh.reindex() == {"files": 2, "results": 1}
    assert fresh.store.validations("1abc")["fake"]["result"] == {"value": 42}
    assert fresh.update(search=False, download=False, **VALIDATE, validate=True)["up_to_date"] == 1
    assert FakeStep.calls == ["1abc"]  # nothing ran again


def test_reindex_keeps_the_step_version_of_each_result(setup, tmp_path):
    """``reindex`` records which step version made each result, so newer versions still rerun.

    Protects against a reindexed database treating old results as current.
    Example: results from version 1 are reindexed while the step is at version 2;
    the next validation run reruns the step."""
    from tfvp import Database
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, download=True, validate=True, steps=["fake"], readme=False)
    db.close()
    FakeStep.version = 2          # the step's results changed since
    fresh = Database(tmp_path / "fresh.sqlite", data_root=root, queries={"q": tmp_path / "q.json"},
                     rcsb=lambda: rcsb, downloader=lambda connections: None, attributes={}, layout="{query}/{entry}")
    fresh.select("beginning", "2026-01-31")
    fresh.layout()
    fresh.reindex()
    fresh.update(search=False, validate=True, steps=["fake"], readme=False)
    assert FakeStep.calls == ["1abc", "1abc"], FakeStep.calls
