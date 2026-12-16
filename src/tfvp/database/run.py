"""The stages ``search``, ``download`` and ``validate``, and ``update``, which runs them together."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from datetime import date

from tqdm.auto import tqdm

from tfvp.database import files, validation
from tfvp.database import search as search_stage
from tfvp.database.definition import NO_OPTIONS
from tfvp.database.search import _date_text
from tfvp.database.tasks import run_tasks
from tfvp.download.filetypes import FILE_TYPES


def search(db, start: str | date = "last_update", end: str | date = "today",
           queries: Sequence[str] | str = "all") -> list[str]:
    """``Database.search``."""
    run_id = db.store.start_run("search", _date_text(start), _date_text(end))
    counts, found = run_search(db, start, end, queries)
    db.store.finish_run(run_id, counts)
    return found


def download(db, file_types: Sequence[str] = FILE_TYPES, entries: Sequence[str] | str = "all",
             connections: int = 20) -> dict:
    """``Database.download``."""
    db.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
    run_id = db.store.start_run("download", None, None)
    counts: dict = {}
    download_and_validate(db, counts, entries, file_types, {}, NO_OPTIONS, download=True, validate=False,
                                keep_files=True, readme=False, connections=connections, prefetch=2,
                                force=False, retry_failed=False, window=max(connections, 1))
    db.store.finish_run(run_id, counts)
    return {"files": counts.get("files", {"ok": 0, "unavailable": 0, "error": 0})}


def validate(db, steps: Sequence, entries: Sequence[str] | str = "all",
             step_options: Mapping[str, dict] = NO_OPTIONS, readme: bool = True, force: bool = False,
             retry_failed: bool = False, workers: int = 1) -> dict:
    """``Database.validate``."""
    classes = steps_to_run(db, steps)
    run_id = db.store.start_run("validate", None, None)
    counts: dict = {}
    validated = download_and_validate(db, counts, entries, (), classes, step_options, download=False,
                                            validate=True, keep_files=True, readme=readme, connections=0,
                                            prefetch=workers, force=force, retry_failed=retry_failed,
                                            workers=workers)
    if readme and validated:
        counts["protein_folders"] = update_protein_folders(db, validated)
    db.store.finish_run(run_id, counts)
    return counts


def update(db, steps: Sequence = (), start: str | date = "last_update", end: str | date = "today",
           queries: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
           file_types: Sequence[str] | None = None, step_options: Mapping[str, dict] = NO_OPTIONS,
           keep_files: bool = True, readme: bool = True, connections: int = 20, prefetch: int = 2,
           force: bool = False, retry_failed: bool = False, workers: int = 1) -> dict:
    """``Database.update``."""
    if not steps and file_types is None:
        raise ValueError("Name the validation steps to run (steps=...), or the file_types to download; "
                         "tfvp.steps.describe() lists the steps. To only search, use db.search().")
    if not steps and not keep_files:
        raise ValueError("keep_files=False without steps would delete what it downloads")
    classes = steps_to_run(db, steps) if steps else {}
    if file_types is None:
        file_types = needed_file_types(db, classes)
    run_id = db.store.start_run("update", _date_text(start), _date_text(end))
    counts, _ = run_search(db, start, end, queries)
    validated = download_and_validate(db, counts, entries, file_types, classes, step_options, download=True,
                                            validate=bool(classes), keep_files=keep_files, readme=readme,
                                            connections=connections, prefetch=prefetch,
                                            force=force, retry_failed=retry_failed, workers=workers)
    if readme and validated:
        counts["protein_folders"] = update_protein_folders(db, validated)
    db.store.finish_run(run_id, counts)
    return counts


def write_readmes(db, entries: Sequence[str] | str = "all") -> dict:
    """``Database.write_readmes``."""
    db.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
    counts = {"readmes": write_entry_readmes(db, entries, {}, skip=set())}
    counts["protein_folders"] = update_protein_folders(db, None)
    return counts


def run_search(db, start, end, queries) -> tuple[dict, list[str]]:
    """Counts of the search stages, and the IDs of the entries found."""
    selected = db.select(start, end, queries)
    found = selected.pop("entry_ids")
    return {"select": selected, "attributes": db.fetch_attributes(), "moved": db.layout()}, found


def steps_to_run(db, steps: Sequence) -> dict:
    """The step classes to run, after checking there are some and a data root."""
    if not steps:
        raise ValueError("Name the validation steps to run, e.g. steps=tfvp.steps.PHENIX or "
                         "steps=['phenix_molprobity', 'em_map_fit']; tfvp.steps.describe() lists every step, and "
                         "tfvp.steps has lists of them by kind (DATA, FIT, GEOMETRY, COMPARISONS) and by "
                         "software (LICENSED, PHENIX, CCPEM, CCP4, OPEN_SOURCE)")
    db.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
    return validation.runnable(db, validation.resolve_steps(steps))


def needed_file_types(db, classes: dict) -> tuple[str, ...]:
    """The file types the steps read (their ``<kind>_path`` parameters), in the database's order."""
    from tfvp.validate.runner import file_kinds

    wanted = set()
    for cls in classes.values():
        tool = db.tools.get(getattr(cls, "package", ""))
        step = cls(tool=tool) if getattr(cls, "package", "") else cls()
        wanted.update(file_kinds(step))
    return tuple(kind for kind in db.file_types if kind in wanted)


