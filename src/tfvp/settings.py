"""A database's definition as stored in the SQLite file, and which changes are structural.

A database is defined by its file, where its downloaded data go
(``data_root``), its queries, its attributes and its layout. ``tfvp.Database``
stores the definition in the database (``meta`` and ``query`` tables), with
``data_root`` relative to the database file, so ``tfvp.Database.open(database_path)``
reopens it and the folder can be moved. Run options (file types, validation
steps) are not part of the definition; they are arguments of each run.

Changing the definition of an existing database is structural, except for
adding a query or an attribute: changing, removing or reordering
attributes, changing or removing a query, or changing the layout or data
root needs ``accept_changes=True``.
"""

from __future__ import annotations

import os
from pathlib import Path

from tfvp.attributes import describe


def stored(data_root: Path | None, layout: str, attributes: dict, base: Path | None, tools: dict | None = None) -> dict:
    """The definition as stored in the database (queries are stored separately).

    Args:
        data_root: Folder for the downloaded data, if there is one yet.
        layout: Layout template.
        attributes: ``{name: attribute object}``.
        tools: ``{package: tfvp.tools.Tool}`` of the licensed steps.
        base: Folder of the database file; ``data_root`` is stored relative to it
            (absolute for a database in memory, ``None``).

    Returns:
        ``{"data_root", "layout", "attributes", "tools"}`` with attributes as
        descriptions (see ``tfvp.attributes.describe``) and tools as
        ``{"path", "version", "commands"}``.
    """
    root = Path(data_root).resolve() if data_root else None
    if root is not None:
        root = (Path(os.path.relpath(root, base)) if base else root).as_posix()
    return {"data_root": root,
            "layout": layout,
            "attributes": {name: describe(value) for name, value in attributes.items()},
            "tools": {name: {"path": tool.path, "version": tool.version, "commands": dict(tool.commands)}
                      for name, tool in sorted((tools or {}).items())}}


def structural_changes(old: dict | None, new: dict, old_queries: dict, new_queries: dict) -> list[str]:
    """Describe structural changes; adding a query or an attribute is not one.

    Args:
        old: ``stored()`` definition in the database (``None`` for a new database).
        new: ``stored()`` definition requested.
        old_queries: Stored ``{name: search node}``.
        new_queries: Requested ``{name: search node}``.

    Returns:
        One sentence per change.
    """
    changes = []
    for name, node in old_queries.items():
        if name not in new_queries:
            changes.append(f"query {name!r} was removed (its searched dates are forgotten; its entries stay; "
                           f"db.remove(queries={name!r}) removes them too)")
        elif new_queries[name] != node:
            changes.append(f"query {name!r} changed (it will be searched again from the beginning)")
    if old is None:
        return changes
    if old["data_root"] and old["data_root"] != new["data_root"]:  # setting the first one is fine
        changes.append(f"the data_root changed from {old['data_root']!r} to {new['data_root']!r} "
                       f"(entry folders are not moved)")
    if old["layout"] != new["layout"]:
        changes.append(f"the layout changed from {old['layout']!r} to {new['layout']!r} (folders will move)")
    after = "the attributes after it are computed again; folders may move"
    for name, description in old["attributes"].items():
        if name not in new["attributes"]:
            changes.append(f"attribute {name!r} was removed ({after})")
        elif new["attributes"][name] != description:
            changes.append(f"attribute {name!r} changed from {description!r} to {new['attributes'][name]!r} "
                           f"(it and {after})")
    for name, tool in (old.get("tools") or {}).items():
        now = (new.get("tools") or {}).get(name)
        if now is None:
            changes.append(f"tool {name!r} was removed (its steps no longer run; their results stay)")
            continue
        if now["version"] != tool["version"]:
            changes.append(f"tool {name!r} changed from version {tool['version']} to {now['version']} "
                           f"(its steps' results are redone)")
        if now["commands"] != tool["commands"]:
            changes.append(f"the commands of tool {name!r} changed from {tool['commands']} to {now['commands']} "
                           f"(the steps whose commands changed are redone)")
    for name, description in (old.get("file_types") or {}).items():
        now = (new.get("file_types") or {}).get(name)
        if now is None:
            changes.append(f"file type {name!r} was removed (its files stay; steps reading it get no input)")
        elif now != description:
            changes.append(f"file type {name!r} changed from {description!r} to {now!r} (new files are "
                           f"downloaded; the files already downloaded stay)")
    kept = [name for name in new["attributes"] if name in old["attributes"]]
    if kept != [name for name in old["attributes"] if name in new["attributes"]]:
        changes.append(f"the order of the attributes changed to {kept} (attributes see the ones before them, "
                       f"so those that moved and {after})")
    return changes
