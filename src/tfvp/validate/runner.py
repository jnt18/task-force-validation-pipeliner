"""How the database calls validation steps: from an entry's data to a step's arguments.

A step's ``run`` names what it reads (see ``tfvp.validate.base``). For one
entry, the runner gives each parameter its value:

=================== ===================================================================
Parameter           Value
=================== ===================================================================
``entry_id``        The entry's ID (``entry.id``)
``method``          Its experimental method(s) (``entry.method``), e.g. ``"X-RAY DIFFRACTION"``
``entry_dir``       The entry folder
``out_dir``         The step's folder, ``validation/<folder>``; created before ``run``
``<kind>_path``     The entry's (primary) file of that kind: ``cif_path``, ``pdb_path``,
                    ``sf_cif_path``, ``mtz_path``, ``em_map_path``, ``em_header_path``,
                    or one of the database's own ``file_types``
``<kind>_paths``    Every file of that kind (a list)
a step name         That step's result for the entry (the step runs first)
a column name       The entry's value in that column of ``Database.entries()``:
                    ``title``, ``release_date``, ``revision_date``, ``version``,
                    ``queries``, ``emdb_ids``, ``superseded_by``, or an attribute
                    (entry-level: its value; entity-level: the list of its entities' values)
``cache``           A dict shared by the steps of one entry in one run, for objects
                    worth reusing (e.g. cctbx results); a step must work without it
``db``              The database (``tfvp.database.context.StepContext``), for steps that
                    compare the entry with others; such steps run after the others
=================== ===================================================================

A step whose ``applies_to`` does not include the entry's method is
``not_applicable`` without looking further. A value that is missing (no
file of that kind, no value) makes a required
parameter's step ``no_input: needs <parameter>`` without calling it; an
optional parameter (with a default) then keeps its default.

A name is looked up in the order of the table (fixed inputs, step results,
files, columns), and the first match wins. ``check_parameters`` warns when a
parameter's name matches more than one of them.

``validate_entry`` runs steps in dependency order. ``levels`` groups them into
levels whose steps do not depend on each other, the basis for running the
steps of one entry in parallel.
"""

from __future__ import annotations

import logging
import warnings
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from tfvp.validate.base import (
    NoInput,
    NotApplicable,
    Validator,
    relative,
    remove_new_files,
)

logger = logging.getLogger(__name__)

#: Parameters every step can take, besides files, attributes and other steps' results.
FIXED_INPUTS = ("entry_id", "method", "entry_dir", "out_dir", "cache", "db")
# Columns of Database.entries() a step can take besides the attributes (``id``, ``method`` and
# ``path`` are the fixed inputs ``entry_id``, ``method`` and ``entry_dir``).
ENTRY_COLUMNS = ("title", "release_date", "revision_date", "version", "queries", "emdb_ids", "superseded_by")


@dataclass
class EntryData:
    """What the runner knows about one entry: the values steps' parameters take.

    Args:
        entry_id: The entry's ID.
        entry_dir: The entry folder.
        method: Its experimental method(s).
        files: ``{kind: [paths, primary first]}``.
        columns: Its values in the other columns of ``Database.entries()`` (``ENTRY_COLUMNS``
            and the attributes), ``{column: value}``.
        results: Successful results of steps, ``{step name: result}`` (filled while running).
    """

    entry_id: str
    entry_dir: Path
    method: str | None = None
    files: dict[str, list[Path]] = field(default_factory=dict)
    columns: dict[str, object] = field(default_factory=dict)
    results: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_folder(cls, entry_id: str, entry_dir, method: str | None = None, file_types=None,
                    columns: Mapping | None = None) -> EntryData:
        """The data of an entry folder, its files found by the file types (default: the built-in ones)."""
        from tfvp.download.filetypes import find_files

        entry_dir = Path(entry_dir)
        return cls(entry_id, entry_dir, method, find_files(entry_dir, entry_id, file_types), dict(columns or {}))


def file_kind(parameter: str) -> tuple[str, bool] | None:
    """The file kind a parameter names, and whether it takes several: ``"cif_path"`` → ``("cif", False)``."""
    for suffix, many in (("_paths", True), ("_path", False)):
        if parameter.endswith(suffix) and len(parameter) > len(suffix):
            return parameter[:-len(suffix)], many
    return None


def file_kinds(step: Validator) -> list[str]:
    """The file kinds a step reads (from its parameter names), which ``update`` downloads for it."""
    kinds = []
    for name in step.parameters():
        found = file_kind(name)
        if found and found[0] not in kinds:
            kinds.append(found[0])
    return kinds


