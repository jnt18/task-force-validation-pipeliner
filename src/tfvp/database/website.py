"""The table of insidecorona.net/our-database, built from the database."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tfvp.database import search
from tfvp.database.frames import plain, records

WEBSITE_COLUMNS = ("pdbid", "datapath", "github", "protein", "virus", "method", "hasRerefinement", "resolution",
                   "rmsd_median", "rwork", "rfree", "description")
WEBSITE_SCHEMA = """
CREATE TABLE stats (pdbid text, datapath text, github text, protein text, virus text, method text,
                    hasRerefinement int, resolution real, rmsd_median real, rwork real, rfree real, description text)
"""
ENTRY_FIELDS = ("id", "title", "method", "release_date", "revision_date", "version", "path", "superseded_by")
NUMBERS = ("resolution", "rwork", "rfree", "rmsd_median")


def website(db, path: str | Path = "", *, protein: str = "protein", virus: str = "query",
            description: str = "title", resolution: str = "deposited.resolution",
            rwork: str = "deposited.r_work", rfree: str = "deposited.r_free",
            rmsd_median: str = "rmsd.rmsd_median",
            github: str = "", rerefinement: str = "pdb_redo"):
    """``Database.website``."""
    from tfvp.database.frames import frame
    from tfvp.validate.base import succeeded

    entries = search.entry_records(db)
    sources = {"protein": protein, "virus": virus, "description": description, "resolution": resolution,
               "rwork": rwork, "rfree": rfree, "rmsd_median": rmsd_median}
    values = {column: _source_values(db, entries, source) for column, source in sources.items()}
    rerefined = {row["entry_id"] for row in db.store.db.execute(
        "SELECT entry_id, status FROM validation WHERE step = ?", (rerefinement,)) if succeeded(row["status"])}
    rows = []
    for entry in entries:
        row = {"pdbid": entry["id"], "datapath": entry["path"],
               "github": github.format(path=entry["path"], entry=entry["id"]) if github and entry["path"] else None,
               "method": entry["method"], "hasRerefinement": int(entry["id"] in rerefined)}
        for column in sources:
            row[column] = values[column].get(entry["id"])
        for column in NUMBERS:
            row[column] = _number(row[column])
        rows.append(tuple(row[column] for column in WEBSITE_COLUMNS))
    kinds = {column: ("float" if column in NUMBERS else "int" if column == "hasRerefinement" else "str")
             for column in WEBSITE_COLUMNS}
    table = frame(rows, kinds)
    if path:
        _write(table, Path(path).resolve())
    return table


def _write(table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.unlink(missing_ok=True)
    if path.suffix.lower() == ".json":
        temporary.write_text(json.dumps(records(table), indent=1), encoding="utf-8")
    elif path.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        connection = sqlite3.connect(temporary)
        with connection:
            connection.execute(WEBSITE_SCHEMA)
            connection.executemany(f"INSERT INTO stats VALUES ({', '.join('?' * len(WEBSITE_COLUMNS))})",
                                   [tuple(row.values()) for row in records(table)])
        connection.close()
    else:
        raise ValueError(f"Unknown website format {path.suffix!r}; use .json, .db, .sqlite or .sqlite3")
    temporary.replace(path)


def _source_values(db, entries: list[dict], source: str) -> dict[str, object]:
    """``{entry_id: value}`` for a source (see ``website``)."""
    if not source:
        return {}
    if source in ("query", "queries"):
        return {e["id"]: " / ".join(e["queries"]) or None for e in entries}
    if source in ENTRY_FIELDS:
        return {e["id"]: e[source] for e in entries}
    if source in db.attributes:
        return {e["id"]: " / ".join(e["attributes"][source]) or None for e in entries}
    try:
        frame = db.metrics([source])
    except ValueError as exc:
        raise ValueError(f"{source!r} is not an entry field ({', '.join(ENTRY_FIELDS)}), 'query', an attribute "
                         f"({', '.join(db.attributes) or 'none'}) or a metric: {exc}") from None
    return {entry_id: plain(value) for entry_id, value in zip(frame["id"], frame[source], strict=True)}


def _number(value):
    if value is None or isinstance(value, (int, float)):
        return value
    try:
        return float(str(value).split(" / ")[0])
    except ValueError:
        return None
