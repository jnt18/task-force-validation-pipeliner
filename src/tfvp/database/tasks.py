"""The downloads and steps of a run as tasks for the scheduler (``tfvp.scheduler``).

``run_tasks`` turns what each entry needs (file types to download, steps
to run) into tasks:

==================================  ==========================  ==============================================
Task                                Place                       Waits for
==================================  ==========================  ==============================================
``("download", entry, file type)``  ``download``: threads       nothing
                                    (``connections``)
``("step", entry, step)``           ``processes``               the downloads of the file types it reads,
                                    (``workers > 1``),          the steps whose results it reads (and
                                    ``local`` (one thread),     ``after``); a step taking ``db``: every other
                                    ``docker`` or ``main``      step of the entry that takes no ``db``
==================================  ==========================  ==============================================

A step runs in the process pool if it can (``tfvp.validate.workers.portable``),
else in one thread of the main process; a step with a Docker container in
a thread that needs the container to itself; a step taking ``db``, which
reads the database, in the main thread. Steps of an entry that write the
same folder (``validation/molprobity/``) never run at the same time, so a
failed step's cleanup removes only its own files.

Outcomes are recorded in the main thread as they arrive: each download in
the ``download`` and ``file`` tables at once; an entry's steps, summary
and README when its last task is done. A step whose download failed is
skipped and runs on the next run (the entry is counted as waiting for
files).
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from functools import partial

from tqdm.auto import tqdm

from tfvp.database import files, validation
from tfvp.download.runner import Fetch, SharedDownloader, download_type
from tfvp.scheduler import SKIPPED, Place, Scheduler, Task
from tfvp.validate.base import status_text


@dataclass
class _Entry:
    """What a run knows about one entry while its tasks run."""

    entry: dict
    needed: dict
    left: int = 0
    data: object = None
    cache: dict = field(default_factory=dict)
    claims: dict = field(default_factory=dict)
    skip: object = None
    row: dict | None = None
    failed_downloads: set = field(default_factory=set)
    outcomes: list = field(default_factory=list)
    skipped: bool = False


def run_tasks(db, work: Sequence[tuple[dict, list[str], dict]], steps: dict, classes: dict, counts: dict, *,
              connections: int, workers: int, window: int, keep_files: bool) -> tuple[set[str], list[str]]:
    """Download and validate entries with the scheduler.

    Args:
        db: The database.
        work: ``(entry, file types to download, steps needed)`` per entry, in order.
        steps: The run's step objects (``_validator``), with ``readme`` if READMEs are written.
        classes: The step classes by name.
        counts: Counts to add to (``files``, ``validated``, ``errors``, ``files_deleted``).
        connections: Concurrent downloads.
        workers: Processes for the steps that can run in one (1: one thread here).
        window: Entries in progress at most.
        keep_files: ``False``: delete the files downloaded for an entry once it is done.

    Returns:
        The IDs of the entries validated, and those with a failed download.
    """
    from tfvp.validate.runner import compares, dependencies, file_kinds
    from tfvp.validate.workers import process_pool, service

    entries = {e["id"]: _Entry(e, needed) for e, _, needed in work}
    validated: set[str] = set()
    waiting: list[str] = []
    with ExitStack() as stack:
        needed_names = {name for _, _, needed in work for name in needed}
        processes, portable = (process_pool({n: steps[n] for n in needed_names}, workers)
                               if workers > 1 and needed_names else (None, set()))
        if processes is not None:
            stack.callback(processes.shutdown, cancel_futures=True)
        docker_steps = {name for name in needed_names if service(steps[name]) is not None}
        threads = stack.enter_context(ThreadPoolExecutor(max(connections, 1) + len(docker_steps) + 1,
                                                         thread_name_prefix="tfvp"))
        downloads = any(pending for _, pending, _ in work)
        shared = (stack.enter_context(SharedDownloader(lambda: db._downloader(connections=connections)))
                  if downloads else None)
        places = {"download": Place(threads, max(connections, 1)), "local": Place(threads, 1),
                  "docker": Place(threads, max(len(docker_steps), 1)), "main": Place(None)}
        if processes is not None:
            places["processes"] = Place(processes, workers)

        def place(name: str) -> str:
            step = steps[name]
            if compares(step):
                return "main"
            if name in docker_steps:
                return "docker"
            return "processes" if name in portable else "local"

        def prepare_download(state: _Entry, name: str):
            entry = state.entry
            if state.row is None:
                state.row, state.skip = files.row(entry), files.skip(db, entry)
            folder = db.data_root / entry["path"]
            fetch = Fetch(folder, get=shared.get, skip=state.skip, claims=state.claims, file_type=name)
            return download_type, db.file_types[name], state.row, fetch, folder

        def prepare_step(state: _Entry, name: str):
            from tfvp.database.context import StepContext
            from tfvp.download.filetypes import find_files
            from tfvp.validate.runner import validate_step

            step = steps[name]
            if state.failed_downloads & set(file_kinds(step)):
                state.skipped = True
                return None
            if state.data is None:
                state.data = validation.validation_data(db, steps, state.entry, state.needed)
            else:  # files downloaded since
                state.data.files = find_files(state.data.entry_dir, state.entry["id"], db.file_types)
            data = replace(state.data, results=dict(state.data.results), files=dict(state.data.files))
            where = place(name)
            if where == "processes":
                from tfvp.validate.workers import run_step

                return run_step, name, data
            db_context = StepContext(db) if where == "main" else None
            return (partial(validate_step, step, data, cache=state.cache, db=db_context),)

        tasks = []
        for group, (entry, pending, needed) in enumerate(work):
            state, eid = entries[entry["id"]], entry["id"]
            for name in pending:
                tasks.append(Task(("download", eid, name), group, "download",
                                  partial(prepare_download, state, name)))
            entry_dir = db.data_root / entry["path"]
            for name in needed:
                step = steps[name]
                after = [("download", eid, kind) for kind in file_kinds(step) if kind in pending]
                after += [("step", eid, other) for other in dependencies(step, needed)]
                if compares(step):  # after every step of the entry that does not compare too
                    after += [("step", eid, other) for other in needed if not compares(steps[other])]
                resources = []
                if "out_dir" in step.parameters():
                    resources.append(("folder", str(step.output_dir(entry_dir))))
                if name in docker_steps:
                    resources.append(("service", name))
                tasks.append(Task(("step", eid, name), group, place(name), partial(prepare_step, state, name),
                                  after=tuple(after), resources=tuple(resources)))
            state.left = len(pending) + len(needed)

        def finish(state: _Entry) -> None:
            entry = state.entry
            if state.outcomes:
                validation.write_entry_results(db, steps, entry, state.data, state.outcomes)
                validation.record_validation(db, entry, state.outcomes, classes)
                counts["validated"] += 1
                counts["errors"] += sum(status.startswith("error") for _, status, _ in state.outcomes)
                validated.add(entry["id"])
            if state.skipped:
                waiting.append(entry["id"])
            if not keep_files:
                counts["files_deleted"] += files.delete_transient(db, entry)
            state.data = state.cache = None  # free them: the run may have many entries

        with tqdm(total=len(work), desc="Updating", unit="entry") as progress:
            scheduler = Scheduler(places, window=window)
            for task, value, error in scheduler.run(tasks):
                kind, eid, name = task.key
                state = entries[eid]
                if kind == "download":
                    outcome = value if error is None else {"status": "error", "reason": f"{error}"[:500],
                                                           "result": [], "fetched": []}
                    for result in files.record_downloads(db, state.entry, {name: outcome}, transient=not keep_files):
                        counts["files"][result["status"]] += 1
                    if outcome["status"] == "error":
                        state.failed_downloads.add(name)
                elif value is not SKIPPED:
                    outcome = value if error is None else {"status": "error", "reason": f"worker failed: {error}"[:500],
                                                           "result": None}
                    state.outcomes.append((name, status_text(outcome), outcome["result"]))
                    if outcome["status"] == "done":
                        state.data.results[name] = outcome["result"]
                state.left -= 1
                if not state.left:
                    finish(state)
                    progress.update()
    return validated, waiting
