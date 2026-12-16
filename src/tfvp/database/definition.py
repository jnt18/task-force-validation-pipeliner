"""A database's definition: creating, opening and changing it, and reading it back with ``config()``."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from tfvp.database import existing
from tfvp.database import settings as settings_io
from tfvp.database.layout import BUILT_IN_FIELDS, check_template
from tfvp.database.settings import column_type, rebuild
from tfvp.database.store import FIXED_COLUMNS, Store
from tfvp.download.downloader import Downloader
from tfvp.rcsb import RcsbClient, load_query
from tfvp.search import runner as attribute_runner
from tfvp.search.base import Attribute, Cache
from tfvp.search.uniprot_match import UniProtMatch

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


def create(db, database_path: str | Path | None = None, *, queries: Mapping[str, object] = NO_OPTIONS,
             data_root: str | Path | None = None, attributes: Sequence[object] = DEFAULT_ATTRIBUTES,
             layout: str = DEFAULT_LAYOUT, tools: Mapping[str, object] = NO_OPTIONS,
             file_types: Sequence[object] = (),
             accept_changes: bool = False, read_existing: bool | None = None,
             rcsb: Callable[[], RcsbClient] = RcsbClient, downloader: Callable[..., Downloader] = Downloader):
    from tfvp.download.base import FileType
    from tfvp.download.filetypes import BUILT_IN

    db.database_path = Path(database_path).resolve() if database_path else None
    db.layout_template = layout
    #: ``{name: Attribute}``, in the order given.
    db.attributes = _by_name(attributes)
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
    db.file_types = {**BUILT_IN, **own}
    db._own_file_types = own
    db.queries = {}
    for name, query in queries.items():
        if not NAME.fullmatch(name):
            raise ValueError(f"Query name {name!r} may only contain letters, digits, '-', '_' and '.'")
        db.queries[name] = load_query(query)
    for name, value in db.attributes.items():
        if value.level not in ("entity", "entry"):
            raise ValueError(f"Attribute {name!r} has level {value.level!r}; use 'entity' or 'entry'")
        attribute_runner.check_parameters(name, value, db.attributes)
    attribute_runner.order(db.attributes)  # raises for attributes reading each other in a circle
    check_template(layout, db.attributes)
    from tfvp.download.runner import check_parameters as check_download

    for name, file_type in own.items():
        check_download(name, file_type, [*FIXED_COLUMNS["entry"], "queries", *db.attributes])
    db.rcsb = rcsb()
    db._downloader = downloader

    if db.database_path is None:
        db.store = Store(":memory:")
    else:
        if not db.database_path.exists():
            print(f"Creating new database at {db.database_path}")
        db.database_path.parent.mkdir(parents=True, exist_ok=True)
        db.store = Store(db.database_path)
    try:
        stored_definition = db.store.get_meta("definition") or {}
        stored_root = stored_definition.get("data_root")
        base = db.database_path.parent if db.database_path else Path.cwd()
        stored_root = (base / stored_root).resolve() if stored_root else None
        db.tools = _tools(tools, stored_definition.get("tools") or {})
        db._data_root = Path(data_root).resolve() if data_root else stored_root  # else keep the stored one
        apply_definition(db, accept_changes)
        if db._data_root is not None:
            db._data_root.mkdir(parents=True, exist_ok=True)
            # A new database, or a new data root: read what is already there (asking first).
            if read_existing or (read_existing is None and db._data_root != stored_root):
                existing.read_existing(db, ask=read_existing is None)
    except Exception:
        db.store.close()
        raise


def data_root(db) -> Path:
    """``Database.data_root``."""
    if db._data_root is None:
        where = f"tfvp.Database.open({str(db.database_path)!r}, data_root=...)" if db.database_path \
            else "tfvp.Database(..., data_root=...)"
        raise MissingDataRoot(f"This database has no data_root, the folder for downloads and validation "
                              f"results; give it one with {where}")
    return db._data_root


def open_database(cls, database_path: str | Path, *, data_root: str | Path | None = None,
         queries: Mapping[str, object] = NO_OPTIONS, attributes: Sequence[object] = (),
         layout: str = "", tools: Mapping[str, object] = NO_OPTIONS,
         file_types: Sequence[object] = (), accept_changes: bool = False,
         read_existing: bool | None = None, rcsb: Callable[[], RcsbClient] = RcsbClient,
         downloader: Callable[..., Downloader] = Downloader) -> "Database":
    """``Database.open``."""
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
               tools=tools, file_types=list({**stored_types, **given_types}.values()), accept_changes=accept_changes,
               read_existing=read_existing, rcsb=rcsb, downloader=downloader)


def config(db) -> dict:
    """``Database.config``."""
    return {"database_path": db.database_path and str(db.database_path),
            "data_root": db._data_root and str(db._data_root), "queries": dict(db.queries),
            "attributes": list(db.attributes.values()), "layout": db.layout_template, "tools": dict(db.tools),
            "file_types": list(db._own_file_types.values())}


def shapes(db) -> dict[str, tuple[str, bool]]:
    """``{name: (level, many)}`` of the attributes, as the store needs them."""
    return {name: (value.level, value.many) for name, value in db.attributes.items()}


def apply_definition(db, accept_changes: bool) -> None:
    """Compare the definition with the database's, then record it."""
    stored_queries = db.store.queries()
    old = db.store.get_meta("definition")
    new = settings_io.stored(db._data_root, db.layout_template, db.attributes,
                             db.database_path and db.database_path.parent, db.tools)
    if db._own_file_types:
        new["file_types"] = {name: {"class": f"{type(value).__module__}:{type(value).__qualname__}",
                                    "settings": value.settings()}
                             for name, value in db._own_file_types.items()}
    changes = settings_io.structural_changes(old, new, stored_queries, db.queries)
    if changes and not accept_changes:
        raise SettingsChanged("The definition changes what this database was built with:\n  - "
                              + "\n  - ".join(changes)
                              + "\nUndo the changes, or pass accept_changes=True to apply them.")
    before = (old or {}).get("attributes", {})
    for name, description in new["attributes"].items():
        attribute = db.attributes[name]
        if before.get(name) != description:
            reason = attribute.missing_requirements(**services(db, attribute.missing_requirements))
            if reason:
                raise ValueError(f"Attribute {name!r} cannot work: {reason}")
    # An attribute keeps its values unless it changed or reads (directly or not) one that changed.
    changed = [name for name in before if new["attributes"].get(name) != before[name]]
    stale = [*changed, *sorted(attribute_runner.readers(db.attributes, changed))]
    for name in set(stored_queries) - set(db.queries):
        db.store.remove_query(name)
    for name, node in db.queries.items():
        if stored_queries.get(name) != node:
            db.store.save_query(name, node)
    db.store.sync_attribute_columns(
        {name: (value.level, column_type(value)) for name, value in db.attributes.items()}, stale)
    db.store.set_meta("definition", new)


