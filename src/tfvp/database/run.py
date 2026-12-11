"""``update``: search, then per entry download and validate."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from datetime import date

from tqdm.auto import tqdm

from tfvp.fetch import FILE_TYPES
from tfvp.database.definition import NO_OPTIONS
from tfvp.database.search import _date_text


class RunMixin:
    """``update``, which runs the stages."""

    def update(self, start: str | date = "last_update", end: str | date = "today",
               queries: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
               file_types: Sequence[str] = FILE_TYPES, steps: Sequence = (),
               step_options: Mapping[str, dict] = NO_OPTIONS, search: bool = True, download: bool = False,
               validate: bool = False, keep_files: bool = True, readme: bool | str = True, connections: int = 20,
               prefetch: int = 2, force: bool = False, retry_failed: bool = False) -> dict:
        """Search, and optionally per entry download its files and validate them.

        The search comes first and is complete before anything is
        downloaded: every query is searched in batched requests, then the
        attributes are fetched or computed and the folders assigned. Then
        downloads run ahead of validation by at most ``prefetch`` entries,
        in a background thread. Every entry that still needs files or a
        step is processed, not only those found in this date range, so an
        interrupted run is finished by the next, and adding a file type or a
        step is running again with it included.

        By default ``update()`` only searches, so you can look at
        ``db.entries()`` before downloading anything; ``update(search=False,
        download=True, validate=True, steps=...)`` then downloads and validates what was
        found. Downloading and validating need a data root (see
        ``Database.open``).

        Args:
            start: ``"last_update"`` (the last day each query was searched up
                to; an error for a query never searched), ``"beginning"``, or
                a date (``YYYY-MM-DD``). Only used by the search.
            end: ``"today"`` or a date.
            queries: Names of the queries to search, or ``"all"``.
            entries: Entry IDs to download and validate, or ``"all"``.
            file_types: File types to download (see ``tfvp.fetch``).
            steps: The validation steps to run, required with ``validate``:
                step names (see ``tfvp.steps``: ``tfvp.steps.describe()``
                lists them, and ``tfvp.steps.GEOMETRY``, ``tfvp.steps.PHENIX``
                etc. group them) and/or ``ValidationStep`` subclasses. Steps
                whose tools are not installed are reported and left out.
            step_options: ``{step: {option: value}}`` (see each step's docstring).
            search: Search RCSB for entries released or revised between
                ``start`` and ``end``, fetch their attributes and assign
                folders. ``False`` works on the entries already found.
            download: Download the files entries need. ``False`` (the
                default) downloads nothing; with ``validate``, only files
                already downloaded are validated.
            validate: Run the validation ``steps``. ``False`` (the default)
                only searches and/or downloads.
            keep_files: Keep the downloaded input files. ``False`` deletes
                the files this run downloaded once the entry is validated
                (validation outputs are always kept), so only a few entries'
                files are on disk at a time; they are downloaded again if a
                later step needs them.
            readme: ``True``: write ``README.md`` for each entry validated
                in this run, and describe the protein folders they are in
                (see ``write_protein_folders``; with a ``protein`` attribute
                and a layout with a ``{protein}`` folder). ``"all"``: also rewrite the README of every other
                entry with a folder (e.g. after adding an attribute, since
                the Overview lists them); ``update(search=False,
                readme="all")`` does only that. ``False``: write none.
            connections: Concurrent downloads.
            prefetch: Entries downloaded ahead of the one being validated.
            force: Re-run the steps even if they are up to date.
            retry_failed: Re-run steps that ended with an error.

        Returns:
            Counts from each stage.

        Raises:
            ValueError: If there is nothing to do (``search``, ``download``
                and ``validate`` all off, and ``readme`` not ``"all"``), or
                for ``download=True, validate=False, keep_files=False``.
            MissingDataRoot: If downloading, validating or ``readme="all"``
                is asked for and the database has no data root.
        """
        if readme not in (True, False, "all"):
            raise ValueError(f"readme is True, False or 'all', not {readme!r}")
        if not (search or download or validate or readme == "all"):
            raise ValueError("Nothing to do: search, download and validate are all False")
        if download or validate or readme == "all":
            self.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
        if download and not (validate or keep_files):
            raise ValueError("validate=False with keep_files=False would delete what it downloads")
        if validate and not steps:
            raise ValueError("Name the validation steps to run, e.g. steps=tfvp.steps.PHENIX or "
                             "steps=['phenix_molprobity', 'em_map_fit']; tfvp.steps.describe() lists every step, and "
                             "tfvp.steps has lists of them by kind (DATA, FIT, GEOMETRY, COMPARISONS) and by "
                             "software (LICENSED, PHENIX, CCPEM, CCP4, OPEN_SOURCE)")
        classes = self._runnable(self._resolve_steps(steps)) if validate else {}
        run_id = self.store.start_run("update", _date_text(start) if search else None,
                                      _date_text(end) if search else None)
        counts: dict = {}
        if search:
            counts.update(select=self.select(start, end, queries), attributes=self.fetch_attributes(),
                          moved=self.layout())
        validated: set[str] = set()
        if download or validate:
            validated = self._download_and_validate(counts, entries, file_types, classes, step_options, download,
                                                    validate, keep_files, bool(readme), connections, prefetch,
                                                    force, retry_failed)
        if readme == "all":
            counts["readmes"] = self._write_readmes(entries, classes, skip=validated)
        if readme == "all" or (readme and validated):
            counts["protein_folders"] = self._write_protein_folders(None if readme == "all" else validated)
        self.store.finish_run(run_id, counts)
        return counts

    def _download_and_validate(self, counts: dict, entries, file_types, classes: dict, step_options, download: bool,
                               validate: bool, keep_files: bool, readme: bool, connections: int, prefetch: int,
                               force: bool, retry_failed: bool) -> set[str]:
        """The per-entry part of ``update``; adds to ``counts`` and returns the IDs validated."""
        if download:
            counts["files"] = {"ok": 0, "unavailable": 0, "error": 0}
        counts.update(validated=0, errors=0, up_to_date=0, waiting_for_files=0, files_deleted=0)

        work, unplaced, validated = [], [], set()
        for entry in self._entries(entries):
            if not entry["path"]:  # found by a search that was interrupted before folders were assigned
                unplaced.append(entry["id"])
                continue
            needed = self._needed_steps(entry, classes, force, retry_failed) if validate else {}
            groups = []
            if download:  # deleted inputs only come back (refetch_deleted) for an entry that needs a step
                groups = self._pending_groups(entry, file_types, refetch_deleted=bool(needed))
                if validate and groups and not needed:
                    # New files are coming (e.g. a file type was added): steps that lacked input run on
                    # them in this run, with inputs deleted by keep_files=False fetched again.
                    needed = {name: True for name, record in self.store.validations(entry["id"]).items()
                              if name in classes and record["status"].startswith(("no_input", "not_applicable"))}
                    if needed:
                        groups = self._pending_groups(entry, file_types, refetch_deleted=True)
            elif needed:
                self._adopt_files(entry, FILE_TYPES)
            if needed or groups:
                work.append((entry, groups, needed))
            else:
                counts["up_to_date"] += 1

        waiting = []
        items = (self._download_stream([(e, g) for e, g, _ in work], connections, ahead=max(prefetch, 1))
                 if download else ((e, []) for e, _, _ in work))
        needs = {entry["id"]: needed for entry, _, needed in work}
        with ExitStack() as stack:
            validator = self._validator(classes, stack, step_options, readme) if any(needs.values()) else None
            for entry, results in tqdm(items, total=len(work), desc="Updating", unit="entry"):
                self._record_fetch(entry, results, transient=not keep_files)
                for result in results:
                    counts["files"][result["status"]] += 1
                needed = needs[entry["id"]]
                if validate and not needed and any(r["status"] == "ok" for r in results):
                    # New files (e.g. a file type added): steps that lacked them run now, not next time.
                    needed = self._needed_steps(entry, classes, force, retry_failed)
                if not needed:
                    if not keep_files:
                        counts["files_deleted"] += self._delete_transient(entry)
                    continue
                if not self._files_ready(entry):
                    waiting.append(entry["id"])
                    continue
                if validator is None:
                    validator = self._validator(classes, stack, step_options, readme)
                outcomes = self._validate_entry(validator, entry, needed)
                self._record_validation(entry, outcomes, classes)
                counts["validated"] += 1
                validated.add(entry["id"])
                counts["errors"] += sum(status.startswith("error") for _, status, _ in outcomes)
                if not keep_files:
                    counts["files_deleted"] += self._delete_transient(entry)
            if validator is not None:
                self._finish_steps(validator, classes)
        counts["waiting_for_files"] = len(waiting)
        if unplaced:
            counts["without_folder"] = len(unplaced)
            print(f"{len(unplaced)} entries have no folder yet; run with search=True to finish their search.")
        if waiting:
            shown = ", ".join(waiting[:10]) + (", ..." if len(waiting) > 10 else "")
            hint = "their downloads failed; run again to retry" if download else "run with download=True first"
            print(f"{len(waiting)} entries have no finished downloads ({shown}); {hint}.")
        return validated

    def _write_protein_folders(self, entry_ids: set[str] | None) -> int:
        """Rewrite the protein folders of these entries (``None``: all); 0 if the layout has none."""
        from tfvp.database.protein_folders import folder_template

        if "protein" not in self.attributes:
            return 0
        try:
            folder_template(self.layout_template, "protein")
        except ValueError:
            return 0
        folders = "all" if entry_ids is None else [
            folder for folder, found in self.protein_folders().items() if any(e["id"] in entry_ids for e in found)]
        return len(self.write_protein_folders(folders=folders))

    def _write_readmes(self, entries, classes: dict, skip: set[str]) -> int:
        """Rewrite the README of every entry with a folder, except ``skip``; returns how many."""
        from tfvp.database.readme import Readme
        from tfvp.validate.registry import STEPS

        writer = Readme(step_classes={**STEPS, **classes})
        rows = [e for e in self._entries(entries) if e["id"] not in skip]
        return sum(writer.write(self, entry) is not None for entry in tqdm(rows, desc="README", unit="entry"))
