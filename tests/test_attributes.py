"""Attributes: what is stored about each entity or entry, and how entities are named.

Built-in attributes read RCSB fields, UniProt or FASTA files; attribute
classes of your own plug in. Values are computed once per entity or entry,
each attribute after the attributes it reads (its ``compute``'s parameters).

Failures guarded against:

- **Wrong names:** every product of a polyprotein named after the
  polyprotein, the same product named differently in two UniProt entries (two
  folders for one protein), RNA or antibodies given a protein's name.
- **Recomputing too much or too little:** all values recomputed when one
  attribute is added, or values kept although an attribute they depend on
  changed.
- **Attributes that do not survive reopening:** classes of your own not
  rebuilt from their import path, or rebuilt with other settings.
- **The wrong reference sequence** for the sequence step: another strain from
  the same FASTA file, or the whole polyprotein instead of the product, in
  the wrong numbering.
- **Typos** in RCSB paths and layout fields going unnoticed.
"""


import pytest
from fakes import (
    DESCRIPTION,
    FILES,
    MUTANT,
    POLYPROTEIN,
    REFERENCE,
    Antibody,
    FakeCache,
    FakeRcsb,
    Journals,
    Shout,
    fasta_match,
    reopen,
    row,
    uniprot_entries,
)

from tfvp import Database, SettingsChanged
from tfvp.search.attributes import Attribute, RcsbAttribute, UniProtMatch