def dependencies(step: Validator, step_names: Iterable[str]) -> set[str]:
    """The steps (among ``step_names``) that must run before ``step`` on an entry."""
    names = set(step_names)
    return ({name for name in step.parameters() if name in names} | set(step.after) & names) - {step.name}


def compares(step: Validator) -> bool:
    """Whether a step reads the database (other entries): it runs after the others, in the main process."""
    return "db" in step.parameters()


def sources(name: str, kinds: Iterable[str], columns: Iterable[str], step_names: Iterable[str]) -> list[str]:
    """Where the runner could take a parameter's value from, first match (the one used) first.

    Args:
        name: The parameter's name.
        kinds: The database's file kinds.
        columns: The columns of ``Database.entries()`` a step can take (``ENTRY_COLUMNS`` and the attributes).
        step_names: The steps of the run.

    Returns:
        Descriptions such as ``"the fixed input 'out_dir'"`` or ``"the attribute column 'resolution'"``.
    """
    kind = file_kind(name)
    found = []
    if name in FIXED_INPUTS:
        found.append(f"the fixed input {name!r}")
    if name in set(step_names):
        found.append(f"the result of the step {name!r}")
    if kind and kind[0] in set(kinds):
        found.append(f"the {kind[0]!r} file{'s' if kind[1] else ''}")
    if name in set(columns) and name not in FIXED_INPUTS:
        found.append(f"the column {name!r}")
    return found


def check_parameters(step: Validator, kinds: Iterable[str], columns: Iterable[str],
                     step_names: Iterable[str]) -> None:
    """Check that the database can give each of a step's parameters a value, and only one.

    Args:
        step: The step object.
        kinds: The database's file kinds.
        columns: The columns of ``Database.entries()`` a step can take (``ENTRY_COLUMNS`` and the attributes).
        step_names: The steps of the run.

    Raises:
        ValueError: A parameter's name matches nothing.

    Warns:
        UserWarning: A parameter's name matches several things (e.g. an attribute named like a
        step); the first, which it gets, is named.
    """
    kinds, columns, step_names = set(kinds), set(columns), set(step_names) - {step.name}
    for name in step.parameters():
        found = sources(name, kinds, columns, step_names)
        if len(found) > 1:
            warnings.warn(f"{step.name}.run takes {name!r}, which is {' and '.join(found)}; it gets {found[0]}. "
                          "Rename one of them to remove the doubt.", stacklevel=2)
        if found:
            continue
        raise ValueError(
            f"{step.name}.run takes {name!r}, which the database cannot give. Parameters are {', '.join(FIXED_INPUTS)}, "
            f"the name of another step of the run ({sorted(step_names)}), "
            f"<kind>_path or <kind>_paths for the file kinds {sorted(kinds)}, "
            f"or a column of the entries table ({sorted(columns)})")


def levels(steps: Mapping[str, Validator]) -> list[list[str]]:
    """Steps in dependency order, as levels whose steps do not depend on each other.

    Within a level the order of ``steps`` is kept. Steps of one level could
    run at the same time.

    Raises:
        ValueError: If steps depend on each other in a circle.
    """
    remaining = {name: dependencies(step, steps) for name, step in steps.items()}
    ordered: list[list[str]] = []
    done: set[str] = set()
    while remaining:
        level = [name for name, needs in remaining.items() if needs <= done]
        if not level:
            raise ValueError(f"The steps {sorted(remaining)} depend on each other in a circle")
        ordered.append(level)
        done.update(level)
        for name in level:
            del remaining[name]
    return ordered


def not_applicable(step: Validator, method: str | None) -> str | None:
    """Why a step does not apply to an entry with this method (its ``applies_to``), if it does not."""
    from tfvp.validate.base import experiment_methods

    if step.applies_to and not experiment_methods(method) & {m.upper() for m in step.applies_to}:
        return f"only for {', '.join(m.lower() for m in step.applies_to)} entries"
    return None


def arguments(step: Validator, data: EntryData, *, out_dir: Path | None = None, cache: dict | None = None,
              db=None) -> dict:
    """The values of a step's parameters for an entry.

    Raises:
        NotApplicable: The step is not for the entry's method (``applies_to``).
        NoInput: A required parameter has no value (``needs <parameter>``).
    """
    reason = not_applicable(step, data.method)
    if reason:
        raise NotApplicable(reason)
    fixed = {"entry_id": data.entry_id, "method": data.method, "entry_dir": data.entry_dir,
             "out_dir": out_dir if out_dir is not None else step.output_dir(data.entry_dir),
             "cache": cache if cache is not None else {}, "db": db}
    values = {}
    for name, parameter in step.parameters().items():
        kind = file_kind(name)
        if name in fixed:
            value = fixed[name]
        elif name in data.results:
            value = data.results[name]
        elif kind is not None and kind[0] in data.files:
            paths = data.files[kind[0]]
            value = list(paths) if kind[1] else paths[0]
        else:
            value = data.columns.get(name)
        if value is None or (kind is not None and kind[1] and not value):
            if parameter.default is parameter.empty:
                raise NoInput(f"needs {name}")
            continue
        values[name] = value
    return values


