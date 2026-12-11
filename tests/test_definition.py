"""Defining a database: what is stored in its file, and how it may change.

A database's definition (queries, attributes, layout and data root) lives in
its SQLite file, so a later session only needs the path. Passing a
definition again may add queries and attributes freely; anything that would
change what is stored needs ``accept_changes=True``. The presets are ordinary
definitions.

Failures guarded against:

- **A definition that is lost:** not stored, stored relative to the wrong
  folder (a database moved with its data must still find it), or not saved
  from an in-memory database.
- **Accidental changes:** a slightly different layout, attribute or query
  moving every folder or emptying a column without asking.
- **Databases that cannot be reopened**, or files that silently become new
  empty databases (a typo in the path).
- **The data root:** demanded where it is not needed (searching), forgotten
  when the definition is passed again, or missing when downloading.
"""

import json
import shutil

import pytest
from fakes import DESCRIPTION, FILES, QUERY, VALIDATE, reopen

from tfvp import Database, MissingDataRoot, SettingsChanged, presets
from tfvp.attributes import FastaMatch, RcsbAttribute
from tfvp.rcsb import load_query


def test_new_database_says_what_it_creates_and_open_needs_an_existing_database(setup, capsys):
    """A new database announces itself once; ``open`` refuses files that hold no database.

    Protects against a typo in a path silently creating an empty database.
    Example: ``Database.open("projcet.sqlite")`` raises FileNotFoundError, and an
    empty file raises "holds no definition"."""
    make, rcsb, _, root = setup
    make().close()
    assert capsys.readouterr().out == f"Creating new database at {root / 'db.sqlite'}\n"
    make().close()
    assert capsys.readouterr().out == ""  # existing database: nothing new
    with pytest.raises(FileNotFoundError, match="create one with tfvp.Database"):
        Database.open(root / "projcet.sqlite")
    (root / "empty.sqlite").touch()
    with pytest.raises(ValueError, match="holds no definition"):
        Database.open(root / "empty.sqlite")


def test_definition_is_stored_in_the_database_and_survives_moving(setup, tmp_path):
    """The queries, layout and data root are stored in the file, which can be moved with its data.

    Protects against a database that only works where it was made. Example: a
    database copied with its folders to ``elsewhere/`` opens with the data root
    ``elsewhere/`` and keeps its searched date ranges."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    make(layout="{year}/{entry}", queries={"q": {"query": QUERY}}).update(
        "beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    db = reopen(root, rcsb)
    assert db.layout_template == "{year}/{entry}" and db.queries == {"q": QUERY}
    assert db.store.get_meta("definition")["data_root"] == "."
    assert db.entries()["path"].to_list() == ["2026/1abc"]
    db.close()

    moved = tmp_path / "elsewhere"
    shutil.copytree(root, moved)
    db = Database.open(moved / "db.sqlite", rcsb=lambda: rcsb)
    assert db.data_root == moved.resolve()
    assert db.coverage() == {"q": [(None, "2026-01-31")]}


def test_database_in_memory_runs_and_can_be_saved(setup, tmp_path):
    """A database without a path lives in memory, works fully, and can be saved to a file.

    Protects against trying things out leaving files behind, and against losing
    the work when it is worth keeping. Example: ``Database(None, ...)`` searches,
    downloads and validates; ``save("copy/saved.sqlite")`` writes a file that
    reopens with the same entries and data root (and refuses to overwrite)."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make(database=None, attributes=DESCRIPTION)
    assert db.database_path is None and db.config()["database_path"] is None
    db.update(start="beginning", end="2026-02-01", download=True, validate=True, steps=["fake", "needs_pdb"])
    assert db.entries()["id"].to_list() == ["1abc"]
    saved = db.save(tmp_path / "copy" / "saved.sqlite")
    with pytest.raises(FileExistsError):
        db.save(saved)
    db.close()
    assert not (root / "db.sqlite").exists()
    reopened = Database.open(saved, rcsb=lambda: rcsb)
    assert reopened.data_root == root and reopened.entries()["id"].to_list() == ["1abc"]
    reopened.close()


def test_data_root_is_needed_only_to_download_and_validate(setup):
    """Searching needs no data root; downloading asks for one; a data root given later is kept.

    Protects against forcing a folder on users who only want the metadata, and
    against losing the data root when the definition is passed again. Example:
    ``update(download=True)`` on a database without data root raises
    MissingDataRoot; ``Database.open(path, data_root=...)`` then works."""
    make, rcsb, downloader, root = setup
    rcsb.add("1abc", "2026-01-10")
    db = make(data_root=None)
    assert db.config()["data_root"] is None
    counts = db.update(start="beginning", end="2026-02-01")  # searches only, by default
    assert "files" not in counts and db.entries()["path"].to_list() == ["q/1abc"]
    with pytest.raises(MissingDataRoot, match="data_root"):
        db.update(search=False, download=True)
    with pytest.raises(MissingDataRoot):
        db.data_root
    db.close()
    assert not (root / "q").exists()  # no folders without a data root
    opened = Database.open(root / "db.sqlite", data_root=root, rcsb=lambda: rcsb,
                           downloader=lambda connections: downloader)  # the first data root is no change
    opened.update(search=False, download=True, validate=True, **VALIDATE)
    assert (root / "q/1abc/1abc.cif").is_file()
    opened.close()
    again = make(data_root=None)  # the full definition without a data root keeps the stored one
    assert again.data_root == root
    again.close()


