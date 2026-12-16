"""What every validation step shares: its inputs, running, recording, metrics.

A step's ``run`` names what it reads; ``tfvp.validate.runner`` fills the
parameters from an entry, decides ``no_input`` when a required one has no
value, turns exceptions into statuses and never raises;
``write_summary`` records outcomes in ``validation_summary.json``;
``Metric`` turns findings into numbers for the database.

Failures guarded against:

- **Results lost:** a later failure (a web service down, a crash) replacing
  an earlier success, or one step's record overwriting another's.
- **Steps on entries they do not apply to:** X-ray tools on NMR entries,
  joint X-ray/neutron or MicroED entries skipped because their method name
  is not exactly "X-RAY DIFFRACTION".
- **The wrong input file:** structure factors (``-sf.cif``) taken for the
  model, extensions in upper case missed.
- **Steps that cannot be read or tested on their own:** inputs hidden in
  the database instead of named, a typo in a parameter name silently
  giving ``no_input`` for every entry, half-written output left after a
  failure.
- **Metrics that are not numbers:** text, lists or booleans stored as
  values, or a result without the value crashing the run.
- **Steps nobody chose:** validation running without named steps, or a
  step missing from the lists in ``tfvp.steps``.
"""

from pathlib import Path

import pytest
from fakes import Score, make_entry, record, run_and_record

from tfvp.download.filetypes import find_files
from tfvp.validate.base import (
    Metric,
    NotApplicable,
    Validator,
    is_diffraction,
    is_em,
    load_summary,
    status_text,
)
from tfvp.validate.runner import (
    EntryData,
    arguments,
    check_parameters,
    levels,
    validate_entry,
    validate_step,
)


def test_summary_is_persisted_and_merged_across_runs(tmp_path):
    """Each step's findings are kept in ``validation_summary.json``, next to those of other steps.

    Protects against one step's record overwriting another's. Example: after
    ``score`` and ``other`` both record, the summary holds both."""
    entry = make_entry(tmp_path)
    assert run_and_record(Score(value=1), entry) == "done"
    record(entry, "other", {"x": 2})

    store = load_summary(entry.entry_dir)
    assert store["score"]["data"] == {"value": 1}
    assert store["other"]["data"] == {"x": 2}


def test_failure_never_replaces_earlier_success(tmp_path):
    """A failed rerun never replaces an earlier successful result.

    Protects against losing good results to a transient failure (a web service
    down, a tool crash). Example: value 1 is recorded; a rerun raising "boom"
    returns ``error: boom`` and the summary still holds 1."""
    entry = make_entry(tmp_path)
    run_and_record(Score(value=1), entry)
    assert run_and_record(Score(fail=True), entry).startswith("error: boom")
    assert load_summary(entry.entry_dir)["score"]["data"] == {"value": 1}


def test_a_step_runs_on_its_own_files(tmp_path):
    """A step is called with plain values, no database: what it reads is its parameters.

    Protects against steps that only work inside ``update``. Example: a step
    counting a model's lines runs on a file path and an output folder, and
    through the runner on an entry folder, with the same result;
    ``validate_entry`` gives a row per step with its status, reason and
    result, and a failed step does not stop the others."""
    class Lines(Validator):
        name = "lines"

        def run(self, entry_id: str, cif_path: Path, out_dir: Path) -> dict:
            (out_dir / "count.txt").write_text(str(len(cif_path.read_text().splitlines())))
            return {"lines": len(cif_path.read_text().splitlines()), "report": out_dir / "count.txt"}

    (tmp_path / "1abc.cif").write_text("a\nb\n")
    (tmp_path / "out").mkdir()
    direct = Lines().run(entry_id="1abc", cif_path=tmp_path / "1abc.cif", out_dir=tmp_path / "out")
    assert direct["lines"] == 2
    outcome = validate_step(Lines(), EntryData.from_folder("1abc", tmp_path))
    status, result = status_text(outcome), outcome["result"]
    assert status == "done" and result == {"lines": 2, "report": "validation/lines/count.txt"}
    found = validate_entry([Lines()], {"id": "1abc"}, tmp_path)
    assert found.to_dict("records") == [{"step": "lines", "status": "done", "reason": None, "result": result}]

    class Broken(Validator):
        name = "broken"

        def run(self, entry_id: str) -> dict:
            raise RuntimeError("crashed")

    (tmp_path / "validation" / "lines" / "count.txt").unlink()
    found = validate_entry([Broken(), Lines()], {"id": "1abc"}, tmp_path)
    assert list(found["status"]) == ["error", "done"] and found["reason"][0] == "crashed"
    assert (tmp_path / "validation" / "lines" / "count.txt").is_file()


def test_missing_input_is_no_input_and_failures_leave_no_files(tmp_path):
    """A required input without a value gives ``no_input``; a failed run removes what it wrote.

    Protects against steps crashing on missing files and half-written output
    being read later. Example: a step needing ``mtz_path`` on an entry
    without one is ``no_input: needs mtz_path`` (not called); a step that
    writes then raises leaves no ``validation/broken`` folder."""
    class NeedsData(Validator):
        name = "needs_data"

        def run(self, mtz_path: Path) -> dict:
            raise AssertionError("not called without an mtz")

    class Broken(Validator):
        name = "broken"

        def run(self, out_dir: Path) -> dict:
            (out_dir / "half.txt").write_text("x")
            raise RuntimeError("crashed")

    entry = make_entry(tmp_path)
    assert validate_step(NeedsData(), entry) == {"status": "no_input", "reason": "needs mtz_path", "result": None}
    assert validate_step(Broken(), entry) == {"status": "error", "reason": "crashed", "result": None}
    assert not (entry.entry_dir / "validation" / "broken").exists()