def test_attributes_are_stored_used_in_layout_and_backfilled(setup):
    """Attributes become columns and folder names; an added attribute is filled in for existing entries only.

    Protects against recomputing everything when one attribute is added, and
    against typos in paths or layouts going unnoticed. Example: adding
    ``journal`` computes 1 value (not the organism again) and is listed by
    ``entries()``, the entity's organism by ``entities()``; ``RcsbAttribute("entry.struct.titlex")``
    and a layout ``{organsim}`` are refused."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    organism = [RcsbAttribute("organism", "rcsb_entity_source_organism.ncbi_scientific_name")]
    db = make(attributes=organism, layout="{organism}/{entry}")
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert (root / "organism_of_1abc/1abc/1abc.cif").is_file()
    assert db.entries()["organism"].to_list() == [["organism of 1abc"]]

    both = [*organism, RcsbAttribute("journal", "entry.rcsb_primary_citation.journal_abbrev")]
    db = make(attributes=both, layout="{organism}/{entry}")  # adding is fine
    assert db.update(end="2026-01-31", file_types=FILES)["attributes"] == 1  # backfilled: only the new attribute
    assert db.entries()["journal"].to_list() == ["journal of 1abc"]  # one value per entry
    entities = db.entities()  # entity-level attributes, one row per entity; entry-level ones are not here
    assert list(entities.columns) == ["id", "entry_id", "queries", "organism"]
    assert row(entities) == ("1abc_1", "1abc", ["q"], ["organism of 1abc"])  # a list: one per source organism

    with pytest.raises(SettingsChanged, match="attribute 'journal' was removed"):
        make(attributes=organism, layout="{organism}/{entry}")
    with pytest.raises(ValueError, match="RcsbAttribute"):
        RcsbAttribute("title", "entry.struct.titlex")
    with pytest.raises(ValueError, match="unknown field"):
        make(attributes=both, layout="{organsim}/{entry}")


def test_attributes_read_the_attributes_their_parameters_name(setup):
    """An attribute gets the values its ``compute`` names; it is computed after them and again when they change.

    Protects against attributes that depend on others getting stale or
    missing inputs, and against recomputing attributes that did not change.
    Example: the entry-level ``summary``, defined first, reads both entities'
    descriptions, the journal and the title; changing ``description``
    recomputes ``shout`` and ``summary`` (which read it) but not ``journal``;
    the order attributes are given in does not matter."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10", description="spike")
    rcsb.entity_data["1abc_2"] = dict(polymer_type="Protein", sequence="CCC")
    rcsb.values[("rcsb_polymer_entity.pdbx_description", "1abc_2")] = ["fab"]
    attributes = [Journals(), *DESCRIPTION, RcsbAttribute("journal", "rcsb_primary_citation.journal_abbrev"), Shout()]
    db = make(attributes=attributes, layout="{journal}/{entry}")
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert ("entry", ["1abc"]) in rcsb.requests  # the entry attribute is fetched per entry
    title = row(db.entries(), named=True)["title"]
    assert Journals.seen == {"id": ["1abc"], "description": [["fab", "spike"]], "journal": ["journal of 1abc"],
                             "title": [title]}
    assert (root / "journal_of_1abc/1abc/1abc.cif").is_file()
    first = row(db.entries(), named=True)
    assert first["summary"] == "2 in journal of 1abc" and first["shout"] == ["FAB", "SPIKE"]

    Shout.calls = 0
    Journals.seen = {}
    rcsb.values[("rcsb_entity_source_organism.ncbi_scientific_name", "1abc_1")] = ["virus"]
    changed = [RcsbAttribute("description", "rcsb_entity_source_organism.ncbi_scientific_name")
               if a.name == "description" else a for a in attributes]
    with pytest.raises(SettingsChanged, match="attributes that read it are computed again"):
        make(attributes=changed, layout="{journal}/{entry}")
    db = make(attributes=changed, layout="{journal}/{entry}", accept_changes=True)
    requests = len(rcsb.requests)
    db.update(end="2026-01-31", file_types=FILES)
    assert Shout.calls == 1 and db.entries()["shout"].to_list() == [["ORGANISM OF 1ABC", "VIRUS"]]
    assert Journals.seen["description"] == [["organism of 1abc", "virus"]]  # summary reads description
    assert ("entry", ["1abc"]) not in rcsb.requests[requests:]  # journal reads nothing that changed
    reordered = sorted(changed, key=lambda a: ("shout", "journal", "description", "summary").index(a.name))
    make(attributes=reordered, layout="{journal}/{entry}")  # the order given does not matter

    with pytest.raises(ValueError, match="'titel', which the database cannot give"):
        class Typo(Attribute):
            name = "typo"

            def compute(self, titel):
                return titel
        make(attributes=[*DESCRIPTION, Typo()], layout="{entry}")

    # The path decides the level: entry fields, also seen from an entity, are stored per entry.
    for path, level in [("struct.title", "entry"), ("entry.struct.title", "entry"), ("rcsb_id", "entity"),
                        ("rcsb_entity_source_organism.ncbi_scientific_name", "entity")]:
        assert RcsbAttribute("x", path).level == level
    assert RcsbAttribute("title", "entry.struct.title").data_path == "struct.title"
    with pytest.raises(ValueError, match="rcsb_entity_source_organism.ncbi_scientific_name"):
        RcsbAttribute("organism", "ncbi_scientific_name")  # not specific enough: the full paths are listed


