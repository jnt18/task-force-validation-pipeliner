"""Validating several entries at once, in worker processes (``validate(workers=n)``).

Each worker process gets its own copy of the step objects when it starts
and runs the steps of one entry at a time (``tfvp.validate.runner.validate_entry``).
It never opens the database: the main process sends it the entry's data
(``EntryData``) and records the outcomes it sends back. Steps that read the
database (``db``) or share a Docker container run in the main process.

Processes are started with ``spawn``, so a script that uses ``workers``
must guard its code with ``if __name__ == "__main__":``; notebooks need
nothing. Step classes must be importable: a class defined in a notebook
cell runs in the main process.
"""

from __future__ import annotations

import pickle
from collections.abc import Mapping
from concurrent.futures import Future, ProcessPoolExecutor
from multiprocessing import get_context

from tfvp.validate.base import ValidationStep
from tfvp.validate.runner import EntryData, compares, validate_entry

_STEPS: dict[str, ValidationStep] = {}


def _start(steps: dict[str, ValidationStep]) -> None:
    global _STEPS
    _STEPS = steps


def _run(names: list[str], data: EntryData) -> tuple[list[tuple], dict[str, dict]]:
    outcomes = validate_entry({name: _STEPS[name] for name in names}, data)
    return outcomes, data.results


def portable(step: ValidationStep) -> bool:
    """Whether a step can run in a worker process: it reads no database, shares no container and can be pickled."""
    if compares(step) or getattr(step, "service", None) is not None or step.options.get("service") is not None:
        return False
    try:
        pickle.loads(pickle.dumps(step))
    except Exception:  # noqa: BLE001 - e.g. a class defined in a notebook
        return False
    return True


class Workers:
    """A pool of worker processes for the steps that can run there.

    Args:
        steps: The run's step objects by name.
        workers: Number of processes.
    """

    def __init__(self, steps: Mapping[str, ValidationStep], workers: int):
        self.portable = {name: step for name, step in steps.items() if portable(step)}
        self.pool = ProcessPoolExecutor(workers, mp_context=get_context("spawn"), initializer=_start,
                                        initargs=(self.portable,)) if self.portable else None

    def submit(self, names: list[str], data: EntryData) -> Future:
        """Run steps of an entry in a worker; the future gives ``(outcomes, results)``."""
        if self.pool is None or not names:
            future: Future = Future()
            future.set_result(([], {}))
            return future
        return self.pool.submit(_run, names, data)

    def close(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)