def test_unknown_parameters_are_refused_and_dependencies_ordered():
    """A parameter the database cannot give is an error before any work; steps run after those they read.

    Protects against a typo silently giving ``no_input`` for every entry,
    and a step reading another's result before it exists. Example:
    ``mtz_pth`` is refused, naming the parameters there are; a step taking
    ``score`` runs in the level after ``score``."""
    class Typo(Validator):
        name = "typo"

        def run(self, mtz_pth: Path) -> dict:
            return {}

    class UsesScore(Validator):
        name = "uses_score"

        def run(self, score: dict) -> dict:
            return {"double": score["value"] * 2}

    with pytest.raises(ValueError, match="mtz_pth.*cannot give.*<kind>_path"):
        check_parameters(Typo(), ["cif", "mtz"], [], ["typo"])
    steps = {"uses_score": UsesScore(), "score": Score(value=2)}
    assert levels(steps) == [["score"], ["uses_score"]]


def test_names_that_match_several_inputs_are_warned_about():
    """A parameter whose name matches several inputs is warned about, naming the one it gets.

    Protects against a step silently getting a file or a step's result when
    its author meant an attribute of the same name. Example: with an
    attribute ``score`` and a step ``score``, a step taking ``score`` is
    warned that it gets the step's result; with an attribute ``map_path`` and
    a file kind ``map``, that it gets the file."""
    class UsesScore(Validator):
        name = "uses_score"

        def run(self, score: dict, map_path: Path) -> dict:
            return {}

    with pytest.warns(UserWarning) as caught:
        check_parameters(UsesScore(), ["cif", "map"], ["score", "map_path"], ["score", "uses_score"])
    messages = [str(w.message) for w in caught]
    assert any("'score'" in m and "it gets the result of the step 'score'" in m for m in messages)
    assert any("'map_path'" in m and "it gets the 'map' file" in m for m in messages)


def test_structure_factor_cif_is_not_taken_as_model(tmp_path):
    """``-sf.cif`` structure-factor files are not mistaken for models; extensions are case-insensitive.

    Protects against steps reading reflection data as coordinates. Example: of
    ``1abc-sf.cif``, ``1abc.cif``, ``1abc-assembly1.cif`` and ``1abc.MTZ`` the
    model is ``1abc.cif``, the data ``1abc.MTZ`` and the structure factors
    ``1abc-sf.cif``."""
    for name in ("1abc-sf.cif", "1abc.cif", "1abc.MTZ", "1abc-assembly1.cif"):
        (tmp_path / name).write_text("")
    found = find_files(tmp_path, "1abc")
    assert [p.name for p in found["cif"]] == ["1abc.cif", "1abc-assembly1.cif"] and [p.name for p in found["mtz"]] == ["1abc.MTZ"]
    assert [p.name for p in found["sf_cif"]] == ["1abc-sf.cif"] and "pdb" not in found


def test_methods_decide_which_steps_apply(tmp_path):
    """Experimental methods decide which steps apply, also for combined methods.

    Protects against X-ray tools running on NMR entries (reported as "no input"
    instead of "not applicable") and against joint X-ray/neutron or MicroED
    entries being skipped. Example: ``"NEUTRON DIFFRACTION; X-RAY DIFFRACTION"``
    is diffraction and not EM; ``"SOLUTION NMR"`` makes xtriage not applicable,
    with or without an mtz."""
    from tfvp.validate.data.xtriage import Xtriage

    assert is_diffraction("NEUTRON DIFFRACTION; X-RAY DIFFRACTION") and not is_em("NEUTRON DIFFRACTION; X-RAY DIFFRACTION")
    assert is_diffraction("ELECTRON CRYSTALLOGRAPHY") and not is_em("ELECTRON CRYSTALLOGRAPHY")
    assert is_em("ELECTRON MICROSCOPY") and not is_diffraction("SOLUTION NMR")
    # applies_to decides before files are looked for: an NMR entry is not "missing" an mtz
    empty = EntryData.from_folder("1abc", tmp_path, "SOLUTION NMR")
    assert status_text(validate_step(Xtriage(), empty)) == "not_applicable: only for x-ray diffraction, neutron diffraction, " \
        "electron crystallography, fiber diffraction, powder diffraction entries"
    (tmp_path / "x.mtz").write_text("")
    nmr = EntryData.from_folder("1abc", tmp_path, "SOLUTION NMR")
    outcome = validate_step(Xtriage(), nmr)
    status, _ = status_text(outcome), outcome["result"]
    assert status.startswith("not_applicable")
    with pytest.raises(NotApplicable):
        Xtriage().run(**arguments(Xtriage(), nmr))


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
    from tfvp.validate.data.auspex import Auspex

    values = {name: spec.value(name, {"ice_ring_scores": [{"score": None, "resolution": "3-4"}]})
              for name, spec in Auspex.metrics.items()}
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
    row = table[table["step"] == "molprobity"].iloc[0].to_dict()
    assert (row["kind"], row["software"], row["counterpart"]) == ("geometry", "open source", "phenix_molprobity")
    assert row["file_types"] == ["cif", "pdb", "mtz", "sf_cif"]  # its _path parameters: what update downloads
    assert table.loc[table["step"] == "ccpem_em_map_fit", "software"].item() == "CCP-EM"
    make, rcsb, _, _ = setup
    rcsb.add("1abc", "2026-01-10")
    db = make()
    with pytest.raises(ValueError, match="Name the validation steps to run.*tfvp.steps.describe"):
        db.validate(steps=[])
    assert db.search(start="beginning", end="2026-01-31") == ["1abc"]  # searching needs no steps