def test_computed_attribute_is_stored_rebuilt_or_must_be_passed_again(setup):
    """Your own attribute classes are computed once, recorded by import path and rebuilt on opening.

    Protects against recomputing attributes on every run and against databases
    that cannot be reopened. Example: ``Shout("!")`` is stored as
    ``fakes:Shout`` with its settings and recreated by ``Database.open``; a class
    defined inside a function cannot be imported, so opening asks to pass it."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10", description="spike")
    Shout.calls = 0
    db = make(attributes=[*DESCRIPTION, Shout("!")], layout="{shout}/{entry}")
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert (root / "SPIKE/1abc/1abc.cif").is_file()  # "!" is not kept in folder names
    assert db.entries()["shout"].to_list() == [["SPIKE!"]]
    db.update(end="2026-01-31", file_types=FILES)
    assert Shout.calls == 1  # computed once per entity
    assert db.store.get_meta("definition")["attributes"]["shout"]["class"] == "fakes:Shout"

    reopened = reopen(root, rcsb)
    assert isinstance(reopened.attributes["shout"], Shout) and reopened.attributes["shout"].suffix == "!"
    reopened.close()
    with pytest.raises(SettingsChanged, match="attribute 'shout' changed"):
        make(attributes=[*DESCRIPTION, Shout("?")], layout="{shout}/{entry}")

    class Local(Shout):  # cannot be imported again
        pass

    make(attributes=[*DESCRIPTION, Local("!")], layout="{shout}/{entry}", accept_changes=True)
    with pytest.raises(ValueError, match="Pass it when opening"):
        reopen(root, rcsb)
    reopened = Database.open(root / "db.sqlite", attributes=[Local("!")], rcsb=lambda: rcsb)
    assert list(reopened.attributes) == ["description", "shout"]  # passed again, same place
    reopened.close()
    with pytest.raises(TypeError, match="must be tfvp.search.attributes.Attribute objects"):
        make(attributes=[object()], layout="{shout}/{entry}")
    with pytest.raises(ValueError, match="Two attributes are named 'shout'"):
        make(attributes=[Shout(), Shout("!")], layout="{shout}/{entry}")
    with pytest.raises(TypeError, match="as a list"):
        make(attributes={"shout": Shout()}, layout="{shout}/{entry}")


def test_own_category_and_combined_folder_names(setup):
    """An attribute class of your own can be used in folder names next to built-in fields.

    Protects against custom categories (here: antibody or not) being unusable in
    layouts, and against passing a path string where an attribute is expected.
    Example: ``{query}_{kind}/{entry}`` gives ``q_antibody/1abc`` and ``q_other/2def``."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10", description="Fab heavy chain")
    rcsb.add("2def", "2026-01-10", description="Spike")
    db = make(attributes=[*DESCRIPTION, Antibody()], layout="{query}_{kind}/{entry}")
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert db.entries()["path"].to_list() == ["q_antibody/1abc", "q_other/2def"]
    with pytest.raises(TypeError, match="RcsbAttribute"):
        make(attributes=["rcsb_polymer_entity.pdbx_description"])


