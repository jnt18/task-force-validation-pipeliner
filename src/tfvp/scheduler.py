"""Running tasks that wait for each other, in pools: the downloads and steps of ``update``.

A ``Task`` says what it waits for (``after``), where it runs (``place``:
a pool of threads or processes, or the main thread) and what it must have
to itself while it runs (``resources``, e.g. an entry's output folder or a
Docker container). ``Scheduler.run`` starts every task whose tasks
``after`` are done, while its place has room and its resources are free,
oldest ``group`` (entry) first, and yields each outcome in the main
thread as it arrives. It knows nothing about entries, files or steps:
``tfvp.database.run`` builds the tasks (see ``docs/design/task_pool.md``).

Example::

    tasks = [Task("a", group=0, place="threads", prepare=lambda: (sum, [1, 2])),
             Task("b", group=0, place="threads", prepare=lambda: (print, "a is done"), after=("a",))]
    with ThreadPoolExecutor(4) as threads:
        for task, value, error in Scheduler({"threads": Place(threads, 4)}).run(tasks):
            ...
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from concurrent.futures import FIRST_COMPLETED, Executor, Future, wait
from dataclasses import dataclass, field
from itertools import islice

#: The value a task yields when its ``prepare`` returned ``None``: it did not run.
SKIPPED = object()


@dataclass(eq=False)
class Task:
    """One unit of work.

    Args:
        key: Its name among the run's tasks, used by other tasks' ``after``.
        group: Tasks of a lower group start first; a group is one entry, and
            ``Scheduler(window=...)`` limits how many are in progress.
        place: The ``Place`` it runs in.
        prepare: Called in the main thread when the task is ready to start:
            returns ``(function, *arguments)`` to run in the place, or ``None``
            to skip the task (it yields ``SKIPPED``). For a process pool the
            function and arguments must be picklable.
        after: Keys of the tasks that must be done first, whatever their
            outcome; keys that are not in the run are ignored.
        resources: Names of what the task needs to itself while it runs;
            each has room for one task unless ``Scheduler(capacities=...)``
            gives more.
    """

    key: Hashable
    group: int
    place: str
    prepare: Callable[[], tuple | None]
    after: tuple = ()
    resources: tuple = ()


@dataclass
class Place:
    """Where tasks run: an executor (``None``: the main thread, one task at a time) and how many tasks at once."""

    executor: Executor | None
    capacity: int = 1


@dataclass
class Scheduler:
    """Runs tasks in dependency order in their places.

    Args:
        places: Places by name.
        window: At most this many groups in progress (started, not all done);
            ``None``: no limit.
        capacities: How many tasks each resource takes at once (default 1).
    """

    places: Mapping[str, Place]
    window: int | None = None
    capacities: Mapping[Hashable, int] = field(default_factory=dict)

    def run(self, tasks: Iterable[Task]) -> Iterator[tuple[Task, object, BaseException | None]]:
        """Run the tasks; yield ``(task, value, error)`` for each in the main thread as it ends.

        ``value`` is what the task's function returned, or ``SKIPPED``;
        ``error`` the exception it raised (then ``value`` is ``None``). A
        failed task does not stop the run: the tasks after it still start,
        and their ``prepare`` decides what to do.

        Raises:
            ValueError: If a task names an unknown place, keys repeat, or
                tasks wait for each other in a circle.
        """
        tasks = list(tasks)
        keys = {t.key for t in tasks}
        if len(keys) != len(tasks):
            raise ValueError("Task keys must be unique")
        unknown = {t.place for t in tasks} - set(self.places)
        if unknown:
            raise ValueError(f"Unknown places {sorted(unknown)}; there are {sorted(self.places)}")
        waits_for = {t.key: len({k for k in t.after if k in keys and k != t.key}) for t in tasks}
        dependents: dict[Hashable, list[Hashable]] = {}
        for task in tasks:
            for key in {k for k in task.after if k in keys and k != task.key}:
                dependents.setdefault(key, []).append(task.key)
        todo: dict[int, list[Task]] = {}  # by group, lowest first; the given order within a group
        for task in sorted(tasks, key=lambda t: t.group):
            todo.setdefault(task.group, []).append(task)
        left = {group: len(group_tasks) for group, group_tasks in todo.items()}
        running: dict[Future, Task] = {}
        busy = {name: 0 for name in self.places}
        used: dict[Hashable, int] = {}
        open_groups: set[int] = set()

        def can_start(task: Task) -> bool:
            return (not waits_for[task.key] and busy[task.place] < self.places[task.place].capacity
                    and all(used.get(r, 0) < self.capacities.get(r, 1) for r in task.resources))

        def take(task: Task) -> None:
            todo[task.group].remove(task)
            if not todo[task.group]:
                del todo[task.group]
            open_groups.add(task.group)
            busy[task.place] += 1
            for resource in task.resources:
                used[resource] = used.get(resource, 0) + 1

        def ended(task: Task) -> None:
            busy[task.place] -= 1
            for resource in task.resources:
                used[resource] -= 1
            for key in dependents.get(task.key, ()):
                waits_for[key] -= 1
            left[task.group] -= 1
            if not left[task.group]:
                open_groups.discard(task.group)

        def next_outcome():
            """Start what can start; the outcome of a task that ended at once (main thread, skipped), if one did."""
            # the groups in progress first, then new ones in order, as many as the window has room for
            room = None if self.window is None else self.window - len(open_groups)
            new = (g for g in todo if g not in open_groups)
            groups = [*sorted(g for g in open_groups if g in todo), *(new if room is None else islice(new, max(room, 0)))]
            for group in groups:
                for task in list(todo.get(group, ())):
                    if all(busy[n] >= p.capacity for n, p in self.places.items()):
                        return None
                    if not can_start(task):
                        continue
                    take(task)
                    call = task.prepare()
                    if call is None:
                        ended(task)
                        return task, SKIPPED, None
                    executor = self.places[task.place].executor
                    if executor is None:  # the main thread: run it now
                        try:
                            outcome = task, call[0](*call[1:]), None
                        except Exception as exc:  # noqa: BLE001 - reported to the caller
                            outcome = task, None, exc
                        ended(task)
                        return outcome
                    try:
                        running[executor.submit(*call)] = task
                    except Exception as exc:  # noqa: BLE001 - e.g. a broken process pool
                        ended(task)
                        return task, None, exc
            return None

        while todo or running:
            outcome = next_outcome()
            if outcome is not None:
                yield outcome
                continue
            if not running:
                raise ValueError(f"Tasks wait for each other in a circle: "
                                 f"{sorted(str(t.key) for ts in todo.values() for t in ts)[:10]}")
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in sorted(done, key=lambda f: running[f].group):
                task = running.pop(future)
                ended(task)
                error = future.exception()
                yield task, (None if error else future.result()), error
