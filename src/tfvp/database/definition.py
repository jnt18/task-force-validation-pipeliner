"""A database's definition: creating, opening and changing it, and reading it back with ``config()``."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from tfvp.database import settings as settings_io
from tfvp.database.settings import column_type, rebuild
from tfvp.search.base import Attribute, Cache
from tfvp.search.uniprot_match import UniProtMatch
from tfvp.download.downloader import Downloader
from tfvp.database.layout import BUILT_IN_FIELDS, check_template
from tfvp.search import runner as attribute_runner
from tfvp.rcsb import RcsbClient, load_query
from tfvp.database.store import FIXED_COLUMNS, Store

if TYPE_CHECKING:
    from tfvp.database import Database

NAME = re.compile(r"[A-Za-z0-9._-]+")
# Built-in validation steps, in run order (see tfvp.validate.registry).
# The UniProt protein each entity comes from names the folders by default (every entry also has its title).
DEFAULT_ATTRIBUTES: tuple = (UniProtMatch(),)
RESERVED = sorted({*BUILT_IN_FIELDS, *FIXED_COLUMNS["entity"], *FIXED_COLUMNS["entry"], "queries", "values",
                   "attributes", "rcsb", "cache"})
DEFAULT_LAYOUT = "{query}/{protein}/{entry}"
NO_OPTIONS: Mapping[str, dict] = MappingProxyType({})


class SettingsChanged(ValueError):
    """The definition changes something the database was built with."""


class MissingDataRoot(ValueError):
    """The database has no data root, which downloading and validating need."""


def _by_name(attributes: Sequence[object]) -> dict:
    """``{name: attribute}`` of the attributes given, checking each one and their names.

    Raises:
        TypeError: For something that is not an ``Attribute`` (an RCSB path as text, a dict).
        ValueError: For a name that is not a Python identifier, reserved, or used twice.
    """
    if isinstance(attributes, Mapping):
        raise TypeError("Pass attributes as a list, each with its name, e.g. "
                        "[RcsbAttribute('description', 'rcsb_polymer_entity.pdbx_description')]")
    found: dict[str, Attribute] = {}
    for value in attributes:
        if isinstance(value, str):
            raise TypeError(f"Attribute {value!r} is a string; pass RCSB paths as "
                            f"tfvp.search.rcsb_attribute.RcsbAttribute(name, {value!r})")
        if not isinstance(value, Attribute):
            raise TypeError(f"Attributes must be tfvp.search.base.Attribute objects, e.g. "
                            f"RcsbAttribute(name, path) or a subclass of your own; got {value!r}")
        name = value.name
        if not name.isidentifier() or name in RESERVED:
            raise ValueError(f"Attribute name {name!r} of {value!r} must be a Python identifier and not one of "
                             f"{RESERVED}")
        if name in found:
            raise ValueError(f"Two attributes are named {name!r}")
        found[name] = value
    return found


class DefinitionMixin:
    """Defining a database and opening it again (see ``Database``)."""

    def __init__(self, database_path: str | Path | None = None, *, queries: Mapping[str, object] = NO_OPTIONS,
                 data_root: str | Path | None = None, attributes: Sequence[object] = DEFAULT_ATTRIBUTES,
                 layout: str = DEFAULT_LAYOUT, tools: Mapping[str, object] = NO_OPTIONS,
                 file_types: Sequence[object] = (),
                 accept_changes: bool = False, read_existing: bool | None = None,
                 rcsb: Callable[[], RcsbClient] = RcsbClient, downloader: Callable[..., Downloader] = Downloader):
        from tfvp.download.base import FileType
        from tfvp.download.filetypes import BUILT_IN

        self.database_path = Path(database_path).resolve() if database_path else None
        self.layout_template = layout
        #: ``{name: Attribute}``, in the order given.
        self.attributes = _by_name(attributes)
        own: dict[str, FileType] = {}
        for value in file_types:
            if not isinstance(value, FileType):
                raise TypeError(f"File types must be tfvp.download.base.FileType objects, e.g. "
                                f"UrlFile(name, url); got {value!r}")
            if not value.name.isidentifier():
                raise ValueError(f"File type name {value.name!r} of {value!r} must be a Python identifier "
                                 f"(validators take it as {value.name or 'name'}_path)")
            if value.name in own:
                raise ValueError(f"Two file types are named {value.name!r}")
            own[value.name] = value
        #: ``{name: FileType}``: the built-in file types and the database's own (which may replace them).
        self.file_types = {**BUILT_IN, **own}
        self._own_file_types = own
        self.queries = {}
        for name, query in queries.items():
            if not NAME.fullmatch(name):
                raise ValueError(f"Query name {name!r} may only contain letters, digits, '-', '_' and '.'")
            self.queries[name] = load_query(query)
        for name, value in self.attributes.items():
            if value.level not in ("entity", "entry"):
                raise ValueError(f"Attribute {name!r} has level {value.level!r}; use 'entity' or 'entry'")
            attribute_runner.check_parameters(name, value, self.attributes)
        attribute_runner.order(self.attributes)  # raises for attributes reading each other in a circle
        check_template(layout, self.attributes)
        from tfvp.download.runner import check_parameters as check_download

        for name, file_type in own.items():
            check_download(name, file_type, [*FIXED_COLUMNS["entry"], "queries", *self.attributes])
        self.rcsb = rcsb()
        self._downloader = downloader

        if self.database_path is None:
            self.store = Store(":memory:")
        else:
            if not self.database_path.exists():
                print(f"Creating new database at {self.database_path}")
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            self.store = Store(self.database_path)
        try:
            stored_definition = self.store.get_meta("definition") or {}
            stored_root = stored_definition.get("data_root")
            base = self.database_path.parent if self.database_path else Path.cwd()
            stored_root = (base / stored_root).resolve() if stored_root else None
            self.tools = _tools(tools, stored_definition.get("tools") or {})
            self._data_root = Path(data_root).resolve() if data_root else stored_root  # else keep the stored one
            self._apply_definition(accept_changes)
            if self._data_root is not None:
                self._data_root.mkdir(parents=True, exist_ok=True)
                # A new database, or a new data root: read what is already there (asking first).
                if read_existing or (read_existing is None and self._data_root != stored_root):
                    self._read_existing(ask=read_existing is None)
        except Exception:
            self.store.close()
            raise

    @property
    def data_root(self) -> Path:
        """Folder for the downloaded data and validation results.

        Raises:
            MissingDataRoot: If none was given yet.
        """
        if self._data_root is None:
            where = f"tfvp.Database.open({str(self.database_path)!r}, data_root=...)" if self.database_path \
                else "tfvp.Database(..., data_root=...)"
            raise MissingDataRoot(f"This database has no data_root, the folder for downloads and validation "
                                  f"results; give it one with {where}")
        return self._data_root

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
        database_path = Path(database_path).resolve()
        if not database_path.is_file():
            raise FileNotFoundError(f"No database at {database_path}; create one with tfvp.Database(...)")
        store = Store(database_path)
        try:
            saved, stored_queries = store.get_meta("definition"), store.queries()
        finally:
            store.close()
        if saved is None:
            raise ValueError(f"{database_path} holds no definition; create one with tfvp.Database(...)")
        given = _by_name(attributes)
        stored_attributes = {}
        for name, description in saved["attributes"].items():
            if name in given:
                stored_attributes[name] = given[name]  # keeps its place
                continue
            try:
                stored_attributes[name] = rebuild(description)
            except ValueError as exc:
                raise ValueError(f"Attribute {name!r}: {exc}. Pass it when opening: "
                                 f"Database.open(database_path, attributes=[...])") from None
        given_types = {file_type.name: file_type for file_type in file_types}
        stored_types = {}
        for name, description in (saved.get("file_types") or {}).items():
            if name in given_types:
                continue
            try:
                stored_types[name] = rebuild(description)
            except ValueError as exc:
                raise ValueError(f"File type {name!r}: {exc}. Pass it when opening: "
                                 f"Database.open(database_path, file_types=[...])") from None
        return cls(database_path, data_root=data_root, queries={**stored_queries, **queries},
                   attributes=list({**stored_attributes, **given}.values()), layout=layout or saved["layout"],
                   tools=tools, file_types=list({**stored_types, **given_types}.values()), accept_changes=accept_changes, read_existing=read_existing, rcsb=rcsb,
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
        return {"database_path": self.database_path and str(self.database_path),
                "data_root": self._data_root and str(self._data_root), "queries": dict(self.queries),
                "attributes": list(self.attributes.values()), "layout": self.layout_template, "tools": dict(self.tools),
                "file_types": list(self._own_file_types.values())}

    def _shapes(self) -> dict[str, tuple[str, bool]]:
        """``{name: (level, many)}`` of the attributes, as the store needs them."""
        return {name: (value.level, value.many) for name, value in self.attributes.items()}

    def __repr__(self) -> str:
        return (f"Database({self.database_path and str(self.database_path)!r}, "
                f"data_root={self._data_root and str(self._data_root)!r}, "
                f"queries={list(self.queries)}, attributes={self.attributes!r}, layout={self.layout_template!r})")

    def _apply_definition(self, accept_changes: bool) -> None:
        """Compare the definition with the database's, then record it."""
        stored_queries = self.store.queries()
        old = self.store.get_meta("definition")
        new = settings_io.stored(self._data_root, self.layout_template, self.attributes,
                                 self.database_path and self.database_path.parent, self.tools)
        if self._own_file_types:
            new["file_types"] = {name: {"class": f"{type(value).__module__}:{type(value).__qualname__}",
                                        "settings": value.settings()}
                                 for name, value in self._own_file_types.items()}
        changes = settings_io.structural_changes(old, new, stored_queries, self.queries)
        if changes and not accept_changes:
            raise SettingsChanged("The definition changes what this database was built with:\n  - "
                                  + "\n  - ".join(changes)
                                  + "\nUndo the changes, or pass accept_changes=True to apply them.")
        before = (old or {}).get("attributes", {})
        for name, description in new["attributes"].items():
            attribute = self.attributes[name]
            if before.get(name) != description:
                reason = attribute.missing_requirements(**self._services(attribute.missing_requirements))
                if reason:
                    raise ValueError(f"Attribute {name!r} cannot work: {reason}")
        # An attribute keeps its values unless it changed or reads (directly or not) one that changed.
        changed = [name for name in before if new["attributes"].get(name) != before[name]]
        stale = [*changed, *sorted(attribute_runner.readers(self.attributes, changed))]
        for name in set(stored_queries) - set(self.queries):
            self.store.remove_query(name)
        for name, node in self.queries.items():
            if stored_queries.get(name) != node:
                self.store.save_query(name, node)
        self.store.sync_attribute_columns(
            {name: (value.level, column_type(value)) for name, value in self.attributes.items()}, stale)
        self.store.set_meta("definition", new)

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
        import shutil

        entries = [entries] if isinstance(entries, str) else list(entries)
        queries = [queries] if isinstance(queries, str) else list(queries)
        if not entries and not queries:
            raise ValueError("Name the entries or queries to remove: remove(entries=[...]) or remove(queries=[...])")
        labels = self.store.labels()
        if unknown := [name for name in queries if name not in self.queries and name not in labels]:
            raise KeyError(f"No query {', '.join(map(repr, unknown))}; the queries are {sorted(self.queries)}"
                           + (f" and the labels {labels}" if labels else ""))
        entries = [e.lower() for e in entries]
        known = {e["id"] for e in self.store.entries(entries, include_superseded=True)}
        if unknown := [e for e in entries if e not in known]:
            raise KeyError(f"No entry {', '.join(map(repr, unknown))} in this database")
        if delete_folders:
            self.data_root  # noqa: B018 - raises MissingDataRoot before anything is removed
        removed = [self.store.remove_query_and_entries(name) for name in queries]
        if entries:
            removed.append(self.store.remove_entries(entries))
        for name in queries:
            self.queries.pop(name, None)
        deleted = 0
        if delete_folders:
            for path in (path for r in removed for path in r["paths"]):
                folder = self.data_root / path if path else None
                if folder and folder.is_dir():
                    shutil.rmtree(folder)
                    deleted += 1
        if queries:
            self.layout()  # entries another query also found may have a new folder
        return {"entries": sum(len(r["entries"]) for r in removed),
                "entities": sum(len(r["entities"]) for r in removed), "folders_deleted": deleted}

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
        import sqlite3

        target = Path(database_path).resolve()
        if target.exists():
            raise FileExistsError(f"{target} exists; choose a new file")
        target.parent.mkdir(parents=True, exist_ok=True)
        copy = sqlite3.connect(target)
        try:
            self.store.db.backup(copy)
            definition = self.store.get_meta("definition")
            definition["data_root"] = settings_io.stored(self._data_root, "", {}, target.parent)["data_root"]
            with copy:
                copy.execute("UPDATE meta SET value = ? WHERE key = 'definition'", (json.dumps(definition),))
        finally:
            copy.close()
        return target

    def close(self) -> None:
        """Close the database connection."""
        self.store.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


    def _services(self, function) -> dict:
        """The services (``rcsb``, ``cache``) a function of an attribute takes, by its parameter names."""
        import inspect

        services = {"rcsb": self.rcsb, "cache": Cache(self.store)}
        return {name: value for name, value in services.items() if name in inspect.signature(function).parameters}


