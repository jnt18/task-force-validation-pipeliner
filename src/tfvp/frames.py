"""Building the pandas DataFrames that ``Database`` methods return, with consistent column types."""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def frame(rows: Iterable, columns: Mapping[str, str]):
    """A DataFrame of ``rows`` (dicts or tuples) with the given columns and types.

    Args:
        rows: One dict (keyed by column) or tuple (in column order) per row.
        columns: ``{name: kind}``; kinds: ``"str"`` and ``"list"`` (Python
            objects, ``None`` where missing), ``"float"`` (NaN where
            missing), ``"int"`` and ``"bool"`` (pandas' nullable ``Int64`` and
            ``boolean``), ``"date"`` (datetime64), ``"any"`` (as pandas infers).

    Returns:
        A ``pandas.DataFrame``.
    """
    import pandas as pd

    rows = list(rows)
    table = pd.DataFrame(rows if rows else None, columns=list(columns))
    for name, kind in columns.items():
        if kind == "float":
            table[name] = pd.to_numeric(table[name], errors="coerce").astype("float64")
        elif kind == "int":
            table[name] = table[name].astype("Int64")
        elif kind == "bool":
            table[name] = table[name].astype("boolean")
        elif kind == "date":
            table[name] = pd.to_datetime(table[name])
        elif kind in ("str", "list"):
            table[name] = table[name].astype(object).where(table[name].notna(), None)
    return table


def plain(value):
    """A DataFrame cell as a plain Python value: ``None`` for missing values, ``int``/``float`` for numpy numbers."""
    import pandas as pd

    if isinstance(value, (list, tuple, dict)):
        return value
    if value is None or pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def records(table) -> list[dict]:
    """A DataFrame's rows as dicts of plain Python values (for JSON and SQLite)."""
    return [{column: plain(value) for column, value in row.items()} for row in table.to_dict("records")]
