"""``README.md`` in each entry folder, written by ``validate`` and ``update`` for every validated entry, and by ``write_readmes``."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path


class Readme:
    """Writes an entry's ``README.md`` from its validation results and the database.

    The Overview section lists the entry's attributes and queries; the rest
    comes from ``validation/validation_summary.json`` (see
    ``tfvp.validate.readme``).

    Args:
        step_classes: ``{name: ValidationStep class}`` of the steps the README
            reports on (missing ones are listed as not performed).
        check_links: Check external links before writing them (needs network).
    """

    def __init__(self, step_classes: Mapping[str, type], check_links: bool = True):
        from tfvp.validate.readme import LinkChecker

        self.step_classes = dict(step_classes)
        self.links = LinkChecker() if check_links else _NoLinks()

    def write(self, db, entry: dict) -> Path | None:
        """Write one entry's README.

        Args:
            db: The database.
            entry: The entry, as ``db._entries`` returns it.

        Returns:
            The README path, or None if the entry has no folder.
        """
        from tfvp.validate.base import Entry, find_structure_files
        from tfvp.validate.readme import README_NAME, render_readme

        if not entry["path"] or not (db.data_root / entry["path"]).is_dir():
            return None
        directory = db.data_root / entry["path"]
        target = Entry(pdb_id=entry["id"], path=directory, exp_method=entry["method"],
                       files=find_structure_files(directory))
        text = render_readme(target, target.load_summary(), self.step_classes, self.links,
                             overview=overview(entry))
        readme = directory / README_NAME
        temporary = readme.with_suffix(".md.tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(readme)
        return readme


def overview(entry: dict) -> dict[str, str]:
    """The README's Overview lines for an entry: its title, attributes and queries.

    Args:
        entry: An entry with ``attributes`` (lists of text) and ``queries``.

    Returns:
        ``{label: text}``; ``protein`` is labelled "Protein name" as in the original READMEs.
    """
    lines = {"Title": entry["title"] or "none"}
    for name, values in entry["attributes"].items():
        label = "Protein name" if name == "protein" else name.replace("_", " ").capitalize()
        lines[label] = ", ".join(values) or "none"
    lines["Query" if len(entry["queries"]) == 1 else "Queries"] = ", ".join(entry["queries"])
    return lines


class _NoLinks:
    def exists(self, url: str, probe: str = "") -> bool:
        return False
