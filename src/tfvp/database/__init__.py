"""``Database``: the definition of what to validate, and running it.

Define a database once; this creates its SQLite file, which stores the
definition::

    import tfvp
    from rcsbapi.search import search_attributes as attrs

    sars2 = attrs.rcsb_entity_source_organism.taxonomy_lineage.name == "Severe acute respiratory syndrome coronavirus 2"
    db = tfvp.Database("sars.sqlite", queries={"SARS-CoV-2": sars2})
    db.search(start="beginning")
    db = tfvp.Database.open("sars.sqlite", data_root="data")
    db.download(file_types=["cif", "pdb"])
    db.validate(steps=tfvp.steps.GEOMETRY)
    # later runs, all three at once: db.update(steps=tfvp.steps.GEOMETRY)

Reopen it later with ``tfvp.Database.open("sars.sqlite")``. To change the
definition, call ``tfvp.Database`` again with the full definition:
additions (a query, an attribute) just apply; changing or removing what is
already stored raises ``SettingsChanged`` unless ``accept_changes=True``.

The stages are methods: ``search``, ``download`` and ``validate``, and
``update`` runs all three together, faster. Every run can be interrupted and started again: files that were
downloaded and steps that were validated (for the entry's current revision)
are not repeated. Downloads run in a background thread with their own event
loop, so runs work in Jupyter notebooks as well as in scripts.
"""

from tfvp.database.database import Database
from tfvp.database.definition import (
           DEFAULT_ATTRIBUTES,
           DEFAULT_LAYOUT,
           NO_OPTIONS,
           MissingDataRoot,
           SettingsChanged,
)

__all__ = ["DEFAULT_ATTRIBUTES", "DEFAULT_LAYOUT", "NO_OPTIONS", "Database", "MissingDataRoot",
           "SettingsChanged"]
