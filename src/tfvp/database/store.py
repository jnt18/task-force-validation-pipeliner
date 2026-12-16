"""SQLite storage for a database (``tfvp.sqlite``).

The database is the source of truth: which entries and entities
the queries matched, their metadata and attributes, which date ranges each query
has covered, the state of every downloaded file and the outcome of every
validation step. All dates are ISO text (``YYYY-MM-DD``); timestamps are UTC
ISO text.

Schema changes are numbered migrations in ``MIGRATIONS``; opening a database
applies the ones it has not seen yet.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DB_NAME = "tfvp.sqlite"

MIGRATIONS = [
    """
    -- The definition (JSON values: data root, layout, attributes) and bookkeeping.
    CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE query (
        name TEXT PRIMARY KEY,
        json TEXT NOT NULL,          -- the RCSB Search API node
        added TEXT NOT NULL
    );
    -- Date ranges a query has been searched for. start NULL = from the beginning.
    CREATE TABLE coverage (
        query TEXT NOT NULL REFERENCES query(name) ON DELETE CASCADE,
        start TEXT,
        end TEXT NOT NULL
    );
    -- One row per PDB entry; entry-level attributes are added as columns.
    CREATE TABLE entry (
        id TEXT PRIMARY KEY,
        title TEXT,
        method TEXT,
        release_date TEXT,
        revision_date TEXT,
        version TEXT,                -- "major.minor" revision
        emdb_ids TEXT,               -- JSON list
        has_experimental_data INTEGER,
        path TEXT,                   -- folder relative to the data root
        superseded_by TEXT,
        added TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    -- One row per polymer entity a query matched; entity-level attributes are added as columns.
    CREATE TABLE entity (
        id TEXT PRIMARY KEY,         -- e.g. "6m0j_2"
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE
    );
    CREATE INDEX entity_entry ON entity(entry_id);
    CREATE TABLE entity_query (
        entity_id TEXT NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
        query TEXT NOT NULL REFERENCES query(name) ON DELETE CASCADE,
        PRIMARY KEY (entity_id, query)
    );
    -- Which attribute values were computed (a computed value may be NULL).
    CREATE TABLE attribute_done (
        level TEXT NOT NULL,         -- entity or entry
        id TEXT NOT NULL,
        name TEXT NOT NULL,
        PRIMARY KEY (level, id, name)
    );
    -- Data computed attributes fetched from elsewhere (e.g. UniProt entries), so
    -- names stay the same across runs and nothing is fetched twice.
    CREATE TABLE cache (
        namespace TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT NOT NULL,         -- JSON
        fetched TEXT NOT NULL,
        PRIMARY KEY (namespace, key)
    );
    -- One row per file an entry needs. status: ok, unavailable (not deposited
    -- or not provided), error, deleted (removed after validation by update()).
    CREATE TABLE file (
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        name TEXT NOT NULL,          -- file name inside the entry folder
        kind TEXT NOT NULL,          -- cif, pdb, sf_cif, mtz, em_map, em_header
        url TEXT,
        revision TEXT,               -- entry version the file belongs to
        status TEXT NOT NULL,
        size INTEGER,
        transient INTEGER NOT NULL DEFAULT 0,  -- fetched by update(), deleted after validation
        error TEXT,
        updated TEXT NOT NULL,
        PRIMARY KEY (entry_id, name)
    );
    CREATE TABLE validation (
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        step TEXT NOT NULL,
        step_version INTEGER NOT NULL,
        entry_version TEXT,
        status TEXT NOT NULL,
        result TEXT,                 -- JSON from Validator.summarize
        finished TEXT NOT NULL,
        PRIMARY KEY (entry_id, step)
    );
    -- Numbers from validation results (see Validator.metrics) and, as step
    -- "deposited", the resolution and R values from the entry's header; one row each.
    CREATE TABLE metric (
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        step TEXT NOT NULL,
        name TEXT NOT NULL,
        value REAL,
        PRIMARY KEY (entry_id, step, name)
    );
    CREATE TABLE run (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        started TEXT NOT NULL,
        finished TEXT,
        start_date TEXT,
        end_date TEXT,
        summary TEXT                 -- JSON
    );
    """,
    """
    -- Every revision of an entry a search has seen (RCSB only reports the latest), for the weekly reports.
    CREATE TABLE revision (
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        version TEXT NOT NULL,
        revision_date TEXT,
        PRIMARY KEY (entry_id, version)
    );
    INSERT OR IGNORE INTO revision SELECT id, version, revision_date FROM entry WHERE version IS NOT NULL;
    -- Structure comparisons of the rmsd step, one row per pair of entries (entry_1 < entry_2):
    -- the chain pair with the lowest Calpha/P RMSD, for the entries' versions at the time.
    CREATE TABLE rmsd_pair (
        entry_1 TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        entry_2 TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        version_1 TEXT,
        version_2 TEXT,
        chain_1 TEXT,
        chain_2 TEXT,
        rmsd REAL,                   -- NULL: no chains to compare
        aligned_atoms INTEGER,
        settings TEXT NOT NULL,      -- JSON: the step options the pair was computed with
        computed TEXT NOT NULL,
        PRIMARY KEY (entry_1, entry_2)
    );
    """,
    """
    -- Entries read from folders already in the data root keep their folder (layout() does not move them).
    -- origin: NULL = found by a search; 'rcsb' = read from a folder, an RCSB entry; 'local' = read from a
    -- folder, not an RCSB entry (its metadata from the model file; never downloaded or searched).
    ALTER TABLE entry ADD COLUMN origin TEXT;
    """,
    """
    -- Each file type's download for an entry, as the validation table records each step:
    -- the download counterpart, which says whether a file type still needs downloading.
    -- status: ok (files), not_applicable (no files for this entry), unavailable (the server
    -- has none) or error: ... (retried next run); files: JSON list of the file names it gave.
    CREATE TABLE download (
        entry_id TEXT NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        file_type TEXT NOT NULL,
        entry_version TEXT,
        status TEXT NOT NULL,
        files TEXT NOT NULL DEFAULT '[]',
        finished TEXT NOT NULL,
        PRIMARY KEY (entry_id, file_type)
    );
    """,
]
LEVELS = ("entity", "entry")
# Columns tfvp itself needs; every other column of entity and entry is an attribute.
FIXED_COLUMNS = {
    "entity": ("id", "entry_id"),
    "entry": ("id", "title", "method", "release_date", "revision_date", "version", "emdb_ids", "has_experimental_data",
              "path", "superseded_by", "added", "updated", "origin"),
}


def now() -> str:
    """Current UTC time as ISO text (microseconds, so events within a second keep their order)."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def merge_ranges(ranges: Iterable[tuple[str | None, str]]) -> list[tuple[str | None, str]]:
    """Merge overlapping or adjacent date ranges.

    Args:
        ranges: ``(start, end)`` pairs of ISO dates; ``start=None`` means
            from the beginning.

    Returns:
        Sorted, non-overlapping ranges. Ranges that touch (one ends the day
        before the next starts) are merged.
    """
    ordered = sorted(ranges, key=lambda r: (r[0] is not None, r[0] or ""))
    merged: list[list] = []
    for start, end in ordered:
        if merged and (start is None or _day(start) <= _day(merged[-1][1]) + timedelta(days=1)):
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [tuple(r) for r in merged]


def gaps(ranges: Iterable[tuple[str | None, str]]) -> list[tuple[str, str]]:
    """Dates missing between merged ranges.

    Args:
        ranges: ``(start, end)`` pairs, as for ``merge_ranges``.

    Returns:
        ``(first_missing_day, last_missing_day)`` pairs.
    """
    merged = merge_ranges(ranges)
    return [((_day(a[1]) + timedelta(days=1)).isoformat(), (_day(b[0]) - timedelta(days=1)).isoformat())
            for a, b in zip(merged, merged[1:])]


class Store:
    """Connection to the SQLite file behind a ``tfvp.Database``.

    Args:
        path: Database file; created with the current schema if missing.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    def _migrate(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            with self.db:
                self.db.executescript(script)
                self.db.execute(f"PRAGMA user_version = {number}")

    def close(self) -> None:
        """Close the connection."""
        self.db.close()

    # Settings snapshot ------------------------------------------------------------

    def get_meta(self, key: str):
        """A stored setting.

        Args:
            key: Setting name.

        Returns:
            The decoded JSON value, or ``None`` if unset.
        """
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else json.loads(row["value"])

    def set_meta(self, key: str, value) -> None:
        """Store a setting.

        Args:
            key: Setting name.
            value: JSON-serialisable value.
        """
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value, sort_keys=True)))

    # Cache for computed attributes -------------------------------------------------

    def cache_get(self, namespace: str, keys: Iterable[str] | str = "all") -> dict[str, object]:
        """Cached values.

        Args:
            namespace: E.g. ``"uniprot"``.
            keys: Keys to look up, or ``"all"``.

        Returns:
            ``{key: value}`` for the keys found, in the order they were stored.
        """
        if keys == "all":
            rows = self.db.execute("SELECT key, value FROM cache WHERE namespace = ? ORDER BY rowid", (namespace,))
            return {r["key"]: json.loads(r["value"]) for r in rows}
        found = {}
        keys = list(keys)
        for start in range(0, len(keys), 500):
            chunk = keys[start:start + 500]
            rows = self.db.execute(f"SELECT key, value FROM cache WHERE namespace = ? AND key IN "
                                   f"({', '.join('?' * len(chunk))}) ORDER BY rowid", (namespace, *chunk))
            found.update({r["key"]: json.loads(r["value"]) for r in rows})
        return found

    def cache_set(self, namespace: str, values: dict[str, object]) -> None:
        """Store values in the cache.

        Args:
            namespace: E.g. ``"uniprot"``.
            values: ``{key: JSON-serialisable value}``.
        """
        stamp = now()
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?)",
                                [(namespace, key, json.dumps(value), stamp) for key, value in values.items()])

    # Queries and their coverage -------------------------------------------------

    def queries(self) -> dict[str, dict]:
        """Stored queries (not labels).

        Returns:
            ``{name: search node}``.
        """
        return {r["name"]: json.loads(r["json"]) for r in self.db.execute("SELECT name, json FROM query")
                if r["json"] != "null"}

    def labels(self) -> list[str]:
        """Query names read from folders that name no query of the database; never searched.

        Returns:
            The names, sorted.
        """
        return [r[0] for r in self.db.execute("SELECT name FROM query WHERE json = 'null' ORDER BY name")]

    def add_label(self, name: str) -> None:
        """Store a label: a query name from a folder, without a search behind it.

        Args:
            name: The name.
        """
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO query VALUES (?, 'null', ?)", (name, now()))

    def add_entities(self, entities: Iterable[dict], queries: Iterable[str] = ()) -> None:
        """Insert entities, linked to queries or labels (if any).

        Args:
            entities: Dicts with ``id`` and ``entry_id`` (lowercase).
            queries: Names of stored queries or labels.
        """
        queries = list(queries)
        with self.db:
            for entity in entities:
                self.db.execute("INSERT OR IGNORE INTO entity (id, entry_id) VALUES (?, ?)",
                                (entity["id"], entity["entry_id"]))
                self.db.executemany("INSERT OR IGNORE INTO entity_query VALUES (?, ?)",
                                    [(entity["id"], query) for query in queries])

    def set_origin(self, entry_id: str, origin: str | None) -> None:
        """Mark an entry as read from a folder (``"rcsb"`` or ``"local"``).

        Args:
            entry_id: Entry ID.
            origin: ``"rcsb"``, ``"local"`` or ``None``.
        """
        with self.db:
            self.db.execute("UPDATE entry SET origin = ? WHERE id = ?", (origin, entry_id))

    def promote_local(self, entry_id: str) -> None:
        """Mark a local entry (read from a folder) as an RCSB entry, once a search found it.

        Args:
            entry_id: Entry ID.
        """
        with self.db:
            self.db.execute("UPDATE entry SET origin = 'rcsb' WHERE id = ? AND origin = 'local'", (entry_id,))

    def mark_attributes_done(self, level: str, ids: Iterable[str], names: Iterable[str]) -> None:
        """Record attributes as computed for records whose values are set otherwise (or unknown).

        Args:
            level: ``"entity"`` or ``"entry"``.
            ids: Record IDs.
            names: Attribute names.
        """
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO attribute_done VALUES (?, ?, ?)",
                                [(level, record, name) for record in ids for name in names])

    def save_query(self, name: str, node: dict) -> None:
        """Store a query. Replacing one forgets its coverage and its matches.

        Args:
            name: Query name.
            node: RCSB search node.
        """
        with self.db:
            self.db.execute("DELETE FROM query WHERE name = ?", (name,))  # cascades to coverage and matches
            self.db.execute("INSERT INTO query VALUES (?, ?, ?)", (name, json.dumps(node, sort_keys=True), now()))

    def remove_query(self, name: str) -> None:
        """Forget a query, its coverage and its matches; the entries stay.

        Args:
            name: Query name.
        """
        with self.db:
            self.db.execute("DELETE FROM query WHERE name = ?", (name,))

    def remove_query_and_entries(self, name: str) -> dict:
        """Forget a query with everything only it found: entities, entries and their results.

        Entities another query also matched stay, and so do entries with such
        an entity (they keep that entity only).

        Args:
            name: Query name.

        Returns:
            As ``remove_entries``.
        """
        with self.db:
            entities = [r[0] for r in self.db.execute(
                "SELECT entity_id FROM entity_query WHERE query = ? AND entity_id NOT IN "
                "(SELECT entity_id FROM entity_query WHERE query != ?) ORDER BY entity_id", (name, name))]
            removed = self._remove(entities, sorted({e.rsplit("_", 1)[0] for e in entities}))
            self.db.execute("DELETE FROM query WHERE name = ?", (name,))  # and its coverage and matches
        return removed

    def remove_entries(self, ids: Iterable[str]) -> dict:
        """Forget entries with their entities, attribute values, files and results.

        The dates searched stay, so a search over them does not find the
        entries again unless it is told to (``start``/``end`` covering them).

        Args:
            ids: Entry IDs (lowercase).

        Returns:
            ``{"entities": [...], "entries": [...], "paths": [...]}``: the IDs
            removed and the folders of the entries removed (relative to the
            data root; ``None`` for entries without one).
        """
        ids = sorted(set(ids))
        with self.db:
            entities = [r[0] for r in self.db.execute(
                f"SELECT id FROM entity WHERE entry_id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)]
            return self._remove(entities, ids)

    def _remove(self, entities: list[str], candidates: list[str]) -> dict:
        """Delete entities, then those of the candidate entries left without entities (inside a transaction)."""
        self.db.executemany("DELETE FROM entity WHERE id = ?", [(e,) for e in entities])
        rows = self.db.execute(
            f"SELECT id, path FROM entry WHERE id IN ({','.join('?' * len(candidates))}) AND NOT EXISTS "
            "(SELECT 1 FROM entity WHERE entity.entry_id = entry.id) ORDER BY id", candidates).fetchall()
        entries, paths = [r[0] for r in rows], [r[1] for r in rows]
        # files, validation results, metrics, revisions and RMSD pairs go with the entry (ON DELETE CASCADE)
        self.db.executemany("DELETE FROM entry WHERE id = ?", [(e,) for e in entries])
        self.db.executemany("DELETE FROM attribute_done WHERE level = 'entity' AND id = ?", [(e,) for e in entities])
        self.db.executemany("DELETE FROM attribute_done WHERE level = 'entry' AND id = ?", [(e,) for e in entries])
        return {"entities": entities, "entries": entries, "paths": paths}

    def coverage(self, query: str) -> list[tuple[str | None, str]]:
        """Merged date ranges already searched for a query.

        Args:
            query: Query name.

        Returns:
            Sorted ``(start, end)`` ranges; ``start=None`` means from the beginning.
        """
        rows = self.db.execute("SELECT start, end FROM coverage WHERE query = ?", (query,)).fetchall()
        return merge_ranges((r["start"], r["end"]) for r in rows)

    def add_coverage(self, query: str, start: str | None, end: str) -> None:
        """Record that a query was searched for ``start``–``end`` (merged with earlier ranges).

        Args:
            query: Query name.
            start: First day, or ``None`` for from the beginning.
            end: Last day.
        """
        merged = merge_ranges([*self.coverage(query), (start, end)])
        with self.db:
            self.db.execute("DELETE FROM coverage WHERE query = ?", (query,))
            self.db.executemany("INSERT INTO coverage VALUES (?, ?, ?)", [(query, s, e) for s, e in merged])

    # Entries and entities ------------------------------------------------------

    def upsert_entries(self, entries: Iterable[dict]) -> list[str]:
        """Insert or update entries from RCSB metadata.

        Args:
            entries: Dicts with the ``entry`` columns (``id`` lowercase).

        Returns:
            IDs whose version changed (revised) or that are new.
        """
        changed = []
        stamp = now()
        columns = ("title", "method", "release_date", "revision_date", "version", "emdb_ids", "has_experimental_data")
        with self.db:
            for entry in entries:
                row = self.db.execute("SELECT version FROM entry WHERE id = ?", (entry["id"],)).fetchone()
                values = [json.dumps(entry[c]) if c == "emdb_ids" else entry.get(c) for c in columns]
                if row is None:
                    self.db.execute(
                        f"INSERT INTO entry (id, {', '.join(columns)}, added, updated) "
                        f"VALUES ({', '.join('?' * (len(columns) + 3))})",
                        (entry["id"], *values, stamp, stamp))
                    changed.append(entry["id"])
                else:
                    self.db.execute(
                        f"UPDATE entry SET {', '.join(f'{c} = ?' for c in columns)}, updated = ? WHERE id = ?",
                        (*values, stamp, entry["id"]))
                    if row["version"] != entry.get("version"):
                        changed.append(entry["id"])
                if entry.get("version"):
                    self.db.execute("INSERT OR IGNORE INTO revision VALUES (?, ?, ?)",
                                    (entry["id"], entry["version"], entry.get("revision_date")))
        return changed

    def upsert_entities(self, entities: Iterable[dict], query: str) -> None:
        """Insert entities and link them to the query that matched them.

        Args:
            entities: Dicts with ``id`` and ``entry_id`` (lowercase).
            query: Name of the query that matched them.
        """
        with self.db:
            for entity in entities:
                self.db.execute("INSERT INTO entity (id, entry_id) VALUES (?, ?) "
                                "ON CONFLICT(id) DO UPDATE SET entry_id = excluded.entry_id",
                                (entity["id"], entity["entry_id"]))
                self.db.execute("INSERT OR IGNORE INTO entity_query VALUES (?, ?)", (entity["id"], query))

    def mark_superseded(self, replacements: dict[str, str]) -> list[str]:
        """Mark entries replaced by newer ones.

        Args:
            replacements: Old entry ID → new entry ID.

        Returns:
            Old IDs that are in the database and were newly marked.
        """
        marked = []
        with self.db:
            for old, new in replacements.items():
                cursor = self.db.execute(
                    "UPDATE entry SET superseded_by = ? WHERE id = ? AND superseded_by IS NOT ?", (new, old, new))
                if cursor.rowcount:
                    marked.append(old)
        return marked

    def attribute_columns(self, level: str) -> dict[str, str]:
        """The attribute columns of a table.

        Args:
            level: ``"entity"`` or ``"entry"``.

        Returns:
            ``{name: declared SQLite type}``.
        """
        return {row["name"]: row["type"] for row in self.db.execute(f"PRAGMA table_info({_table(level)})")
                if row["name"] not in FIXED_COLUMNS[level]}

    def sync_attribute_columns(self, wanted: dict[str, tuple[str, str]], stale: Iterable[str] = ()) -> None:
        """Make the attribute columns match the definition.

        Columns of removed attributes, of ``stale`` ones and of ones whose level
        or type changed are dropped (with their values); missing ones are
        added, empty.

        Args:
            wanted: ``{name: (level, SQLite type)}`` of every attribute.
            stale: Attributes whose values must be computed again.
        """
        stale = set(stale)
        with self.db:
            for level in LEVELS:
                for name, declared in self.attribute_columns(level).items():
                    if name in stale or wanted.get(name) != (level, declared):
                        self.db.execute(f'ALTER TABLE {_table(level)} DROP COLUMN "{name}"')
                        self.db.execute("DELETE FROM attribute_done WHERE name = ?", (name,))
                existing = self.attribute_columns(level)
                for name, (want_level, sql_type) in wanted.items():
                    if want_level == level and name not in existing:
                        self.db.execute(f'ALTER TABLE {_table(level)} ADD COLUMN "{name}" {sql_type}'.rstrip())
                        self.db.execute("DELETE FROM attribute_done WHERE name = ?", (name,))

    def set_attributes(self, name: str, level: str, values: dict[str, object]) -> None:
        """Store an attribute's values and record them as computed.

        Args:
            name: Attribute name (its column).
            level: ``"entity"`` or ``"entry"``.
            values: ``{id: value}``; lists are stored as JSON.
        """
        with self.db:
            self.db.executemany(f'UPDATE {_table(level)} SET "{name}" = ? WHERE id = ?',
                                [(json.dumps(v) if isinstance(v, list) else v, i) for i, v in values.items()])
            self.db.executemany("INSERT OR IGNORE INTO attribute_done VALUES (?, ?, ?)",
                                [(level, i, name) for i in values])

    def clear_entry_attributes(self, entry_ids: Iterable[str]) -> None:
        """Mark all attribute values of entries and their entities to be computed again.

        Args:
            entry_ids: Entry IDs (e.g. revised entries).
        """
        ids = [(e,) for e in entry_ids]
        with self.db:
            self.db.executemany("DELETE FROM attribute_done WHERE level = 'entity' AND id IN "
                                "(SELECT id FROM entity WHERE entry_id = ?)", ids)
            self.db.executemany("DELETE FROM attribute_done WHERE level = 'entry' AND id = ?", ids)

    def _values(self, name: str, level: str, many: bool) -> dict[str, object]:
        """``{id: value}`` of an attribute column (lists decoded)."""
        return {r[0]: (json.loads(r[1]) if many and r[1] is not None else r[1]) for r in self.db.execute(
            f'SELECT id, "{name}" FROM {_table(level)}')}

    def _entry_values(self, name: str, level: str, many: bool) -> dict[str, object]:
        """``{entry_id: value}``: an entry-level value, or the sorted unique values of the entry's entities."""
        if level == "entry":
            return self._values(name, level, many)
        found: dict[str, set] = {}
        for r in self.db.execute(f'SELECT entry_id, "{name}" FROM entity'):
            value = json.loads(r[1]) if many and r[1] is not None else r[1]
            found.setdefault(r[0], set()).update(v for v in (value if many else [value]) or [] if v is not None)
        return {entry: sorted(values, key=str) for entry, values in found.items()}

    def records_without(self, name: str, level: str, inputs: dict[str, tuple[str, bool]]) -> list[dict]:
        """What an attribute's ``compute`` gets: the entities (or entries) with no value for it yet.

        Args:
            name: Attribute name.
            level: Its level, ``"entity"`` or ``"entry"``.
            inputs: ``{name: (level, many)}`` of the attributes whose values
                the records carry (those it reads).

        Returns:
            One dict per entity (``id``, ``entry_id``) or entry (``id``),
            plus the value of each input. An entity carries its entry's
            entry-level values; an entry carries the sorted unique values of
            its entities for entity-level ones.
        """
        sql = "SELECT id, entry_id FROM entity" if level == "entity" else "SELECT id, id AS entry_id FROM entry"
        records = {r["id"]: {"id": r["id"], **({"entry_id": r["entry_id"]} if level == "entity" else {})}
                   for r in self.db.execute(
                       f"{sql} WHERE id NOT IN (SELECT id FROM attribute_done WHERE level = ? AND name = ?) "
                       f"ORDER BY id", (level, name))}
        for input_name, (input_level, many) in inputs.items():
            if level == "entity" and input_level == "entity":
                values = self._values(input_name, "entity", many)
                for record_id, record in records.items():
                    record[input_name] = values.get(record_id)
            else:
                values = self._entry_values(input_name, input_level, many)
                for record in records.values():
                    record[input_name] = values.get(record.get("entry_id", record["id"]),
                                                    [] if input_level == "entity" else None)
        return list(records.values())

    def entries(self, ids: Iterable[str] | None = None, *, include_superseded: bool = False,
                attributes: dict[str, tuple[str, bool]] | None = None) -> list[dict]:
        """Entries with their queries and attributes.

        Args:
            ids: Only these entries (``None``: all).
            include_superseded: Also return superseded entries.
            attributes: ``{name: (level, many)}`` of the attributes to return.

        Returns:
            The ``entry`` columns tfvp needs (``emdb_ids`` decoded), plus
            ``queries`` (sorted list), ``values`` (``{name: value}``: an
            entry-level value, or the sorted unique values of the entry's
            entities) and ``attributes`` (the same as lists of text, for
            folder names and READMEs).
        """
        attributes = attributes or {}
        sql = f"SELECT {', '.join(FIXED_COLUMNS['entry'])} FROM entry"
        where, params = [], []
        if not include_superseded:
            where.append("superseded_by IS NULL")
        if ids is not None:
            ids = list(ids)
            where.append(f"id IN ({', '.join('?' * len(ids))})")
            params += ids
        if where:
            sql += " WHERE " + " AND ".join(where)
        entries = {r["id"]: dict(r) for r in self.db.execute(sql + " ORDER BY id", params)}
        for entry in entries.values():
            entry["emdb_ids"] = json.loads(entry["emdb_ids"] or "[]")
            entry["queries"] = []
            entry["values"], entry["attributes"] = {}, {}
        for row in self.db.execute(
                "SELECT DISTINCT e.entry_id, q.query FROM entity e JOIN entity_query q ON q.entity_id = e.id "
                "ORDER BY q.query"):
            if row["entry_id"] in entries:
                entries[row["entry_id"]]["queries"].append(row["query"])
        for name, (level, many) in attributes.items():
            values = self._entry_values(name, level, many)
            for entry_id, entry in entries.items():
                value = values.get(entry_id, [] if level == "entity" or many else None)
                entry["values"][name] = value
                items = value if isinstance(value, list) else [] if value is None else [value]
                entry["attributes"][name] = sorted({str(v) for v in items})
        return list(entries.values())

    def entries_under(self, folder: str) -> list[dict]:
        """Entries (not superseded) whose folder lies inside a folder.

        Args:
            folder: Folder relative to the data root; ``""`` is the data root itself.

        Returns:
            Dicts with ``id``, ``path``, ``version`` and ``method``, sorted by ID.
        """
        folder = folder.strip("/")
        prefix = folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/" if folder else ""
        return [dict(r) for r in self.db.execute(
            "SELECT id, path, version, method FROM entry WHERE superseded_by IS NULL AND path IS NOT NULL "
            "AND path LIKE ? ESCAPE '\\' ORDER BY id", (prefix + "%",))]

    def entity_values(self, entry_id: str, attributes: dict[str, bool]) -> dict[str, dict]:
        """An entry's entities (those a query matched) with their attribute values.

        Args:
            entry_id: Entry ID.
            attributes: ``{name: many}`` of entity-level attributes.

        Returns:
            ``{entity_id: {name: value}}`` (lists decoded).
        """
        found = {}
        for row in self.db.execute("SELECT * FROM entity WHERE entry_id = ? ORDER BY id", (entry_id,)):
            row = dict(row)
            found[row["id"]] = {name: (json.loads(row[name]) if many and row.get(name) is not None
                                       else row.get(name)) for name, many in attributes.items()}
        return found

    def entity_queries(self) -> dict[str, list[str]]:
        """The queries that matched each entity.

        Returns:
            ``{entity_id: [query, ...]}``, queries sorted.
        """
        found: dict[str, list[str]] = {}
        for r in self.db.execute("SELECT entity_id, query FROM entity_query ORDER BY query"):
            found.setdefault(r[0], []).append(r[1])
        return found

    def set_path(self, entry_id: str, path: str) -> None:
        """Store an entry's folder (relative to the data root).

        Args:
            entry_id: Entry ID.
            path: Folder relative to the data root.
        """
        with self.db:
            self.db.execute("UPDATE entry SET path = ? WHERE id = ?", (path, entry_id))

    # Files ---------------------------------------------------------------------

    def files(self, entry_id: str) -> dict[str, dict]:
        """An entry's file records by file name.

        Args:
            entry_id: Entry ID.

        Returns:
            ``{name: row dict}``.
        """
        return {r["name"]: dict(r) for r in self.db.execute("SELECT * FROM file WHERE entry_id = ?", (entry_id,))}

    def set_file(self, entry_id: str, name: str, kind: str, *, status: str, revision: str | None,
                 url: str | None = None, size: int | None = None, transient: bool = False,
                 error: str | None = None) -> None:
        """Record a file's state.

        Args:
            entry_id: Entry ID.
            name: File name inside the entry folder.
            kind: File kind (``cif``, ``pdb``, ``sf_cif``, ``mtz``, ``em_map``, ``em_header``).
            status: ``ok``, ``unavailable``, ``error`` or ``deleted``.
            revision: Entry version the file belongs to.
            url: Where it was downloaded from.
            size: Size in bytes.
            transient: Fetched by ``update()``; deleted after validation.
            error: Error message for ``status="error"``.
        """
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO file VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entry_id, name, kind, url, revision, status, size, int(transient), error, now()))

    # Validation ------------------------------------------------------------------

    def downloads(self, entry_id: str) -> dict[str, dict]:
        """An entry's download records by file type, with ``files`` decoded.

        Args:
            entry_id: Entry ID.

        Returns:
            ``{file type: row dict}``.
        """
        records = {}
        for row in self.db.execute("SELECT * FROM download WHERE entry_id = ?", (entry_id,)):
            record = dict(row)
            record["files"] = json.loads(record["files"])
            records[record["file_type"]] = record
        return records

    def set_download(self, entry_id: str, file_type: str, *, entry_version: str | None, status: str,
                     files: list[str]) -> None:
        """Record a file type's download for an entry.

        Args:
            entry_id: Entry ID.
            file_type: The file type's name.
            entry_version: Entry version downloaded for.
            status: ``ok``, ``not_applicable``, ``unavailable`` or ``error: ...``.
            files: The names of the files it gave, in the entry folder.
        """
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO download VALUES (?, ?, ?, ?, ?, ?)",
                            (entry_id, file_type, entry_version, status, json.dumps(files), now()))

    def validations(self, entry_id: str) -> dict[str, dict]:
        """An entry's validation records by step name.

        Args:
            entry_id: Entry ID.

        Returns:
            ``{step: row dict}`` with ``result`` decoded.
        """
        records = {}
        for row in self.db.execute("SELECT * FROM validation WHERE entry_id = ?", (entry_id,)):
            record = dict(row)
            record["result"] = json.loads(record["result"]) if record["result"] else None
            records[record["step"]] = record
        return records

    def set_validation(self, entry_id: str, step: str, *, step_version: int, entry_version: str | None,
                       status: str, result: dict | None) -> None:
        """Record a validation step's outcome.

        Args:
            entry_id: Entry ID.
            step: Step name.
            step_version: The step's ``version``.
            entry_version: Entry version that was validated.
            status: Status string returned by the step.
            result: Findings from ``Validator.summarize``.
        """
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO validation VALUES (?, ?, ?, ?, ?, ?, ?)",
                (entry_id, step, step_version, entry_version, status,
                 json.dumps(result) if result is not None else None, now()))

    def set_metrics(self, entry_id: str, step: str, values: dict[str, float | None]) -> None:
        """Replace a step's numbers for an entry.

        Args:
            entry_id: Entry ID.
            step: Step name.
            values: ``{metric name: value}``; ``None`` values are left out.
        """
        with self.db:
            self.db.execute("DELETE FROM metric WHERE entry_id = ? AND step = ?", (entry_id, step))
            self.db.executemany("INSERT INTO metric VALUES (?, ?, ?, ?)",
                                [(entry_id, step, name, value) for name, value in values.items()
                                 if value is not None])

    def all_validations(self) -> list[dict]:
        """Every validation record.

        Returns:
            Rows as dicts with ``result`` decoded.
        """
        rows = []
        for row in self.db.execute("SELECT * FROM validation"):
            record = dict(row)
            record["result"] = json.loads(record["result"]) if record["result"] else None
            rows.append(record)
        return rows

    def metric_values(self, keys: Iterable[tuple[str, str]]) -> dict[str, dict[tuple[str, str], float]]:
        """Stored numbers.

        Args:
            keys: ``(step, metric name)`` pairs.

        Returns:
            ``{entry_id: {(step, name): value}}``.
        """
        keys = set(keys)
        found: dict[str, dict] = {}
        for row in self.db.execute("SELECT * FROM metric"):
            if (row["step"], row["name"]) in keys:
                found.setdefault(row["entry_id"], {})[(row["step"], row["name"])] = row["value"]
        return found

    # Revisions and structure comparisons --------------------------------------------

    def revisions(self) -> list[dict]:
        """Every recorded revision.

        Returns:
            Dicts with ``entry_id``, ``version`` and ``revision_date``.
        """
        return [dict(r) for r in self.db.execute("SELECT * FROM revision ORDER BY entry_id, version")]

    def pairs(self, entry_id: str) -> dict[str, dict]:
        """The stored comparisons of an entry, seen from it.

        Args:
            entry_id: Entry ID.

        Returns:
            ``{other_id: {...}}`` with ``chain``, ``other_chain``, ``version``,
            ``other_version``, ``rmsd``, ``aligned_atoms`` and ``settings``.
        """
        found = {}
        for row in self.db.execute("SELECT * FROM rmsd_pair WHERE entry_1 = ? OR entry_2 = ?", (entry_id, entry_id)):
            mine, theirs = ("1", "2") if row["entry_1"] == entry_id else ("2", "1")
            found[row[f"entry_{theirs}"]] = {
                "chain": row[f"chain_{mine}"], "other_chain": row[f"chain_{theirs}"],
                "version": row[f"version_{mine}"], "other_version": row[f"version_{theirs}"],
                "rmsd": row["rmsd"], "aligned_atoms": row["aligned_atoms"], "settings": json.loads(row["settings"])}
        return found

    def set_pairs(self, rows: Iterable[dict]) -> None:
        """Store comparisons, replacing earlier ones of the same entries.

        Args:
            rows: Dicts with ``entry``, ``other``, ``version``,
                ``other_version``, ``chain``, ``other_chain``, ``rmsd``,
                ``aligned_atoms`` and ``settings``.
        """
        stamp = now()
        values = []
        for r in rows:
            mine = (r["entry"], r["version"], r["chain"])
            theirs = (r["other"], r["other_version"], r["other_chain"])
            first, second = (mine, theirs) if r["entry"] < r["other"] else (theirs, mine)
            values.append((first[0], second[0], first[1], second[1], first[2], second[2], r["rmsd"],
                           r["aligned_atoms"], json.dumps(r["settings"], sort_keys=True), stamp))
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO rmsd_pair VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)

    def current_pairs(self, ids: Iterable[str]) -> list[dict]:
        """Comparisons among entries, for their current versions.

        Args:
            ids: Entry IDs; only pairs of two of them are returned.

        Returns:
            Rows of ``rmsd_pair`` as dicts (``settings`` decoded).
        """
        ids = set(ids)
        rows = []
        for row in self.db.execute(
                "SELECT p.* FROM rmsd_pair p JOIN entry a ON a.id = p.entry_1 JOIN entry b ON b.id = p.entry_2 "
                "WHERE p.version_1 IS a.version AND p.version_2 IS b.version ORDER BY p.entry_1, p.entry_2"):
            if row["entry_1"] in ids and row["entry_2"] in ids:
                rows.append({**dict(row), "settings": json.loads(row["settings"])})
        return rows

    def succeeded_steps(self, step: str) -> set[str]:
        """Entries with a successful result of a step.

        Args:
            step: Step name.

        Returns:
            Entry IDs.
        """
        return {r["entry_id"] for r in self.db.execute("SELECT entry_id, status FROM validation WHERE step = ?",
                                                       (step,))
                if not str(r["status"]).startswith(("error", "no_input", "not_applicable"))}

    # Runs --------------------------------------------------------------------------

    def start_run(self, kind: str, start: str | None, end: str | None) -> int:
        """Record the start of a run.

        Args:
            kind: ``search``, ``download``, ``validate`` or ``update``.
            start: First day of the date range, if any.
            end: Last day of the date range, if any.

        Returns:
            The run ID.
        """
        with self.db:
            return self.db.execute("INSERT INTO run (kind, started, start_date, end_date) VALUES (?, ?, ?, ?)",
                                   (kind, now(), start, end)).lastrowid

    def finish_run(self, run_id: int, summary: dict) -> None:
        """Record the end of a run.

        Args:
            run_id: ID from ``start_run``.
            summary: JSON-serialisable counts.
        """
        with self.db:
            self.db.execute("UPDATE run SET finished = ?, summary = ? WHERE id = ?",
                            (now(), json.dumps(summary), run_id))


def _table(level: str) -> str:
    if level not in LEVELS:
        raise ValueError(f"An attribute's level is 'entity' or 'entry', not {level!r}")
    return level
