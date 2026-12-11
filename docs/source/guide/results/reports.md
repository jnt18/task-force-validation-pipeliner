---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.report
  - tfvp.Database.write_reports
---

# Weekly reports

Which entries were released or revised, per PDB release (Wednesday), from
the database alone, so no files are needed:

```python
db.report()                                  # the latest release week: week, query, entry, change, date, version, protein
db.report("2026-10-28", "2026-11-25", by="gene")
db.write_reports("weekly_reports")           # {week}_update_report.txt and latest_update_report.txt
```

`write_reports` writes the task force's text reports: per query, the
revised entries, the new entries and the new entries by protein (or the
attribute given as `by`). They are rewritten, not appended to. Revisions are
those the searches have seen, so for every revision to appear, search every
week.
