"""Running steps in worker processes (``validate(workers=n)``), one step per call.

Each worker process gets its own copy of the step objects when it starts.
The scheduler (``tfvp.scheduler``) sends it one step of one entry at a
time with the entry's data (``EntryData``, its files and the results of
the steps it reads) and records the outcome it sends back; a worker never
opens the database. Steps that read the database (``db``) or share a
Docker container do not run here (see ``portable``).

A worker keeps the ``cache`` of the last few entries it ran steps of, so a
step reuses what an earlier step of the entry left there (``charts`` the
cctbx results of ``cablam`` and ``molprobity``) when both ran in the same
process; otherwise it computes them again, as every step must be able to.

Processes are started with ``spawn``, so a script that uses ``workers``
must guard its code with ``if __name__ == "__main__":``; notebooks need
nothing. Step classes must be importable: a class defined in a notebook
cell runs in the main process.
"""

from __future__ import annotations

import pickle
import threading
from collections import OrderedDict
from collections.abc import Mapping
from concurrent.futures import Future, ProcessPoolExecutor
from multiprocessing import get_context

from tfvp.validate.base import Validator
from tfvp.validate.runner import EntryData, compares, validate_step

_STEPS: dict[str, Validator] = {}
_CACHES: OrderedDict[str, dict] = OrderedDict()
#: Entries whose cache a worker keeps.
CACHED_ENTRIES = 8


def _start(steps: dict[str, Validator]) -> None:
    global _STEPS
    _STEPS = steps


def run_step(name: str, data: EntryData) -> tuple[str, dict | None]:
    """Run one step on one entry in a worker process: ``validate_step`` with the entry's cache there."""
    cache = _CACHES.pop(data.entry_id, None)
    _CACHES[data.entry_id] = cache = {} if cache is None else cache
    while len(_CACHES) > CACHED_ENTRIES:
        _CACHES.popitem(last=False)
    return validate_step(_STEPS[name], data, cache=cache)


def service(step: Validator):
    """The Docker container a step runs its tool in, if it uses one."""
    return getattr(step, "service", None) or step.options.get("service")


def portable(step: Validator) -> bool:
    """Whether a step can run in a worker process: it reads no database, shares no container and can be pickled."""
    if compares(step) or service(step) is not None:
        return False
    try:
        pickle.loads(pickle.dumps(step))
    except Exception:  # noqa: BLE001 - e.g. a class defined in a notebook
        return False
    return True


class AffinityPool:
    """Worker processes that send a step to the process holding its entry's cache when that one is free.

    The steps of an entry that share a folder (``validation/molprobity/``)
    also share cctbx results in the entry's ``cache`` (``charts`` reuses
    those of ``cablam`` and ``molprobity``), which only reaches a step run
    in the same process. ``submit`` prefers a free process that last ran a
    step of the same entry and folder, else any free one; it never waits
    for a busy one, so the preference costs nothing. The scheduler submits
    only while a process is free (its place's capacity is ``workers``).

    Args:
        steps: The step objects that can run in a worker (see ``portable``).
        workers: Number of processes.
    """

    def __init__(self, steps: Mapping[str, Validator], workers: int):
        self._steps = steps
        self._pools = [ProcessPoolExecutor(1, mp_context=get_context("spawn"), initializer=_start,
                                           initargs=(dict(steps),)) for _ in range(workers)]
        self._running: list[Future | None] = [None] * workers
        self._last: list[tuple | None] = [None] * workers
        self._lock = threading.Lock()

    def submit(self, fn, name: str, data: EntryData) -> Future:
        """Run ``fn(name, data)`` (``run_step``) in a free process, the one with the entry's cache if free."""
        key = (data.entry_id, self._steps[name].folder)
        with self._lock:
            free = [i for i, f in enumerate(self._running) if f is None or f.done()]
            if not free:
                free = list(range(len(self._pools)))  # not expected: queue on the least recent
            chosen = next((i for i in free if self._last[i] == key), free[0])
            future = self._pools[chosen].submit(fn, name, data)
            self._running[chosen], self._last[chosen] = future, key
        return future

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        for pool in self._pools:
            pool.shutdown(wait=wait, cancel_futures=cancel_futures)


def process_pool(steps: Mapping[str, Validator], workers: int) -> tuple[AffinityPool | None, set[str]]:
    """A pool of ``workers`` processes for the steps that can run there, and their names.

    Returns:
        ``(pool, names)``; no pool if no step can run in one.
    """
    portable_steps = {name: step for name, step in steps.items() if portable(step)}
    if not portable_steps:
        return None, set()
    return AffinityPool(portable_steps, workers), set(portable_steps)
