"""Ready-made definitions: what the Coronavirus Structural Task Force searched and how it named folders.

Each preset is a dict of ``tfvp.Database`` arguments (queries, attributes and
layout), so a database with it is::

    import tfvp
    from tfvp import presets

    db = tfvp.Database("covid.sqlite", **presets.covid())

Folders are ``pdb/<protein>/<query>/<entry>``, the protein named after the
reference sequence (FASTA files shipped with tfvp) each entity matches best.
Title, version, method and resolution are always stored. Pass ``data_root``
as well, or later to ``Database.open``, to download and validate.
"""

from __future__ import annotations

from pathlib import Path

FASTA_DIR = Path(__file__).parent / "fasta"
LAYOUT = "pdb/{protein}/{query}/{entry}"
LINEAGE = "rcsb_entity_source_organism.taxonomy_lineage.name"


def _organism(name: str, without: str | None = None):
    from rcsbapi.search import search_attributes as attrs

    lineage = attrs.rcsb_entity_source_organism.taxonomy_lineage.name
    return (lineage == name) & ~(lineage == without) if without else lineage == name


def _definition(queries: dict, fasta: list[str]) -> dict:
    from tfvp.search.attributes import FastaMatch

    return {"queries": queries, "attributes": {"protein": FastaMatch([FASTA_DIR / name for name in fasta])},
            "layout": LAYOUT}


def covid() -> dict:
    """SARS-CoV and SARS-CoV-2, as the task force followed them.

    Returns:
        ``{"queries", "attributes", "layout"}``: the queries ``SARS-CoV``
        (SARS-related coronaviruses except SARS-CoV-2) and ``SARS-CoV-2``,
        proteins named after ``SARS-CoV.fasta`` and ``SARS-CoV-2.fasta``.
    """
    return _definition(
        {"SARS-CoV": _organism("Severe acute respiratory syndrome-related coronavirus",
                               without="Severe acute respiratory syndrome coronavirus 2"),
         "SARS-CoV-2": _organism("Severe acute respiratory syndrome coronavirus 2", without="Octopus")},
        ["SARS-CoV.fasta", "SARS-CoV-2.fasta"])


def influenza() -> dict:
    """The influenza A subtypes H1N1, H3N2, H5N1 and H5N8.

    Returns:
        ``{"queries", "attributes", "layout"}``: one query per subtype,
        proteins named after ``H3N2.fasta`` (the only influenza reference
        shipped; its proteins also match the other subtypes').
    """
    return _definition({name: _organism(name) for name in ("H1N1", "H3N2", "H5N1", "H5N8")}, ["H3N2.fasta"])
