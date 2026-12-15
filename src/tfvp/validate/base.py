"""Entry context and the common lifecycle of every validation step.

The original pipeline was a set of shell scripts (``utils/validate_pipline``)
that each looped over the repository and skipped an entry when its output
file existed. Here every validation is a ``ValidationStep`` subclass and
``ValidationStep.run`` owns the shared parts: checking the inputs, skipping
finished work, cleaning up after a failure and recording the outcome.

New compared with the original: each step's findings are stored in the
entry's ``validation/validation_summary.json`` (via ``summarize``), which the
README step renders. A later failure never replaces an earlier success, so
re-running steps never loses results.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any

logger = logging.getLogger(__name__)

SUMMARY_NAME = "validation_summary.json"
EM_METHOD = "ELECTRON MICROSCOPY"
# Methods whose deposited data are structure factors (reflections).
from tfvp.fetch import DIFFRACTION_METHODS  # noqa: E402
# Status prefixes that mean a step produced no usable results.
UNSUCCESSFUL = ("error", "no_input", "not_applicable")


@dataclass(frozen=True)
class Metric:
    """A number a step reports, as stored in the database's ``metric`` table.

    Attributes:
        description: What the number is, e.g. ``"Clashscore"``.
        better: ``"lower"``, ``"higher"`` or ``None`` (neither).
        unit: Unit, e.g. ``"%"`` or ``"Å"``; empty if none.
        extract: Function computing the number from the step's ``summarize``
            result; default: the result's value under the metric's name.
    """

    description: str
    better: str | None = None
    unit: str = ""
    extract: Callable[[dict], Any] | None = None

    def value(self, name: str, result: dict | None) -> float | None:
        """The number from a step result.

        Args:
            name: The metric's name (its key in ``ValidationStep.metrics``).
            result: The step's ``summarize`` result.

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
        status: Status returned by ``ValidationStep.run``.

    Returns:
        False for ``error``, ``no_input`` and ``not_applicable`` statuses.
    """
    return not str(status).startswith(UNSUCCESSFUL)


@dataclass
class Entry:
    """Paths, metadata and shared results for one structure entry.

    Args:
        pdb_id: PDB identifier.
        path: Entry folder (holds the model, data and ``validation/``).
        exp_method: Experimental method, e.g. ``"X-RAY DIFFRACTION"``.
        files: Input files by kind: ``"pdb"``, ``"cif"``, ``"mtz"``.
        results: In-memory results shared between the steps of one run
            (e.g. MolProbity's result object, reused by the charts).
        context: The database, for steps that need more than the entry's
            own files (``tfvp.database.context.StepContext``); ``None`` when
            a step runs outside ``tfvp.Database.update``.
    """

    pdb_id: str
    path: Path
    exp_method: str | None = None
    files: dict[str, Path | None] = field(default_factory=dict)
    results: dict[str, Any] = field(default_factory=dict)
    context: Any = None

    def __post_init__(self):
        self.path = Path(self.path)
        self.validation_dir = self.path / "validation"
        self.auspex_dir = self.validation_dir / "auspex"
        self.haruspex_dir = self.validation_dir / "haruspex"
        self.em_validation_dir = self.validation_dir / "em_validation"
        self.molprobity_dir = self.validation_dir / "molprobity"
        self.summary_path = self.validation_dir / SUMMARY_NAME
        self.model_path = self.files.get("pdb") or self.files.get("cif")

    @property
    def methods(self) -> set[str]:
        """The entry's experimental methods, upper case (RCSB joins several with ``"; "``)."""
        if not isinstance(self.exp_method, str):
            return set()
        return {m.strip().upper() for m in self.exp_method.replace(",", ";").split(";") if m.strip()}

    @property
    def is_em(self) -> bool:
        """Whether the entry is a cryo-EM structure (alone or with other methods)."""
        return EM_METHOD in self.methods

    @property
    def is_xray(self) -> bool:
        """Whether X-ray diffraction is one of the entry's methods (also joint X-ray/neutron entries)."""
        return "X-RAY DIFFRACTION" in self.methods

    @property
    def is_diffraction(self) -> bool:
        """Whether the entry has diffraction data: X-ray, neutron, electron crystallography (MicroED), fibre."""
        return bool(self.methods & set(DIFFRACTION_METHODS))

    def rel(self, path) -> str:
        """Express a path relative to the entry folder, as stored in summaries.

        Args:
            path: A path inside the entry folder.

        Returns:
            The relative POSIX path, or ``str(path)`` if it lies outside.
        """
        try:
            return Path(path).resolve().relative_to(self.path.resolve()).as_posix()
        except ValueError:
            return str(path)

    def load_summary(self) -> dict[str, dict]:
        """Persisted per-step records from this and all earlier runs.

        Returns:
            ``{step_name: {"status", "data", "updated"}}``; empty if none.
        """
        try:
            return json.loads(self.summary_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Unreadable %s (%s); starting afresh", self.summary_path, exc)
            return {}

    def has_result(self, step_name: str) -> bool:
        """Whether a successful result of ``step_name`` is recorded.

        Args:
            step_name: ``ValidationStep.name`` of the step.

        Returns:
            True if the stored record has a successful status.
        """
        record = self.load_summary().get(step_name)
        return bool(record) and succeeded(record.get("status", ""))

    def record(self, step_name: str, status: str, data: dict | None = None, version: int | None = None) -> None:
        """Store a step's outcome, never replacing an earlier success with a failure.

        Args:
            step_name: ``ValidationStep.name`` of the step.
            status: Status string returned by the step.
            data: JSON-serialisable findings from ``ValidationStep.summarize``.
            version: The step's ``version``, so a database reading the summary knows which version made it.
        """
        store = self.load_summary()
        previous = store.get(step_name)
        if not succeeded(status) and previous and succeeded(previous.get("status", "")):
            return
        store[step_name] = {"status": status, "data": data or {}, "version": version,
                            "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self._write_summary(store)

    def forget(self, step_names) -> None:
        """Drop steps' records, e.g. results of an earlier revision of the entry.

        Args:
            step_names: ``ValidationStep.name`` of each step to forget.
        """
        store = self.load_summary()
        if any(name in store for name in step_names):
            self._write_summary({k: v for k, v in store.items() if k not in step_names})

    def _write_summary(self, store: dict) -> None:
        self.validation_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.summary_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(store, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self.summary_path)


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


def _all_atom_input(entry) -> str | None:
    """``check_input`` of the all-atom geometry steps: not for Cα-only models."""
    if entry.model_path is not None and reduced_model(entry.model_path):
        return "not_applicable: the model has only Cα or P atoms (CaBLAM still applies)"
    return None


def find_structure_files(path_in_repo) -> dict[str, Path | None]:
    """Find an entry's model and reflection files.

    Matching is by extension only (case-insensitive), so different PDB-ID
    casing conventions work; ``*-sf.cif`` structure-factor files are not taken
    for models. Density maps are found by ``haruspex.find_map``.

    Args:
        path_in_repo: Entry folder.

    Returns:
        ``{"pdb": ..., "cif": ..., "mtz": ...}`` with a Path or ``None`` each.
    """
    found = {"pdb": None, "cif": None, "mtz": None}
    path = Path(path_in_repo)
    for file in sorted(path.iterdir()) if path.is_dir() else []:
        kind = file.suffix.lower().lstrip(".")
        if file.is_file() and kind in found and found[kind] is None and not file.name.lower().endswith("-sf.cif"):
            found[kind] = file
    return found


class ValidationStep:
    """Base class of all validation steps.

    Subclasses set ``name`` and implement ``execute``; the other hooks have
    defaults. ``run`` calls them in order: ``check_input`` →
    (``is_complete`` → skip) → ``prepare`` → ``execute`` → ``format_result``
    → ``summarize`` → record. Optionally they set ``version``, ``metrics``
    (the numbers in their ``summarize`` result worth comparing across
    entries), ``file_types`` (the files they read, which ``update``
    downloads for them) and ``missing_requirements`` (tools the step needs).

    Steps that need more than the entry's own files (other entries,
    attribute values, reference sequences) read ``entry.context``, and may
    implement ``finish``, which ``validate`` and ``update`` call once after
    the last entry.

    Args:
        skip_existing: Skip entries whose output is complete and recorded.
        **options: Step-specific options (see each step's docstring).
    """

    name = ""
    record_result = True
    # Raise when a step's results change, so existing results are redone.
    version = 1
    # Numbers the step reports, stored in the database's metric table.
    metrics: Mapping[str, Metric] = NO_METRICS
    #: The file types the step reads (see ``tfvp.fetch.FILE_TYPES``): ``update`` downloads these for the
    #: steps it runs. The default is the model in both formats.
    file_types: tuple[str, ...] = ("cif", "pdb")

    @classmethod
    def needed_file_types(cls, tool=None) -> tuple[str, ...]:
        """The file types this step reads; ``tool`` is the licensed program's installation, if any."""
        return cls.file_types

    @classmethod
    def missing_requirements(cls) -> str | None:
        """Why the step cannot run on this machine, if it cannot.

        Checked once per run, so that a missing tool is reported once instead
        of failing every entry.

        Returns:
            A reason (with how to fix it), or ``None`` if the step can run.
        """
        return None

    def __init__(self, *, skip_existing: bool = True, **options):
        self.skip_existing = skip_existing
        self.options = options

    def run(self, entry: Entry) -> str:
        """Run the step on one entry and record the outcome.

        Args:
            entry: The entry to validate.

        Returns:
            A status string: ``done ...``, ``skipped``, ``no_input: ...``,
            ``not_applicable: ...`` or ``error: ...``. Never raises.
        """
        try:
            reason = self.check_input(entry)
        except Exception as exc:  # noqa: BLE001 - e.g. a model gemmi cannot read; run() never raises
            logger.exception("%s could not check the input of %s", self.name, entry.pdb_id)
            reason = f"error: {exc}"
        if reason:
            self._record(entry, reason)
            return reason
        if self.skip_existing and self.is_complete(entry):
            if not self.record_result or entry.has_result(self.name):
                return "skipped"
            logger.info("%s output exists for %s but has no stored summary; re-running", self.name, entry.pdb_id)
        output_dir = self.output_dir(entry)
        existed = output_dir.exists() if output_dir else True
        before = set(output_dir.rglob("*")) if output_dir and existed else set()
        try:
            self.prepare(entry)
            result = self.execute(entry)
            status = self.format_result(result)
            data = self.summarize(entry, result) if succeeded(status) else None
        except Exception as exc:
            logger.exception("%s failed for %s", self.name, entry.pdb_id)
            status, data = f"error: {exc}", None
        if status.startswith("error"):
            self.cleanup(entry, output_dir, existed, before)
        self._record(entry, status, data)
        return status

    def _record(self, entry: Entry, status: str, data: dict | None = None) -> None:
        if self.record_result:
            entry.record(self.name, status, data, version=self.version)

    def existing_output(self, entry: Entry) -> Path | None:
        """Where output of this step already is for an entry, if it can be read without running the step.

        Used when a database reads folders already in its data root. The
        default is ``None``: results come only from ``validation_summary.json``.

        Args:
            entry: The entry.

        Returns:
            The output folder, or ``None``.
        """
        return None

    def recover(self, entry: Entry, out_dir: Path) -> dict:
        """The step's result read from existing output (see ``existing_output``), as ``summarize`` gives it.

        Args:
            entry: The entry.
            out_dir: The folder ``existing_output`` returned.

        Returns:
            The result, with ``provenance`` ``{"recovered": folder}``.
        """
        raise NotImplementedError(f"{self.name} cannot read existing output")

    def check_input(self, entry: Entry) -> str | None:
        """Decide whether the step applies to the entry.

        Args:
            entry: The entry to validate.

        Returns:
            ``None`` to run, or a ``no_input: ...``/``not_applicable: ...`` reason.
        """
        return None

    def target(self, entry: Entry) -> Path | None:
        """Main output file of the step, if it has one.

        Args:
            entry: The entry to validate.

        Returns:
            The file whose existence marks the step as complete, or ``None``.
        """
        return None

    def is_complete(self, entry: Entry) -> bool:
        """Whether the step's output already exists (default: ``target`` is a file).

        Args:
            entry: The entry to validate.

        Returns:
            True if the step can be skipped when ``skip_existing`` is set.
        """
        target = self.target(entry)
        return target is not None and target.is_file()

    def output_dir(self, entry: Entry) -> Path | None:
        """Folder the step writes to; new files there are removed after a failure.

        Args:
            entry: The entry to validate.

        Returns:
            The output folder, or ``None`` if the step writes no files.
        """
        return None

    def prepare(self, entry: Entry) -> None:
        """Create the output folder before ``execute``.

        Args:
            entry: The entry to validate.
        """
        output_dir = self.output_dir(entry)
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)

    def execute(self, entry: Entry):
        """Do the work. Exceptions become ``error: ...`` statuses.

        Args:
            entry: The entry to validate.

        Returns:
            Any result object; it is passed to ``format_result`` and ``summarize``.
        """
        raise NotImplementedError

    def finish(self, context) -> None:
        """Work left after the last entry of a run, e.g. a figure over several entries.

        Called once per run by ``tfvp.Database.update`` (also when no entry
        needed the step); does nothing by default.

        Args:
            context: The database (``tfvp.database.context.StepContext``).
        """

    def format_result(self, result) -> str:
        """Turn the ``execute`` result into a status string.

        Args:
            result: Return value of ``execute``.

        Returns:
            The status; ``"done"`` by default.
        """
        return "done"

    def summarize(self, entry: Entry, result) -> dict:
        """Findings worth reporting, stored in ``validation_summary.json``.

        Args:
            entry: The validated entry.
            result: Return value of ``execute``.

        Returns:
            A JSON-serialisable dict (paths relative to the entry folder).
        """
        return {}

    def cleanup(self, entry: Entry, output_dir: Path | None, existed: bool, before: set[Path]) -> None:
        """Remove files a failed run created, keeping earlier output.

        Args:
            entry: The entry that failed.
            output_dir: The step's output folder.
            existed: Whether the folder existed before the run.
            before: Paths in the folder before the run.
        """
        if output_dir is None or not output_dir.exists():
            return
        for path in sorted(output_dir.rglob("*"), reverse=True):
            if path not in before:
                shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        if not existed:
            shutil.rmtree(output_dir, ignore_errors=True)
        elif not any(output_dir.iterdir()):
            output_dir.rmdir()