def _tools(given: Mapping[str, object], stored: Mapping[str, dict]) -> dict:
    """The database's licensed tools: the stored ones, updated with those given.

    Like the data root, tools belong to a computer: omitted ones are kept,
    a plain path only moves a stored tool (keeping its commands), and
    ``None`` removes one. A version that is not given is read from the
    program, else the stored one is kept.

    Raises:
        ValueError: For an unknown package, a command for a step of another
            package, or a version that cannot be determined.
    """
    from tfvp.validate.tools import PACKAGES, Tool, as_tool, detect_version
    from tfvp.validate.registry import LICENSED

    tools = {name: as_tool(value) for name, value in stored.items()}
    for name, value in given.items():
        if name not in PACKAGES:
            raise ValueError(f"Unknown tool {name!r}; the licensed packages are {list(PACKAGES)}")
        if value is None:
            tools.pop(name, None)
            continue
        tool = as_tool(value)
        if not isinstance(value, Tool) and name in tools:  # a new path for a stored tool
            tool = Tool(tool.path, None, dict(tools[name].commands))
        for step in tool.commands:
            if step not in LICENSED or LICENSED[step].package != name:
                steps = [s for s, cls in LICENSED.items() if cls.package == name]
                raise ValueError(f"Tool {name!r} has a command for {step!r}, which is not one of its steps {steps}")
        version = tool.version or detect_version(PACKAGES[name], tool) or (stored.get(name) or {}).get("version")
        if version is None:
            raise ValueError(f"Could not read the {PACKAGES[name].label} version in {tool.path}; give it: "
                             f"tools={{{name!r}: tfvp.validate.tools.Tool({tool.path!r}, version='...')}}")
        tools[name] = Tool(tool.path, version, dict(tool.commands))
    return tools
