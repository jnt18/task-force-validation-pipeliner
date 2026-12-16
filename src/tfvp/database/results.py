"""Results: the tables, SQL over them, and views (entries, status, metrics)."""

from __future__ import annotations

from collections.abc import Sequence

from tfvp.database import definition, search, validation
from tfvp.rcsb import DEPOSITED_METRICS
from tfvp.steps import ALL as ALL_STEPS


def tables(db) -> list[str]:
    """``Database.tables``."""
    return [row[0] for row in db.store.db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]


def sql(db, query: str, params: Sequence = ()):
    """``Database.sql``."""
    import pandas as pd

    cursor = db.store.db.execute(query, tuple(params))
    columns = [d[0] for d in cursor.description]
    return pd.DataFrame([tuple(r) for r in cursor.fetchall()], columns=columns)


def entries(db, entries: Sequence[str] | str = "all", include_superseded: bool = False):
    """``Database.entries``."""
    from tfvp.database.frames import frame

    rows = search.entry_records(db, entries, include_superseded=include_superseded)
    columns = {"id": "str", "title": "str", "method": "str", "release_date": "date", "revision_date": "date",
               "version": "str", "queries": "list", **{name: "any" for name in db.attributes},
               "emdb_ids": "list", "path": "str", "superseded_by": "str"}
    return frame(({**r, **{name: r["values"][name] for name in db.attributes}} for r in rows), columns)


def entities(db, entries: Sequence[str] | str = "all", include_superseded: bool = False):
    """``Database.entities``."""
    from tfvp.database.frames import frame

    shapes = {name: many for name, (level, many) in definition.shapes(db).items() if level == "entity"}
    matched = db.store.entity_queries()
    rows = [{"id": entity_id, "entry_id": entry["id"], "queries": matched.get(entity_id, []), **values}
            for entry in search.entry_records(db, entries, include_superseded=include_superseded)
            for entity_id, values in db.store.entity_values(entry["id"], shapes).items()]
    return frame(rows, {"id": "str", "entry_id": "str", "queries": "list", **{name: "any" for name in shapes}})


def status(db, steps: Sequence = ALL_STEPS):
    """``Database.status``."""
    from tfvp.database.frames import frame

    classes = validation.resolve_steps(steps)
    table = {name: {"done": 0, "error": 0, "no_input": 0, "not_applicable": 0, "to_do": 0,
                    "missing": cls.missing_requirements() or validation.licensed_missing(db, cls) or ""}
             for name, cls in classes.items()}
    for entry in search.entry_records(db):
        needed = validation.needed_steps(db, entry, classes, False, False)
        records = db.store.validations(entry["id"])
        for name in classes:
            if name in needed:
                table[name]["to_do"] += 1
                continue
            status = records[name]["status"]
            kind = next((k for k in ("error", "no_input", "not_applicable") if status.startswith(k)), "done")
            table[name][kind] += 1
    return frame([{"step": name, **values} for name, values in table.items()],
                 {"step": "str", "done": "int", "error": "int", "no_input": "int", "not_applicable": "int",
                  "to_do": "int", "missing": "str"})


def metrics(db, names: Sequence[str] | str = "all", entries: Sequence[str] | str = "all",
            include_superseded: bool = False):
    """``Database.metrics``."""
    from tfvp.database.frames import frame
    from tfvp.validate.registry import LICENSED, STEPS

    update_metric_definitions(db)
    stored = [(r["step"], r["name"]) for r in db.store.db.execute(
        "SELECT DISTINCT step, name FROM metric ORDER BY step, name")]
    defined = [*(("deposited", name) for name in DEPOSITED_METRICS),
               *((step, name) for step, cls in {**STEPS, **LICENSED}.items() for name in cls.metrics)]
    available = stored + [key for key in defined if key not in stored]
    if names == "all":
        columns = {f"{step}.{name}": (step, name) for step, name in stored}
    else:
        columns = {}
        for requested in names:
            step, _, name = requested.rpartition(".")
            matches = [key for key in available if key[1] == name and (not step or key[0] == step)]
            if len(matches) != 1:
                problem = "is ambiguous" if matches else "is not a metric of any step"
                options = [f"{s}.{n}" for s, n in (matches or available)]
                raise ValueError(f"Metric {requested!r} {problem}; choose from {options}")
            columns[requested] = matches[0]
    values = db.store.metric_values(columns.values())
    rows = [{"id": entry["id"], **{column: values.get(entry["id"], {}).get(key)
                                   for column, key in columns.items()}}
            for entry in search.entry_records(db, entries, include_superseded=include_superseded)]
    return frame(rows, {"id": "str", **{column: "float" for column in columns}})


def update_metric_definitions(db) -> None:
    """Recompute stored numbers from results when the built-in steps' metric definitions changed."""
    from tfvp.validate.registry import LICENSED, STEPS

    STEPS = {**STEPS, **LICENSED}
    definitions = {name: sorted(cls.metrics) for name, cls in STEPS.items() if cls.metrics}
    if db.store.get_meta("metric_definitions") == definitions:
        return
    for record in db.store.all_validations():
        cls = STEPS.get(record["step"])
        if cls is not None and cls.metrics:
            db.store.set_metrics(record["entry_id"], record["step"],
                                   {metric: spec.value(metric, record["result"])
                                    for metric, spec in cls.metrics.items()})
    db.store.set_meta("metric_definitions", definitions)
