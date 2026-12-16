"""``Validator``, the base class of every validation step, and its helpers.

A step is a description (``name``, ``version``, ``metrics``) and one method,
``run``, whose parameters are everything the step reads::

    class Xtriage(Validator):
        name = "xtriage"

        def run(self, entry_id: str, method: str, mtz_path: Path, out_dir: Path) -> dict:
            ...
            return {"completeness": 98.1}

so a step can be called on its own files, without a database::

    Xtriage().run(entry_id="5rvt", method="X-RAY DIFFRACTION",
                      mtz_path=Path("5rvt.mtz"), out_dir=Path("tmp"))

The parameter names say where the database takes the values from (see
``tfvp.validate.runner``, which calls steps for ``validate``/``update``):
``entry_id``, ``method``, ``<kind>_path``/``<kind>_paths`` for files,
``out_dir``, ``entry_dir``, another step's name (its result), a column of
``Database.entries()`` (``title``, ``queries``, an attribute, ...), ``cache``
and ``db``.

The original pipeline was a set of shell scripts (``utils/validate_pipline``)
that each looped over the repository. New compared with the original: each
step's findings are stored in the entry's
``validation/validation_summary.json``, which the README renders. A later
failure never replaces an earlier success, so re-running steps never loses
results.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable, Mapping
import inspect
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any

from tfvp.methods import DIFFRACTION_METHODS, EM_METHOD

logger = logging.getLogger(__name__)

SUMMARY_NAME = "validation_summary.json"
# Status prefixes that mean a step produced no usable results.
UNSUCCESSFUL = ("error", "no_input", "not_applicable")


@dataclass(frozen=True)
class Metric:
    """A number a step reports, as stored in the database's ``metric`` table.

    Attributes:
        description: What the number is, e.g. ``"Clashscore"``.
        better: ``"lower"``, ``"higher"`` or ``None`` (neither).
        unit: Unit, e.g. ``"%"`` or ``"Å"``; empty if none.
        extract: Function computing the number from the step's ``run``
            result; default: the result's value under the metric's name.
    """

    description: str
    better: str | None = None
    unit: str = ""
    extract: Callable[[dict], Any] | None = None

    def value(self, name: str, result: dict | None) -> float | None:
        """The number from a step result.

        Args:
            name: The metric's name (its key in ``Validator.metrics``).
            result: The step's ``run`` result.

        Returns:
            The value as a float, or ``None`` if the result has none.
        """
        if not result:
            return None
        try:
            value = self.extract(result) if self.extract else result.get(name)
            return None if value is None or isinstance(value, bool) else float(value)
        except (TypeError, ValueError, KeyError, IndexError, AttributeError):  # a result without the number
            return None


NO_METRICS: Mapping[str, Metric] = MappingProxyType({})


def packages_missing(*modules: str, extra: str = "validate") -> str | None:
    """Why a step's Python packages cannot be imported, if they cannot.

    Args:
        *modules: Top-level modules the step imports, e.g. ``"mmtbx"``.
        extra: The tfvp extra that installs them.

    Returns:
        A reason naming the missing modules and how to install them, or ``None``.
    """
    from importlib.util import find_spec

    missing = [module for module in modules if find_spec(module) is None]
    if not missing:
        return None
    return f"{', '.join(missing)} not installed; install tfvp with pip install 'tfvp[{extra}]'"


def cctbx_missing() -> str | None:
    """Why cctbx cannot be used, if it cannot (see ``packages_missing``)."""
    return packages_missing("mmtbx", "iotbx", "libtbx")


def chem_data_missing() -> str | None:
    """Why cctbx's ``chem_data`` reference data cannot be used, if it cannot.

    Returns:
        A reason, or ``None`` if the monomer library, Ramachandran/rotamer
        and CaBLAM data are installed, with the rotamer/Ramachandran caches
        built and up to date.
    """
    reason = cctbx_missing()
    if reason:
        return reason
    import libtbx.load_env  # noqa: F401 - sets up libtbx.env
    import libtbx

    for part in ("geostd", "mon_lib", "rotarama_data", "cablam_data"):
        if not libtbx.env.find_in_repositories(relative_path=f"chem_data/{part}", optional=True):
            return f"cctbx's chem_data ({part}) is not installed; run tfvp.install_chem_data()"
    return _rotarama_cache_missing()


def _rotarama_cache_missing() -> str | None:
    """Why the pickled rotamer/Ramachandran tables cannot be used, if they cannot (the check cctbx makes)."""
    import os

    from mmtbx.rotamer.rotamer_eval import find_rotarama_data_dir, open_rotarama_dlite

    folder = find_rotarama_data_dir()
    if os.path.exists(os.path.join(folder, "NO_UPDATE")):
        return None
    database = open_rotarama_dlite(rotarama_data_dir=folder)
    tables = [f for f in os.listdir(folder) if f.startswith(("rota8000-", "rama8000-")) and f.endswith(".data")]
    for data in sorted(tables):
        pickle = data[:-len(".data")] + ".pickle"
        stale = database.pair_info(source_path=data, target_path=pickle, path_prefix=folder).needs_update
        if stale or not os.path.exists(os.path.join(folder, pickle)):
            return ("cctbx's rotamer and Ramachandran caches (chem_data/rotarama_data/*.pickle) are missing or "
                    "out of date; run tfvp.install_chem_data() to build them")
    return None


def succeeded(status: str) -> bool:
    """Whether a step status string means the step produced results.

    Args:
        status: Status returned by ``Validator.run``.

    Returns:
        False for ``error``, ``no_input`` and ``not_applicable`` statuses.
    """
    return not str(status).startswith(UNSUCCESSFUL)


def status_text(outcome: dict) -> str:
    """An outcome's status and reason in one string, as the database stores it.

    ``validate_step`` and ``download_type`` return ``{"status", "reason",
    "result"}``; this joins the first two: ``"not_applicable: no map"``, or
    ``"done"`` when there is no reason.
    """
    return f"{outcome['status']}: {outcome['reason']}" if outcome.get("reason") else outcome["status"]


def experiment_methods(method: str | None) -> set[str]:
    """An entry's experimental methods, upper case (RCSB joins several with ``"; "``).

    Args:
        method: The entry's ``method`` column, e.g. ``"X-RAY DIFFRACTION"``.

    Returns:
        The set of methods; empty for ``None``.
    """
    if not isinstance(method, str):
        return set()
    return {m.strip().upper() for m in method.replace(",", ";").split(";") if m.strip()}


def is_em(method: str | None) -> bool:
    """Whether the method is (or includes) cryo-EM."""
    return EM_METHOD in experiment_methods(method)


def is_diffraction(method: str | None) -> bool:
    """Whether the method has diffraction data: X-ray, neutron, electron crystallography (MicroED), fibre."""
    return bool(experiment_methods(method) & set(DIFFRACTION_METHODS))


def load_summary(entry_dir) -> dict[str, dict]:
    """The step records in an entry's ``validation/validation_summary.json``.

    Args:
        entry_dir: The entry folder.

    Returns:
        ``{step_name: {"status", "data", "version", "updated"}}``; empty if none.
    """
    path = Path(entry_dir) / "validation" / SUMMARY_NAME
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("Unreadable %s (%s); starting afresh", path, exc)
        return {}


def write_summary(entry_dir, records: Mapping[str, dict], forget=()) -> None:
    """Store step outcomes in an entry's ``validation_summary.json``.

    A failure never replaces an earlier success of the same step.

    Args:
        entry_dir: The entry folder.
        records: ``{step_name: {"status", "data", "version"}}``.
        forget: Step names whose earlier records are dropped first (results
            of an earlier model, which a failure must not leave behind).
    """
    store = {k: v for k, v in load_summary(entry_dir).items() if k not in set(forget)}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for name, record in records.items():
        previous = store.get(name)
        if not succeeded(record["status"]) and previous and succeeded(previous.get("status", "")):
            continue
        store[name] = {"status": record["status"], "data": record.get("data") or {},
                       "version": record.get("version"), "updated": now}
    validation_dir = Path(entry_dir) / "validation"
    validation_dir.mkdir(parents=True, exist_ok=True)
    temporary = validation_dir / (SUMMARY_NAME + ".tmp")
    temporary.write_text(json.dumps(store, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(validation_dir / SUMMARY_NAME)


def reduced_model(model_path) -> bool:
    """Whether a model has only one atom per polymer residue (Cα- or P-only models).

    All-atom checks (hydrogens, clashes, rotamers, Ramachandran) mean nothing
    for such models; CaBLAM is made for them.

    Args:
        model_path: PDB or mmCIF model.

    Returns:
        True if every polymer residue has at most one non-hydrogen atom.
    """
    import gemmi

    structure = gemmi.read_structure(str(model_path))
    structure.setup_entities()
    counts = [sum(1 for atom in residue if not atom.is_hydrogen())
              for chain in structure[0] for residue in chain.get_polymer()]
    return bool(counts) and max(counts) <= 1


def require_all_atoms(model_path) -> None:
    """Raise ``NotApplicable`` for a Cα- or P-only model (for the all-atom geometry steps)."""
    if model_path is not None and reduced_model(model_path):
        raise NotApplicable("the model has only Cα or P atoms (CaBLAM still applies)")




class NotApplicable(Exception):  # noqa: N818 - an outcome, not an error
    """Raised by ``Validator.run`` when the step does not apply to the entry (``not_applicable: ...``)."""


class NoInput(Exception):  # noqa: N818 - an outcome, not an error
    """Raised by ``Validator.run`` when input it needs is missing (``no_input: ...``)."""


class Validator:
    """Base class of all validation steps.

    Subclasses set ``name`` and implement ``run``, whose parameters are
    everything the step reads (see the module docstring and
    ``tfvp.validate.runner.FIXED_INPUTS``). A parameter without a default is
    required: when its value is missing (no file of that kind), the step is
    not called and its status is ``no_input: needs <parameter>``. ``run``
    returns the step's findings as a dict (``Path`` values are stored
    relative to the entry folder), or raises ``NotApplicable`` or
    ``NoInput``; any other exception is recorded as ``error: ...``.

    Optionally they set ``version`` (raise it when results change, so they
    are redone), ``metrics`` (the numbers in the result worth comparing
    across entries), ``folder`` (``out_dir`` is ``validation/<folder>``,
    default the step's name), ``after`` (steps to run first, e.g. to reuse
    their ``cache``), ``applies_to`` (the experimental methods it is for)
    and ``missing_requirements`` (tools the step needs).

    Args:
        **options: Step-specific options (see each step's docstring), in ``self.options``.
    """

    name = ""
    #: Raise when a step's results change, so existing results are redone.
    version = 1
    #: Numbers the step reports, stored in the database's metric table.
    metrics: Mapping[str, Metric] = NO_METRICS
    #: ``out_dir`` is ``validation/<folder>``; default: the step's name.
    folder = ""
    #: Steps to run before this one on an entry (besides those whose results it takes as parameters).
    after: tuple[str, ...] = ()
    #: Experimental methods the step applies to (``entry.method``, e.g. ``DIFFRACTION_METHODS``); empty: all.
    #: For other entries the runner records ``not_applicable`` without looking for files.
    applies_to: tuple[str, ...] = ()

    def __init__(self, **options):
        self.options = options

    @classmethod
    def missing_requirements(cls) -> str | None:
        """Why the step cannot run on this machine, if it cannot.

        Checked once per run, so that a missing tool is reported once instead
        of failing every entry.

        Returns:
            A reason (with how to fix it), or ``None`` if the step can run.
        """
        return None

    def parameters(self) -> dict[str, inspect.Parameter]:
        """The inputs the step reads: ``run``'s parameters by name."""
        return {name: parameter for name, parameter in inspect.signature(self.run).parameters.items()
                if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)}

    def output_dir(self, entry_dir: Path) -> Path:
        """The step's ``out_dir`` for an entry folder: ``validation/<folder or name>``."""
        return Path(entry_dir) / "validation" / (self.folder or self.name)

    def run(self, **inputs) -> dict:
        """Validate one entry.

        Args:
            **inputs: What the step reads; a subclass names them as parameters.

        Returns:
            The findings, JSON-serialisable (``Path`` values allowed).

        Raises:
            NotApplicable: The step does not apply to the entry.
            NoInput: Input the step needs is missing.
        """
        raise NotImplementedError

    def finish(self, db) -> None:
        """Work left after the last entry of a run, e.g. a figure over several entries.

        Called once per run by ``tfvp.Database.update`` (also when no entry
        needed the step); does nothing by default.

        Args:
            db: The database (``tfvp.database.context.StepContext``).
        """

    def existing_output(self, entry_dir: Path, entry_id: str) -> Path | None:
        """Where output of this step already is for an entry, if it can be read without running the step.

        Used when a database reads folders already in its data root. The
        default is ``None``: results come only from ``validation_summary.json``.

        Args:
            entry_dir: The entry folder.
            entry_id: The entry's ID.

        Returns:
            The output folder, or ``None``.
        """
        return None

    def recover(self, out_dir: Path, entry_dir: Path, entry_id: str) -> dict:
        """The step's result read from existing output (see ``existing_output``), as ``run`` returns it.

        Args:
            out_dir: The folder ``existing_output`` returned.
            entry_dir: The entry folder.
            entry_id: The entry's ID.

        Returns:
            The result, with ``provenance`` ``{"recovered": folder}``.
        """
        raise NotImplementedError(f"{self.name} cannot read existing output")


def relative(value, entry_dir: Path):
    """A step result with every ``Path`` made relative to the entry folder (POSIX), as stored in summaries."""
    if isinstance(value, Path):
        try:
            return value.resolve().relative_to(Path(entry_dir).resolve()).as_posix()
        except ValueError:
            return str(value)
    if isinstance(value, dict):
        return {key: relative(item, entry_dir) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [relative(item, entry_dir) for item in value]
    return value


def remove_new_files(out_dir: Path, existed: bool, before: set[Path]) -> None:
    """Remove files a failed run created in ``out_dir``, keeping earlier output."""
    if not out_dir.exists():
        return
    for path in sorted(out_dir.rglob("*"), reverse=True):
        if path not in before:
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    if not existed:
        shutil.rmtree(out_dir, ignore_errors=True)
    elif not any(out_dir.iterdir()):
        out_dir.rmdir()
