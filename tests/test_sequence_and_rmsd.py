"""The comparisons: sequence alignment with reference sequences, and RMSD between entries.

Failures guarded against:

- **False mutations:** expression tags aligned with the reference residues
  next to a construct (8ilc's GSHM tag), modified residues such as
  selenomethionine counted as substitutions.
- **Wrong numbers:** identity or unmodelled ranges computed over the wrong
  residues, mutations in the wrong numbering.
- **RMSD work repeated:** pairs computed again every run, or between
  unrelated proteins.
- **RMSD with the wrong coordinates:** a partner compared with its model of
  an earlier revision, or a missing model crashing the step.
- **Stale RMSD results:** earlier entries' results not updated when new
  entries join their folder.
"""


from pathlib import Path

import pandas as pd
import pytest
from fakes import MUTANT, REFERENCE, database, fasta_match, mmcif, row

from tfvp.database import search
from tfvp.validate.base import status_text
from tfvp.validate.comparisons import rmsd as rmsd_module
from tfvp.validate.comparisons.rmsd import Rmsd
from tfvp.validate.comparisons.sequence import SequenceAlignment
from tfvp.validate.runner import EntryData, validate_step


class ComparisonDb:
    """A stand-in for the ``db`` comparison steps take (``StepContext``), over entries ``{id: (path, version)}``.

    Every entry has one entity, of the protein ``Spike``; pairs and results are kept in dicts."""

    def __init__(self, root: Path, entries: dict[str, tuple[str, str]]):
        self.data_root, self._entries = root, entries
        self.rows, self.results, self.metrics = {}, {}, {}

    def entry(self, entry_id):
        path, version = self._entries[entry_id]
        return {"id": entry_id, "path": path, "version": version}

    def entries_under(self, folder):
        return [self.entry(i) for i, (path, _) in sorted(self._entries.items())
                if not folder or path.startswith(folder + "/")]

    def model_file(self, entry_id, version):
        path = self.data_root / self._entries[entry_id][0] / f"{entry_id}.cif"
        return path if path.is_file() and version == self._entries[entry_id][1] else None

    def entities(self, entry_id):
        return {f"{entry_id}_1": {"protein": ["Spike"]}}

    def references(self, values, attribute):
        return {key: [{"name": "Spike", "sequence": REFERENCE, "start": 1}] for key, value in values.items()
                if attribute == "protein" and value == ["Spike"]}

    def set_pairs(self, rows):
        for r in rows:
            mine, theirs = (r["entry"], r["version"], r["chain"]), (r["other"], r["other_version"], r["other_chain"])
            first, second = sorted([mine, theirs])
            self.rows[first[0], second[0]] = {
                "entry_1": first[0], "entry_2": second[0], "version_1": first[1], "version_2": second[1],
                "chain_1": first[2], "chain_2": second[2], "rmsd": r["rmsd"], "aligned_atoms": r["aligned_atoms"],
                "settings": r["settings"]}

    def pairs(self, entry_id):
        found = {}
        for pair in self.rows.values():
            if entry_id in (pair["entry_1"], pair["entry_2"]):
                mine, theirs = ("1", "2") if pair["entry_1"] == entry_id else ("2", "1")
                found[pair[f"entry_{theirs}"]] = {"version": pair[f"version_{mine}"],
                                                  "other_version": pair[f"version_{theirs}"],
                                                  "settings": pair["settings"]}
        return found

    def current_pairs(self, ids):
        ids = set(ids)
        return [pair for _, pair in sorted(self.rows.items()) if pair["entry_1"] in ids and pair["entry_2"] in ids]

    def succeeded(self, step):
        return set(self.results)

    def update_result(self, entry_id, step, changes):
        self.results[entry_id].update(changes)

    def set_metrics(self, entry_id, step, values):
        self.metrics[entry_id] = values


