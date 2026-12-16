"""The task pool in a database run: an entry's steps as tasks (``tfvp.database.tasks``)."""

import pytest


def _results(db, entry_id):
    return {name: record["result"] for name, record in db.store.validations(entry_id).items()}


def _overlap(a, b):
    return a["start"] < b["end"] and b["start"] < a["end"]


@pytest.fixture
def three_entries(setup):
    for entry_id in ("1abc", "2def", "3ghi"):
        setup[1].add(entry_id, "2026-01-10")
    return setup


def test_independent_steps_of_one_entry_run_at_the_same_time(setup):
    """With workers, an entry's steps that do not depend on each other run in parallel; a step reading both waits.

    Protects against an entry's steps running one after another (the time
    of all of them instead of the longest), and against a step starting
    before the steps whose results it reads. Example: slow_a and slow_b of
    one entry overlap in two processes; after_both starts after both ended
    and gets their results."""
    from fakes import AfterBoth, SlowA, SlowB

    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.update(steps=[SlowA, SlowB, AfterBoth], start="beginning", end="2026-01-31", workers=2,
                       readme=False)
    assert counts["validated"] == 1 and counts["errors"] == 0
    results = _results(db, "1abc")
    assert _overlap(results["slow_a"], results["slow_b"])
    assert results["slow_a"]["pid"] != results["slow_b"]["pid"]
    assert results["after_both"]["start"] >= max(results["slow_a"]["end"], results["slow_b"]["end"])


def test_a_container_step_does_not_hold_up_the_workers(three_entries):
    """A step in a Docker container runs beside the worker processes, not in place of them.

    Protects against the main process running the container steps of one
    entry while the workers wait for new entries (each update's speed then
    being the container steps'). Example: while one entry's in_container
    step runs (1 s), the workers run slow_a of other entries; the container
    steps never overlap each other (one container)."""
    from fakes import InContainer, SlowA

    make, _, _, _ = three_entries
    db = make()
    db.update(steps=[InContainer, SlowA], start="beginning", end="2026-01-31", workers=2, readme=False)
    results = {e: _results(db, e) for e in ("1abc", "2def", "3ghi")}
    container = [r["in_container"] for r in results.values()]
    workers = [r["slow_a"] for r in results.values()]
    assert any(_overlap(c, w) for c in container for w in workers)
    assert not any(_overlap(a, b) for i, a in enumerate(container) for b in container[i + 1:])


def test_steps_writing_one_folder_never_run_together(setup):
    """Steps of an entry sharing an output folder run one at a time, even with workers.

    Protects against a failed step's cleanup (removing the files new in its
    folder) deleting another step's output, as the geometry steps share
    validation/molprobity/. Example: shared_a and shared_b of one entry do
    not overlap with two workers."""
    from fakes import SharedFolderA, SharedFolderB

    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(steps=[SharedFolderA, SharedFolderB], start="beginning", end="2026-01-31", file_types=["cif"],
              workers=2, readme=False)
    results = _results(db, "1abc")
    assert not _overlap(results["shared_a"], results["shared_b"])


def test_a_failed_download_holds_back_only_the_steps_reading_it(setup):
    """A step whose input failed to download waits for the next run; the entry's other steps run now.

    Protects against a step recording no_input for a file that exists (it
    only failed to download), and against one failed file holding back
    every step of the entry. Example: the pdb download fails: needs_pdb is
    not run and the entry counts as waiting; fake (reading the cif) runs.
    The next run downloads the pdb and runs needs_pdb."""
    make, rcsb, downloader, _ = setup
    rcsb.add("1abc", "2026-01-10")
    downloader.fail.add("1abc.pdb")
    db = make()
    counts = db.update(steps=["fake", "needs_pdb"], start="beginning", end="2026-01-31", readme=False)
    assert counts["waiting_for_files"] == 1 and set(db.store.validations("1abc")) == {"fake"}
    downloader.fail.clear()
    counts = db.update(steps=["fake", "needs_pdb"], start="beginning", end="2026-01-31", readme=False)
    assert counts["waiting_for_files"] == 0 and db.store.validations("1abc")["needs_pdb"]["status"] == "done"


def test_steps_comparing_entries_run_after_the_others_in_the_main_process(setup):
    """Several steps taking ``db`` run after the entry's other steps, in the main process.

    Protects against two comparison steps (sequence and rmsd) waiting for
    each other forever, and against one reading the database from another
    thread or process. Example: compares_a and compares_b both run after
    slow_b, in this process's main thread."""
    import os
    import threading

    from fakes import ComparesA, ComparesB, SlowA, SlowB

    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    counts = db.update(steps=[SlowA, SlowB, ComparesA, ComparesB], start="beginning", end="2026-01-31",
                       workers=2, readme=False)
    assert counts["errors"] == 0
    results = _results(db, "1abc")
    for name in ("compares_a", "compares_b"):
        assert results[name]["pid"] == os.getpid() and results[name]["thread"] == threading.get_ident()
        assert results[name]["start"] >= max(results["slow_a"]["end"], results["slow_b"]["end"])


def test_steps_sharing_a_folder_run_in_the_process_holding_the_entrys_cache(setup):
    """Steps of an entry that share a folder run in the same worker process, so they share its cache.

    Protects against charts computing again what cablam and molprobity left
    in the entry's cache (80 s instead of 2 s on a cryo-EM entry) because it
    ran in another worker process. Example: shared_a and shared_b of one
    entry run in the same process, while slow_b runs in another."""
    from fakes import SharedFolderA, SharedFolderB, SlowB

    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(steps=[SharedFolderA, SharedFolderB, SlowB], start="beginning", end="2026-01-31", workers=2,
              readme=False)
    results = _results(db, "1abc")
    assert results["shared_a"]["pid"] == results["shared_b"]["pid"]
