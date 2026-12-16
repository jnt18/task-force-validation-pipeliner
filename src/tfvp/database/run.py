"""The stages ``search``, ``download`` and ``validate``, and ``update``, which runs them together."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from datetime import date

from tqdm.auto import tqdm

from tfvp.download.filetypes import FILE_TYPES
from tfvp.database.definition import NO_OPTIONS
from tfvp.database.search import _date_text


class RunMixin:
    """The stages: ``search``, ``download`` and ``validate``, and ``update``, which runs all three."""

    def search(self, start: str | date = "last_update", end: str | date = "today",
               queries: Sequence[str] | str = "all") -> list[str]:
        """Search RCSB for entries released or revised between ``start`` and ``end``.

        Every query is searched in batched requests, then the attributes of
        the entities found are fetched or computed and each entry is given
        its folder (``select``, ``fetch_attributes`` and ``layout``). Changes
        the tables ``query``/``coverage`` (the dates searched), ``entry``
        and ``entity`` (the entries and entities found, with their
        attributes).

        The IDs it returns pick out this search's entries everywhere else:
        ``entries(found)`` and ``entities(found)`` show their attributes,
        ``download(entries=found)`` and ``validate(entries=found)`` work on
        them only, and ``metrics(entries=found)`` shows their numbers. The
        counts (entries found, new or revised, superseded, attribute values
        stored, folders moved) are in the ``run`` table.

        Args:
            start: ``"last_update"`` (the last day each query was searched up
                to; an error for a query never searched), ``"beginning"``, or
                a date (``YYYY-MM-DD``).
            end: ``"today"`` or a date.
            queries: Names of the queries to search, or ``"all"``.

        Returns:
            The IDs of the entries found, sorted, e.g. ``["9umy", "9z45"]``:
            every entry the queries matched in the date range (also those
            already searched before), without superseded ones.
        """
        run_id = self.store.start_run("search", _date_text(start), _date_text(end))
        counts, found = self._search(start, end, queries)
        self.store.finish_run(run_id, counts)
        return found

    def download(self, file_types: Sequence[str] = FILE_TYPES, entries: Sequence[str] | str = "all",
                 connections: int = 20) -> dict:
        """Download the files of the entries found, into their folders below the data root.

        Files already downloaded and up to date are skipped, so an
        interrupted download is finished by running it again. Changes the
        ``file`` table (each file's status and checksum).

        Args:
            file_types: File types to download (see ``tfvp.download.filetypes``):
                by default the built-in ones; also the database's own. The
                validation steps say which they read (``tfvp.steps.describe()``).
            entries: Entry IDs, e.g. those ``search`` returned, to work on only
                them; ``"all"``: every entry that still needs it.
            connections: Concurrent downloads.

        Returns:
            ``{"files": {"ok": ..., "unavailable": ..., "error": ...}}``: the
            files downloaded, those the entries do not have, and failures.

        Raises:
            MissingDataRoot: If the database has no data root.
        """
        self.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
        run_id = self.store.start_run("download", None, None)
        counts: dict = {}
        self._download_and_validate(counts, entries, file_types, {}, NO_OPTIONS, download=True, validate=False,
                                    keep_files=True, readme=False, connections=connections, prefetch=2,
                                    force=False, retry_failed=False)
        self.store.finish_run(run_id, counts)
        return {"files": counts.get("files", {"ok": 0, "unavailable": 0, "error": 0})}

    def validate(self, steps: Sequence, entries: Sequence[str] | str = "all",
                 step_options: Mapping[str, dict] = NO_OPTIONS, readme: bool = True, force: bool = False,
                 retry_failed: bool = False, workers: int = 1) -> dict:
        """Run validation steps on the files already downloaded.

        Only steps without an up-to-date result run: a step runs again when
        its version, its input files or (for licensed steps) the program's
        version or commands change. Changes the tables ``validation`` (each
        step's outcome and full result per entry) and ``metric`` (its
        numbers).

        Args:
            steps: The steps to run: step names (``tfvp.steps.describe()``
                lists them, and ``tfvp.steps.GEOMETRY``, ``tfvp.steps.PHENIX``
                etc. group them) and/or ``ValidationStep`` subclasses. Steps
                whose tools are not installed are reported and left out.
            entries: Entry IDs, e.g. those ``search`` returned, to work on only
                them; ``"all"``: every entry that still needs it.
            step_options: ``{step: {option: value}}`` (see each step's docstring).
            readme: Write ``README.md`` for each entry validated, and
                describe the protein folders they are in (see
                ``write_protein_folders``).
            force: Re-run the steps even if they are up to date.
            retry_failed: Re-run steps that ended with an error.
            workers: Entries validated at the same time, each in its own
                process (see ``tfvp.validate.workers``). Steps comparing
                entries and Docker-based steps still run one entry at a time.
                In a script, guard the code with ``if __name__ == "__main__":``.

        Returns:
            Counts: entries validated, with errors, already up to date and
            waiting for files.

        Raises:
            ValueError: If no steps are named.
            MissingDataRoot: If the database has no data root.
        """
        classes = self._steps_to_run(steps)
        run_id = self.store.start_run("validate", None, None)
        counts: dict = {}
        validated = self._download_and_validate(counts, entries, (), classes, step_options, download=False,
                                                validate=True, keep_files=True, readme=readme, connections=0,
                                                prefetch=workers, force=force, retry_failed=retry_failed,
                                                workers=workers)
        if readme and validated:
            counts["protein_folders"] = self._write_protein_folders(validated)
        self.store.finish_run(run_id, counts)
        return counts

    def update(self, steps: Sequence = (), start: str | date = "last_update", end: str | date = "today",
               queries: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
               file_types: Sequence[str] | None = None, step_options: Mapping[str, dict] = NO_OPTIONS,
               keep_files: bool = True, readme: bool = True, connections: int = 20, prefetch: int = 2,
               force: bool = False, retry_failed: bool = False, workers: int = 1) -> dict:
        """Search, download and validate: the fastest way to run all three.

        Does what ``search``, ``download`` and ``validate`` do one after the
        other, faster: validation starts as soon as an entry's files are
        there, while the next entries download (at most ``prefetch`` ahead,
        in a background thread), and only the file types the ``steps`` read
        are downloaded. Every entry that still needs files or a step is
        processed, not only those found in this date range, so an
        interrupted run is finished by the next, and adding a step is
        running again with it included.

        Args:
            steps: The validation steps to run (as for ``validate``).
                Without steps, ``update`` searches and downloads
                ``file_types``.
            start, end, queries: The search (as for ``search``).
            entries: Entry IDs to download and validate, or ``"all"`` (every
                entry that still needs it, not only those found now).
            file_types: File types to download; by default those the steps
                read (each step's ``file_types``).
            step_options, readme, force, retry_failed, workers: As for ``validate``.
            keep_files: Keep the downloaded input files. ``False`` deletes
                the files this run downloaded once the entry is validated
                (validation outputs are always kept), so only a few entries'
                files are on disk at a time; they are downloaded again if a
                later step needs them.
            connections: Concurrent downloads.
            prefetch: Entries downloaded ahead of the one being validated
                (at least ``workers``).

        Returns:
            Counts from each stage.

        Raises:
            ValueError: If neither ``steps`` nor ``file_types`` is given, or
                for ``keep_files=False`` without steps.
            MissingDataRoot: If the database has no data root.
        """
        if not steps and file_types is None:
            raise ValueError("Name the validation steps to run (steps=...), or the file_types to download; "
                             "tfvp.steps.describe() lists the steps. To only search, use db.search().")
        if not steps and not keep_files:
            raise ValueError("keep_files=False without steps would delete what it downloads")
        classes = self._steps_to_run(steps) if steps else {}
        if file_types is None:
            file_types = self._file_types(classes)
        run_id = self.store.start_run("update", _date_text(start), _date_text(end))
        counts, _ = self._search(start, end, queries)
        validated = self._download_and_validate(counts, entries, file_types, classes, step_options, download=True,
                                                validate=bool(classes), keep_files=keep_files, readme=readme,
                                                connections=connections, prefetch=max(prefetch, workers),
                                                force=force, retry_failed=retry_failed, workers=workers)
        if readme and validated:
            counts["protein_folders"] = self._write_protein_folders(validated)
        self.store.finish_run(run_id, counts)
        return counts

    def write_readmes(self, entries: Sequence[str] | str = "all") -> dict:
        """Rewrite the ``README.md`` of every entry with a folder, and the protein folders.

        ``validate`` writes the READMEs of the entries it validates; this
        rewrites all of them, e.g. after adding an attribute, which each
        README's Overview lists.

        Args:
            entries: Entry IDs, or ``"all"``.

        Returns:
            Counts: READMEs and protein folders written.

        Raises:
            MissingDataRoot: If the database has no data root.
        """
        self.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
        counts = {"readmes": self._write_readmes(entries, {}, skip=set())}
        counts["protein_folders"] = self._write_protein_folders(None)
        return counts

    def _search(self, start, end, queries) -> tuple[dict, list[str]]:
        """Counts of the search stages, and the IDs of the entries found."""
        selected = self.select(start, end, queries)
        found = selected.pop("entry_ids")
        return {"select": selected, "attributes": self.fetch_attributes(), "moved": self.layout()}, found

    def _steps_to_run(self, steps: Sequence) -> dict:
        """The step classes to run, after checking there are some and a data root."""
        if not steps:
            raise ValueError("Name the validation steps to run, e.g. steps=tfvp.steps.PHENIX or "
                             "steps=['phenix_molprobity', 'em_map_fit']; tfvp.steps.describe() lists every step, and "
                             "tfvp.steps has lists of them by kind (DATA, FIT, GEOMETRY, COMPARISONS) and by "
                             "software (LICENSED, PHENIX, CCPEM, CCP4, OPEN_SOURCE)")
        self.data_root  # noqa: B018 - raises MissingDataRoot before any work is done
        return self._runnable(self._resolve_steps(steps))

    def _file_types(self, classes: dict) -> tuple[str, ...]:
        """The file types the steps read (their ``<kind>_path`` parameters), in the database's order."""
        from tfvp.validate.runner import file_kinds

        wanted = set()
        for cls in classes.values():
            tool = self.tools.get(getattr(cls, "package", ""))
            step = cls(tool=tool) if getattr(cls, "package", "") else cls()
            wanted.update(file_kinds(step))
        return tuple(kind for kind in self.file_types if kind in wanted)

    def _download_and_validate(self, counts: dict, entries, file_types, classes: dict, step_options, download: bool,
                               validate: bool, keep_files: bool, readme: bool, connections: int, prefetch: int,
                               force: bool, retry_failed: bool, workers: int = 1) -> set[str]:
        """The per-entry part of ``update``; adds to ``counts`` and returns the IDs validated."""
        if download:
            counts["files"] = {"ok": 0, "unavailable": 0, "error": 0}
        counts.update(validated=0, errors=0, up_to_date=0, waiting_for_files=0, files_deleted=0)

        work, unplaced, validated = [], [], set()
        for entry in self._chosen_entries(entries):
            if not entry["path"]:  # found by a search that was interrupted before folders were assigned
                unplaced.append(entry["id"])
                continue
            needed = self._needed_steps(entry, classes, force, retry_failed) if validate else {}
            pending: set[str] = set()
            if download and entry["origin"] != "local":  # local files are not at RCSB
                # deleted inputs only come back (refetch_deleted) for an entry that needs a step
                pending = self._pending_files(entry, file_types, refetch_deleted=bool(needed))
                if validate and pending and not needed:
                    # New files are coming (e.g. a file type was added): steps that lacked input run on
                    # them in this run, with inputs deleted by keep_files=False fetched again.
                    needed = {name: True for name, record in self.store.validations(entry["id"]).items()
                              if name in classes and record["status"].startswith(("no_input", "not_applicable"))}
                    if needed:
                        pending = self._pending_files(entry, file_types, refetch_deleted=True)
            elif needed:
                self._adopt_files(entry, list(self.file_types))
            if needed or pending:
                work.append((entry, pending, needed))
            else:
                counts["up_to_date"] += 1

        waiting = []
        items = (self._download_stream([(e, file_types, p) for e, p, _ in work], connections,
                                       ahead=max(prefetch, 1))
                 if download else ((e, []) for e, _, _ in work))
        needs = {entry["id"]: needed for entry, _, needed in work}
        pending: list[tuple] = []  # entries started, in order: (entry, what _end_entry needs)

        def finish(entry, started):
            outcomes = self._end_entry(validator, started)
            self._record_validation(entry, outcomes, classes)
            counts["validated"] += 1
            validated.add(entry["id"])
            counts["errors"] += sum(status.startswith("error") for _, status, _ in outcomes)
            if not keep_files:
                counts["files_deleted"] += self._delete_transient(entry)

        with ExitStack() as stack:
            validator = self._validator(classes, stack, step_options, readme) if any(needs.values()) else None
            pool = None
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
                if workers > 1 and pool is None:
                    from tfvp.validate.workers import Workers

                    pool = Workers({n: s for n, s in validator.items() if n in classes}, workers)
                    stack.callback(pool.close)
                pending.append((entry, self._start_entry(validator, entry, needed, pool)))
                # keep the workers busy, recording finished entries in order
                while pending and (pool is None or len(pending) > workers or pending[0][1][3].done()):
                    finish(*pending.pop(0))
            while pending:
                finish(*pending.pop(0))
            if validator is not None:
                self._finish_steps(validator, classes)
        counts["waiting_for_files"] = len(waiting)
        if unplaced:
            counts["without_folder"] = len(unplaced)
            print(f"{len(unplaced)} entries have no folder yet; run db.search() to finish their search.")
        if waiting:
            shown = ", ".join(waiting[:10]) + (", ..." if len(waiting) > 10 else "")
            hint = "their downloads failed; run again to retry" if download else "download them first (db.download)"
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
        rows = [e for e in self._chosen_entries(entries) if e["id"] not in skip]
        return sum(writer.write(self, entry) is not None for entry in tqdm(rows, desc="README", unit="entry"))
