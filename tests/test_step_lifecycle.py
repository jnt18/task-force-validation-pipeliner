"""What every validation step shares: applying, running, recording, skipping, metrics.

``ValidationStep.run`` decides whether a step applies to an entry, skips work
that is finished, records the outcome in ``validation_summary.json`` and
never raises; ``Metric`` turns findings into numbers for the database.

Failures guarded against:

- **Results lost:** a later failure (a web service down, a crash) replacing
  an earlier success, or one step's record overwriting another's.
- **Finished work rerun**, or output on disk without a recorded summary
  never rerun.
- **Steps on entries they do not apply to:** X-ray tools on NMR entries,
  joint X-ray/neutron or MicroED entries skipped because their method name
  is not exactly "X-RAY DIFFRACTION".
- **The wrong input file:** structure factors (``-sf.cif``) taken for the
  model, extensions in upper case missed.
- **Metrics that are not numbers:** text, lists or booleans stored as
  values, or a result without the value crashing the run.- **Steps nobody chose:** validation running without named steps, or a
  step missing from the lists in ``tfvp.steps``.
"""


import pytest
from fakes import Score, make_entry

from tfvp.validate.base import Entry, Metric, ValidationStep, find_structure_files


def test_summary_is_persisted_and_merged_across_runs(tmp_path):
    """Each step's findings are kept in ``validation_summary.json``, next to those of other steps.

    Protects against one step's record overwriting another's. Example: after
    ``score`` and ``other`` both record, the summary holds both."""
    entry = make_entry(tmp_path)
    assert Score(value=1).run(entry) == "done"
    entry.record("other", "done", {"x": 2})

    store = entry.load_summary()
    assert store["score"]["data"] == {"value": 1}
    assert store["other"]["data"] == {"x": 2}


def test_failure_never_replaces_earlier_success(tmp_path):
    """A failed rerun never replaces an earlier successful result.

    Protects against losing good results to a transient failure (a web service
    down, a tool crash). Example: value 1 is recorded; a rerun raising "boom"
    returns ``error: boom`` and the summary still holds 1."""
    entry = make_entry(tmp_path)
    Score(value=1).run(entry)
    assert Score(fail=True, skip_existing=False).run(entry).startswith("error")
    assert entry.load_summary()["score"]["data"] == {"value": 1}


def test_complete_output_without_summary_is_rerun(tmp_path):
    """A step whose output exists but has no recorded summary runs again once.

    Protects against results that exist on disk but nowhere in the summary (an
    interrupted run). Example: the first run records value 3; the second is
    skipped and keeps it."""
    entry = make_entry(tmp_path)

    class Done(Score):
        def is_complete(self, entry):
            return True

    assert Done(value=3).run(entry) == "done"  # no stored summary yet
    assert Done(value=4).run(entry) == "skipped"
    assert entry.load_summary()["score"]["data"] == {"value": 3}


def test_default_is_complete_checks_target(tmp_path):
    """By default a step is complete when its target file exists.

    Protects against rerunning finished steps. Example: a step writing
    ``out.txt`` runs once, then reports ``skipped``."""
    class Step(ValidationStep):
        name = "demo"

        def target(self, entry):
            return entry.path / "out.txt"

        def execute(self, entry):
            self.target(entry).write_text("done")

    entry = Entry("1abc", tmp_path)
    assert Step().run(entry) == "done"
    assert Step().run(entry) == "skipped"


def test_structure_factor_cif_is_not_taken_as_model(tmp_path):
    """``-sf.cif`` structure-factor files are not mistaken for models; extensions are case-insensitive.

    Protects against steps reading reflection data as coordinates. Example: of
    ``1abc-sf.cif``, ``1abc.cif`` and ``1abc.MTZ`` the model is ``1abc.cif`` and
    the data ``1abc.MTZ``."""
    for name in ("1abc-sf.cif", "1abc.cif", "1abc.MTZ"):
        (tmp_path / name).write_text("")
    found = find_structure_files(tmp_path)
    assert found["cif"].name == "1abc.cif" and found["mtz"].name == "1abc.MTZ" and found["pdb"] is None