def test_sequence_step_finds_mutations_and_unmodelled_residues(setup, tmp_path, monkeypatch):
    """The sequence step reports mutations, unmodelled residues and identity, and the README shows them.

    Protects against wrong mutation lists or unmodelled ranges. Example: F5Y in
    a 20-residue construct gives 95 % identity; chain A without residues 1–2 and
    18–20 gives "A: 1-2, 18-20"; 12.5 % of the deposited residues are unmodelled."""
    from tfvp.database.readme import Readme
    from tfvp.validate.registry import STEPS

    match = fasta_match(tmp_path, monkeypatch, {REFERENCE: {"1abc_1"}})
    models = {"1abc": ([(MUTANT, {"A": range(3, 18), "B": range(1, 21)})], 0.0)}
    db, root = database(setup, models, {"1abc": "Spike"}, layout="{query}/{entry}", attributes=[match])
    db.validate(steps=["sequence"], readme=False)
    result = db.store.validations("1abc")["sequence"]["result"]
    entity = result["entities"][0]
    assert entity["reference"] == "Spike" and entity["mutations"] == ["F5Y"] and entity["identity"] == 95.0
    assert entity["unmodelled"] == {"A": "1-2, 18-20", "B": ""}
    assert result["unmodelled"] == pytest.approx(100 * 5 / 40)
    metrics = db.metrics(["sequence.identity", "sequence.mutations", "sequence.unmodelled"])
    assert row(metrics) == ("1abc", 95.0, 1.0, 12.5)
    report = (root / "q/1abc/validation/sequence_alignment.txt").read_text()
    assert "Mutations (reference numbering): F5Y" in report and "Unmodelled: 1-2, 18-20 (5 of 20 residues)" in report
    Readme(STEPS, check_links=False).write(db, search.entry_records(db, ["1abc"])[0])
    readme = (root / "q/1abc/README.md").read_text()
    assert "## Sequence" in readme and "| 1 | A, B | Spike | 95.0 % | F5Y | A: 1-2, 18-20 |" in readme
    db.close()


def test_sequence_step_runs_on_its_own_files(tmp_path):
    """The sequence step can be called on a model file, with or without a database for reference sequences.

    Protects against the step depending on the database for more than the
    reference sequences. Example: with a stand-in ``db``, F5Y is found at 95 %
    identity; without one, only the unmodelled residues are reported."""
    entry_dir = tmp_path / "1abc"
    entry_dir.mkdir()
    cif = entry_dir / "1abc.cif"
    cif.write_text(mmcif("1abc", [(MUTANT, {"A": range(3, 18), "B": range(1, 21)})]))
    step = SequenceAlignment()
    result = step.run(entry_id="1abc", cif_path=cif, entry_dir=entry_dir, db=ComparisonDb(tmp_path, {}))
    assert result["report"] == entry_dir / "validation/sequence_alignment.txt" and result["report"].is_file()
    entity = result["entities"][0]
    assert entity["mutations"] == ["F5Y"] and result["identity"] == 95.0 and result["mutations"] == 1
    assert entity["unmodelled"] == {"A": "1-2, 18-20", "B": ""} and result["unmodelled"] == 12.5
    alone = step.run(entry_id="1abc", cif_path=cif, entry_dir=entry_dir)
    assert "reference" not in alone["entities"][0] and alone["mutations"] is None and alone["unmodelled"] == 12.5
    outcome = validate_step(step, EntryData("1abc", entry_dir, files={"cif": [cif]}))
    status, stored = status_text(outcome), outcome["result"]
    assert status == "done" and stored["report"] == "validation/sequence_alignment.txt"


