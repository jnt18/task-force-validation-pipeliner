"""Weekly reports: which entries were released or revised, per PDB release week."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from tfvp.database.search import _iso

LATEST_NAME = "latest_update_report.txt"


def release_week(day: date) -> date:
    """The PDB release (a Wednesday) a date belongs to: the Wednesday on or before it.

    Args:
        day: A date.

    Returns:
        The Wednesday.
    """
    return day - timedelta(days=(day.weekday() - 2) % 7)


class ReportsMixin:
    """``report`` and ``write_reports``, from the database alone (no files needed)."""

    def _report_range(self, start, end) -> tuple[date, date]:
        last = date.today() if end == "today" else date.fromisoformat(_iso(end))
        first = release_week(last) if start is None else date.fromisoformat(_iso(start))
        if first > last:
            raise ValueError(f"start {first} is after end {last}")
        return first, last

    def report(self, start: str | date | None = None, end: str | date = "today", by: str = "protein"):
        """The entries released or revised in a date range, one row per entry, query and week.

        Weeks are PDB releases: each date belongs to the Wednesday on or
        before it. Revisions are the ones the searches have seen (each search
        records the version it finds), so search weekly for every revision to
        be listed. An entry released and revised in the same week is listed
        as new; superseded entries are left out.

        Args:
            start: First day; ``None`` (the default) for the latest release
                week up to ``end``.
            end: Last day, or ``"today"``.
            by: Attribute to list with each entry (its values ``-``-joined,
                as in folder names), or ``""`` for none.

        Returns:
            A pandas DataFrame with ``week``, ``query``, ``entry``,
            ``change`` (``new`` or ``revised``), ``date``, ``version`` and
            the ``by`` attribute, sorted by week, query and entry.

        Raises:
            ValueError: For an unknown attribute or a start after the end.
        """
        from tfvp.database.frames import frame

        if by and by not in self.attributes:
            raise ValueError(f"Unknown attribute {by!r}; the database has {list(self.attributes)}")
        first, last = self._report_range(start, end)
        entries = {e["id"]: e for e in self._entries()}
        changes: dict[tuple[str, date], tuple[str, str, str]] = {}
        for entry in entries.values():
            released = entry["release_date"]
            if released and first.isoformat() <= released <= last.isoformat():
                changes[(entry["id"], release_week(date.fromisoformat(released)))] = ("new", released, None)
        for revision in self.store.revisions():
            entry = entries.get(revision["entry_id"])
            day = revision["revision_date"]
            if (entry is None or not day or day == entry["release_date"]
                    or not first.isoformat() <= day <= last.isoformat()):
                continue
            key = (entry["id"], release_week(date.fromisoformat(day)))
            if key not in changes or (changes[key][0] == "revised" and changes[key][1] <= day):
                changes[key] = ("revised", day, revision["version"])
        rows = []
        for (entry_id, week), (change, day, version) in changes.items():
            entry = entries[entry_id]
            label = ("-".join(entry["attributes"][by]) or "none") if by else None
            for query in entry["queries"] or ["no_query"]:
                rows.append({"week": week, "query": query, "entry": entry_id, "change": change,
                             "date": date.fromisoformat(day), "version": version or entry["version"],
                             **({by: label} if by else {})})
        columns = {"week": "date", "query": "str", "entry": "str", "change": "str", "date": "date",
                   "version": "str", **({by: "str"} if by else {})}
        return frame(rows, columns).sort_values(["week", "query", "entry"], ignore_index=True)

    def write_reports(self, folder: str | Path, start: str | date | None = None, end: str | date = "today",
                      by: str = "protein") -> list[Path]:
        """Write the weekly reports as text files, in the format of the original task force.

        Writes ``{week}_update_report.txt`` for every release week in the
        range (also weeks with nothing new) and ``latest_update_report.txt``
        for the whole range. Each lists, per query, the revised entries, the
        new entries, and the new entries grouped by ``by``. Files are
        rewritten, not appended to, so writing a week again gives the same file.

        Args:
            folder: Folder for the reports (created if missing).
            start: First day; ``None`` (the default) for the latest release week.
            end: Last day, or ``"today"``.
            by: Attribute to group the new entries by, or ``""`` for no grouping.

        Returns:
            The files written, the latest report last.
        """
        first, last = self._report_range(start, end)
        table = self.report(first, last, by=by)
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        written = []
        week = release_week(first)
        while week <= last:
            path = folder / f"{week.isoformat()}_update_report.txt"
            path.write_text(render_report(f"{week.isoformat()} weekly", table[table["week"].dt.date == week], by),
                            encoding="utf-8")
            written.append(path)
            week += timedelta(days=7)
        path = folder / LATEST_NAME
        path.write_text(render_report(f"{first.isoformat()} until {last.isoformat()}", table, by), encoding="utf-8")
        return [*written, path]


def render_report(header: str, table, by: str) -> str:
    """One report's text.

    Args:
        header: E.g. ``"2026-11-25 weekly"``.
        table: Rows of ``Database.report``.
        by: The grouping column, or ``""``.

    Returns:
        The text.
    """
    lines = [f"{header} report", ""]
    for query in sorted(set(table["query"])):
        rows = table[table["query"] == query]
        revised = sorted(set(rows.loc[rows["change"] == "revised", "entry"]))
        new = rows[rows["change"] == "new"]
        lines += [f"{query}:",
                  f"##### {len(revised)} revised structures #####", ", ".join(revised), "",
                  f"##### {len(new)} new structures #####", ", ".join(sorted(new["entry"])), ""]
        if by:
            lines.append(f"##### new structures by {by} #####")
            for value in sorted(set(new[by])):
                lines += [value, ">" + " ".join(sorted(new.loc[new[by] == value, "entry"]))]
            lines.append("")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"