def test_open_adds_what_is_passed_to_the_stored_definition(setup):
    """``Database.open`` adds new queries and attributes to the stored definition but guards changes.

    Protects against having to repeat the whole definition to add one query,
    and against changing it by accident. Example: opening with a new query ``r``
    and attribute ``journal`` keeps ``q`` and ``description`` and adds both;
    opening with another layout raises SettingsChanged."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    make(attributes=DESCRIPTION, layout="{query}/{entry}").close()
    opened = Database.open(root / "db.sqlite", queries={"r": QUERY},
                          attributes={"journal": RcsbAttribute("rcsb_primary_citation.journal_abbrev")},
                          rcsb=lambda: rcsb)
    assert list(opened.queries) == ["q", "r"] and list(opened.attributes) == ["description", "journal"]
    assert opened.sql("SELECT * FROM entry").columns[-1] == "journal"  # a new column
    opened.close()
    reopened = reopen(root, rcsb)
    assert list(reopened.queries) == ["q", "r"] and list(reopened.attributes) == ["description", "journal"]
    reopened.close()
    with pytest.raises(SettingsChanged, match="layout changed"):
        Database.open(root / "db.sqlite", layout="{entry}", rcsb=lambda: rcsb)
    with pytest.raises(SettingsChanged, match="attribute 'description' changed"):
        Database.open(root / "db.sqlite", rcsb=lambda: rcsb,
                     attributes={"description": RcsbAttribute("rcsb_entity_source_organism.ncbi_scientific_name")})
    Database.open(root / "db.sqlite", layout="{entry}", accept_changes=True, rcsb=lambda: rcsb).close()
    assert reopen(root, rcsb).layout_template == "{entry}"


def test_structural_changes_need_accept_changes(setup, tmp_path):
    """Changing what a database was built with needs ``accept_changes=True``, and then applies it.

    Protects against accidentally moving folders or emptying attributes by
    passing a slightly different definition. Example: a new layout raises
    SettingsChanged "the layout changed"; with ``accept_changes=True`` the entry
    folders move (``protein_of_1abc/q/1abc`` → ``ab/1abc``). Changed or removed
    queries and attributes and a new data root behave the same way."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    protein = {"protein": RcsbAttribute("rcsb_polymer_entity.pdbx_description")}
    make(attributes=protein, layout="{protein}/{query}/{entry}").update(
        "beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    assert (root / "protein_of_1abc/q/1abc/1abc.cif").is_file()

    with pytest.raises(SettingsChanged, match="the layout changed"):
        make(attributes=protein, layout="{entry[1:3]}/{entry}")
    db = make(attributes=protein, layout="{entry[1:3]}/{entry}", accept_changes=True)
    assert db.layout() == 1
    assert (root / "ab/1abc/1abc.cif").is_file()
    assert not (root / "protein_of_1abc").exists()
    reopen(root, rcsb).close()  # the accepted definition was saved

    with pytest.raises(SettingsChanged, match="attribute 'protein' changed"):
        make(attributes={"protein": RcsbAttribute("rcsb_entity_source_organism.ncbi_scientific_name")}, layout="{entry[1:3]}/{entry}")
    with pytest.raises(SettingsChanged, match="the data_root changed"):
        make(attributes=protein, layout="{entry[1:3]}/{entry}", data_root=tmp_path / "elsewhere")
    (tmp_path / "q.json").write_text(json.dumps({"query": {**QUERY, "service": "full_text"}}))
    reopen(root, rcsb).close()  # opening uses the stored query, not the file
    with pytest.raises(SettingsChanged, match="query 'q' changed"):
        make(attributes=protein, layout="{entry[1:3]}/{entry}")
    db = make(attributes=protein, layout="{entry[1:3]}/{entry}", accept_changes=True)
    assert db.coverage() == {"q": []}
    with pytest.raises(SettingsChanged, match="query 'q' was removed"):
        make(attributes=protein, layout="{entry[1:3]}/{entry}", queries={})


def test_presets_are_database_arguments():
    """The covid and influenza presets are plain ``Database`` arguments with the task force's queries.

    Protects against presets that cannot be passed as ``Database(**preset)`` or
    that lack their FASTA files. Example: ``covid()`` has the queries SARS-CoV
    (excluding SARS-CoV-2) and SARS-CoV-2, a FastaMatch ``protein`` attribute and
    the layout ``pdb/{protein}/{query}/{entry}``."""
    covid, influenza = presets.covid(), presets.influenza()
    assert list(covid["queries"]) == ["SARS-CoV", "SARS-CoV-2"]
    assert list(influenza["queries"]) == ["H1N1", "H3N2", "H5N1", "H5N8"]
    sars = load_query(covid["queries"]["SARS-CoV"])
    assert [node["parameters"]["negation"] for node in sars["nodes"]] == [False, True]
    for preset in (covid, influenza):
        assert set(preset) == {"queries", "attributes", "layout"} and preset["layout"] == presets.LAYOUT
        protein = preset["attributes"]["protein"]
        assert isinstance(protein, FastaMatch) and protein.proteins  # the FASTA files ship with tfvp


def test_a_database_takes_a_preset():
    """A preset makes a working database, in memory and without a data root.

    Protects against presets that only work with extra arguments. Example:
    ``Database(**presets.influenza())`` has the four influenza queries and the
    task force layout."""
    db = Database(**presets.influenza(), rcsb=lambda: None)  # in memory, no data root
    assert db.config()["database_path"] is None and db.config()["data_root"] is None
    assert list(db.queries) == ["H1N1", "H3N2", "H5N1", "H5N8"] and db.layout_template == presets.LAYOUT
    db.close()
