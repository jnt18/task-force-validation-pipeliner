"""Searching RCSB: queries, the dates searched, and the fields attributes read.

Queries can be written with rcsb-api or copied from rcsb.org; each run
continues from the last day searched; days missing between runs are reported.

Failures guarded against:

- **Queries read wrongly:** JSON copied from rcsb.org with paging and sorting
  options, or a query that is stored one way and read back another (every
  reopening would then look like a changed definition).
- **Days searched twice or never:** overlapping ranges searched again, gaps
  between runs left unnoticed, a newly added query searched only from the last
  update instead of from the beginning.
- **Values lost along RCSB field paths:** lists flattened, numbers turned
  into text, or a typo in a field name giving an unhelpful error.
"""

import json
import warnings

import pytest
from fakes import FILES, QUERY

from tfvp import Database
from tfvp.rcsb import leaf_values, load_query
from tfvp.database.store import gaps, merge_ranges


def test_load_query_accepts_rcsb_api_queries():
    """rcsb-api queries written with operators are stored, and read back unchanged.

    Protects against a query being stored differently from how it is read again,
    which would make every reopening look like a changed definition. Example:
    ``(attrs.rcsb_entity_source_organism.taxonomy_lineage.id == "2697049") &
    TextQuery("protease")`` gives the same node before and after JSON."""
    from rcsbapi.search import TextQuery
    from rcsbapi.search import search_attributes as attrs

    query = (attrs.rcsb_entity_source_organism.taxonomy_lineage.id == "2697049") & TextQuery("protease")
    node = load_query(query)
    assert node["type"] == "group" and node == load_query(json.dumps(node))  # stored and read back alike


def test_load_query_accepts_copied_search_api_json():
    """A query copied from rcsb.org's "Search API" button is read as it is.

    Protects against users having to edit the JSON by hand: paging and sorting
    are dropped, the content type is kept, and JSON without a ``query`` part is
    refused. Example: ``{"query": ..., "request_options": {"paginate": ...}}``
    gives the bare search node plus ``_content_type: ["experimental"]``."""
    copied = {"query": QUERY, "return_type": "entry",
              "request_options": {"paginate": {"start": 0, "rows": 25}, "results_content_type": ["experimental"]}}
    node = load_query(json.dumps(copied))
    assert node["parameters"] == QUERY["parameters"] and node["_content_type"] == ["experimental"]
    with pytest.raises(ValueError):
        load_query({"return_type": "entry"})


def test_values_at_attribute_paths():
    """Values are collected along a dotted path, through lists, keeping numbers as numbers.

    Protects against attributes losing values (several methods, several
    organisms) or turning numbers into text. Example: ``entry.exptl.method`` of
    two methods gives ``["X-RAY", "NEUTRON"]``; a missing path gives ``[]``."""
    data = {"entry": {"exptl": [{"method": "X-RAY"}, {"method": "NEUTRON"}]}, "src": [{"n": 1}, {"n": None}]}
    assert leaf_values(data, "entry.exptl.method") == ["X-RAY", "NEUTRON"]
    assert leaf_values(data, "src.n") == [1] and leaf_values(data, "missing.x") == []  # numbers stay numbers


def test_path_lookup_and_missing_database(setup):
    """Field names are found in RCSB's schema, and opening a missing database explains how to create one.

    Protects against unhelpful errors for typos. Example: ``find_paths("journal_abbrev")``
    lists ``entry.rcsb_primary_citation.journal_abbrev``; opening ``missing.sqlite``
    raises FileNotFoundError saying "create one with tfvp.Database"."""
    from tfvp.rcsb import find_paths

    assert "entry.rcsb_primary_citation.journal_abbrev" in find_paths("journal_abbrev")
    assert find_paths("no_such_field") == []
    with pytest.raises(FileNotFoundError, match="create one with"):
        Database.open(setup[3] / "missing.sqlite")


def test_ranges_merge_and_report_gaps():
    """Searched date ranges merge, and the days missing between them are found.

    Protects against searching a query twice for the same days, or silently
    skipping days between two runs. Example: 1 Jan–1 Feb and 2 Feb–1 Mar merge
    into 1 Jan–1 Mar; 1 Jan–1 Feb and 1 Mar–1 Apr leave the gap 2 Feb–28 Feb."""
    assert merge_ranges([("2026-01-01", "2026-02-01"), ("2026-02-02", "2026-03-01")]) == [("2026-01-01", "2026-03-01")]
    assert merge_ranges([(None, "2026-01-05"), ("2026-01-03", "2026-02-01")]) == [(None, "2026-02-01")]
    assert gaps([("2026-01-01", "2026-02-01"), ("2026-03-01", "2026-04-01")]) == [("2026-02-02", "2026-02-28")]