def test_defaults_name_folders_after_the_uniprot_protein(setup, fake_uniprot):
    """With the default definition, entries go to ``{query}/{protein}/{entry}`` named by UniProt.

    Protects against the defaults needing configuration to give useful folders.
    Example: an entity mapped to residues 70–138 of P1 lands in ``q/nsp2/1abc``,
    and the UniProt entry is cached in the database."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.alignments["1abc_1"] = [{"accession": "P1", "start": 70, "end": 138}]
    db = make(attributes=Database.__init__.__kwdefaults__["attributes"],
                   layout=Database.__init__.__kwdefaults__["layout"])
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    assert db.layout_template == "{query}/{protein}/{entry}"
    assert (root / "q/nsp2/1abc/1abc.cif").is_file()
    assert db.entries()["protein"].to_list() == [["nsp2"]]
    assert set(db.store.cache_get("uniprot")) == {"P1"}


def test_uniprot_match_uses_rcsb_mappings_and_splits_polyproteins(fake_uniprot):
    """UniProtMatch names entities after the UniProt product they cover, splitting polyproteins.

    Protects against every SARS-CoV-2 non-structural protein being called
    "Replicase polyprotein 1ab", and against fetching UniProt repeatedly.
    Example: residues 67–138 of P1 give ``nsp2``; 67–216 give ``nsp3, nsp2``; an
    unmapped entity is aligned to the cached entries; RNA gives ``rna``."""
    from tfvp.search.attributes import UniProtMatch

    rcsb = FakeRcsb()
    rcsb.alignments = {"a_1": [{"accession": "P1", "start": 67, "end": 138}],      # nsp2
                       "b_1": [{"accession": "P1", "start": 67, "end": 216}],      # nsp2-nsp3 fusion
                       "c_1": [{"accession": "Q1", "start": 19, "end": 95}]}       # not split: entry name
    rcsb.entity_data = {"a_1": dict(polymer_type="Protein"), "b_1": dict(polymer_type="Protein"),
                        "c_1": dict(polymer_type="Protein"), "d_1": dict(polymer_type="Protein", sequence="EVQL" * 30),
                        "e_1": dict(polymer_type="RNA"),
                        "f_1": dict(polymer_type="Protein", sequence="GSHM" + POLYPROTEIN[66:138]),  # unmapped
                        "g_1": dict(polymer_type="Protein", sequence="W" * 80)}                      # designed
    ids = list(rcsb.entity_data)
    cache = FakeCache()
    values = UniProtMatch(rename={"nsp2": "Nsp2"}).compute(id=ids, rcsb=rcsb, cache=cache)
    assert dict(zip(ids, values)) == {"a_1": ["Nsp2"], "b_1": ["nsp3", "Nsp2"], "c_1": ["Receptor"],
                                      "d_1": ["not_assigned"], "e_1": ["rna"], "f_1": ["Nsp2"], "g_1": ["not_assigned"]}
    assert sorted(fake_uniprot) == ["P1", "Q1"]
    assert UniProtMatch(unmatched="").compute(id=ids, rcsb=rcsb, cache=cache)[ids.index("d_1")] == []
    assert sorted(fake_uniprot) == ["P1", "Q1"]  # cached: not fetched again


def test_uniprot_products_with_the_same_sequence_keep_one_name():
    """The same mature product keeps one name across UniProt entries.

    Protects against nsp2 from pp1a and from pp1ab ending up in two folders
    because UniProt names them differently. Example: a second entry's
    "nsp2 (other name)" with the same sequence is renamed ``nsp2``."""
    from tfvp.search.attributes import Product, Reference, consistent_names

    short = Reference("P2", "Polyprotein 1a", POLYPROTEIN[:138], (Product("nsp2 (other name)", 67, 138),))
    renamed = consistent_names([uniprot_entries()[0], short])
    assert renamed[1].products[0].name == "nsp2"


def test_uniprot_match_gives_the_mature_product_in_uniprot_numbering(fake_uniprot):  # noqa: F811
    """UniProtMatch gives the matched product's sequence, numbered as in UniProt.

    Protects against mutations being reported in the wrong numbering or against
    the whole polyprotein. Example: an entity mapped to nsp2 (residues 67–138)
    gets that slice with ``start=67``; an unsplit receptor gets its full
    sequence; mappings are cached and not fetched again."""
    rcsb = FakeRcsb()
    rcsb.alignments = {"a_1": [{"accession": "P1", "start": 67, "end": 138}],
                       "c_1": [{"accession": "Q1", "start": 19, "end": 95}]}
    rcsb.entity_data = {"a_1": dict(polymer_type="Protein"), "c_1": dict(polymer_type="Protein")}
    cache = FakeCache()
    UniProtMatch().compute(id=list(rcsb.entity_data), rcsb=rcsb, cache=cache)
    rcsb.alignments = {}  # cached by compute, so not asked again
    found = UniProtMatch().reference_sequences([{"id": "a_1", "value": ["nsp2"]}, {"id": "c_1", "value": []}],
                                               rcsb=rcsb, cache=cache)
    polyprotein, receptor = (r.sequence for r in uniprot_entries())
    assert found == {"a_1": [{"name": "nsp2", "sequence": polyprotein[66:138], "start": 67, "id": "P1",
                              "source": "UniProt, residues 67-138", "url": "https://www.uniprot.org/uniprotkb/P1"}],
                     "c_1": [{"name": "Receptor", "sequence": receptor, "start": 1, "id": "Q1", "source": "UniProt",
                              "url": "https://www.uniprot.org/uniprotkb/Q1"}]}


def test_fasta_match_keeps_the_sequences_that_matched(tmp_path, monkeypatch):
    """FastaMatch records which reference sequences matched each entity, for the sequence step.

    Protects against the sequence step aligning with the wrong strain of a
    protein, or searching RCSB again. Example: an entity found by the first
    "Spike" sequence gets only that sequence back; without the cache it gets
    every sequence named "Spike"."""
    match = fasta_match(tmp_path, monkeypatch, {REFERENCE: {"1abc_1"}})
    rcsb = FakeRcsb()
    rcsb.entity_data = {"1abc_1": dict(polymer_type="Protein", sequence=MUTANT)}
    cache = FakeCache()
    assert match.compute(id=["1abc_1"], rcsb=rcsb, cache=cache) == ["Spike"]
    found = match.reference_sequences([{"id": "1abc_1", "value": "Spike"}], cache=cache)
    assert found == {"1abc_1": [{"name": "Spike", "sequence": REFERENCE, "start": 1, "id": "P1", "source": "ref",
                                 "url": None}]}  # "P1" is no real accession, so no link
    # Without a cached search (named before, or by its neighbours): every sequence of the name.
    assert len(match.reference_sequences([{"id": "1abc_1", "value": "Spike"}], cache=FakeCache())["1abc_1"]) == 2


def test_attributes_run_on_their_own_and_in_dependency_order():
    """An attribute is called with plain lists, without a database; the runner orders attributes by what they read.

    Protects against attributes that can only be tried inside a database, and
    against attributes computed before the ones they read. Example:
    ``Antibody().compute(description=[...])`` works on its own;
    ``compute_attributes`` gives 1abc's entities their description and kind,
    and its entry the list of its entities' values, although ``kind`` is
    given before ``description``; attributes reading each other, or
    ``compute`` returning too few values, are errors."""
    from fakes import Antibody

    from tfvp.search.runner import compute_attribute, compute_attributes, order

    assert Antibody().compute(description=["Fab heavy chain", "Spike", None]) == ["antibody", "other", "other"]

    rcsb = FakeRcsb()
    rcsb.add("1abc", "2026-01-10", description="Fab light chain")
    attributes = [Antibody(), *DESCRIPTION]
    assert order({a.name: a for a in attributes}) == ["description", "kind"]
    found = compute_attributes(attributes, ["1ABC"], rcsb=rcsb)
    assert [(e["id"], e["entry_id"], e["description"], e["kind"]) for e in found["entities"]] == \
        [("1abc_1", "1abc", "Fab light chain", "antibody")]
    assert found["entries"][0]["kind"] == ["antibody"] and found["entries"][0]["title"] == "t"
    with pytest.raises(ValueError, match="RCSB has no entries 9zzz"):
        compute_attributes(attributes, ["9zzz"], rcsb=rcsb)

    class A:
        def compute(self, b):
            return b

    class B:
        def compute(self, a):
            return a

    with pytest.raises(ValueError, match="circle"):
        order({"a": A(), "b": B()})

    class TooFew:
        def compute(self, id):
            return id[:1]

    with pytest.raises(ValueError, match="returned 1 values for 2 rows"):
        compute_attribute(TooFew(), [{"id": "x"}, {"id": "y"}])


def test_an_attribute_that_cannot_work_is_refused_when_added(setup):
    """``missing_requirements`` says why an attribute cannot work; the database refuses it then, not mid-search.

    Protects against a search failing after an hour because a file is
    missing. Example: an attribute whose FASTA file is gone is refused with
    the reason; it gets the database's ``rcsb`` when it asks for it."""
    make, rcsb, _, root = setup
    seen = []

    class NeedsFile(Attribute):
        name = "refs"

        def compute(self, id):
            return id

        def missing_requirements(self, rcsb):
            seen.append(rcsb)
            return "refs.fasta does not exist"

    with pytest.raises(ValueError, match="Attribute 'refs' cannot work: refs.fasta does not exist"):
        make(attributes=[NeedsFile()], layout="{entry}")
    assert seen == [rcsb]
