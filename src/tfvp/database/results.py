"""Results: the tables, SQL over them, and views (entries, status, metrics)."""

from __future__ import annotations

from collections.abc import Sequence

from tfvp.rcsb import DEPOSITED_METRICS
from tfvp.steps import ALL as ALL_STEPS


class ResultsMixin:
    """Reading results: ``tables``, ``sql`` and the views built on them."""

    def tables(self) -> list[str]:
        """The names of the database tables.

        Read one with ``db.sql("SELECT * FROM <name>")``; the README's
        Tables section says what each holds, and ``store.py`` has the schema.

        Returns:
            Table names, e.g. ``["meta", "query", "coverage", "entry", ...]``.
        """
        return [row[0] for row in self.store.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]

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
            The rows as a polars DataFrame (types inferred from the values;
            JSON columns stay text, see ``pl.col(...).str.json_decode()``).
        """
        import polars as pl

        cursor = self.store.db.execute(query, tuple(params))
        columns = [d[0] for d in cursor.description]
        return pl.DataFrame([tuple(r) for r in cursor.fetchall()], schema=columns, orient="row",
                            infer_schema_length=None)

    def entries(self, entries: Sequence[str] | str = "all", include_superseded: bool = False):
        """Entries with their queries, attributes and folders.

        Args:
            entries: Entry IDs (e.g. those ``search`` returned), or ``"all"``.
            include_superseded: Also list superseded entries.

        Returns:
            A polars DataFrame, one row per entry: ``id``, ``title``, ``method``, dates,
            ``version``, ``queries``, one column per attribute, ``emdb_ids``,
            ``path`` and ``superseded_by``. An entry-level attribute is its
            value; an entity-level one is the list of its entities' values.
        """
        import polars as pl

        rows = self._entries(entries, include_superseded=include_superseded)
        fixed = {"id": pl.String, "title": pl.String, "method": pl.String, "release_date": pl.Date, "revision_date": pl.Date,
                 "version": pl.String, "queries": pl.List(pl.String)}
        tail = {"emdb_ids": pl.List(pl.String), "path": pl.String, "superseded_by": pl.String}
        columns = [pl.Series(name, [r[name] for r in rows], dtype=pl.String if dtype == pl.Date else dtype)
                   for name, dtype in fixed.items()]
        columns += [pl.Series(name, [r["values"][name] for r in rows], strict=False) for name in self.attributes]
        columns += [pl.Series(name, [r[name] for r in rows], dtype=dtype) for name, dtype in tail.items()]
        return pl.DataFrame(columns).with_columns(pl.col("release_date", "revision_date").str.to_date())

    def entities(self, entries: Sequence[str] | str = "all", include_superseded: bool = False):
        """The polymer entities found, with the queries that matched them and their attributes.

        ``entries()`` lists each entity-level attribute per entry, as the list
        of its entities' values; this has one row per entity.

        Args:
            entries: Entry IDs (e.g. those ``search`` returned), or ``"all"``.
            include_superseded: Also list the entities of superseded entries.

        Returns:
            A polars DataFrame, one row per entity: ``id`` (e.g. ``"9z45_1"``),
            ``entry_id``, ``queries`` and one column per entity-level attribute.
        """
        import polars as pl

        shapes = {name: many for name, (level, many) in self._shapes().items() if level == "entity"}
        matched = self.store.entity_queries()
        rows = [{"id": entity_id, "entry_id": entry["id"], "queries": matched.get(entity_id, []), **values}
                for entry in self._entries(entries, include_superseded=include_superseded)
                for entity_id, values in self.store.entity_values(entry["id"], shapes).items()]
        columns = [pl.Series("id", [r["id"] for r in rows], dtype=pl.String),
                   pl.Series("entry_id", [r["entry_id"] for r in rows], dtype=pl.String),
                   pl.Series("queries", [r["queries"] for r in rows], dtype=pl.List(pl.String))]
        columns += [pl.Series(name, [r[name] for r in rows], strict=False) for name in shapes]
        return pl.DataFrame(columns)

    def status(self, steps: Sequence = ALL_STEPS):
        """What is done and what is left, per validation step.

        Args:
            steps: Step names and/or ``ValidationStep`` subclasses (default:
                every built-in step, ``tfvp.steps.ALL``).

        Returns:
            A polars DataFrame with one row per step and columns ``done``,
            ``error``, ``no_input``, ``not_applicable``, ``to_do`` and
            ``missing`` (why the step cannot run here; empty if it can).
        """
        import polars as pl

        classes = self._resolve_steps(steps)
        table = {name: {"done": 0, "error": 0, "no_input": 0, "not_applicable": 0, "to_do": 0,
                        "missing": cls.missing_requirements() or self._licensed_missing(cls) or ""}
                 for name, cls in classes.items()}
        for entry in self._entries():
            needed = self._needed_steps(entry, classes, False, False)
            records = self.store.validations(entry["id"])
            for name in classes:
                if name in needed:
                    table[name]["to_do"] += 1
                    continue
                status = records[name]["status"]
                kind = next((k for k in ("error", "no_input", "not_applicable") if status.startswith(k)), "done")
                table[name][kind] += 1
        return pl.DataFrame([{"step": name, **values} for name, values in table.items()])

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
            A polars DataFrame with ``id`` and one float column per metric
            (null where a step has no result).

        Raises:
            ValueError: For unknown or ambiguous metric names.
        """
        import polars as pl

        from tfvp.validate.registry import LICENSED, STEPS

        self._update_metric_definitions()
        stored = [(r["step"], r["name"]) for r in self.store.db.execute(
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
        values = self.store.metric_values(columns.values())
        rows = [{"id": entry["id"], **{column: values.get(entry["id"], {}).get(key)
                                       for column, key in columns.items()}}
                for entry in self._entries(entries, include_superseded=include_superseded)]
        return pl.DataFrame(rows, schema={"id": pl.String, **{column: pl.Float64 for column in columns}})

    def _update_metric_definitions(self) -> None:
        """Recompute stored numbers from results when the built-in steps' metric definitions changed."""
        from tfvp.validate.registry import LICENSED, STEPS

        STEPS = {**STEPS, **LICENSED}
        definitions = {name: sorted(cls.metrics) for name, cls in STEPS.items() if cls.metrics}
        if self.store.get_meta("metric_definitions") == definitions:
            return
        for record in self.store.all_validations():
            cls = STEPS.get(record["step"])
            if cls is not None and cls.metrics:
                self.store.set_metrics(record["entry_id"], record["step"],
                                       {metric: spec.value(metric, record["result"])
                                        for metric, spec in cls.metrics.items()})
        self.store.set_meta("metric_definitions", definitions)