def test_start_must_be_explicit_for_a_query_never_searched(setup, tmp_path):
    """A query that was never searched must be given a start date; later runs continue where it ended.

    Protects against a new query silently being searched only from "last update"
    (missing all earlier structures). Example: adding query ``r`` and running
    ``search()`` raises "'r' has never been searched"; ``start="beginning"`` works,
    and the next run searches from the last day covered."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    with pytest.raises(ValueError, match="never been searched.*start='beginning'"):
        db.update(file_types=FILES)
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    db.update(end="2026-02-28", file_types=FILES)  # last_update
    assert rcsb.searches == [(None, "2026-01-31"), ("2026-01-31", "2026-02-28")]

    (tmp_path / "r.json").write_text(json.dumps(QUERY))
    db = make(queries={"q": tmp_path / "q.json", "r": tmp_path / "r.json"})  # adding a query is fine
    with pytest.raises(ValueError, match="'r' has never been searched"):
        db.update(end="2026-02-28", file_types=FILES)
    db.update(start="beginning", end="2026-02-28", queries=["r"], file_types=FILES)
    assert db.coverage() == {"q": [(None, "2026-02-28")], "r": [(None, "2026-02-28")]}


def test_gap_between_requested_ranges_warns(setup):
    """Leaving days unsearched between runs gives a warning naming the days.

    Protects against silently missing structures released in a gap. Example:
    searching January, then March warns about 2026-02-02 to 2026-02-28; searching
    February then fills the gap without a warning."""
    make, _, _, _ = setup
    db = make()
    db.update(start="2026-01-01", end="2026-02-01", file_types=FILES)
    with pytest.warns(UserWarning, match="2026-02-02 to 2026-02-28"):
        db.update(start="2026-03-01", end="2026-04-01", file_types=FILES)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        db.update(start="2026-02-02", end="2026-02-28", file_types=FILES)  # fills the gap
    assert db.coverage() == {"q": [("2026-01-01", "2026-04-01")]}


def test_remove_queries_removes_what_only_they_found(setup, tmp_path):
    """``remove(queries=...)`` deletes a query and the entries only it found, with their files and results.

    Protects against a dropped query leaving its structures, numbers or
    folders behind, and against it taking entries another query also found.
    Example: ``q`` found 1abc, ``r`` found 1abc and 2def; removing ``r``
    removes 2def (its metrics and, with ``delete_folders``, its folder) and
    keeps 1abc, whose folder moves from ``q-r/1abc`` to ``q/1abc``."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-02-10")
    (tmp_path / "r.json").write_text(json.dumps(QUERY))
    db = make(queries={"q": tmp_path / "q.json", "r": tmp_path / "r.json"})
    db.update(steps=["fake"], start="beginning", end="2026-01-31", queries=["q"], readme=False)
    db.update(steps=["fake"], start="beginning", end="2026-02-28", queries=["r"], readme=False)
    assert db.entities()["queries"].to_list() == [["q", "r"], ["r"]]
    assert db.entries()["path"].to_list() == ["q-r/1abc", "r/2def"] and (root / "r/2def").is_dir()

    with pytest.raises(KeyError, match="No query 'x'"):
        db.remove(queries="x")
    counts = db.remove(queries=["r"], delete_folders=True)
    assert counts == {"entries": 1, "entities": 1, "folders_deleted": 1}
    assert db.entries()["id"].to_list() == ["1abc"] and db.entities()["queries"].to_list() == [["q"]]
    assert db.metrics()["id"].to_list() == ["1abc"] and set(db.coverage()) == {"q"}
    assert not (root / "r/2def").exists()
    assert db.entries()["path"].to_list() == ["q/1abc"] and (root / "q/1abc").is_dir()  # moved: {query} is now q
    db.close()
    assert list(Database.open(root / "db.sqlite").queries) == ["q"]  # gone from the file too


def test_remove_entries_undoes_a_search(setup):
    """``remove(entries=found)`` removes what a search found, with its files and results; the dates stay searched.

    Protects against an unwanted search leaving entries, numbers or folders
    behind, against removing entries the search did not find, and against a
    typo removing nothing silently. Example: a January search finds 1abc, a
    February one 2def; removing the February IDs leaves 1abc only; the next
    search from "last_update" does not find 2def again, searching February
    again does."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-02-10")
    db = make()
    db.update(steps=["fake"], start="beginning", end="2026-01-31", readme=False)
    found = db.search(end="2026-02-28")
    db.update(steps=["fake"], end="2026-02-28", readme=False)
    assert found == ["2def"] and (root / "q/2def").is_dir()

    with pytest.raises(ValueError, match="Name the entries or queries"):
        db.remove()
    with pytest.raises(KeyError, match="No entry '9zzz'"):
        db.remove(entries=["2def", "9zzz"])
    assert db.entries()["id"].to_list() == ["1abc", "2def"]  # nothing removed after the error
    assert db.remove(entries=found, delete_folders=True) == {"entries": 1, "entities": 1, "folders_deleted": 1}
    assert db.entries()["id"].to_list() == ["1abc"] and db.entities()["id"].to_list() == ["1abc_1"]
    assert db.metrics()["id"].to_list() == ["1abc"] and not (root / "q/2def").exists()
    assert db.sql("SELECT DISTINCT entry_id FROM validation")["entry_id"].to_list() == ["1abc"]
    assert db.search(end="2026-02-28") == []  # "last_update": only the last day, so 2def is not found again
    assert db.search(start="2026-02-01", end="2026-02-28") == ["2def"]  # searched again on purpose
