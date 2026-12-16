"""Folder layout: where each entry's files go, relative to the data root.

The layout is a ``str.format`` template over these fields:

=========== ===========================================================
``entry``   Entry ID, lowercase (``6m0j``)
``query``   Names of the queries that matched the entry, sorted, ``-``-joined
``method``  Experimental method, e.g. ``x-ray_diffraction``
``year``    Release year
=========== ===========================================================

plus one field per attribute of the database: the values of the entry's
entities, sorted, ``-``-joined (``none`` if there are none).

Examples: ``"{query}/{protein}/{entry}"`` (the default, with a ``protein``
attribute), ``"pdb/{protein}/{query}/{entry}"`` (the original repository),
``"{entry[1:3]}/{entry}"`` (wwPDB-style split), ``"{organism}/{year}/{entry}"``.
Folder names keep only letters, digits and ``._+-``.
"""

from __future__ import annotations

import re
import string
from pathlib import PurePosixPath

BUILT_IN_FIELDS = ("entry", "query", "method", "year")


class _Text(str):
    """A str whose slices stay usable in templates (``{entry[1:3]}``)."""

    def __getitem__(self, key):
        if isinstance(key, str) and re.fullmatch(r"-?\d*:-?\d*", key):
            start, stop = (int(x) if x else None for x in key.split(":"))
            return str.__getitem__(self, slice(start, stop))
        return str.__getitem__(self, key)


def _safe(text: str) -> str:
    """Folder-name-safe text: letters, digits and ``._+-``; other runs become ``_``."""
    return re.sub(r"[^A-Za-z0-9._+-]+", "_", text.strip()).strip("_") or "none"


def fields(entry: dict) -> dict[str, str]:
    """Template fields of an entry.

    Args:
        entry: An entry dict from ``Store.entries``.

    Returns:
        ``{field: value}`` for the template.
    """
    return {
        "entry": _Text(entry["id"]),
        "query": _Text(_safe("-".join(entry.get("queries") or ["no_query"]))),
        "method": _Text(_safe((entry.get("method") or "unknown").lower().replace("; ", "-"))),
        "year": _Text((entry.get("release_date") or "unknown")[:4]),
        **{name: _Text(_safe("-".join(values) or "none")) for name, values in entry.get("attributes", {}).items()},
    }


def check_template(template: str, attributes=()) -> None:
    """Fail early on a template with unknown fields.

    Args:
        template: Layout template.
        attributes: Names of the database's attributes.

    Raises:
        ValueError: Naming the unknown fields.
    """
    used = {re.split(r"[.\[]", name)[0] for _, name, _, _ in string.Formatter().parse(template) if name}
    unknown = used - set(BUILT_IN_FIELDS) - set(attributes)
    if unknown:
        raise ValueError(f"Layout {template!r} uses unknown field(s) {sorted(unknown)}; available: "
                         f"{[*BUILT_IN_FIELDS, *attributes]}")
    if "entry" not in used:
        raise ValueError(f"Layout {template!r} must contain {{entry}}, or entries would share folders")


def entry_path(layout: str, entry: dict) -> str:
    """Folder of an entry, relative to the data root.

    Args:
        layout: Template string.
        entry: An entry dict from ``Store.entries``.

    Returns:
        A relative POSIX path.

    Raises:
        ValueError: If the result is empty, absolute or leaves the data root.
    """
    path = layout.format(**fields(entry))
    path = PurePosixPath(str(path))
    if not path.parts or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Layout gave an invalid path for {entry['id']}: {path}")
    return path.as_posix()
