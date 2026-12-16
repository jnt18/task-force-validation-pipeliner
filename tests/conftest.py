"""Fixtures shared by the test modules (pytest finds them here)."""

import json

import pytest
from fakes import (
    PLAIN,
    QUERY,
    FakeDownloader,
    FakeRcsb,
    FakeValidator,
    NeedsPdb,
    uniprot_entries,
)

from tfvp import Database
from tfvp.validate import registry as built_in


@pytest.fixture


def setup(tmp_path, monkeypatch):
    """Returns (make, rcsb, downloader, root); make(**definition) defines the database with data in root."""
    monkeypatch.setitem(built_in.STEPS, "fake", FakeValidator)
    monkeypatch.setitem(built_in.STEPS, "needs_pdb", NeedsPdb)
    FakeValidator.calls, NeedsPdb.calls = [], []
    FakeValidator.version = 1
    rcsb, downloader = FakeRcsb(), FakeDownloader()
    root = tmp_path / "database"
    query_file = tmp_path / "q.json"
    query_file.write_text(json.dumps({"query": QUERY}))

    def make(database=root / "db.sqlite", **definition):
        defaults = dict(data_root=root, queries={"q": query_file}, **PLAIN)
        return Database(database, rcsb=lambda: rcsb, downloader=lambda connections: downloader,
                       **{**defaults, **definition})

    return make, rcsb, downloader, root


@pytest.fixture


def fake_uniprot(monkeypatch):
    """UniProt without network; returns the list of fetched accessions."""
    from tfvp.search import uniprot_match

    fetched = []

    def fetch(accessions):
        fetched.extend(accessions)
        return [r for r in uniprot_entries() if r.accession in accessions]

    monkeypatch.setattr(uniprot_match, "fetch_uniprot", fetch)
    return fetched