def test_rmsd_step_runs_with_a_database_stand_in(tmp_path, monkeypatch):
    """The RMSD step reads and stores everything through its ``db`` parameter, and ``finish`` updates every entry.

    Protects against the step needing more of the database than ``db`` gives.
    Example: 1abc and 2abc are compared while 3abc's model is not on disk
    yet (1abc: one pair, one unavailable), then 3abc arrives; after ``finish``
    each says ``compared = 2``, its CSV lists both partners and the folder has
    a heatmap; running an entry again computes no pair."""
    one = [(REFERENCE, {"A": range(1, 21)})]
    db = ComparisonDb(tmp_path, {e: (f"q/Spike/{e}", "1.0") for e in ("1abc", "2abc", "3abc")})
    step = Rmsd()

    def write(entry_id, shift=0.0):
        (tmp_path / "q/Spike" / entry_id).mkdir(parents=True)
        (tmp_path / "q/Spike" / entry_id / f"{entry_id}.cif").write_text(mmcif(entry_id, one, shift))

    write("1abc")
    write("2abc")
    for entry_id in ("1abc", "2abc", "3abc"):
        entry_dir = tmp_path / "q/Spike" / entry_id
        if entry_id == "3abc":
            write("3abc", 0.6)
        outcome = validate_step(step, EntryData(entry_id, entry_dir, files={"cif": [entry_dir / f"{entry_id}.cif"]}),
                                  db=db)
        status, result = status_text(outcome), outcome["result"]
        assert status == "done", status
        db.results[entry_id] = result
    assert (db.results["1abc"]["compared"], db.results["1abc"]["unavailable"]) == (1, 1)
    assert db.results["3abc"]["compared"] == 2
    assert db.results["1abc"]["report"] == "validation/rmsd.csv" and db.results["1abc"]["heatmap"] == "../heatmap.png"
    assert not (tmp_path / "q/Spike/1abc/validation/rmsd").exists()
    step.finish(db)
    assert len(db.rows) == 3 and db.rows["1abc", "2abc"]["rmsd"] == 0.0
    assert [db.results[e]["compared"] for e in ("1abc", "2abc", "3abc")] == [2, 2, 2]
    assert db.metrics["1abc"] == {"rmsd_min": 0.0, "rmsd_median": db.results["1abc"]["rmsd_median"], "compared": 2.0}
    csv = (tmp_path / "q/Spike/1abc/validation/rmsd.csv").read_text().splitlines()
    assert csv[1].startswith("1abc,A,2abc,A,0.0") and len(csv) == 3
    assert (tmp_path / "q/Spike/heatmap.png").is_file()

    counted = []
    real = rmsd_module.compare
    monkeypatch.setattr(rmsd_module, "compare", lambda *a: counted.append(a[0]) or real(*a))
    entry_dir = tmp_path / "q/Spike/1abc"
    assert status_text(validate_step(step, EntryData("1abc", entry_dir, files={"cif": [entry_dir / "1abc.cif"]}), db=db)) == "done"
    assert counted == []


def test_modified_residues_count_as_their_parent():
    """Modified residues count as their parent amino acid in sequence alignments.

    Protects against selenomethionine or phosphoserine being reported as
    mutations. Example: ``MSE`` is M, ``SEP`` is S, ``UNK`` is X, and with
    microheterogeneity (``ALA,GLY``) the first residue counts."""
    from tfvp.validate.comparisons.sequence import _one_letter

    assert _one_letter(["MET", "MSE", "SEP", "UNK", "ALA,GLY", "XYZ1", "PSU", "A"]) == "MMSXAXUA"


def test_expression_tags_are_not_mutations():
    """Expression tags at a construct's ends are reported apart, not as mutations.

    Protects against every tagged construct listing its tag as mutations (8ilc
    listed I2481G, N2482S, P2483H, T2484M for its GSHM tag). Example: a
    His-tagged construct gives no mutations and 100 % identity, while a real
    mutation at the first or third-last residue is still found."""
    from tfvp.validate.comparisons.sequence import align_reference

    reference = ("MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVKVKALPDAQFEVVHSLAKWKRQTLGQHDFSAGEGLYT"
                 "HMKALRPDEDRLSPLHSVYVDQWDWERVMGDGERQFSTLKSTVEAIWAGIKATEAAVSEEFGLAPFLPDQIHFVHSQELLSRYPDLDAKGRERA"
                 "IAKDLGAVFLVGIGGKLSDGHRHDVRAPDYDDWSTPSELG")
    core = reference[100:200]
    candidates = [{"name": "x", "sequence": reference, "start": 1}]
    tagged = align_reference("MGSSHHHHHHSSGLVPRGSH" + core + "LEHHHHHH", candidates)
    assert tagged["mutations"] == [] and tagged["identity"] == 100.0 and tagged["terminal_differences"]
    assert (tagged["reference_start"], tagged["reference_end"]) == (101, 200)
    assert align_reference("W" + core[1:], candidates)["mutations"] == ["P101W"]  # a real one at the end stays
    assert align_reference(core[:-3] + "W" + core[-2:], candidates)["mutations"] == ["L198W"]


