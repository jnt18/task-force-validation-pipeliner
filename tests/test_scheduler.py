"""The scheduler (``tfvp.scheduler``) on fake tasks: no database, files or steps."""

import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import pytest

from tfvp.scheduler import SKIPPED, Place, Scheduler, Task


def run(tasks, places=None, **kwargs):
    with ThreadPoolExecutor(8) as threads:
        places = places or {"threads": Place(threads, 8)}
        return [(t.key, value, error) for t, value, error in Scheduler(places, **kwargs).run(tasks)]


def task(key, group=0, *, after=(), seconds=0.0, place="threads", resources=(), log=None, fail=False):
    def work():
        if log is not None:
            log.append(("start", key, time.monotonic()))
        time.sleep(seconds)
        if log is not None:
            log.append(("end", key, time.monotonic()))
        if fail:
            raise RuntimeError(f"{key} failed")
        return key

    return Task(key, group, place, lambda: (work,), after=after, resources=resources)


def test_a_task_starts_after_the_tasks_it_waits_for_and_independent_ones_run_together():
    """Tasks wait only for what they name; the others run at the same time.

    Protects against an entry's steps running one after another when they do
    not depend on each other (what the pool is for), and against a step
    starting before its input. Example: b and c both take 0.2 s and wait for
    a; they overlap, and d, waiting for both, starts after both ended."""
    log = []
    tasks = [task("a", log=log, seconds=0.05), task("b", after=("a",), seconds=0.2, log=log),
             task("c", after=("a",), seconds=0.2, log=log), task("d", after=("b", "c"), log=log)]
    started = time.monotonic()
    outcomes = run(tasks)
    assert time.monotonic() - started < 0.4  # b and c overlapped
    times = {(kind, key): t for kind, key, t in log}
    assert times["start", "b"] >= times["end", "a"] and times["start", "c"] >= times["end", "a"]
    assert times["start", "d"] >= max(times["end", "b"], times["end", "c"])
    assert {key: value for key, value, _ in outcomes} == {"a": "a", "b": "b", "c": "c", "d": "d"}


def test_a_place_runs_at_most_its_capacity_and_a_resource_one_task():
    """A place's capacity and a resource bound how many tasks run at once.

    Protects against more processes than ``workers``, and against two steps
    of an entry writing one folder at once (whose cleanup after a failure
    would remove the other's files). Example: 6 tasks in a place of 2 never
    run more than 2 at once; 3 tasks sharing a folder never overlap."""
    active, most, lock = [0], [0], threading.Lock()

    def counting():
        with lock:
            active[0] += 1
            most[0] = max(most[0], active[0])
        time.sleep(0.03)
        with lock:
            active[0] -= 1

    with ThreadPoolExecutor(8) as threads:
        tasks = [Task(i, 0, "two", lambda: (counting,)) for i in range(6)]
        list(Scheduler({"two": Place(threads, 2)}).run(tasks))
        assert most[0] == 2
        most[0] = 0
        tasks = [Task(i, 0, "many", lambda: (counting,), resources=("1abc/molprobity",)) for i in range(3)]
        tasks += [Task(i + 3, 0, "many", lambda: (counting,)) for i in range(2)]  # no resource: alongside
        list(Scheduler({"many": Place(threads, 8)}).run(tasks))
        assert most[0] == 3  # one folder task and the two free ones


def test_groups_start_in_order_within_the_window():
    """Lower groups (earlier entries) start first, and at most ``window`` are in progress.

    Protects against downloading far ahead of validation (disk use with
    keep_files=False) and against entries finishing in random order.
    Example: with a window of 2, group 2 starts only after group 0 or 1 is
    done."""
    log = []
    tasks = [task(f"{g}{i}", g, seconds=0.02, log=log) for g in (2, 0, 1) for i in range(2)]
    run(tasks, window=2)
    starts = [key for kind, key, _ in log if kind == "start"]
    ends = {key: t for kind, key, t in log if kind == "end"}
    first_2 = min(t for kind, key, t in log if kind == "start" and key.startswith("2"))
    assert set(starts[:4]) == {"00", "01", "10", "11"}
    assert first_2 >= min(max(ends["00"], ends["01"]), max(ends["10"], ends["11"]))


