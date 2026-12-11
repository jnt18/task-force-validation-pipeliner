---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.website
---

# The website table

`db.website()` returns the table behind the Coronavirus Structural Task
Force's website, one row per entry, with the columns of its `stats` table
(`pdbid`, `datapath`, `github`, `protein`, `virus`, `method`,
`hasRerefinement`, `resolution`, `rmsd_median`, `rwork`, `rfree`, `description`).
Given a path, it also writes it: `.db`/`.sqlite` as an SQLite file with a
`stats` table, `.json` as the list the page loads.

```python
db.website("site/stats.db", github="https://github.com/me/structures/tree/main/{path}")
```

Each column's source is an option: an entry field, `"query"`, an attribute
or a metric. The defaults are `protein="protein"`, `virus="query"`,
`description="title"`, `resolution="deposited.resolution"`,
`rwork="deposited.r_work"` and `rfree="deposited.r_free"`, as on the site,
and `rmsd_median="rmsd.rmsd_median"`: the median RMSD to the other entries in
the entry's folder (the original's `rmsd` column, renamed);
`rfree="molprobity.r_free"` shows recalculated values instead.
`hasRerefinement` is 1 where `pdb_redo` succeeded.
