"""``Database``: every public method in one place.

Each method's docstring is here; its work is a function of the same
stage's module, taking the database as ``db``:

=================== ==========================================================
Module              Methods
=================== ==========================================================
``definition``      creating (``Database(...)``), ``open``, ``config``, ``remove``, ``save``, ``close``
``run``             ``search``, ``download``, ``validate``, ``update``, ``write_readmes``
``search``          ``select``, ``fetch_attributes``, ``layout``, ``coverage``
``validation``      ``check_tools``
``results``         ``tables``, ``sql``, ``entries``, ``entities``, ``status``, ``metrics``
``compare``         ``rmsd``, ``rmsd_heatmap``
``reports``         ``report``, ``write_reports``
``protein_folders`` ``protein_folders``, ``write_protein_folders``
``website``         ``website``
=================== ==========================================================

``files`` (downloads), ``existing`` (reading the data root) and ``tasks``
(the task pool) have no public methods; the stage modules call them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

from tfvp.database import (
    compare,
    definition,
    protein_folders,
    reports,
    results,
    run,
    search,
    validation,
    website,
)
from tfvp.database.definition import DEFAULT_ATTRIBUTES, DEFAULT_LAYOUT, NO_OPTIONS
from tfvp.download.downloader import Downloader
from tfvp.download.filetypes import FILE_TYPES
from tfvp.rcsb import RcsbClient
from tfvp.steps import ALL as ALL_STEPS


class Database:
    """Define a database, creating its SQLite file if it does not exist.

    The definition is stored in the file; later sessions reopen it with
    ``Database.open(database_path)``. Paths are relative to the current
    working directory.

    Args:
        database_path: The SQLite file (created if missing). ``None`` (the
            default) keeps the database in memory, for trying things out: it
            is gone when Python exits unless copied to a file with ``save``.
        queries: ``{name: query}``, all queries of the database. A query is an
            rcsb-api search query (``(attrs.rcsb_entry_info.resolution_combined
            <= 3.0) & TextQuery(...)``, with ``attrs`` being
            ``rcsbapi.search.search_attributes``), a JSON file as copied from "Search API" on
            rcsb.org, or that JSON as a dict. None for a database of files you
            already have (see ``read_existing``).
        data_root: Folder for the downloaded data and validation results:
            one folder per entry, as given by ``layout``. Stored relative to
            the database file. Only downloading and validating need it, so it
            can be given later, to ``Database.open``; without it, the stored
            one is kept.
        attributes: Attributes stored for every polymer entity (or entry,
            for entry-level attributes), each under its ``name`` and usable
            in ``layout``, such as ``tfvp.search.uniprot_match.UniProtMatch()``
            (named ``protein``),
            ``RcsbAttribute("organism", "rcsb_entity_source_organism.ncbi_scientific_name")``
            or your own ``Attribute`` subclass (see ``tfvp.search``).
            Each is computed after the attributes its ``compute`` reads.
        layout: Folder template over the attributes and ``entry``, ``query``,
            ``method`` and ``year`` (see ``tfvp.database.layout``).
        file_types: File types to download besides (or, with the same
            name, instead of) the built-in ones, e.g.
            ``[UrlFile("alphafold", "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif")]``.
            Validators read them as ``<name>_path`` (see ``tfvp.download.filetypes``).
        read_existing: Whether to read entry folders already in the data
            root: ``None`` (the default) lists what it holds and asks when
            the data root is new to the database; ``True`` reads without
            asking; ``False`` leaves them. See ``tfvp.database.existing``.
        accept_changes: Apply structural changes to an existing database
            instead of raising ``SettingsChanged``.
        rcsb: Factory for the RCSB client; replaceable for testing.
        downloader: Factory ``(connections) -> Downloader``; replaceable for testing.

    Raises:
        SettingsChanged: If the definition changes what the database was built
            with and ``accept_changes`` is not set. The message lists the changes.
    """

    def __init__(self, database_path: str | Path | None = None, *, queries: Mapping[str, object] = NO_OPTIONS,
                 data_root: str | Path | None = None, attributes: Sequence[object] = DEFAULT_ATTRIBUTES,
                 layout: str = DEFAULT_LAYOUT, tools: Mapping[str, object] = NO_OPTIONS,
                 file_types: Sequence[object] = (),
                 accept_changes: bool = False, read_existing: bool | None = None,
                 rcsb: Callable[[], RcsbClient] = RcsbClient, downloader: Callable[..., Downloader] = Downloader):
        definition.create(self, database_path, queries=queries, data_root=data_root, attributes=attributes,
                          layout=layout, tools=tools, file_types=file_types, accept_changes=accept_changes,
                          read_existing=read_existing, rcsb=rcsb, downloader=downloader)

    @property
    def data_root(self) -> Path:
        """Folder for the downloaded data and validation results.

        Raises:
            MissingDataRoot: If none was given yet.
        """
        return definition.data_root(self)

    @classmethod
    def open(cls, database_path: str | Path, *, data_root: str | Path | None = None,
             queries: Mapping[str, object] = NO_OPTIONS, attributes: Sequence[object] = (),
             layout: str = "", tools: Mapping[str, object] = NO_OPTIONS,
             file_types: Sequence[object] = (), accept_changes: bool = False,
             read_existing: bool | None = None, rcsb: Callable[[], RcsbClient] = RcsbClient,
             downloader: Callable[..., Downloader] = Downloader) -> "Database":
        """Open an existing database, optionally adding to its definition.

        Whatever is passed is added to the stored definition: a query or an
        attribute under a new name is added (attributes after the stored
        ones), one under a stored name replaces it, and ``data_root`` or
        ``layout`` replace the stored ones. So adding a query is
        ``Database.open(path, queries={"new": query})``, without repeating
        the others, and giving the database its data root before the first
        download is ``Database.open(path, data_root="data")``. Replacing
        something is a structural change and needs ``accept_changes=True``
        (see ``tfvp.Database``); removing something needs the full
        definition, ``tfvp.Database(...)``.

        Args:
            database_path: The database file.
            data_root: The folder for downloads and validation results
                (default: the stored one).
            queries: Queries to add or replace.
            attributes: Attributes to add or replace; also how to pass an
                attribute whose class cannot be imported again (e.g. one
                defined in a notebook).
            layout: A new layout (default: the stored one).
            tools: Licensed programs to add or update, e.g. a new path for
                the stored Phenix on this computer (see ``tfvp.validate.tools``).
            file_types: File types to add or replace (see ``tfvp.download.filetypes``);
                also how to pass one whose class cannot be imported again.
            accept_changes: Apply structural changes.
            read_existing: Read entry folders already in the data root (see
                ``tfvp.Database``): ``None`` asks when the data root is new
                to the database, ``True`` reads without asking (also to read
                folders added later), ``False`` leaves them.
            rcsb: Factory for the RCSB client; replaceable for testing.
            downloader: Factory for the downloader; replaceable for testing.

        Returns:
            The database.

        Raises:
            FileNotFoundError: If the file does not exist (``tfvp.Database(...)`` creates one).
            ValueError: If the file holds no definition, or a stored attribute cannot be recreated.
            SettingsChanged: If what is passed replaces something and
                ``accept_changes`` is not set.
        """
        return definition.open_database(cls, database_path, data_root=data_root, queries=queries,
                                        attributes=attributes, layout=layout, tools=tools, file_types=file_types,
                                        accept_changes=accept_changes, read_existing=read_existing, rcsb=rcsb,
                                        downloader=downloader)

    def config(self) -> dict:
        """The definition, as stored in the database.

        Everything ``tfvp.Database(...)`` was given that defines the database
        (run options such as file types and steps are arguments of each
        ``update``). ``tfvp.Database(**db.config())`` defines the same
        database again, so this is also how to change one thing: edit the
        dict and pass it back.

        Returns:
            ``{"database_path", "data_root", "queries", "attributes", "layout", "tools", "file_types"}``:
            absolute paths (``None`` for a database in memory or without a
            data root), the queries as RCSB Search API nodes (the JSON
            rcsb.org shows), each attribute in definition order as the
            object it was given as, and the licensed tools as
            ``tfvp.validate.tools.Tool`` objects.
        """
        return definition.config(self)

    def __repr__(self) -> str:
        return (f"Database({self.database_path and str(self.database_path)!r}, "
                f"data_root={self._data_root and str(self._data_root)!r}, "
                f"queries={list(self.queries)}, attributes={self.attributes!r}, layout={self.layout_template!r})")

    def remove(self, entries: Sequence[str] | str = (), queries: Sequence[str] | str = (),
               delete_folders: bool = False) -> dict:
        """Remove entries, or queries with everything only they found, from the database.

        ``entries`` removes those entries with all their entities, attribute
        values, file records, validation results and metrics; passing what
        ``search`` returned undoes that search's entries. The dates searched
        are kept, so a later search from ``"last_update"`` does not find
        them again; searching their dates again (``start``/``end``) does.

        ``queries`` removes each query, the dates it was searched for, the
        entities only it matched and the entries left without entities.
        Entries another query also found stay, without this query's entities
        (their folder moves if the layout uses ``{query}``). Passing the full
        definition without a query (``accept_changes=True``) only forgets
        the query and its dates; this removes what it found too.

        The entry folders in the data root stay unless ``delete_folders``.
        Protein folder READMEs and weekly reports are rewritten by
        ``write_protein_folders`` and ``write_reports``.

        Args:
            entries: Entry IDs, e.g. those ``search`` returned, or one ID.
            queries: Query names, or one name.
            delete_folders: Also delete the removed entries' folders (downloads
                and validation outputs) from the data root.

        Returns:
            Counts: ``entries`` and ``entities`` removed, ``folders_deleted``.

        Raises:
            ValueError: If neither entries nor queries are given.
            KeyError: For an entry or query the database does not have; then
                nothing is removed.
        """
        return definition.remove(self, entries, queries, delete_folders)

    def save(self, database_path: str | Path) -> Path:
        """Copy the database to a file, e.g. to keep one that lives in memory.

        This object goes on using the database it has; reopen the copy with
        ``Database.open(database_path)``. The data root is stored relative to
        the new file.

        Args:
            database_path: The new database file; must not exist yet.

        Returns:
            The file's absolute path.

        Raises:
            FileExistsError: If the file exists.
        """
        return definition.save(self, database_path)

    def close(self) -> None:
        """Close the database connection."""
        return definition.close(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def select(self, start: str | date = "last_update", end: str | date = "today",
               queries: Sequence[str] | str = "all") -> dict:
        """Search queries for entities released or revised in a date range and store them.

        Args:
            start: ``"last_update"`` (the last day each query was searched up
                to; an error for a query never searched), ``"beginning"``, or
                a date (``YYYY-MM-DD``).
            end: ``"today"`` or a date.
            queries: Names of the queries to search, or ``"all"``.

        Returns:
            Counts: ``{"entities", "entries", "new_or_revised", "superseded"}``,
            and ``"entry_ids"``, the entries found (sorted, without
            superseded ones).
        """
        return search.select(self, start, end, queries)

    def fetch_attributes(self) -> int:
        """Fetch or compute attribute values for the entities and entries that lack them.

        Each attribute is computed after those it reads (``tfvp.search.runner.order``),
        for the rows without a value: new entities or entries, those of revised
        entries, and all of them when the attribute (or one it reads) was added
        or changed. The database chooses the rows and stores the values;
        ``compute_attribute`` fills the parameters and calls ``compute``.

        Returns:
            Number of values stored.
        """
        return search.fetch_attributes(self)

    def layout(self) -> int:
        """Assign each entry its folder, moving folders whose path changed.

        Returns:
            Number of entries whose folder was set or moved.
        """
        return search.layout(self)

    def coverage(self) -> dict[str, list[tuple[str | None, str]]]:
        """Date ranges each query has been searched for.

        Returns:
            ``{query: [(start, end), ...]}``; ``start=None`` means from the beginning.
        """
        return search.coverage(self)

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
            steps: Built-in step names and/or ``Validator`` subclasses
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
        return validation.check_tools(self, steps, entry, run, keep, timeout)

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
        return run.search(self, start, end, queries)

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
        return run.download(self, file_types, entries, connections)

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
                etc. group them) and/or ``Validator`` subclasses. Steps
                whose tools are not installed are reported and left out.
            entries: Entry IDs, e.g. those ``search`` returned, to work on only
                them; ``"all"``: every entry that still needs it.
            step_options: ``{step: {option: value}}`` (see each step's docstring).
            readme: Write ``README.md`` for each entry validated, and
                describe the protein folders they are in (see
                ``write_protein_folders``).
            force: Re-run the steps even if they are up to date.
            retry_failed: Re-run steps that ended with an error.
            workers: Steps run at the same time, each in a worker process
                (see ``tfvp.validate.workers``): steps of several entries,
                and steps of one entry that do not depend on each other.
                Docker-based steps run beside them (one per container),
                steps comparing entries in the main process. In a script,
                guard the code with ``if __name__ == "__main__":``.

        Returns:
            Counts: entries validated, with errors, already up to date and
            waiting for files.

        Raises:
            ValueError: If no steps are named.
            MissingDataRoot: If the database has no data root.
        """
        return run.validate(self, steps, entries, step_options, readme, force, retry_failed, workers)

    def update(self, steps: Sequence = (), start: str | date = "last_update", end: str | date = "today",
               queries: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
               file_types: Sequence[str] | None = None, step_options: Mapping[str, dict] = NO_OPTIONS,
               keep_files: bool = True, readme: bool = True, connections: int = 20, prefetch: int = 2,
               force: bool = False, retry_failed: bool = False, workers: int = 1) -> dict:
        """Search, download and validate: the fastest way to run all three.

        Does what ``search``, ``download`` and ``validate`` do one after the
        other, faster: a step starts as soon as the files it reads are
        there, while other entries download (at most ``workers + prefetch``
        entries in progress), and only the file types the ``steps`` read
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
            prefetch: Entries in progress besides ``workers``: how far
                downloads run ahead of validation.

        Returns:
            Counts from each stage.

        Raises:
            ValueError: If neither ``steps`` nor ``file_types`` is given, or
                for ``keep_files=False`` without steps.
            MissingDataRoot: If the database has no data root.
        """
        return run.update(self, steps, start, end, queries, entries, file_types, step_options, keep_files, readme,
                          connections, prefetch, force, retry_failed, workers)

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
        return run.write_readmes(self, entries)

    def tables(self) -> list[str]:
        """The names of the database tables.

        Read one with ``db.sql("SELECT * FROM <name>")``; the README's
        Tables section says what each holds, and ``store.py`` has the schema.

        Returns:
            Table names, e.g. ``["meta", "query", "coverage", "entry", ...]``.
        """
        return results.tables(self)

    def sql(self, query: str, params: Sequence = ()):
        """Run SQL on the database: read a table, or combine several.

        ``db.sql("SELECT * FROM validation")`` is a whole table;
        entries with a metric::

            db.sql("SELECT e.id, e.resolution, m.value AS clashscore FROM entry e "
                        "JOIN metric m ON m.entry_id = e.id "
                        "WHERE m.step = 'clashscore' AND m.name = 'clashscore'")

        JSON lists (attribute values) unpack with SQLite's ``json_each``.

        Args:
            query: An SQL statement (read only: the connection is the
                database's, so prefer SELECT).
            params: Values for ``?`` placeholders.

        Returns:
            The rows as a pandas DataFrame (types inferred from the values;
            JSON columns stay text, see ``table[column].map(json.loads)``).
        """
        return results.sql(self, query, params)

    def entries(self, entries: Sequence[str] | str = "all", include_superseded: bool = False):
        """Entries with their queries, attributes and folders.

        Args:
            entries: Entry IDs (e.g. those ``search`` returned), or ``"all"``.
            include_superseded: Also list superseded entries.

        Returns:
            A pandas DataFrame, one row per entry: ``id``, ``title``, ``method``, dates,
            ``version``, ``queries``, one column per attribute, ``emdb_ids``,
            ``path`` and ``superseded_by``. An entry-level attribute is its
            value; an entity-level one is the list of its entities' values.
        """
        return results.entries(self, entries, include_superseded)

    def entities(self, entries: Sequence[str] | str = "all", include_superseded: bool = False):
        """The polymer entities found, with the queries that matched them and their attributes.

        ``entries()`` lists each entity-level attribute per entry, as the list
        of its entities' values; this has one row per entity.

        Args:
            entries: Entry IDs (e.g. those ``search`` returned), or ``"all"``.
            include_superseded: Also list the entities of superseded entries.

        Returns:
            A pandas DataFrame, one row per entity: ``id`` (e.g. ``"9z45_1"``),
            ``entry_id``, ``queries`` and one column per entity-level attribute.
        """
        return results.entities(self, entries, include_superseded)

    def status(self, steps: Sequence = ALL_STEPS):
        """What is done and what is left, per validation step.

        Args:
            steps: Step names and/or ``Validator`` subclasses (default:
                every built-in step, ``tfvp.steps.ALL``).

        Returns:
            A pandas DataFrame with one row per step and columns ``done``,
            ``error``, ``no_input``, ``not_applicable``, ``to_do`` and
            ``missing`` (why the step cannot run here; empty if it can).
        """
        return results.status(self, steps)

    def metrics(self, names: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
                include_superseded: bool = False):
        """The validation numbers, one row per entry and one column per metric.

        Metrics are named ``"step.metric"`` (e.g. ``"molprobity.r_free"``);
        ``"metric"`` alone works where only one step has that metric. The
        numbers as deposited are the step ``deposited``:
        ``"deposited.resolution"``, ``"deposited.r_work"`` and
        ``"deposited.r_free"``. See each step's ``metrics`` for what the
        numbers are and which direction is better.

        Args:
            names: Metric names, or ``"all"`` (every metric with values, as
                ``"step.metric"`` columns).
            entries: Entry IDs (e.g. those ``search`` returned), or ``"all"``.
            include_superseded: Also list superseded entries.

        Returns:
            A pandas DataFrame with ``id`` and one float column per metric
            (NaN where a step has no result).

        Raises:
            ValueError: For unknown or ambiguous metric names.
        """
        return results.metrics(self, names, entries, include_superseded)

    def rmsd(self, folder: str = ""):
        """The comparisons among the entries in a folder, one row per pair of entries.

        Each row is the closest pair of chains, at the entries' current
        versions (see the ``rmsd`` step). For a matrix:
        ``db.rmsd(folder).pivot_table(index="entry_1", columns="entry_2", values="rmsd", aggfunc="min")``.

        Args:
            folder: Folder relative to the data root, e.g.
                ``"pdb/Neuraminidase/H1N1"``; ``""`` (the default) for all entries.

        Returns:
            A pandas DataFrame with ``entry_1``, ``chain_1``, ``entry_2``,
            ``chain_2``, ``rmsd`` (Å; NaN where no chains matched) and ``aligned_atoms``.
        """
        return compare.rmsd(self, folder)

    def rmsd_heatmap(self, folder: str = "", path: str | Path | None = None) -> Path:
        """Draw the RMSD matrix of the entries in a folder (needs matplotlib).

        The ``rmsd`` step draws it after each run; this draws it for any
        folder, e.g. a wider one than the step compared in.

        Args:
            folder: Folder relative to the data root; ``""`` for all entries.
            path: The PNG to write; default ``heatmap.png`` in that folder.

        Returns:
            The path written.
        """
        return compare.rmsd_heatmap(self, folder, path)

    def report(self, start: str | date | None = None, end: str | date = "today", by: str = "protein"):
        """The entries released or revised in a date range, one row per entry, query and week.

        Weeks are PDB releases: each date belongs to the Wednesday on or
        before it. Revisions are the ones the searches have seen (each search
        records the version it finds), so search weekly for every revision to
        be listed. An entry released and revised in the same week is listed
        as new; superseded entries are left out.

        Args:
            start: First day; ``None`` (the default) for the latest release
                week up to ``end``.
            end: Last day, or ``"today"``.
            by: Attribute to list with each entry (its values ``-``-joined,
                as in folder names), or ``""`` for none.

        Returns:
            A pandas DataFrame with ``week``, ``query``, ``entry``,
            ``change`` (``new`` or ``revised``), ``date``, ``version`` and
            the ``by`` attribute, sorted by week, query and entry.

        Raises:
            ValueError: For an unknown attribute or a start after the end.
        """
        return reports.report(self, start, end, by)

    def write_reports(self, folder: str | Path, start: str | date | None = None, end: str | date = "today",
                      by: str = "protein") -> list[Path]:
        """Write the weekly reports as text files, in the format of the original task force.

        Writes ``{week}_update_report.txt`` for every release week in the
        range (also weeks with nothing new) and ``latest_update_report.txt``
        for the whole range. Each lists, per query, the revised entries, the
        new entries, and the new entries grouped by ``by``. Files are
        rewritten, not appended to, so writing a week again gives the same file.

        Args:
            folder: Folder for the reports (created if missing).
            start: First day; ``None`` (the default) for the latest release week.
            end: Last day, or ``"today"``.
            by: Attribute to group the new entries by, or ``""`` for no grouping.

        Returns:
            The files written, the latest report last.
        """
        return reports.write_reports(self, folder, start, end, by)

    def protein_folders(self, by: str = "protein") -> dict[str, list[dict]]:
        """The folders named after an attribute, with their entries.

        Args:
            by: The attribute the folders are named after.

        Returns:
            ``{folder relative to the data root: [entries]}``.
        """
        return protein_folders.protein_folders(self, by)

    def write_protein_folders(self, by: str = "protein", folders="all") -> list[Path]:
        """Describe each protein's folder: ``README.md``, ``sequence_info.fasta`` and ``glycosylation.csv``.

        The folders are those the layout names after ``by`` (with
        ``"pdb/{protein}/{query}/{entry}"``: ``pdb/<protein>``); only
        folders that exist in the data root are written. Reference sequences
        come from the attribute (``FastaMatch`` or ``UniProtMatch``), the
        glycans modelled in each structure from the ``sequence`` step.
        ``validate`` and ``update`` write the folders of the entries they
        validated, ``write_readmes`` all of them.

        Args:
            by: The attribute the folders are named after.
            folders: Folders (relative to the data root) to write, or ``"all"``.

        Returns:
            The README files written.

        Raises:
            ValueError: If the layout has no folder named after ``by``.
        """
        return protein_folders.write_protein_folders(self, by, folders)

    def website(self, path: str | Path = "", *, protein: str = "protein", virus: str = "query",
                description: str = "title", resolution: str = "deposited.resolution",
                rwork: str = "deposited.r_work", rfree: str = "deposited.r_free",
                rmsd_median: str = "rmsd.rmsd_median",
                github: str = "", rerefinement: str = "pdb_redo"):
        """The table of insidecorona.net/our-database, one row per entry (superseded ones left out).

        Each text or number column is filled from a *source*: an entry field
        (``id``, ``title``, ``method``, ``path``, ...), ``query`` (the queries that
        matched the entry), an attribute, or a metric such as
        ``"molprobity.r_free"``; ``""`` leaves the column empty. Several
        values are joined with ``" / "``.

        Args:
            path: Also write the table here: ``.db``, ``.sqlite`` or
                ``.sqlite3`` for a SQLite file with a ``stats`` table (the
                schema of the original ``utils/database/stats.db``; replaced
                if it exists), or ``.json`` for the list the web page loads.
            protein: Source of ``protein``.
            virus: Source of ``virus``.
            description: Source of ``description``.
            resolution: Source of ``resolution``.
            rwork: Source of ``rwork``; the original table showed deposited values.
            rfree: Source of ``rfree``.
            rmsd_median: Source of ``rmsd_median``: by default the median
                RMSD to the other entries in the entry's folder (from the
                ``rmsd`` step; renamed from the original table's ``rmsd``).
            github: Link template for ``github``, with ``{path}`` (the entry's
                folder inside the data root) and ``{entry}``; ``""`` for none.
                The original: ``"https://github.com/thorn-lab/coronavirus_structural_task_force/tree/master/{path}"``.
            rerefinement: Validation step whose success sets ``hasRerefinement``.

        Returns:
            A pandas DataFrame with the columns of the original table.

        Raises:
            ValueError: For a source that is none of the above, or an unknown file type.
        """
        return website.website(self, path, protein=protein, virus=virus, description=description,
                               resolution=resolution, rwork=rwork, rfree=rfree, rmsd_median=rmsd_median,
                               github=github, rerefinement=rerefinement)
