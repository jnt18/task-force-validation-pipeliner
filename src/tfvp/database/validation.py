"""The validation stage: which steps an entry needs, and running them."""

from __future__ import annotations

import os
import logging
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path

from tfvp.rcsb import same_model




class ValidationMixin:
    """The validation stage (``validate``, and ``update``)."""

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
            A pandas DataFrame with one row per check and the columns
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
        from tfvp.validate.base import NoInput, NotApplicable, ValidationStep, succeeded
        from tfvp.validate.runner import arguments, run_step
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
                    problem = str(exc).replace("which has no value here", "which is not a placeholder")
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
        copies: dict = {}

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
                copies[record["id"]] = self._entry_data(record, target)
            return copies[record["id"]]

        def applies(step, record) -> str | None:
            """Why a step cannot run on an entry, judged from its inputs alone (None: it may)."""
            data = copies.get(record["id"]) or self._entry_data(record)
            try:
                arguments(step, data, out_dir=check_root / "unused")
            except (NoInput, NotApplicable) as exc:
                return str(exc)
            return None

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
                    for record in [*(r for r in entries if r["id"] in copies), *entries]:
                        reason = applies(step, record) if record["path"] else "no folder"
                        if reason is None:
                            chosen = record
                            break
                        reasons.append(f"{record['id']}: {reason}")
                    if chosen is None:
                        add(name, program(cls), "run", None,
                            "no entry to run on" + (f" ({reasons[0]})" if reasons else ""))
                        continue
                    status, data = run_step(step, copy(chosen), db=StepContext(self))
                    if succeeded(status):
                        numbers = [f"{k}={v:g}" for k, v in (data or {}).items()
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

        A step is needed if it has no result, the entry's model was revised
        (a new major version; see ``tfvp.rcsb.same_model``), the step's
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
            stale = (not same_model(record["entry_version"], entry["version"])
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
        if "recovered" in made:  # read from existing output: the program version is unknown, kept until revised
            return False
        return made != cls.provenance(self.tools.get(cls.package))

    def _validator(self, classes: dict[str, type], stack: ExitStack, step_options: Mapping, readme: bool) -> dict:
        """Step objects for a run, sharing one container per Docker-based tool."""
        from tfvp.database.readme import Readme
        from tfvp.validate.docker_service import ContainerService
        from tfvp.validate.registry import CONTAINERS, STEPS

        steps = {}
        for name, cls in classes.items():
            options = dict(dict(step_options).get(name, {}))
            if getattr(cls, "package", ""):  # a licensed step: its program, from the definition
                options["tool"] = self.tools.get(cls.package)
            if name in CONTAINERS and cls is STEPS.get(name):
                image, platform, run_args = CONTAINERS[name]
                options["service"] = stack.enter_context(ContainerService(image, platform, self.data_root,
                                                                          run_args=run_args))
            steps[name] = cls(**options)
        self._check_step_parameters(steps)
        if readme:
            steps["readme"] = Readme(step_classes={**STEPS, **classes})
        return steps

    def _entry_data(self, entry: dict, directory: Path | None = None):
        """What the steps get for an entry (``tfvp.validate.runner.EntryData``): its files, method, attributes."""
        from tfvp.attributes import level_of
        from tfvp.validate.runner import EntryData

        directory = directory if directory is not None else self.data_root / entry["path"]
        values = entry.get("values") or {}
        attributes = {name: values.get(name) for name, attribute in self.attributes.items()
                      if level_of(attribute) == "entry"}
        return EntryData.from_folder(entry["id"], directory, entry["method"], self.file_types, attributes)

    def _check_step_parameters(self, steps: dict) -> None:
        """Raise ``ValueError`` if a step takes a parameter this database cannot give (before any work)."""
        from tfvp.attributes import level_of
        from tfvp.validate.runner import check_parameters

        entry_level = [name for name, attribute in self.attributes.items() if level_of(attribute) == "entry"]
        for step in steps.values():
            if hasattr(step, "parameters"):
                check_parameters(step, self.file_types, entry_level, steps)

    def _validate_entry(self, steps: dict, entry: dict, needed: dict[str, bool]) -> list[tuple]:
        """Run the needed steps on one entry; returns (step, status, result) for the database."""
        return self._end_entry(steps, self._start_entry(steps, entry, needed, None))

    def _start_entry(self, steps: dict, entry: dict, needed: dict[str, bool], workers) -> tuple:
        """Start validating an entry: the steps that can, in a worker process (``workers``), if any.

        Returns:
            What ``_end_entry`` needs: ``(entry, data, steps left, worker future or None)``.
        """
        from tfvp.validate.base import load_summary, succeeded

        data = self._entry_data(entry)
        # results of other steps the needed ones read: from earlier runs, if not rerun now
        for name, record in load_summary(data.entry_dir).items():
            if name in steps and name not in needed and succeeded(record.get("status", "")):
                data.results[name] = record.get("data") or {}
        names = list(needed)
        if workers is None:
            return entry, data, names, None
        remote = [name for name in names if name in workers.portable]
        # a step another (local) step depends on runs where it is: kept simple by running the
        # portable steps first, in the worker, and the others (comparisons, Docker) afterwards here
        return entry, data, [n for n in names if n not in remote], workers.submit(remote, data)

    def _end_entry(self, steps: dict, started: tuple) -> list[tuple]:
        """Finish an entry started by ``_start_entry``: the steps left, its summary and README.

        Steps run in dependency order (``tfvp.validate.runner.run_entry``),
        those comparing the entry with others (taking ``db``) last.
        """
        from tfvp.database.context import StepContext
        from tfvp.validate.base import write_summary
        from tfvp.validate.runner import compares, run_entry

        entry, data, names, future = started
        outcomes = []
        if future is not None:
            outcomes, results = future.result()
            data.results.update(results)
        local = {name: steps[name] for name in names}
        single = {name: step for name, step in local.items() if not compares(step)}
        outcomes += run_entry(single, data)
        outcomes += run_entry({n: s for n, s in local.items() if n not in single}, data, db=StepContext(self))
        # Results of an earlier revision must not survive a failure of the rerun
        # (write_summary never replaces a success with a failure).
        records = self.store.validations(entry["id"])
        stale = [name for name, _, _ in outcomes
                 if name in records and not same_model(records[name]["entry_version"], entry["version"])]
        write_summary(data.entry_dir, {name: {"status": status, "data": result, "version": steps[name].version}
                                       for name, status, result in outcomes}, forget=stale)
        if outcomes and "readme" in steps:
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


class _AnyValue(dict):
    """Placeholder values that are all present, to find a command's program."""

    def __missing__(self, key):
        return "x"

    def __contains__(self, key):
        return True


class _Placeholders(dict):
    """Every known placeholder, to check a command without an entry."""

    def __init__(self):
        super().__init__(cif_path="model.cif", pdb_path="model.pdb", mtz_path="data.mtz", sf_cif_path="data-sf.cif",
                         em_map_path="map.mrc", em_header_path="emd-1.xml", entry_id="1abc", id="1abc",
                         method="X-RAY DIFFRACTION", entry_dir="1abc", out_dir="out", resolution="3.0",
                         contour="0.1", fasta="sequences.fasta")


def _check_table(rows: list[dict]):
    """``check_tools``' rows as a DataFrame, each step's checks together (versions first)."""
    from tfvp.frames import frame

    order = {step: n for n, step in enumerate(dict.fromkeys(row["step"] for row in rows))}
    rows = sorted(rows, key=lambda row: order[row["step"]])

    return frame(rows, {"step": "str", "program": "str", "check": "str", "ok": "bool", "details": "str"})
