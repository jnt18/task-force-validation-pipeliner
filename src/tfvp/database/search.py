"""The search stage: RCSB search, attributes and folders."""

from __future__ import annotations

import logging
import shutil
import warnings
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from tfvp.database import definition
from tfvp.database.layout import entry_path
from tfvp.database.store import gaps, merge_ranges

logger = logging.getLogger("tfvp")


def windows(db, start, end, queries) -> dict[str, tuple[str | None, str]]:
    """Date range to search for each query; checked for all before anything is searched."""
    end = date.today().isoformat() if end == "today" else _iso(end)
    names = list(db.queries) if queries == "all" else list(queries)
    unknown = set(names) - set(db.queries)
    if unknown:
        raise ValueError(f"Unknown queries {sorted(unknown)}; the database has {list(db.queries)}")
    windows = {}
    for name in names:
        covered = db.store.coverage(name)
        if start == "last_update":
            if not covered:
                raise ValueError(f"Query {name!r} has never been searched, so there is no last update. Pass "
                                 f"start='beginning' (or a date), e.g. search(start='beginning', "
                                 f"queries=[{name!r}]).")
            first = covered[-1][1]  # repeat the last day: later releases on the same day
        elif start == "beginning":
            first = None
        else:
            first = _iso(start)
        if first and first > end:
            raise ValueError(f"start {first} is after end {end}")
        missing = gaps([*covered, (first, end)])
        if missing:
            listed = ", ".join(f"{a} to {b}" for a, b in missing)
            warnings.warn(f"Query {name!r} has never been searched for {listed}; entries released or revised "
                          f"then are missing. Run with start/end set to fill the gap.", stacklevel=4)
        windows[name] = (first, end)
    return windows


def select(db, start: str | date = "last_update", end: str | date = "today",
           queries: Sequence[str] | str = "all") -> dict:
    """``Database.select``."""
    counts = {"entities": 0, "entries": 0, "new_or_revised": 0, "superseded": 0}
    found: set[str] = set()
    for name, (first, last) in windows(db, start, end, queries).items():
        logger.info("Searching %s from %s to %s", name, first or "the beginning", last)
        entities = [{"id": i, "entry_id": i.rsplit("_", 1)[0]} for i in db.rcsb.search(db.queries[name],
                                                                                       first, last)]
        entries, replacements = db.rcsb.entries(sorted({e["entry_id"] for e in entities}))
        known = {e["id"] for e in entries}
        changed = db.store.upsert_entries(entries)
        for entry in entries:  # an entry read as local files that a search finds is an RCSB entry after all
            db.store.promote_local(entry["id"])
        for entry in entries:
            db.store.set_metrics(entry["id"], "deposited", entry["deposited"])
        kept = [e for e in entities if e["entry_id"] in known]
        db.store.upsert_entities(kept, name)
        db.store.clear_entry_attributes(changed)  # revised entries: fetch and compute again
        superseded = db.store.mark_superseded(replacements)
        db.store.add_coverage(name, first, last)
        counts["entities"] += len(entities)
        counts["entries"] += len(entries)
        counts["new_or_revised"] += len(changed)
        counts["superseded"] += len(superseded)
        found |= known
    counts["entry_ids"] = [e["id"] for e in entry_records(db, sorted(found))]  # superseded ones left out
    return counts


def fetch_attributes(db) -> int:
    """``Database.fetch_attributes``."""
    from tfvp.search import runner

    stored = 0
    for name in runner.order(db.attributes):
        attribute = db.attributes[name]
        level, many = attribute.level, attribute.many
        reads = {other: (db.attributes[other].level, db.attributes[other].many)
                 for other in runner.dependencies(attribute, db.attributes)}
        rows = db.store.records_without(name, level, reads)
        if not rows:
            continue
        for row in rows:
            row.setdefault("entry_id", row["id"])
        columns = [c for c in runner.parameters(attribute) if c in runner.ENTRY_COLUMNS]
        if columns:
            entries = {e["id"]: e for e in db.store.entries({r["entry_id"] for r in rows},
                                                              include_superseded=True)}
            for row in rows:
                entry = entries.get(row["entry_id"], {})
                row.update({column: entry.get(column) for column in columns})
        values = runner.compute_attribute(attribute, rows, **definition.services(db, attribute.compute))
        db.store.set_attributes(name, level, {row["id"]: runner.shape(name, row["id"], value, many)
                                                for row, value in zip(rows, values)})
        stored += len(rows)
    return stored


def layout(db) -> int:
    """``Database.layout``."""
    changed = 0
    for entry in entry_records(db):
        if entry["origin"] and entry["path"]:  # read from a folder already in the data root: it stays there
            continue
        path = entry_path(db.layout_template, entry)
        if path == entry["path"]:
            continue
        root = db._data_root  # without one nothing was downloaded, so there is nothing to move
        old = root / entry["path"] if root is not None and entry["path"] else None
        if old is not None and old.exists():
            new = root / path
            if new.exists():
                warnings.warn(f"Cannot move {entry['id']} to {path}: folder exists; kept {entry['path']}")
                continue
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), str(new))
            _remove_empty_parents(old.parent, root)
        db.store.set_path(entry["id"], path)
        changed += 1
    return changed


def entry_records(db, ids: Sequence[str] | str = "all", include_superseded: bool = False) -> list[dict]:
    return db.store.entries(_entry_ids(ids), include_superseded=include_superseded, attributes=definition.shapes(db))


def chosen_entries(db, ids: Sequence[str] | str) -> list[dict]:
    """The entries a method should work on (``entries=`` of download, validate, update, write_readmes).

    Raises:
        ValueError: If an ID is not in the database, or superseded.
    """
    rows = entry_records(db, ids)
    wanted = _entry_ids(ids)
    if wanted is not None:
        found = {row["id"] for row in rows}
        missing = [i for i in dict.fromkeys(wanted) if i not in found]
        if missing:
            stored = {row["id"]: row["superseded_by"] for row in entry_records(db, missing, include_superseded=True)}
            superseded = [f"{i} (superseded by {stored[i]})" for i in missing if i in stored]
            unknown = [i for i in missing if i not in stored]
            parts = []
            if unknown:
                parts.append(f"not in the database: {', '.join(unknown)}. Add entries with a query and "
                             "db.search(), or download an entry's files without a database with a file type's "
                             "download(), e.g. tfvp.download.filetypes.Model('cif').download('5rvt', 'structures/5rvt')")
            if superseded:
                parts.append(f"superseded: {', '.join(superseded)}")
            raise ValueError("Entries " + "; ".join(parts))
    return rows


def coverage(db) -> dict[str, list[tuple[str | None, str]]]:
    """``Database.coverage``."""
    return {name: merge_ranges(db.store.coverage(name)) for name in db.queries}


def _entry_ids(ids: Sequence[str] | str) -> list[str] | None:
    """Entry IDs as stored (lowercase), from a list, one ID, or ``"all"`` (``None``)."""
    if isinstance(ids, str):
        return None if ids == "all" else [ids.lower()]
    return [i.lower() for i in ids]


def _iso(value) -> str:
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError(f"Expected a date (YYYY-MM-DD), got {value!r}") from None


def _date_text(value) -> str:
    return value if isinstance(value, str) and not value[:1].isdigit() else _iso(value)


def _remove_empty_parents(folder: Path, root: Path) -> None:
    while folder != root and folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent
