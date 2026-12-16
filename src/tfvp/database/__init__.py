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

from tfvp.database.compare import CompareMixin
from tfvp.database.definition import (DEFAULT_ATTRIBUTES, DEFAULT_LAYOUT, NO_OPTIONS, DefinitionMixin,
                                      MissingDataRoot, SettingsChanged)
from tfvp.database.files import FilesMixin
from tfvp.database.protein_folders import ProteinFoldersMixin
from tfvp.database.reports import ReportsMixin
from tfvp.database.results import ResultsMixin
from tfvp.database.run import RunMixin
from tfvp.database.search import SearchMixin
from tfvp.database.validation import ValidationMixin
from tfvp.database.existing import ExistingDataMixin
from tfvp.database.website import WebsiteMixin

__all__ = ["DEFAULT_ATTRIBUTES", "DEFAULT_LAYOUT", "NO_OPTIONS", "Database", "MissingDataRoot",
           "SettingsChanged"]


class Database(DefinitionMixin, SearchMixin, FilesMixin, ValidationMixin, RunMixin, ResultsMixin,
               CompareMixin, ReportsMixin, ProteinFoldersMixin, WebsiteMixin, ExistingDataMixin):
    """Define a database, creating its SQLite file if it does not exist.

    The definition is stored in the file; later sessions reopen it with
    ``Database.open(database_path)``. Paths are relative to the current
    working directory.

    Args:
        database_path: The SQLite file (created if missing). ``None`` (the
            default) keeps the database in memory, for trying things out: it
            is gone when Python exits unless copied to a file with ``save``.
        queries: ``{name: query}``, all queries of the database. A query is an
            rcsb-api search query (``(attrs.rcsb_entry_info.resolution_combined
            <= 3.0) & TextQuery(...)``, with ``attrs`` being
            ``rcsbapi.search.search_attributes``), a JSON file as copied from "Search API" on
            rcsb.org, or that JSON as a dict. None for a database of files you
            already have (see ``read_existing``).
        data_root: Folder for the downloaded data and validation results:
            one folder per entry, as given by ``layout``. Stored relative to
            the database file. Only downloading and validating need it, so it
            can be given later, to ``Database.open``; without it, the stored
            one is kept.
        attributes: Attributes stored for every polymer entity (or entry,
            for entry-level attributes), each under its ``name`` and usable
            in ``layout``, such as ``tfvp.search.attributes.UniProtMatch()``
            (named ``protein``),
            ``RcsbAttribute("organism", "rcsb_entity_source_organism.ncbi_scientific_name")``
            or your own ``Attribute`` subclass (see ``tfvp.search.attributes``).
            Each is computed after the attributes its ``compute`` reads.
        layout: Folder template over the attributes and ``entry``, ``query``,
            ``method`` and ``year`` (see ``tfvp.database.layout``).
        file_types: File types to download besides (or, with the same
            name, instead of) the built-in ones, e.g.
            ``[UrlFile("alphafold", "https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v4.cif")]``.
            Validators read them as ``<name>_path`` (see ``tfvp.download.filetypes``).
        read_existing: Whether to read entry folders already in the data
            root: ``None`` (the default) lists what it holds and asks when
            the data root is new to the database; ``True`` reads without
            asking; ``False`` leaves them. See ``tfvp.database.existing``.
        accept_changes: Apply structural changes to an existing database
            instead of raising ``SettingsChanged``.
        rcsb: Factory for the RCSB client; replaceable for testing.
        downloader: Factory ``(connections) -> Downloader``; replaceable for testing.

    Raises:
        SettingsChanged: If the definition changes what the database was built
            with and ``accept_changes`` is not set. The message lists the changes.
    """