def download_and_validate(db, counts: dict, entries, file_types, classes: dict, step_options, download: bool,
                           validate: bool, keep_files: bool, readme: bool, connections: int, prefetch: int,
                           force: bool, retry_failed: bool, workers: int = 1,
                           window: int | None = None) -> set[str]:
    """The per-entry part of ``update``; adds to ``counts`` and returns the IDs validated."""
    if download:
        counts["files"] = {"ok": 0, "unavailable": 0, "error": 0}
    counts.update(validated=0, errors=0, up_to_date=0, waiting_for_files=0, files_deleted=0)

    work, unplaced, validated = [], [], set()
    for entry in search_stage.chosen_entries(db, entries):
        if not entry["path"]:  # found by a search that was interrupted before folders were assigned
            unplaced.append(entry["id"])
            continue
        needed = validation.needed_steps(db, entry, classes, force, retry_failed) if validate else {}
        pending: list[str] = []
        if download and entry["origin"] != "local":  # local files are not at RCSB
            # deleted inputs only come back (refetch_deleted) for an entry that needs a step
            pending = files.pending_files(db, entry, file_types, refetch_deleted=bool(needed))
            if validate and pending and not needed:
                # New files are coming (e.g. a file type was added): steps that lacked input run on
                # them in this run, with inputs deleted by keep_files=False fetched again.
                needed = {name: True for name, record in db.store.validations(entry["id"]).items()
                          if name in classes and record["status"].startswith(("no_input", "not_applicable"))}
                if needed:
                    pending = files.pending_files(db, entry, file_types, refetch_deleted=True)
        elif needed:
            files.adopt_files(db, entry, list(db.file_types))
        if needed or pending:
            work.append((entry, pending, needed))
        else:
            counts["up_to_date"] += 1

    # an entry validated on files downloaded earlier: only if those downloads finished
    unready = {entry["id"] for entry, pending, needed in work
               if needed and not pending and not files.files_ready(db, entry)}
    waiting = [entry["id"] for entry, _, _ in work if entry["id"] in unready]
    work = [item for item in work if item[0]["id"] not in unready]
    if window is None:
        window = workers + prefetch
    with ExitStack() as stack:
        steps = (validation.validator(db, classes, stack, step_options, readme)
                 if any(needed for _, _, needed in work) else {})
        done, failed = run_tasks(db, work, steps, classes, counts, connections=connections, workers=workers,
                                 window=window, keep_files=keep_files)
        validated.update(done)
        waiting += failed
        if steps:
            validation.finish_steps(db, steps, classes)
    counts["waiting_for_files"] = len(waiting)
    if unplaced:
        counts["without_folder"] = len(unplaced)
        print(f"{len(unplaced)} entries have no folder yet; run db.search() to finish their search.")
    if waiting:
        shown = ", ".join(waiting[:10]) + (", ..." if len(waiting) > 10 else "")
        hint = "their downloads failed; run again to retry" if download else "download them first (db.download)"
        print(f"{len(waiting)} entries have no finished downloads ({shown}); {hint}.")
    return validated


def update_protein_folders(db, entry_ids: set[str] | None) -> int:
    """Rewrite the protein folders of these entries (``None``: all); 0 if the layout has none."""
    from tfvp.database.protein_folders import folder_template

    if "protein" not in db.attributes:
        return 0
    try:
        folder_template(db.layout_template, "protein")
    except ValueError:
        return 0
    folders = "all" if entry_ids is None else [
        folder for folder, found in db.protein_folders().items() if any(e["id"] in entry_ids for e in found)]
    return len(db.write_protein_folders(folders=folders))


def write_entry_readmes(db, entries, classes: dict, skip: set[str]) -> int:
    """Rewrite the README of every entry with a folder, except ``skip``; returns how many."""
    from tfvp.database.readme import Readme
    from tfvp.validate.registry import STEPS

    writer = Readme(step_classes={**STEPS, **classes})
    rows = [e for e in search_stage.chosen_entries(db, entries) if e["id"] not in skip]
    return sum(writer.write(db, entry) is not None for entry in tqdm(rows, desc="README", unit="entry"))
