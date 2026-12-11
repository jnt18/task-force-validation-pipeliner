"""Reading the results: metrics, SQL, the website table, READMEs, reports and protein folders.

Failures guarded against:

- **Wrong or ambiguous columns:** a metric name that matches two steps, a
  misspelled one returning nothing instead of an error.
- **A schema that cannot be used:** attributes that are not columns,
  deposited numbers missing from the metrics, a ``config()`` that does not
  reproduce the database.
- **A website table that no longer matches insidecorona.net's.**
- **Misleading READMEs:** steps missing silently, links that were not
  checked, overview values guessed from folder names, programs not credited as
  their licences ask.
- **Reports and protein pages that are wrong or grow:** revisions missed,
  files appended to on every run, wrong references or glycan counts.
"""

import json

import pytest
from fakes import (
    DESCRIPTION_PATH,
    FILES,
    GLYCOPROTEIN,
    QUERY,
    CustomStep,
    EmOnly,
    FakeLinks,
    Score,
    _d,
    database,
    make_entry,
    validated_database,
)

from tfvp import Database
from tfvp.attributes import FastaMatch, RcsbAttribute
from tfvp.validate.readme import render_readme


def test_metrics_are_stored_and_tabulated(setup):
    """Metrics are stored per step and shown as one table, with short names where they are unique.

    Protects against ambiguous or misspelled metric names giving wrong columns.
    Example: ``fake.value`` and ``custom.value`` both exist, so ``"value"`` is
    ambiguous; ``"half"`` is unique; ``"r_fre"`` is not a metric."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-11")
    db = make()
    db.update("beginning", "2026-01-31", file_types=FILES, validate=False, download=True)
    db.update(search=False, download=False, steps=["fake", CustomStep], entries=["1abc"], readme=False, validate=True)
    table = db.metrics()
    assert table.columns == ["id", "custom.value", "deposited.resolution", "fake.half", "fake.value"]
    assert table.rows() == [("1abc", 7.0, 2.0, 21.0, 42.0), ("2def", None, 2.0, None, None)]
    assert db.metrics(["half", "fake.value"]).columns == ["id", "half", "fake.value"]
    with pytest.raises(ValueError, match="ambiguous"):
        db.metrics(["value"])
    assert db.metrics(["molprobity.r_free"])["molprobity.r_free"].to_list() == [None, None]  # no values yet
    with pytest.raises(ValueError, match="not a metric"):
        db.metrics(["r_fre"])


def test_attributes_are_columns_and_deposited_numbers_are_metrics(setup):
    """Attributes are table columns, deposited numbers are metrics, and everything is readable with SQL.

    Protects against a schema that users cannot query, and against ``config()``
    not reproducing the database. Example: ``entity`` has the column
    ``protein``; the deposited R-free 0.24 is metric ``deposited.r_free``;
    ``Database(**db.config())`` opens without SettingsChanged."""
    import polars as pl

    db, root = validated_database(setup)
    names = db.tables()
    assert names[:4] == ["meta", "query", "coverage", "entry"]
    assert {"validation", "metric", "cache"} <= set(names) and "entity_attribute" not in names
    entry = db.sql("SELECT * FROM entry ORDER BY id")
    assert entry.columns[:3] == ["id", "title", "method"] and "resolution" not in entry.columns
    assert entry["title"].to_list() == ["t", "t"]  # fetched with every entry, not an attribute
    entity = db.sql("SELECT * FROM entity ORDER BY id")
    assert entity.columns == ["id", "entry_id", "protein"]
    metric = db.sql("SELECT * FROM metric WHERE step = 'deposited' AND entry_id = '1abc' ORDER BY name")
    assert metric.select("name", "value").rows() == [("r_free", 0.24), ("r_work", 0.19), ("resolution", 2.0)]
    assert db.metrics(["deposited.r_free"])["deposited.r_free"].to_list() == [0.24, None]

    combined = db.sql("SELECT e.id, e.title, en.protein, m.value AS half FROM entry e "
                           "JOIN entity en ON en.entry_id = e.id "
                           "JOIN metric m ON m.entry_id = e.id AND m.step = 'fake' AND m.name = 'half' "
                           "WHERE e.method = ? ORDER BY e.id", ["X-RAY DIFFRACTION"])
    assert combined.rows() == [("1abc", "t", "protein of 1abc", 21.0)]
    frame = db.entries()
    assert frame.schema["title"] == pl.String and frame["protein"].to_list() == [["protein of 1abc"],
                                                                                 ["protein of 2def"]]

    config = db.config()
    assert list(config) == ["database_path", "data_root", "queries", "attributes", "layout", "tools"]
    assert config["data_root"] == str(root.resolve()) and config["queries"] == {"q": QUERY}
    assert repr(config["attributes"]["protein"]) == "RcsbAttribute('rcsb_polymer_entity.pdbx_description')"
    make, rcsb, downloader, _ = setup
    Database(**config, rcsb=lambda: rcsb).close()  # the same definition: no SettingsChanged
    assert "UniProtMatch(unmatched='not_assigned'" in repr(Database.__init__.__kwdefaults__["attributes"]["protein"])
    db.close()


def test_website_table_matches_the_original(setup, tmp_path):
    """The website table has the original's columns and values, as SQLite or JSON.

    Protects against breaking insidecorona.net's table. Example: 1abc's row has
    ``datapath``, the GitHub link, protein, query, method and the deposited R
    values; any metric can be a column (``rfree="fake.half"``)."""
    import sqlite3

    db, _ = validated_database(setup)
    table = db.website(tmp_path / "stats.db", github="https://github.com/me/repo/tree/master/{path}")
    assert table.columns == ["pdbid", "datapath", "github", "protein", "virus", "method", "hasRerefinement",
                             "resolution", "rmsd_median", "rwork", "rfree", "description"]
    connection = sqlite3.connect(tmp_path / "stats.db")
    connection.row_factory = sqlite3.Row
    rows = [dict(r) for r in connection.execute("SELECT * FROM stats ORDER BY pdbid")]
    assert rows[0] == {"pdbid": "1abc", "datapath": "protein_of_1abc/q/1abc",
                       "github": "https://github.com/me/repo/tree/master/protein_of_1abc/q/1abc",
                       "protein": "protein of 1abc", "virus": "q", "method": "X-RAY DIFFRACTION",
                       "hasRerefinement": 0, "resolution": 2.0, "rmsd_median": None, "rwork": 0.19, "rfree": 0.24,
                       "description": "t"}
    assert db.website(rfree="fake.half")["rfree"].to_list() == [21.0, 21.0]
    db.website(tmp_path / "stats.json")
    assert json.loads((tmp_path / "stats.json").read_text())[1]["rfree"] is None
    with pytest.raises(ValueError, match="not an entry field"):
        db.website(protein="proteinn")
    with pytest.raises(ValueError, match="Unknown website format"):
        db.website(tmp_path / "stats.xlsx")


def test_readme_takes_the_overview_from_the_database(setup):
    """The README's overview comes from the database: title, attributes and queries.

    Protects against READMEs guessing the protein from folder names. Example:
    "**Protein name**: protein of 1abc", "**Title**: t", "**Query**: q"."""
    from tfvp.database.readme import Readme
    from tfvp.validate.registry import STEPS as VALIDATION_STEP_CLASSES

    db, root = validated_database(setup)
    entry = db._entries(["1abc"])[0]
    Readme(VALIDATION_STEP_CLASSES, check_links=False).write(db, entry)
    text = (root / "protein_of_1abc/q/1abc/README.md").read_text()
    assert "**Protein name**: protein of 1abc" in text and "**Title**: t" in text
    assert "**Query**: q" in text


def test_readme_lists_missing_steps_and_keeps_old_results(tmp_path):
    """The README lists steps that have not run, except those that do not apply.

    Protects against silent gaps in a README. Example: "score: not run yet" is
    listed, the EM-only step is not; once score has run the section disappears."""
    entry = make_entry(tmp_path)
    classes, links = {"score": Score, "em_only": EmOnly}, FakeLinks()

    text = render_readme(entry, entry.load_summary(), classes, links)
    assert "- **score**: not run yet" in text
    assert "em_only" not in text  # not applicable to X-ray entries

    Score(value=7).run(entry)
    text = render_readme(entry, entry.load_summary(), classes, links)
    assert "## Validation not performed" not in text
    assert "**Protein name**: some protein" in text


def test_unverified_links_are_left_out(tmp_path):
    """The README only links pages that were checked to exist.

    Protects against dead links. Example: only the RCSB link is confirmed, so
    PDBe is left out."""
    entry = make_entry(tmp_path)
    links = FakeLinks({"https://data.rcsb.org/rest/v1/core/entry/1abc"})
    text = render_readme(entry, entry.load_summary(), {}, links)
    assert "**PDBr**: https://www.rcsb.org/structure/1abc" in text
    assert "PDBe" not in text


def test_readme_credits_the_programs_whose_results_it_shows(tmp_path):
    """The README credits the programs whose results the folder holds, as their licences ask.

    Protects against published entry folders without the attribution PDB-REDO's
    usage policy requires. Example: PDB-REDO and CaBLAM results credit Joosten
    et al. (2012), CaBLAM and cctbx, not AUSPEX."""
    entry = make_entry(tmp_path)
    entry.record("pdb_redo", "done", {"directory": "validation/pdb-redo"})
    entry.record("cablam", "done", {})
    text = render_readme(entry, entry.load_summary(), {}, FakeLinks())
    credits = text[text.index("## Credits"):]
    assert "**PDB-REDO**: Joosten et al. (2012)" in credits and "https://pdb-redo.eu/license" in credits
    assert "**CaBLAM (cctbx)**" in credits and "**cctbx**: Grosse-Kunstleve et al. (2002)" in credits
    assert "AUSPEX" not in credits and "Croll et al. (2021)" in credits


def test_update_can_rewrite_every_readme(setup, monkeypatch):
    """``update(readme="all")`` rewrites every entry's README and the protein folders.

    Protects against READMEs missing a newly added attribute. Example: 2 READMEs
    and 2 protein folders are written; ``readme="some"`` is refused."""
    from tfvp.database import readme

    written = []
    monkeypatch.setattr(readme.Readme, "write", lambda self, db, entry: written.append(entry["id"]) or entry["id"])
    db, _ = validated_database(setup)
    counts = db.update(search=False, download=False, validate=False, readme="all")
    assert counts == {"readmes": 2, "protein_folders": 2} and written == ["1abc", "2def"]
    with pytest.raises(ValueError, match="readme is True, False or 'all'"):
        db.update(readme="some", download=True, validate=True)
    with pytest.raises(ValueError, match="Nothing to do"):
        db.update(search=False, download=False, validate=False)


def test_weekly_reports_list_new_and_revised_entries_per_week(setup, tmp_path):  # noqa: F811
    """Weekly reports list new and revised entries per release week, in the task force's format.

    Protects against reports that miss revisions or grow with every run.
    Example: 1abc released 7 Jan and revised 14 Jan appears as new in the first
    week and revised in the second; writing the reports twice gives the same files."""
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-07", description="Spike")
    db = make(attributes={"protein": RcsbAttribute(DESCRIPTION_PATH)})
    db.update("beginning", "2026-01-10")
    rcsb.add("1abc", "2026-01-07", revision="2026-01-14", version="1.1", description="Spike")
    rcsb.add("2abc", "2026-01-14", description="Nucleoprotein")
    rcsb.add("3abc", "2026-01-14", description="Spike")
    db.update("2026-01-10", "2026-01-20")

    table = db.report("2026-01-01", "2026-01-20")
    assert table.select("week", "entry", "change", "version").rows() == [
        (*_d("2026-01-07"), "1abc", "new", "1.1"), (*_d("2026-01-14"), "1abc", "revised", "1.1"),
        (*_d("2026-01-14"), "2abc", "new", "1.0"), (*_d("2026-01-14"), "3abc", "new", "1.0")]
    assert db.report(end="2026-01-20")["entry"].to_list() == ["1abc", "2abc", "3abc"]  # the latest week
    assert db.report(end="2026-01-13")["entry"].to_list() == ["1abc"]  # the week of 2026-01-07
    assert db.report(end="2026-01-06").height == 0

    written = db.write_reports(tmp_path / "reports", "2026-01-01", "2026-01-20")
    assert [p.name for p in written] == ["2025-12-31_update_report.txt", "2026-01-07_update_report.txt",
                                         "2026-01-14_update_report.txt", "latest_update_report.txt"]
    assert (tmp_path / "reports/2026-01-14_update_report.txt").read_text() == (
        "2026-01-14 weekly report\n\nq:\n##### 1 revised structures #####\n1abc\n\n"
        "##### 2 new structures #####\n2abc, 3abc\n\n##### new structures by protein #####\n"
        "Nucleoprotein\n>2abc\nSpike\n>3abc\n")
    assert written[-1].read_text().startswith("2026-01-01 until 2026-01-20 report")
    db.write_reports(tmp_path / "reports", "2026-01-01", "2026-01-20")  # rewritten, not appended to
    assert (tmp_path / "reports/2026-01-14_update_report.txt").read_text().count("weekly report") == 1
    with pytest.raises(ValueError, match="Unknown attribute"):
        db.report(by="organism")
    db.close()


def test_protein_folders_describe_references_glycans_and_structures(setup, tmp_path, monkeypatch):  # noqa: F811
    """Protein folders get the reference sequences, glycosylation sites and structures.

    Protects against protein pages with wrong references or glycan counts.
    Example: two references 95 % identical, the sequon N3 (NVTL) with a glycan
    modelled in 1 of 2 structures, and links to the three entries."""
    (tmp_path / "VirusA.fasta").write_text(f">AA_000001.1 (prot)\n{GLYCOPROTEIN}\n")
    (tmp_path / "VirusB.fasta").write_text(f">AA_000002.1 (prot)\n{GLYCOPROTEIN[:-1]}F\n")
    hits = {GLYCOPROTEIN: {"1abc_1", "2abc_1"}, GLYCOPROTEIN[:-1] + "F": {"3abc_1"}}
    monkeypatch.setattr(FastaMatch, "_search", lambda self, sequence, ids: set(hits.get(sequence, ())) & set(ids))
    match = FastaMatch([tmp_path / "VirusA.fasta", tmp_path / "VirusB.fasta"])
    chain = [(GLYCOPROTEIN, {"A": range(1, 21)})]
    models = {"1abc": (chain, 0.0, [("A", 3)]), "2abc": (chain, 0.0), "3abc": (chain, 0.0, [("A", 3)])}
    db, root = database(setup, models, {e: "x" for e in models}, layout="pdb/{protein}/{query}/{entry}", protein=match)
    db.update(search=False, validate=True, steps=["sequence"], readme=False)
    assert db.store.validations("1abc")["sequence"]["result"]["entities"][0]["glycans"] == [3]

    assert db.write_protein_folders() == [root / "pdb/prot/README.md"]
    fasta = (root / "pdb/prot/sequence_info.fasta").read_text()
    assert fasta.startswith(">AA_000001.1 prot [VirusA]\nMKNVTLLAGSNPSDEQRKWY\n>AA_000002.1 prot [VirusB]")
    csv = (root / "pdb/prot/glycosylation.csv").read_text().splitlines()
    assert csv[1:] == ["prot,AA_000001.1,3,N,NVTL,1,2,1abc", "prot,AA_000002.1,3,N,NVTL,1,1,3abc"]
    readme = (root / "pdb/prot/README.md").read_text()
    assert "3 structures (q: 3)." in readme
    assert "| prot | [AA_000001.1](https://www.ncbi.nlm.nih.gov/protein/AA_000001.1) | VirusA | 1-20 | 2 |" in readme
    assert "AA_000001.1 (VirusA) and AA_000002.1 (VirusB): 95.0 % identical" in readme
    assert "| prot | AA_000001.1 | N3 | NVTL | 1 of 2 |" in readme
    assert "**q**: [1abc](q/1abc), [2abc](q/2abc), [3abc](q/3abc)" in readme

    from tfvp.database import readme as entry_readme

    monkeypatch.setattr(entry_readme.Readme, "write", lambda self, db, entry: None)
    assert db.update(search=False, readme="all")["protein_folders"] == 1
    with pytest.raises(ValueError, match="named after 'organism'"):
        db.write_protein_folders(by="organism")
    db.close()