def validate_step(step: Validator, data: EntryData, *, cache: dict | None = None, db=None) -> dict:
    """Run a step on an entry: the counterpart of ``download_type`` and ``compute_attribute``. Never raises.

    Creates the step's ``out_dir`` if it takes one, and removes the files a
    failed run created there.

    Returns:
        ``{"status", "reason", "result"}``: ``status`` is ``done``,
        ``no_input`` (an input is missing), ``not_applicable`` or ``error``;
        ``reason`` says why, for any but ``done`` (else ``None``);
        ``result`` is the step's result when done (paths relative to the
        entry folder), else ``None``.
    """
    out_dir = step.output_dir(data.entry_dir)
    try:
        values = arguments(step, data, out_dir=out_dir, cache=cache, db=db)
    except NotApplicable as exc:
        return _outcome("not_applicable", exc)
    except NoInput as exc:
        return _outcome("no_input", exc)
    writes = "out_dir" in values
    existed = out_dir.exists()
    before = set(out_dir.rglob("*")) if existed else set()
    if writes:
        out_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = step.run(**values)
    except NotApplicable as exc:
        outcome = _outcome("not_applicable", exc)
    except NoInput as exc:
        outcome = _outcome("no_input", exc)
    except Exception as exc:
        logger.exception("%s failed for %s", step.name, data.entry_id)
        outcome = _outcome("error", exc)
    else:
        return {"status": "done", "reason": None, "result": relative(result or {}, data.entry_dir)}
    if writes:
        remove_new_files(out_dir, existed, before)
    return outcome


def _outcome(status: str, reason) -> dict:
    return {"status": status, "reason": str(reason) or None, "result": None}


def validate_entry(steps: Sequence[Validator | str], entry: str | Mapping, folder, *, file_types=()):
    """Run steps on an entry folder, without a database.

    The counterpart of ``compute_attributes`` and ``download_entry``. Steps
    run in dependency order (see ``levels``): a step whose results another
    takes runs first, and if it did not succeed the other one is
    ``no_input``. Each step's folder is created as needed.

    Args:
        steps: The steps: built-in ones by name (``"clashscore"``) or
            objects.
        entry: The entry's ID, whose row (``method``, ...) is fetched from
            RCSB; or the row itself, with ``id`` and what the steps read
            (``{"id": "mymodel", "method": "X-RAY DIFFRACTION"}`` for a
            model of your own).
        folder: The entry folder, with its files named as the file types
            find them.
        file_types: File types of your own that find files, besides the
            built-in ones.

    Returns:
        A DataFrame with a row per step, in the order given: ``step``,
        ``status`` (``done``, ``no_input``, ``not_applicable`` or
        ``error``), ``reason`` and ``result`` (see ``validate_step``).

    Raises:
        ValueError: If RCSB does not know the entry ID, or a name is not a
            built-in step.
    """
    import pandas as pd

    from tfvp.download.filetypes import BUILT_IN
    from tfvp.rcsb import entry_row

    steps = {step.name: step for step in step_objects(steps)}
    row = dict(entry) if isinstance(entry, Mapping) else entry_row(entry)
    columns = {k: v for k, v in row.items() if k not in ("id", "method")}
    types = {**BUILT_IN, **{file_type.name: file_type for file_type in file_types or ()}}
    data = EntryData.from_folder(row["id"], folder, row.get("method"), types, columns)
    cache: dict = {}
    outcomes = {}
    for level in levels(steps):
        for name in level:
            outcomes[name] = validate_step(steps[name], data, cache=cache)
            if outcomes[name]["status"] == "done":
                data.results[name] = outcomes[name]["result"]
    return pd.DataFrame([{"step": name, **outcomes[name]} for name in steps],
                        columns=["step", "status", "reason", "result"])


def step_objects(steps: Sequence[Validator | str]) -> list[Validator]:
    """Steps given by name (the built-in open-source ones) or as objects, as objects.

    Raises:
        ValueError: If a name is not a built-in step.
    """
    from tfvp.validate.registry import STEPS

    unknown = [s for s in steps if isinstance(s, str) and s not in STEPS]
    if unknown:
        raise ValueError(f"Unknown step(s) {unknown}; the built-in ones are {list(STEPS)}")
    return [STEPS[s]() if isinstance(s, str) else s for s in steps]