def test_a_full_window_does_not_starve_a_group_in_progress():
    """A group in progress keeps going while an earlier group cannot start.

    Protects against a run stopping when the window is full and the first
    waiting entry's tasks have no room (all workers busy). Example: group 1
    is open with a task in the free place; group 0 waits for the busy one."""
    with ThreadPoolExecutor(4) as threads:
        places = {"busy": Place(threads, 1), "free": Place(threads, 1)}
        tasks = [Task("x", 5, "busy", lambda: (time.sleep, 0.05)),
                 Task("g0", 0, "busy", lambda: (time.sleep, 0.01)),
                 Task("g1a", 1, "free", lambda: (time.sleep, 0.01)),
                 Task("g1b", 1, "free", lambda: (time.sleep, 0.01), after=("g1a",))]
        assert {t.key for t, _, _ in Scheduler(places, window=2).run(tasks)} == {"x", "g0", "g1a", "g1b"}


def test_failures_and_skips_are_outcomes_and_the_tasks_after_them_still_start():
    """A task that raises or is skipped is reported; the run goes on.

    Protects against one failed download or step stopping a whole update.
    Example: a raises; b, after a, still runs (its prepare decides, as a
    step needing a failed step is no_input); c is skipped."""
    tasks = [task("a", fail=True), task("b", after=("a",)), Task("c", 0, "threads", lambda: None)]
    outcomes = {key: (value, error) for key, value, error in run(tasks)}
    assert str(outcomes["a"][1]) == "a failed" and outcomes["b"] == ("b", None) and outcomes["c"] == (SKIPPED, None)


def test_main_thread_tasks_run_in_the_callers_thread():
    """A place without an executor runs its tasks in the caller's thread.

    Protects against comparison steps, which read the database, running in
    another thread (SQLite connections belong to one). Example: the task
    sees the caller's thread."""
    seen = []
    tasks = [Task("m", 0, "main", lambda: (lambda: seen.append(threading.get_ident()),))]
    run(tasks, places={"main": Place(None)})
    assert seen == [threading.get_ident()]


def test_tasks_run_in_a_process_pool():
    """Tasks can run in processes: the function and arguments go there.

    Protects against the scheduler only working with threads. Example: pow
    runs in a worker process."""
    with ProcessPoolExecutor(2) as processes:
        tasks = [Task(i, 0, "processes", lambda i=i: (pow, i, 2)) for i in range(4)]
        assert sorted(v for _, v, _ in Scheduler({"processes": Place(processes, 2)}).run(tasks)) == [0, 1, 4, 9]


def test_a_circle_and_unknown_places_are_errors():
    """Tasks waiting for each other in a circle, or naming no known place, raise ValueError.

    Protects against a run hanging forever. Example: a after b after a."""
    with pytest.raises(ValueError, match="circle"):
        run([task("a", after=("b",)), task("b", after=("a",))])
    with pytest.raises(ValueError, match="Unknown places"):
        run([task("a", place="nowhere")])


def test_many_tasks_are_scheduled_quickly():
    """Scheduling 20,000 entries' worth of tasks takes seconds, not hours.

    Protects against the scheduler's own bookkeeping growing with the square
    of the number of tasks (an update can have 100,000s). Example: 20,000
    groups of 5 chained no-op tasks in a window of 8."""
    tasks = [Task((g, i), g, "main", lambda: (int,), after=((g, i - 1),) if i else ()) for g in range(20_000)
             for i in range(5)]
    started = time.monotonic()
    assert sum(1 for _ in Scheduler({"main": Place(None)}, window=8).run(tasks)) == 100_000
    assert time.monotonic() - started < 20
