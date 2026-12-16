# The tests

The tests are there to catch failures. Many reproduce a bug
found while validating real entries, and their docstrings name the entry
(2duc, 6lu7, 32qc, ...).

## Running them

```bash
uv run pytest                          # all tests, about 5 seconds
uv run pytest tests/test_runs.py       # one module
uv run pytest -k free_set              # tests whose name contains "free_set"
```

No network, Docker or validation tool is needed. Tests that use cctbx or
matplotlib (the `validate` extra) skip themselves when it is not installed;
everything else runs with the base install.

## What each module covers

The modules follow the user guide. For each one the table names the kinds of
failure its tests guard against.

| Module | Area | Failures guarded against |
|---|---|---|
| `test_definition` | Defining a database | The definition not stored, or lost when the database is moved; accidental changes that would move folders or empty attributes; databases that cannot be reopened; a missing data root |
| `test_search` | Searching RCSB | Queries read differently from how they were stored; days searched twice or never (gaps, never-searched queries); values lost along RCSB field paths |
| `test_attributes` | Attributes | Wrong protein names (polyproteins, products named differently in UniProt); values recomputed every run, or stale after an earlier attribute changed; attributes that cannot be rebuilt on reopening; the wrong reference sequence for an entity |
| `test_runs` | Runs of `update` | Wasted work (downloading or validating again); skipped work (a new step, a new file type, a revised entry); crashes and interruptions leaving an inconsistent database; one bad entry aborting the run; stale results after a revision; files deleted that a user wanted |
| `test_step_lifecycle` | What every step shares | Results lost to a later failure; finished work rerun; steps run on entries they do not apply to; the wrong file taken as input; metrics that are not numbers |
| `test_xray_steps` | Diffraction data | R-free computed on the wrong reflections; archives unpacked badly or outside their folder; tool output misread |
| `test_geometry_steps`, `test_clashscore_labels`, `test_charts` | Model geometry | Crashes on RNA, long chain IDs, Cα-only models; clashes put on the wrong residue; flips misreported; charts that drop or misplace outliers |
| `test_em_map_fit` | Cryo-EM | Scores that differ from CCP-EM's; nucleotides and ligands left out of the local fit; metadata values that stop the step |
| `test_sequence_and_rmsd` | Comparisons | False mutations (tags, modified residues); wrong unmodelled ranges; RMSD pairs computed again, with the wrong revision, or left stale for earlier entries |
| `test_results` | Results | Ambiguous or wrong metric columns; tables that cannot be queried; a website table that no longer matches the original; READMEs with missing steps, dead links or missing credits; reports that miss revisions or grow with each run |
| `test_licensed` | Licensed software | Numbers whose program is ambiguous (shared names, folders, silent fallback); results of mixed program versions or command lines; tools lost when a database moves; commands not run as given; Phenix, CCP-EM, Privateer or NetNGlyc outputs misread; CCP-EM run on the wrong files; NetNGlyc rerun needlessly or shown as open source; a setup check that misses problems or changes results |

## How they work

The tests replace everything outside `tfvp` with small stand-ins, kept in
`fakes.py`:

- `FakeRcsb` answers searches and data requests from dicts.
  `rcsb.add("1abc", "2026-01-10")` creates an entry with one protein entity;
  `revision=` and `version=` revise it.
- `FakeDownloader` writes each URL into the file it downloads. Files listed
  in its `missing` set give a 404, files in its `fail` set an error.
  `ModelDownloader` writes a small mmCIF model instead, and `mmcif()` builds
  such models with chosen sequences, modelled residues and glycans.
- `FakeValidator`, `NeedsPdb` and `Flaky` are minimal validation steps.
  `Shout`, `Journals` and `Antibody` are minimal attributes: examples of
  the documented extension points.

The `setup` fixture (`conftest.py`) returns `(make, rcsb, downloader, root)`:
`make(**definition)` defines a database in a temporary folder with the fake
RCSB and downloader. Tests that need external programs replace them with
`monkeypatch`; tests of cctbx and matplotlib code run the real libraries on
synthetic inputs.

## What is not tested here

The real services (RCSB, EMDB, UniProt, PDB-REDO, CheckMyMetal), the Docker
tools (AUSPEX, Haruspex) and full validations of real structures take
minutes and need the network, so they are not part of the test suite. They
were checked by hand on a set of real entries chosen for their edge cases:
- X-ray: no structure factors, mmCIF-only, selenomethionine, insertion
  codes, nucleic acids, very high resolution;
- other methods: joint neutron/X-ray, NMR, MicroED;
- cryo-EM: a small map, and one with RNA;
- large structures with long chain IDs.

Their results were also compared with the original task force's published
outputs; see the validation steps' pages in the documentation. The
bugs found that way are pinned by tests here wherever they can be
reproduced without the network.

## Writing a test

- Put it in the module of its topic, and name it after the behaviour it
  protects (`test_failure_never_replaces_earlier_success`), not after a bug.
- Give it a docstring of three parts: one line saying what is checked, what
  it protects against, and a concrete example. The docstrings are published
  in the documentation (Reference → Tests).
- Use the fakes and the `setup` fixture instead of the network; mark tests
  that need optional packages with `pytest.importorskip("mmtbx")`.