def test_methods_decide_which_steps_apply(tmp_path):
    """Experimental methods decide which steps apply, also for combined methods.

    Protects against X-ray tools running on NMR entries (reported as "no input"
    instead of "not applicable") and against joint X-ray/neutron or MicroED
    entries being skipped. Example: ``"NEUTRON DIFFRACTION; X-RAY DIFFRACTION"``
    gets xtriage, AUSPEX and PDB-REDO; ``"SOLUTION NMR"`` gets none of them."""
    from tfvp.validate.data.auspex import AuspexStep
    from tfvp.validate.base import Entry
    from tfvp.validate.fit.pdb_redo import PDBRedoStep
    from tfvp.validate.data.xtriage import XtriageStep

    def entry(method):
        return Entry("1abc", tmp_path, exp_method=method, files={"mtz": tmp_path / "x.mtz"})

    joint = entry("NEUTRON DIFFRACTION; X-RAY DIFFRACTION")
    assert joint.is_xray and joint.is_diffraction and not joint.is_em
    nmr, microed = entry("SOLUTION NMR"), entry("ELECTRON CRYSTALLOGRAPHY")
    for step in (XtriageStep(), AuspexStep(), PDBRedoStep()):
        assert step.check_input(nmr).startswith("not_applicable")
        assert step.check_input(joint) is None
    for step in (XtriageStep(), PDBRedoStep()):  # MicroED: diffraction data, which PDB-REDO also refines
        assert step.check_input(microed) is None
    assert entry("ELECTRON MICROSCOPY").is_em and not entry("ELECTRON CRYSTALLOGRAPHY").is_em


def test_metric_values_are_numbers_or_none():
    """Metric values become floats; anything that is not a number becomes ``None``.

    Protects against storing text or lists in the metric table, or crashing on
    them. Example: ``"1.5"`` gives 1.5, ``[1]`` and ``None`` give ``None``, NaN
    stays NaN (stored as NULL), and a custom ``extract`` that finds nothing
    gives ``None``."""
    import math

    metric = Metric("x")
    assert metric.value("x", {"x": "1.5"}) == 1.5 and metric.value("x", {"x": 2}) == 2.0
    assert metric.value("x", {"x": [1]}) is None and metric.value("x", {"x": None}) is None
    assert metric.value("x", {"x": True}) is None and metric.value("x", {}) is None
    assert math.isnan(metric.value("x", {"x": float("nan")})) and metric.value("x", {"x": "inf"}) == math.inf
    assert Metric("y", extract=lambda result: result["missing"]).value("y", {"a": 1}) is None


def test_metrics_of_incomplete_results_are_none():
    """Metrics computed from results that lack a value give ``None`` instead of raising.

    Protects against one odd result aborting a run while metrics are stored.
    Example: AUSPEX ice-ring scores without a number give no
    ``ice_ring_score_max``."""
    from tfvp.validate.data.auspex import AuspexStep

    values = {name: spec.value(name, {"ice_ring_scores": [{"score": None, "resolution": "3-4"}]})
              for name, spec in AuspexStep.metrics.items()}
    assert values == {"ice_ring_score_max": None, "nemo_count": None}


def test_step_lists_match_the_registered_steps():
    """Every registered step is in exactly one kind list and in ``describe()``; NetNGlyc (per protein) is in none.

    Protects against a new step missing from the lists users choose from.
    Example: adding a step to the registry without adding it to
    ``tfvp.steps`` fails here."""
    from tfvp import steps

    steps._check()


def test_steps_are_named_lists_and_none_run_unless_chosen(setup):
    """``tfvp.steps`` lists every step by kind and by software, and ``validate`` runs only the steps named.

    Protects against steps running that the user did not choose, and step
    lists that miss or repeat a step. Example: ``validate(steps=[])``
    raises and says where the lists are; ``OPEN_SOURCE`` is
    ``DATA + FIT + GEOMETRY + COMPARISONS``; ``describe()`` has one row per
    step, ``molprobity``'s counterpart being ``phenix_molprobity``."""
    from tfvp import steps

    assert set(steps.ALL) == set(steps.OPEN_SOURCE) | set(steps.LICENSED)
    assert not set(steps.OPEN_SOURCE) & set(steps.LICENSED) and "netnglyc" not in steps.ALL
    table = steps.describe()
    assert table["step"].to_list() == list(steps.ALL)
    row = table.filter(table["step"] == "molprobity").row(0, named=True)
    assert (row["kind"], row["software"], row["counterpart"]) == ("geometry", "open source", "phenix_molprobity")
    assert row["file_types"] == ["cif", "pdb", "mtz"]  # what update downloads for it
    assert table.filter(table["step"] == "ccpem_em_map_fit").row(0, named=True)["software"] == "CCP-EM"
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    with pytest.raises(ValueError, match="Name the validation steps to run.*tfvp.steps.describe"):
        db.validate(steps=[])
    assert db.search(start="beginning", end="2026-01-31")["select"]["entries"] == 1  # searching needs no steps
