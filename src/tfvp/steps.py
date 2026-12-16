"""The names of the validation steps, as lists to pass to ``Database.validate`` or ``Database.update``.

No validation step runs unless you name it: choose them here.
Every step's name is a string; the lists group them by the kind of check
they do, and by the licensed program they run::

    import tfvp
    from tfvp import steps

    steps.describe()                       # a table of every step: what it checks, for what, with what
    db.validate(steps=steps.PHENIX + steps.FIT)
    db.update(steps=["phenix_molprobity", "em_map_fit"])

Licensed steps (``phenix_*``, ``ccpem_*``, ``ccp4_*``) run the programs the
task force used, from the database's ``tools``; they are recommended where
you have the programs. Open-source steps (unprefixed names) reimplement them
with open-source software, to try ``tfvp`` out or to work without licences;
their numbers differ (see "Differences from the licensed programs" in the documentation).

Lists:

- by kind of check (open-source steps): ``DATA`` (the experimental data),
  ``FIT`` (model against data), ``GEOMETRY`` (the model's geometry),
  ``COMPARISONS`` (between structures and with reference sequences);
- by software: ``OPEN_SOURCE`` (all open-source steps), ``LICENSED`` (all
  licensed steps), ``PHENIX``, ``CCPEM``, ``CCP4``;
- ``ALL``: every step.

NetNGlyc is not a step: with ``tools={"netnglyc": ...}`` it runs per protein
folder, in ``Database.write_protein_folders``.
"""

from __future__ import annotations

#: ``{step: (kind of check, applies to, what it checks, its counterpart)}``.
_TABLE = {
    "xtriage": ("data", "X-ray", "Diffraction data: resolution, completeness, twinning, anisotropy, ice rings",
                "phenix_xtriage"),
    "auspex": ("data", "X-ray", "Diffraction data: ice rings and other pathologies, as plots", ""),
    "haruspex": ("data", "cryo-EM", "Secondary structure and nucleotides recognised in the map", ""),
    "em_map_fit": ("fit", "cryo-EM", "Model against map: FSCavg, CCC, MI, SMOC outliers", "ccpem_em_map_fit"),
    "pdb_redo": ("fit", "X-ray", "Model against data after re-refinement by PDB-REDO: R values, changes", ""),
    "reduce": ("geometry", "all", "The model with hydrogens added (for the other geometry steps)", "phenix_reduce"),
    "clashscore": ("geometry", "all", "All-atom contacts: clashscore and clashes", "phenix_clashscore"),
    "cablam": ("geometry", "all", "Backbone conformation: CaBLAM outliers", "phenix_cablam"),
    "molprobity": ("geometry", "all", "MolProbity summary: MolProbity score, Ramachandran, rotamers, clashes",
                   "phenix_molprobity"),
    "charts": ("geometry", "all", "Ramachandran page and per-residue multichart (PDF)", "phenix_charts"),
    "checkmymetal": ("geometry", "metal sites", "Metal binding sites (CheckMyMetal web server)", ""),
    "sequence": ("comparisons", "all", "Alignment with the reference sequence; mutations, glycans", ""),
    "rmsd": ("comparisons", "all", "RMSD to the other structures of the same protein", ""),
    "phenix_xtriage": ("data", "X-ray", "phenix.xtriage", "xtriage"),
    "phenix_cablam": ("geometry", "all", "phenix.cablam", "cablam"),
    "phenix_clashscore": ("geometry", "all", "phenix.clashscore", "clashscore"),
    "phenix_reduce": ("geometry", "all", "phenix.reduce -NOFLIP", "reduce"),
    "phenix_molprobity": ("geometry", "all", "phenix.molprobity", "molprobity"),
    "phenix_charts": ("geometry", "all", "rama_chart_pdf and multichart (needs phenix_reduce)", "charts"),
    "ccpem_em_map_fit": ("fit", "cryo-EM", "CCP-EM atomic model validation", "em_map_fit"),
    "ccp4_privateer": ("geometry", "X-ray with sugars", "Privateer: carbohydrate conformation and stereochemistry",
                       ""),
}

#: Open-source steps that check the experimental data.
DATA = ("xtriage", "auspex", "haruspex")
#: Open-source steps that check the model against the data.
FIT = ("em_map_fit", "pdb_redo")
#: Open-source steps that check the model's geometry.
GEOMETRY = ("reduce", "clashscore", "cablam", "molprobity", "charts", "checkmymetal")
#: Open-source steps that compare structures with each other and with reference sequences.
COMPARISONS = ("sequence", "rmsd")
#: Every open-source step.
OPEN_SOURCE = DATA + FIT + GEOMETRY + COMPARISONS

#: The Phenix steps (``tools={"phenix": ...}``).
PHENIX = ("phenix_xtriage", "phenix_reduce", "phenix_clashscore", "phenix_cablam", "phenix_molprobity",
          "phenix_charts")
#: The CCP-EM steps (``tools={"ccpem": ...}``).
CCPEM = ("ccpem_em_map_fit",)
#: The CCP4 steps (``tools={"ccp4": ...}``).
CCP4 = ("ccp4_privateer",)
#: Every licensed step.
LICENSED = PHENIX + CCPEM + CCP4

#: Every step.
ALL = OPEN_SOURCE + LICENSED


def describe():
    """Every step: its name, what it checks, for which structures, with which software, and its counterpart.

    Returns:
        A pandas DataFrame with the columns ``step``, ``kind`` (``data``,
        ``fit``, ``geometry``, ``comparisons``), ``software`` (``open
        source`` or the licensed package), ``applies_to``, ``checks``,
        ``file_types`` (the files it reads, its ``<kind>_path`` parameters,
        which ``update`` downloads for it; for licensed steps, with the
        default commands) and
        ``counterpart`` (the licensed or open-source step doing the same
        check, if there is one).
    """
    import pandas as pd

    from tfvp.validate.tools import PACKAGES
    from tfvp.validate.registry import LICENSED as LICENSED_CLASSES
    from tfvp.validate.registry import STEPS
    from tfvp.validate.runner import file_kinds

    rows = []
    for name in ALL:
        kind, applies, checks, counterpart = _TABLE[name]
        software = PACKAGES[LICENSED_CLASSES[name].package].label if name in LICENSED_CLASSES else "open source"
        cls = LICENSED_CLASSES.get(name) or STEPS[name]
        rows.append({"step": name, "kind": kind, "software": software, "applies_to": applies, "checks": checks,
                     "file_types": file_kinds(cls()), "counterpart": counterpart})
    return pd.DataFrame(rows)


def _check() -> None:
    """Every step is in the table and in exactly one kind list; the lists match the registry."""
    from tfvp.validate.registry import LICENSED as LICENSED_CLASSES
    from tfvp.validate.registry import STEPS

    assert sorted(OPEN_SOURCE) == sorted(STEPS) and len(set(OPEN_SOURCE)) == len(OPEN_SOURCE), OPEN_SOURCE
    assert sorted(LICENSED) == sorted(n for n, c in LICENSED_CLASSES.items() if not c.per_protein), LICENSED
    assert sorted(_TABLE) == sorted(ALL)