def test_rmsd_compares_within_the_folder_once_and_draws_a_heatmap(setup, monkeypatch):
    """RMSD compares each entry with the others in its folder, once per pair, and draws a heatmap.

    Protects against comparing everything with everything, repeating pairs every
    week, and comparing unrelated proteins. Example: three spike entries give
    three pairs and a heatmap; a forced rerun computes nothing; one folder up
    (``depth=1``) only chains of the same protein are compared unless ``match=""``."""
    one = [(REFERENCE, {"A": range(1, 21)})]
    models = {"1abc": (one, 0.0), "2abc": (one, 0.0), "3abc": (one, 0.6), "4xyz": (one, 0.0)}
    db, root = database(setup, models, {"1abc": "Spike", "2abc": "Spike", "3abc": "Spike", "4xyz": "Other"})
    run = {"steps": ["rmsd"], "readme": False}
    db.validate(**run)

    pairs = db.rmsd("q/Spike")
    assert len(pairs) == 3 and set(pairs["entry_1"]) | set(pairs["entry_2"]) == {"1abc", "2abc", "3abc"}
    same = pairs[(pairs["entry_1"] == "1abc") & (pairs["entry_2"] == "2abc")]
    assert same["rmsd"].item() == 0.0 and same["aligned_atoms"].item() == 20
    assert 0 < pairs[(pairs["entry_1"] == "1abc") & (pairs["entry_2"] == "3abc")]["rmsd"].item() < 1
    metrics = db.metrics(["compared", "rmsd_min", "rmsd_median"]).sort_values("id", ignore_index=True)
    assert metrics["compared"].to_list() == [2.0, 2.0, 2.0, 0.0]  # updated after the run, not as validated
    assert metrics["rmsd_min"].to_list()[:2] == [0.0, 0.0] and pd.isna(metrics["rmsd_min"][3])
    csv = (root / "q/Spike/1abc/validation/rmsd.csv").read_text().splitlines()
    assert csv[0] == "entry,chain,other_entry,other_chain,rmsd,aligned_atoms" and csv[1].startswith("1abc,A,2abc,A,0.0")
    assert len(csv) == 3
    assert (root / "q/Spike/heatmap.png").is_file() and not (root / "q/Other/heatmap.png").exists()
    assert db.website()["rmsd_median"].to_list()[:2] == metrics["rmsd_median"].to_list()[:2]

    counted = []
    real = rmsd_module.compare
    monkeypatch.setattr(rmsd_module, "compare", lambda *a: counted.append(a[0]) or real(*a))
    db.validate(force=True, **run)
    assert counted == []  # every pair is stored for these versions

    # One folder up, other proteins are in reach, but only chains of the same protein are compared...
    db.validate(step_options={"rmsd": {"depth": 1}}, force=True, **run)
    pairs = db.rmsd("q")
    assert len(pairs) == 6 and pairs.loc[pairs["entry_2"] == "4xyz", "rmsd"].isna().sum() == 3
    assert (root / "q/heatmap.png").is_file()
    # ... unless the match attribute is switched off, which recomputes the pairs.
    db.validate(step_options={"rmsd": {"depth": 1, "match": ""}}, force=True, **run)
    pairs = db.rmsd("q")
    assert pairs.loc[pairs["entry_2"] == "4xyz", "rmsd"].isna().sum() == 0
    assert db.metrics(["compared"]).sort_values("id")["compared"].to_list() == [3.0, 3.0, 3.0, 3.0]
    db.close()


