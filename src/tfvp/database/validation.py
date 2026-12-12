"""The validation stage: which steps an entry needs, running them, and ``reindex``."""

from __future__ import annotations

import json
import os
import logging
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path

from tqdm.auto import tqdm

from tfvp.fetch import FILE_TYPES


class ValidationMixin:
    """The validation stage (``validate``, and ``update``), and ``reindex``."""

    @staticmethod
    def _resolve_steps(steps: Sequence) -> dict[str, type]:
        """Step classes by name: built-in names first (in pipeline order), then custom classes."""
        from tfvp.validate.base import ValidationStep
        from tfvp.validate.licensed.base import LicensedStep
        from tfvp.validate.registry import LICENSED, STEPS, check_names

        BUILT_IN = {**STEPS, **LICENSED}
        resolved: dict[str, type] = {}
        for step in steps:
            if isinstance(step, str):
                if step not in BUILT_IN:
                    raise ValueError(f"Unknown validation step {step!r}; choose from {list(BUILT_IN)} "
                                     f"or pass a ValidationStep subclass")
                cls = BUILT_IN[step]
                if getattr(cls, "per_protein", False):
                    raise ValueError(f"{step!r} is not run per entry: with tools={{{cls.package!r}: ...}} it runs "
                                     f"in write_protein_folders (and update's protein folders)")
            elif isinstance(step, type) and issubclass(step, ValidationStep) and step.name:
                cls = step
            else:
                raise TypeError(f"A step must be a built-in step name or a ValidationStep subclass with a "
                                f"name, got {step!r}")
            if isinstance(step, type) and issubclass(cls, LicensedStep):
                check_names(open_source={}, licensed={cls.name: cls})
            elif isinstance(step, type):
                check_names(open_source={cls.name: cls}, licensed={})
            if resolved.get(cls.name, cls) is not cls:
                raise ValueError(f"Two different steps are named {cls.name!r}")
            resolved[cls.name] = cls
        return {**{n: resolved[n] for n in BUILT_IN if n in resolved},
                **{n: c for n, c in resolved.items() if n not in BUILT_IN}}

    def _runnable(self, classes: dict[str, type]) -> dict[str, type]:
        """The steps whose tools are installed; the others are reported once and left out.

        A licensed step needs its package in the database's ``tools`` and its
        programs there; it is never replaced by an open-source step.
        """
        runnable = {}
        for name, cls in classes.items():
            reason = cls.missing_requirements() or self._licensed_missing(cls)
            if reason:
                print(f"Skipping {name}: {reason}")
            else:
                runnable[name] = cls
        return runnable

    def _licensed_missing(self, cls) -> str | None:
        """Why a licensed step cannot run with the database's tools, if it cannot."""
        from tfvp.tools import PACKAGES, render
        from tfvp.validate.licensed.base import LicensedStep

        if not (isinstance(cls, type) and issubclass(cls, LicensedStep)):
            return None
        tool = self.tools.get(cls.package)
        label = PACKAGES[cls.package].label
        if tool is None:
            return (f"it runs {label}, which this database has no path for; define it with "
                    f"tools={{{cls.package!r}: '/path/to/{cls.package}'}} (it is never replaced by the "
                    f"open-source step)")
        for template in cls.templates(tool):
            program = render(template, _AnyValue())[0][0]
            if tool.find(program) is None:
                return f"{program} not found in {tool.path} ({label})"
        return None

    def check_tools(self, steps: Sequence = (), entry: str | None = None, run: bool = True, keep: bool = False,
                    timeout: float = 1800):
        """Check that the programs the validation steps rely on are set up, before a run.

        Checks, for each step:

        - **requirements:** what the step needs on this computer: Python
          packages (cctbx, servalcat, TEMPy), the CCP4 monomer library,
          Docker and its images; for a licensed step, its package in
          ``tools``, the package's folder, every program of its commands and
          the placeholders they use;
        - **version** (licensed packages): the version the program reports
          is the one the database was defined with;
        - **run:** the step on one entry, as ``validate`` would run it, but on a
          copy of the entry in ``<data_root>/.tfvp-check/`` (hard links, so
          no data is copied). Nothing is stored and no result changes.

        Args:
            steps: Built-in step names and/or ``ValidationStep`` subclasses
                (default: the open-source steps that need something besides
                the Python packages ``tfvp`` installs, and the licensed steps
                of every package in ``tools``).
            entry: PDB ID of the entry to run on; by default, for each step,
                the first entry it applies to (an X-ray entry with an MTZ for
                ``xtriage``, a cryo-EM entry with a map for ``em_map_fit``).
            run: Run the steps; ``False`` only checks requirements and
                versions (fast).
            keep: Keep ``<data_root>/.tfvp-check/`` with the outputs, to look
                at them; it is replaced by the next check.
            timeout: Seconds per command of a licensed step.

        Returns:
            A polars DataFrame with one row per check and the columns
            ``step`` (empty for a package's version), ``program``
            (``"open source"`` or the licensed package, e.g. ``"Phenix
            1.21.2-5419"``), ``check`` (``requirements``, ``version`` or
            ``run``), ``ok`` (``True``, ``False``, or ``None`` if it was not
            checked, e.g. no entry to run on) and ``details``.
            ``df["ok"].all()`` says whether everything checked passed.

        Example:
            >>> db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
            >>> print(db.check_tools())  # doctest: +SKIP
        """
        import shutil

        from tfvp.database.context import StepContext
        from tfvp.tools import PACKAGES, detect_version, render
        from tfvp.validate.base import Entry, ValidationStep, find_structure_files, succeeded
        from tfvp.validate.licensed.base import LicensedStep
        from tfvp.validate.licensed.netnglyc import predict
        from tfvp.validate.registry import LICENSED, STEPS

        if steps:
            per_protein = {s: LICENSED[s] for s in steps if isinstance(s, str) and s in LICENSED
                           and LICENSED[s].per_protein}
            classes = {**self._resolve_steps([s for s in steps if s not in per_protein]), **per_protein}
        else:
            external = {n: c for n, c in STEPS.items()
                        if c.missing_requirements.__func__ is not ValidationStep.missing_requirements.__func__}
            classes = {**external, **{n: c for n, c in LICENSED.items() if c.package in self.tools}}
        licensed = {n: c for n, c in classes.items() if isinstance(c, type) and issubclass(c, LicensedStep)}
        rows = []

        def add(step, program, check, ok, details):
            rows.append({"step": step, "program": program, "check": check, "ok": ok, "details": details})

        def program(cls):
            return cls.label(self.tools.get(cls.package)) if cls in licensed.values() else "open source"

        for package in dict.fromkeys(c.package for c in licensed.values()):
            label, tool = PACKAGES[package].label, self.tools.get(package)
            if tool is None or not Path(tool.path).is_dir():
                continue  # reported per step
            reported = detect_version(PACKAGES[package], tool)
            name = f"{label} {tool.version}"
            if not PACKAGES[package].version_command:
                add("", name, "version", None, f"{label} has no version command; given as {tool.version}")
            elif reported is None:
                add("", name, "version", False, f"could not read the version in {tool.path}")
            elif reported != tool.version:
                add("", name, "version", False,
                    f"this {label} reports {reported}, the database was defined with {tool.version}; results "
                    f"would be mixed. Use that {label}, or open with tools={{{package!r}: {tool.path!r}}} "
                    f"and accept_changes=True to redo its steps with {reported}")
            else:
                add("", name, "version", True, f"{reported} in {tool.path}")

        ready = {}
        for name, cls in classes.items():
            tool = self.tools.get(getattr(cls, "package", ""))
            if cls in licensed.values() and tool is not None and not Path(tool.path).is_dir():
                problem = f"{tool.path} does not exist"
            else:
                problem = cls.missing_requirements() or self._licensed_missing(cls)
            if cls in licensed.values() and not problem:
                try:
                    for template in cls.templates(tool):
                        render(template, _Placeholders())
                except ValueError as exc:
                    problem = str(exc).replace("which this entry has no file for", "which is not a placeholder")
            if cls in licensed.values() and not problem:
                details = "; ".join(cls.templates(tool))  # the commands that will run
            else:
                details = problem or "installed"
            add(name, program(cls), "requirements", not problem, details)
            if not problem:
                ready[name] = cls

        if not run or not ready or self._data_root is None:
            for name, cls in classes.items():
                reason = "run=False" if not run else ("no data_root" if name in ready else "requirements missing")
                add(name, program(cls), "run", None, f"not run ({reason})")
            return _check_table(rows)

        entries = self._entries([entry] if entry else "all")
        if entry and not entries:
            raise ValueError(f"No entry {entry!r} in this database")
        check_root = self.data_root / ".tfvp-check"
        shutil.rmtree(check_root, ignore_errors=True)
        copies: dict[str, Entry] = {}

        def copy(record):
            if record["id"] not in copies:
                source, target = self.data_root / record["path"], check_root / record["id"]
                for path in source.rglob("*"):
                    relative = path.relative_to(source)
                    if not path.is_file() or relative.parts[0] == "validation":
                        continue
                    (target / relative).parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(path, target / relative)
                    except OSError:
                        shutil.copy2(path, target / relative)
                copies[record["id"]] = Entry(pdb_id=record["id"], path=target, exp_method=record["method"],
                                             files=find_structure_files(target), context=StepContext(self))
            return copies[record["id"]]

        try:
            with ExitStack() as stack:
                options = {name: {"timeout": timeout} for name in ready if name in licensed}
                objects = self._validator({n: c for n, c in ready.items() if not getattr(c, "per_protein", False)},
                                          stack, options, readme=False)
                for name, cls in classes.items():
                    if name not in ready:
                        add(name, program(cls), "run", None, "not run (requirements missing)")
                        continue
                    if getattr(cls, "per_protein", False):  # NetNGlyc: on a short test sequence
                        fasta = check_root / name / "test.fasta"
                        fasta.parent.mkdir(parents=True, exist_ok=True)
                        fasta.write_text(">test\nMFVFLVLLPLVSSQCVNLTTRTQLPPAYTNSFTRGVYYPDKVFRSS\n")
                        try:
                            record = predict(self.tools[cls.package], fasta, fasta.parent, timeout)
                        except Exception as exc:  # noqa: BLE001 - reported
                            add(name, program(cls), "run", False, f"test sequence: {exc}")
                        else:
                            sites = ", ".join(f"{s['sequon']}{s['position']} {s['result']}" for s in record["sites"])
                            add(name, program(cls), "run", True, f"test sequence: {sites or 'no sites'}")
                        continue
                    step, chosen, reasons = objects[name], None, []
                    step.skip_existing = False
                    for record in [*(r for r in entries if r["id"] in copies), *entries]:
                        directory = self.data_root / (record["path"] or "")
                        target = copies.get(record["id"]) or Entry(
                            pdb_id=record["id"], path=directory, exp_method=record["method"],
                            files=find_structure_files(directory))
                        reason = "no model file" if target.model_path is None else step.check_input(target)
                        if reason is None:
                            chosen = record
                            break
                        reasons.append(f"{record['id']}: {reason}")
                    if chosen is None:
                        add(name, program(cls), "run", None,
                            "no entry to run on" + (f" ({reasons[0]})" if reasons else ""))
                        continue
                    target = copy(chosen)
                    status = step.run(target)
                    data = target.load_summary().get(name, {}).get("data") or {}
                    if succeeded(status):
                        numbers = [f"{k}={v:g}" for k, v in data.items()
                                   if isinstance(v, (int, float)) and not isinstance(v, bool)]
                        add(name, program(cls), "run", True,
                            f"{chosen['id']}: {', '.join(numbers[:6]) or 'outputs written'}")
                    else:
                        add(name, program(cls), "run", False if status.startswith("error") else None,
                            f"{chosen['id']}: {status}")
        finally:
            if not keep:
                shutil.rmtree(check_root, ignore_errors=True)
        return _check_table(rows)

    def _needed_steps(self, entry: dict, classes: dict[str, type], force: bool,
                      retry_failed: bool) -> dict[str, bool]:
        """Steps an entry needs, mapped to whether earlier output must be redone.

        A step is needed if it has no result, the entry was revised, the step's
        version went up, it lacked input or did not apply and a file was
        downloaded since, or ``force``/``retry_failed`` asks for it.
        """
        records = self.store.validations(entry["id"])
        downloaded = max((r["updated"] for r in self.store.files(entry["id"]).values() if r["status"] == "ok"),
                         default="")
        needed = {}
        for name, cls in classes.items():
            record = records.get(name)
            if record is None:
                needed[name] = force
                continue
            stale = (record["entry_version"] != entry["version"]
                     or record["step_version"] < cls.version
                     or self._other_provenance(cls, record)
                     or (record["status"].startswith(("no_input", "not_applicable")) and downloaded > record["finished"]))
            failed = record["status"].startswith("error")
            if force or stale or (retry_failed and failed):
                needed[name] = True
        return needed

    def _other_provenance(self, cls, record: dict) -> bool:
        """Whether a licensed step's result was made with another version or command than now."""
        from tfvp.validate.licensed.base import LicensedStep

        if not (isinstance(cls, type) and issubclass(cls, LicensedStep)) or not record.get("result"):
            return False
        made = {k: v for k, v in (record["result"].get("provenance") or {}).items() if k != "run"}
        return made != cls.provenance(self.tools.get(cls.package))

    def _validator(self, classes: dict[str, type], stack: ExitStack, step_options: Mapping, readme: bool) -> dict:
        """Step objects for a run, sharing one container per Docker-based tool."""
        from tfvp.database.readme import Readme
        from tfvp.validate.docker_service import ContainerService
        from tfvp.validate.registry import CONTAINERS, STEPS

        steps = {}
        for name, cls in classes.items():
            options = {"skip_existing": True, **dict(step_options).get(name, {})}
            if getattr(cls, "package", ""):  # a licensed step: its program, from the definition
                options["tool"] = self.tools.get(cls.package)
            if name in CONTAINERS and cls is STEPS.get(name):
                image, platform, run_args = CONTAINERS[name]
                options["service"] = stack.enter_context(ContainerService(image, platform, self.data_root,
                                                                          run_args=run_args))
            steps[name] = cls(**options)
        if readme:
            steps["readme"] = Readme(step_classes={**STEPS, **classes})
        return steps

    def _validate_entry(self, steps: dict, entry: dict, needed: dict[str, bool]) -> list[tuple]:
        """Run the needed steps on one entry; returns (step, status, result) for the database."""
        from tfvp.database.context import StepContext
        from tfvp.validate.base import Entry, find_structure_files, succeeded

        directory = self.data_root / entry["path"]
        target = Entry(pdb_id=entry["id"], path=directory, exp_method=entry["method"],
                       files=find_structure_files(directory), context=StepContext(self))
        outcomes = []
        # Results of an earlier revision must not survive a failure of the rerun
        # (Entry.record never replaces a success with a failure).
        records = self.store.validations(entry["id"])
        target.forget([name for name in needed
                       if name in records and records[name]["entry_version"] != entry["version"]])
        for name, redo in needed.items():
            step = steps[name]
            if target.model_path is None:
                outcomes.append((name, "no_input: no .pdb or .cif file found", None))
                continue
            step.skip_existing = not redo
            status = step.run(target)
            record = target.load_summary().get(name, {})
            if status == "skipped":  # output and summary exist from an earlier run
                status = record.get("status", "done")
            outcomes.append((name, status, record.get("data") if succeeded(status) else None))
        if outcomes and target.model_path is not None and "readme" in steps:
            try:
                steps["readme"].write(self, entry)
            except Exception:  # noqa: BLE001 - the results must still be recorded
                logging.getLogger(__name__).exception("Writing the README of %s failed", entry["id"])
        return outcomes

    def _finish_steps(self, steps: dict, classes: dict[str, type]) -> None:
        """Call each step's ``finish`` once, after the last entry of a run."""
        import logging

        from tfvp.database.context import StepContext

        context = StepContext(self)
        for name in classes:
            try:
                steps[name].finish(context)
            except Exception:  # noqa: BLE001 - the entries' results are stored already
                logging.getLogger(__name__).exception("Finishing %s failed", name)

    def _record_validation(self, entry: dict, outcomes: list[tuple], classes: dict[str, type]) -> None:
        for name, status, result in outcomes:
            cls = classes[name]
            self.store.set_validation(entry["id"], name, step_version=cls.version,
                                      entry_version=entry["version"], status=status, result=result)
            self.store.set_metrics(entry["id"], name, {metric: spec.value(metric, result)
                                                       for metric, spec in cls.metrics.items()})

    def reindex(self) -> dict:
        """Rebuild the database's file and validation records from the entry folders.

        Use it after copying entry folders into a new database, or after the
        database was lost or out of step. Complete files of the current
        revision are recorded as downloaded; results in each entry's
        ``validation/validation_summary.json`` are recorded for steps the
        database has no result for. Results older than the entry's current
        revision are recorded as stale, so the next run redoes them.

        Returns:
            Counts: ``{"files", "results"}`` recorded.
        """
        from tfvp.validate.base import SUMMARY_NAME, succeeded
        from tfvp.validate.registry import LICENSED, STEPS
        STEPS = {**STEPS, **LICENSED}  # noqa: N806 - every built-in step

        counts = {"files": 0, "results": 0}
        for entry in tqdm(self._entries(), desc="Reindexing", unit="entry"):
            counts["files"] += self._adopt_files(entry, FILE_TYPES)
            summary_path = self.data_root / (entry["path"] or "") / "validation" / SUMMARY_NAME
            if not entry["path"] or not summary_path.is_file():
                continue
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            known = self.store.validations(entry["id"])
            revised = entry["revision_date"] or entry["release_date"] or ""
            for name, record in summary.items():
                if name in known or not isinstance(record, dict) or "status" not in record:
                    continue
                cls = STEPS.get(name)
                current = (record.get("updated") or "")[:10] >= revised
                result = record.get("data") if succeeded(record["status"]) else None
                # The version that made the result (older summaries lack it: 1, so they are redone).
                self.store.set_validation(entry["id"], name, step_version=record.get("version") or 1,
                                          entry_version=entry["version"] if current else None,
                                          status=record["status"], result=result)
                if cls is not None:
                    self.store.set_metrics(entry["id"], name, {metric: spec.value(metric, result)
                                                               for metric, spec in cls.metrics.items()})
                counts["results"] += 1
        return counts



class _AnyValue(dict):
    """Placeholder values that are all present, to find a command's program."""

    def __missing__(self, key):
        return "x"

    def __contains__(self, key):
        return True


class _Placeholders(dict):
    """Every known placeholder, to check a command without an entry."""

    def __init__(self):
        super().__init__(model="model.pdb", pdb="model.pdb", cif="model.cif", mtz="data.mtz", map="map.mrc", id="1abc",
                         resolution="3.0", contour="0.1", fasta="sequences.fasta")


def _check_table(rows: list[dict]):
    """``check_tools``' rows as a DataFrame, each step's checks together (versions first)."""
    import polars as pl

    order = {step: n for n, step in enumerate(dict.fromkeys(row["step"] for row in rows))}
    rows = sorted(rows, key=lambda row: order[row["step"]])

    return pl.DataFrame(rows, schema={"step": pl.String, "program": pl.String, "check": pl.String,
                                      "ok": pl.Boolean, "details": pl.String})