def remove(db, entries: Sequence[str] | str = (), queries: Sequence[str] | str = (),
           delete_folders: bool = False) -> dict:
    """``Database.remove``."""
    import shutil

    entries = [entries] if isinstance(entries, str) else list(entries)
    queries = [queries] if isinstance(queries, str) else list(queries)
    if not entries and not queries:
        raise ValueError("Name the entries or queries to remove: remove(entries=[...]) or remove(queries=[...])")
    labels = db.store.labels()
    if unknown := [name for name in queries if name not in db.queries and name not in labels]:
        raise KeyError(f"No query {', '.join(map(repr, unknown))}; the queries are {sorted(db.queries)}"
                       + (f" and the labels {labels}" if labels else ""))
    entries = [e.lower() for e in entries]
    known = {e["id"] for e in db.store.entries(entries, include_superseded=True)}
    if unknown := [e for e in entries if e not in known]:
        raise KeyError(f"No entry {', '.join(map(repr, unknown))} in this database")
    if delete_folders:
        db.data_root  # noqa: B018 - raises MissingDataRoot before anything is removed
    removed = [db.store.remove_query_and_entries(name) for name in queries]
    if entries:
        removed.append(db.store.remove_entries(entries))
    for name in queries:
        db.queries.pop(name, None)
    deleted = 0
    if delete_folders:
        for path in (path for r in removed for path in r["paths"]):
            folder = db.data_root / path if path else None
            if folder and folder.is_dir():
                shutil.rmtree(folder)
                deleted += 1
    if queries:
        db.layout()  # entries another query also found may have a new folder
    return {"entries": sum(len(r["entries"]) for r in removed),
            "entities": sum(len(r["entities"]) for r in removed), "folders_deleted": deleted}


def save(db, database_path: str | Path) -> Path:
    """``Database.save``."""
    import sqlite3

    target = Path(database_path).resolve()
    if target.exists():
        raise FileExistsError(f"{target} exists; choose a new file")
    target.parent.mkdir(parents=True, exist_ok=True)
    copy = sqlite3.connect(target)
    try:
        db.store.db.backup(copy)
        definition = db.store.get_meta("definition")
        definition["data_root"] = settings_io.stored(db._data_root, "", {}, target.parent)["data_root"]
        with copy:
            copy.execute("UPDATE meta SET value = ? WHERE key = 'definition'", (json.dumps(definition),))
    finally:
        copy.close()
    return target


def close(db) -> None:
    """``Database.close``."""
    db.store.close()


def services(db, function) -> dict:
    """The services (``rcsb``, ``cache``) a function of an attribute takes, by its parameter names."""
    import inspect

    services = {"rcsb": db.rcsb, "cache": Cache(db.store)}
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
    from tfvp.validate.registry import LICENSED
    from tfvp.validate.tools import PACKAGES, Tool, as_tool, detect_version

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