def test_rmsd_needs_the_other_models_on_disk(setup):
    """Entries whose model is not on disk are counted as unavailable, not compared.

    Protects against crashes when inputs were deleted. Example: with 2def's
    model removed, 1abc records one unavailable partner and no pairs."""
    one = [(REFERENCE, {"A": range(1, 21)})]
    db, root = database(setup, {"1abc": (one, 0.0), "2abc": (one, 0.0)}, {"1abc": "Spike", "2abc": "Spike"})
    (root / "q/Spike/2abc/2abc.cif").unlink()
    db.validate(steps=["rmsd"], entries=["1abc"], readme=False)
    assert db.store.validations("1abc")["rmsd"]["result"]["unavailable"] == 1
    assert db.rmsd().empty
    db.close()


def test_rmsd_pairs_use_the_partners_current_revision(setup, monkeypatch):
    """RMSD pairs are only computed with a partner's model of its current coordinates (major version).

    Protects against a pair labelled with revision 2.0 but computed from 1.0's
    coordinates, and then never recomputed, and against a partner dropped
    after a minor revision. Example: 2def is revised to 2.0 but its new model
    fails to download; 1abc is not compared with the old file, and the pair
    is computed once 2def's new model arrives; after 1abc's minor revision
    1.1, 3ghi is still compared with 1abc's file of 1.0."""
    make, rcsb, downloader, root = setup
    read = []
    monkeypatch.setattr(rmsd_module, "load_chains", lambda path, eid, ents, match: [path.read_text()])
    monkeypatch.setattr(rmsd_module, "compare", lambda a, b, c: (read.append((a[0], b[0])) or
                        {"chain": "A", "other_chain": "A", "rmsd": 1.0, "aligned_atoms": 3}))
    monkeypatch.setattr(rmsd_module.Rmsd, "missing_requirements", classmethod(lambda cls: None))
    kw = {"file_types": ["cif"], "steps": ["rmsd"], "readme": False,
          "step_options": {"rmsd": {"heatmap": False}}}
    rcsb.add("2def", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", **kw)
    (root / "q/2def/2def.cif").write_text("2def OLD coordinates")
    # 2def revised; 1abc released; 2def's new cif fails to download this run
    rcsb.add("2def", "2026-01-10", revision="2026-02-05", version="2.0")
    rcsb.add("1abc", "2026-02-05")
    downloader.fail = {"2def.cif"}
    db.update(end="2026-02-28", **kw)
    assert "2def" not in db.store.pairs("1abc")  # 2def's model of revision 2.0 was not on disk: not compared
    downloader.fail = set()
    db.update(end="2026-02-28", **kw)   # 2def's new revision arrives and is validated
    assert "OLD" not in str(read), read
    rcsb.add("1abc", "2026-02-05", revision="2026-03-02", version="1.1")
    rcsb.add("3ghi", "2026-03-02")
    db.update(end="2026-03-31", **kw)
    assert set(db.store.pairs("3ghi")) == {"1abc", "2def"}


def test_rmsd_updates_earlier_entries_results_when_new_ones_arrive(setup, monkeypatch):
    """When new entries join a folder, earlier entries' RMSD results are updated along with their metrics.

    Protects against a README saying "compared with 0 entries" while the metrics
    say 1. Example: 1abc is validated alone, 2def arrives; 1abc's stored result
    and metric both say ``compared = 1``."""
    make, rcsb, _, _ = setup
    monkeypatch.setattr(rmsd_module, "load_chains", lambda path, eid, ents, match: [path.read_text()])
    monkeypatch.setattr(rmsd_module, "compare", lambda a, b, c: {"chain": "A", "other_chain": "A", "rmsd": 1.0, "aligned_atoms": 3})
    monkeypatch.setattr(rmsd_module.Rmsd, "missing_requirements", classmethod(lambda cls: None))
    kw = {"file_types": ["cif"], "steps": ["rmsd"], "readme": False,
          "step_options": {"rmsd": {"heatmap": False}}}
    rcsb.add("1abc", "2026-01-10")
    db = make()
    db.update(start="beginning", end="2026-01-31", **kw)
    rcsb.add("2def", "2026-02-05")
    db.update(end="2026-02-28", **kw)
    metric = db.store.metric_values([("rmsd", "compared")])["1abc"][("rmsd", "compared")]
    result = db.store.validations("1abc")["rmsd"]["result"]["compared"]

    assert metric == result == 1, (metric, result)
