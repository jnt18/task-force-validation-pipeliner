"""The search stage: RCSB search, attributes and folders."""

from __future__ import annotations

import logging
import shutil
import warnings
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from tfvp.attributes import level_of, many_of
from tfvp.layout import entry_path
from tfvp.store import gaps, merge_ranges

logger = logging.getLogger("tfvp")


class SearchMixin:
    """The search stage (``search``, and ``update``); each part is also a method."""

    def _windows(self, start, end, queries) -> dict[str, tuple[str | None, str]]:
        """Date range to search for each query; checked for all before anything is searched."""
        end = date.today().isoformat() if end == "today" else _iso(end)
        names = list(self.queries) if queries == "all" else list(queries)
        unknown = set(names) - set(self.queries)
        if unknown:
            raise ValueError(f"Unknown queries {sorted(unknown)}; the database has {list(self.queries)}")
        windows = {}
        for name in names:
            covered = self.store.coverage(name)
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
        counts = {"entities": 0, "entries": 0, "new_or_revised": 0, "superseded": 0}
        found: set[str] = set()
        for name, (first, last) in self._windows(start, end, queries).items():
            logger.info("Searching %s from %s to %s", name, first or "the beginning", last)
            entities = [{"id": i, "entry_id": i.rsplit("_", 1)[0]} for i in self.rcsb.search(self.queries[name],
                                                                                           first, last)]
            entries, replacements = self.rcsb.entries(sorted({e["entry_id"] for e in entities}))
            known = {e["id"] for e in entries}
            changed = self.store.upsert_entries(entries)
            for entry in entries:  # an entry read as local files that a search finds is an RCSB entry after all
                self.store.promote_local(entry["id"])
            for entry in entries:
                self.store.set_metrics(entry["id"], "deposited", entry["deposited"])
            kept = [e for e in entities if e["entry_id"] in known]
            self.store.upsert_entities(kept, name)
            self.store.clear_entry_attributes(changed)  # revised entries: fetch and compute again
            superseded = self.store.mark_superseded(replacements)
            self.store.add_coverage(name, first, last)
            counts["entities"] += len(entities)
            counts["entries"] += len(entries)
            counts["new_or_revised"] += len(changed)
            counts["superseded"] += len(superseded)
            found |= known
        counts["entry_ids"] = [e["id"] for e in self._entries(sorted(found))]  # superseded ones left out
        return counts


    def fetch_attributes(self) -> int:
        """Fetch or compute attribute values for the entities and entries that lack them.

        Attributes are computed in the order they are defined, each for the
        records without a value: new entities or entries, those of revised
        entries, and all of them when the attribute (or one before it) was
        added or changed. Each record carries the values of the attributes
        before it.

        Returns:
            Number of values stored.
        """
        stored = 0
        inputs: dict[str, tuple[str, bool]] = {}
        for name, attribute in self.attributes.items():
            level, many = level_of(attribute), many_of(attribute)
            records = self.store.records_without(name, level, inputs)
            if records:
                values = (attribute.compute(records, self._context()) if _takes_context(attribute)
                          else attribute.compute(records))
                self.store.set_attributes(name, level, {key: _shape(name, key, value, many)
                                                        for key, value in values.items()})
                stored += len(values)
            inputs[name] = (level, many)
        return stored

    def layout(self) -> int:
        """Assign each entry its folder, moving folders whose path changed.

        Returns:
            Number of entries whose folder was set or moved.
        """
        changed = 0
        for entry in self._entries():
            if entry["origin"] and entry["path"]:  # read from a folder already in the data root: it stays there
                continue
            path = entry_path(self.layout_template, entry)
            if path == entry["path"]:
                continue
            root = self._data_root  # without one nothing was downloaded, so there is nothing to move
            old = root / entry["path"] if root is not None and entry["path"] else None
            if old is not None and old.exists():
                new = root / path
                if new.exists():
                    warnings.warn(f"Cannot move {entry['id']} to {path}: folder exists; kept {entry['path']}")
                    continue
                new.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(new))
                _remove_empty_parents(old.parent, root)
            self.store.set_path(entry["id"], path)
            changed += 1
        return changed

    def _entries(self, ids: Sequence[str] | str = "all", include_superseded: bool = False) -> list[dict]:
        return self.store.entries(_entry_ids(ids), include_superseded=include_superseded, attributes=self._shapes())

    def _chosen_entries(self, ids: Sequence[str] | str) -> list[dict]:
        """The entries a method should work on (``entries=`` of download, validate, update, write_readmes).

        Raises:
            ValueError: If an ID is not in the database, or superseded.
        """
        rows = self._entries(ids)
        wanted = _entry_ids(ids)
        if wanted is not None:
            found = {row["id"] for row in rows}
            missing = [i for i in dict.fromkeys(wanted) if i not in found]
            if missing:
                stored = {row["id"]: row["superseded_by"] for row in self._entries(missing, include_superseded=True)}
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


    def coverage(self) -> dict[str, list[tuple[str | None, str]]]:
        """Date ranges each query has been searched for.

        Returns:
            ``{query: [(start, end), ...]}``; ``start=None`` means from the beginning.
        """
        return {name: merge_ranges(self.store.coverage(name)) for name in self.queries}



def _entry_ids(ids: Sequence[str] | str) -> list[str] | None:
    """Entry IDs as stored (lowercase), from a list, one ID, or ``"all"`` (``None``)."""
    if isinstance(ids, str):
        return None if ids == "all" else [ids.lower()]
    return [i.lower() for i in ids]


def _shape(name: str, key: str, value, many: bool):
    """A computed value as stored: a sorted unique list if ``many``, else a single value."""
    items = value if isinstance(value, (list, tuple, set)) else None
    if many:
        return sorted(dict.fromkeys(v for v in (items if items is not None else [value]) if v is not None), key=str)
    if items is None:
        return value
    items = list(dict.fromkeys(items))
    if len(items) > 1:
        raise TypeError(f"Attribute {name!r} gave several values for {key} ({items}); a class with several "
                        f"values per entity or entry sets many = True")
    return items[0] if items else None


def _takes_context(attribute) -> bool:
    import inspect

    return "context" in inspect.signature(attribute.compute).parameters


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
