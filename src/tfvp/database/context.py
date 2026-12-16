"""The database as comparison steps see it (their ``db`` parameter).

Most steps only need the entry's own files. Steps that compare an entry with
other entries, or with reference sequences (``rmsd``, ``sequence``), take a
``db`` parameter: a ``StepContext``, which ``tfvp.Database`` passes to their
``run`` and to every step's ``finish``. Such steps run after the other steps
of an entry, in the main process, so the few writes here are safe.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath

from tfvp.database import definition
from tfvp.rcsb import same_model


class StepContext:
    """The database seen by comparison steps: read access, plus the few writes comparisons need.

    Comparison steps (those whose ``run`` takes ``db``) and ``finish``
    receive one; it is what ``db`` means in a step's signature.

    Args:
        db: The ``tfvp.Database``.
    """

    def __init__(self, db):
        self._db = db

    @property
    def data_root(self) -> Path:
        """The folder the entry folders are in."""
        return self._db.data_root

    @property
    def attributes(self) -> Mapping[str, object]:
        """The database's attributes, ``{name: attribute}``."""
        return self._db.attributes

    def entry(self, entry_id: str) -> dict | None:
        """An entry with its queries and attribute values.

        Args:
            entry_id: Entry ID.

        Returns:
            The entry as ``Store.entries`` gives it (``path``, ``version``,
            ``values``, ...), or ``None`` if the database has no such entry.
        """
        found = self._db.store.entries([entry_id], include_superseded=True, attributes=definition.shapes(self._db))
        return found[0] if found else None

    def model_file(self, entry_id: str, version: str) -> Path | None:
        """An entry's mmCIF model, only if it is on disk and has the coordinates of ``version``.

        A model left on disk from an earlier model (major version) is not
        used, so results are never stored against coordinates that were not
        read; one of an earlier minor version has the same coordinates.

        Args:
            entry_id: Entry ID.
            version: The revision wanted, e.g. ``"1.1"``.

        Returns:
            The file, or ``None``.
        """
        record = self.entry(entry_id)
        if record is None or not record["path"]:
            return None
        directory = self.data_root / record["path"]
        for name, row in self._db.store.files(entry_id).items():
            if (row["kind"] == "cif" and row["status"] == "ok" and same_model(row["revision"], version)
                    and (directory / name).is_file()):
                return directory / name
        return None

    def update_result(self, entry_id: str, step: str, changes: Mapping[str, object]) -> None:
        """Merge values into an entry's stored successful result of a step and its ``validation_summary.json``.

        For steps whose numbers change when other entries are added (``rmsd``).

        Args:
            entry_id: Entry ID.
            step: Step name.
            changes: ``{key: value}`` to set in the result.
        """
        from tfvp.validate.base import load_summary, succeeded, write_summary

        record = self.validation(entry_id, step)
        entry = self.entry(entry_id)
        if not record or record["result"] is None or not entry or not entry["path"]:
            return
        self._db.store.set_validation(entry_id, step, step_version=record["step_version"],
                                      entry_version=record["entry_version"], status=record["status"],
                                      result={**record["result"], **changes})
        entry_dir = self.data_root / entry["path"]
        saved = load_summary(entry_dir).get(step)
        if saved and succeeded(saved.get("status", "")):
            write_summary(entry_dir, {step: {"status": saved["status"], "data": {**saved.get("data", {}), **changes},
                                             "version": saved.get("version")}})

    def entries_under(self, folder: str) -> list[dict]:
        """Entries (not superseded) whose folder lies inside a folder.

        Args:
            folder: Folder relative to the data root; ``""`` for all entries.

        Returns:
            Dicts with ``id``, ``path``, ``version`` and ``method``.
        """
        return self._db.store.entries_under(folder)

    def entities(self, entry_id: str) -> dict[str, dict]:
        """An entry's entities that a query matched, with their entity-level attribute values.

        Args:
            entry_id: Entry ID.

        Returns:
            ``{entity_id: {attribute: value}}``, e.g. ``{"6m0j_2": {"protein": ["Spike glycoprotein"]}}``.
        """
        shapes = {name: attribute.many for name, attribute in self._db.attributes.items()
                  if attribute.level == "entity"}
        return self._db.store.entity_values(entry_id, shapes)

    def references(self, values: Mapping[str, object], attribute: str) -> dict[str, list[dict]]:
        """Reference sequences of entities, from the attribute that named them.

        An attribute can give the sequences behind its values with a
        ``reference_sequences(records, context)`` method; ``FastaMatch`` and
        ``UniProtMatch`` do, from what they cached while naming the entities.

        Args:
            values: ``{entity_id: value of the attribute}``.
            attribute: The attribute's name, e.g. ``"protein"``.

        Returns:
            ``{entity_id: [{"name", "sequence", "start"}]}``, candidates for
            each entity (``start``: the number of the sequence's first
            residue in the reference's numbering); empty if the attribute
            does not exist or gives no sequences.
        """
        source = self._db.attributes.get(attribute)
        if source is None or not hasattr(source, "reference_sequences") or not values:
            return {}
        records = [{"id": key, "value": value} for key, value in values.items()]
        return source.reference_sequences(records, **definition.services(self._db, source.reference_sequences))

    def pairs(self, entry_id: str) -> dict[str, dict]:
        """An entry's stored structure comparisons (see ``Store.pairs``)."""
        return self._db.store.pairs(entry_id)

    def current_pairs(self, ids: Iterable[str]) -> list[dict]:
        """Comparisons among entries at their current versions (see ``Store.current_pairs``)."""
        return self._db.store.current_pairs(ids)

    def set_pairs(self, rows: Iterable[dict]) -> None:
        """Store structure comparisons (see ``Store.set_pairs``)."""
        self._db.store.set_pairs(rows)

    def validation(self, entry_id: str, step: str) -> dict | None:
        """An entry's stored outcome of a step (``status``, ``result``, ...), or ``None``."""
        return self._db.store.validations(entry_id).get(step)

    def succeeded(self, step: str) -> set[str]:
        """IDs of the entries with a successful result of a step."""
        return self._db.store.succeeded_steps(step)

    def set_metrics(self, entry_id: str, step: str, values: Mapping[str, float | None]) -> None:
        """Replace a step's numbers for an entry, e.g. after later entries changed them.

        Args:
            entry_id: Entry ID.
            step: Step name.
            values: ``{metric name: value}``.
        """
        self._db.store.set_metrics(entry_id, step, dict(values))


def folder_above(path: str, depth: int) -> str:
    """The folder ``depth`` levels above an entry's parent folder.

    Args:
        path: Entry folder relative to the data root, e.g. ``"pdb/Spike/SARS-CoV-2/6m0j"``.
        depth: 0 for the folder the entry folder is in, 1 for the one above, ...

    Returns:
        The folder relative to the data root (``""`` once the data root is reached).
    """
    parents = PurePosixPath(path).parents
    folder = parents[min(depth, len(parents) - 1)]
    return "" if str(folder) == "." else folder.as_posix()
