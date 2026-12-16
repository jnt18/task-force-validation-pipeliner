"""Reading what is already in the data root: entry folders, their files and validation results.

When a database is given a data root that already holds entry folders (a
lost database file, the task force's repository, files downloaded
elsewhere, your own models), it lists what it could read, asks, and reads
it in: one entry per folder that holds a model file, its files, and the
results found in ``validation/validation_summary.json`` or in the programs'
output files. Nothing in the data root is changed.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import string
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tqdm.auto import tqdm

from tfvp.attributes import level_of, many_of

#: Folders inside an entry folder that are not entries themselves.
INSIDE_ENTRIES = {"validation", "old", "licensed"}
ENTRY_ID = re.compile(r"[a-z0-9][a-z0-9._+-]*")
PDB_ID = re.compile(r"[0-9][a-z0-9]{3}|pdb_[0-9a-z]{8}")
FILE_KINDS = (("-sf.cif", "sf_cif"), (".cif", "cif"), (".pdb", "pdb"), (".mtz", "mtz"), (".map", "em_map"),
              (".mrc", "em_map"), (".ccp4", "em_map"))


@dataclass
class Found:
    """One entry folder in the data root."""

    id: str
    folder: str                                   # relative to the data root
    values: dict[str, str] = field(default_factory=dict)  # layout fields read from the folder path
    matches_layout: bool = False
    known: bool = False                           # already in the database, in this folder
    files: dict[str, str] = field(default_factory=dict)    # file name -> kind, not yet recorded
    results: dict[str, str] = field(default_factory=dict)  # step -> "summary" or "output", not yet recorded


@dataclass
class Scan:
    """What a data root holds that the database does not."""

    root: Path
    found: list[Found] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (folder, reason)


class ExistingDataMixin:
    """Reading entry folders already in the data root (see ``tfvp.Database``, ``read_existing``)."""

    def _read_existing(self, ask: bool) -> dict | None:
        """Scan the data root, describe what can be read, ask (if ``ask``) and read it.

        Returns:
            The counts read, or ``None`` if there was nothing to read or the answer was no.

        Raises:
            RuntimeError: If ``ask`` and no answer can be read (no interactive input).
        """
        scan = self._scan_data_root()
        if not scan.found:
            if scan.skipped:
                print(_skipped_text(scan))
            return None
        print(self._describe(scan))
        if ask:
            try:
                answer = input("Read them into the database? [y/N] ")
            except (EOFError, OSError):
                raise RuntimeError("The data root already holds entry folders (listed above) and there is no "
                                   "interactive input to ask whether to read them; pass read_existing=True to read "
                                   "them or read_existing=False to leave them") from None
            if answer.strip().lower() not in ("y", "yes"):
                print("Not read. To read them later, open the database with read_existing=True.")
                return None
        return self._read_found(scan)

    # -- scanning -----------------------------------------------------------------------------------

    def _scan_data_root(self) -> Scan:
        """Entry folders (holding a model file) with files or results the database does not have."""
        from tfvp.validate.base import SUMMARY_NAME

        root = self._data_root
        scan = Scan(root)
        pattern = _layout_pattern(self.layout_template)
        known = {e["id"]: e["path"] for e in self.store.entries(include_superseded=True)}
        steps = _step_objects()
        seen: dict[str, str] = {}
        for directory, subdirs, names in os.walk(root):
            subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
            models = sorted(n for n in names if _kind(n) in ("cif", "pdb"))
            if not models:
                continue
            subdirs[:] = []  # an entry folder: its subfolders are its own (validation/, old/)
            folder = Path(directory).relative_to(root).as_posix()
            if folder == ".":
                scan.skipped.append((".", "model files directly in the data root; put each entry in its own folder"))
                continue
            entry_id, values, matched = None, {}, False
            stems = sorted({_stem(n).lower() for n in models})
            match = pattern.fullmatch(folder) if pattern else None
            if match and match.groupdict().get("entry"):
                entry_id, matched = match["entry"].lower(), True
                values = {k: v for k, v in match.groupdict().items() if k != "entry" and v is not None}
            elif len(stems) == 1 or Path(folder).name.lower() in stems:
                entry_id = Path(folder).name.lower() if Path(folder).name.lower() in stems else stems[0]
            if entry_id is None or (len(stems) > 1 and entry_id not in stems):
                scan.skipped.append((folder, f"models of several entries ({', '.join(stems[:3])}); "
                                             f"put each entry in its own folder"))
                continue
            if not ENTRY_ID.fullmatch(entry_id):
                scan.skipped.append((folder, f"{entry_id!r} cannot be an entry ID (letters, digits, '._+-')"))
                continue
            if entry_id in seen:
                scan.skipped.append((folder, f"{entry_id} is also in {seen[entry_id]}"))
                continue
            seen[entry_id] = folder
            if entry_id in known and known[entry_id] != folder:
                scan.skipped.append((folder, f"{entry_id} is in the database already, in {known[entry_id]}"))
                continue
            found = Found(entry_id, folder, values, matched, known=entry_id in known)
            recorded_files = set(self.store.files(entry_id)) if found.known else set()
            found.files = {n: _kind(n) for n in sorted(names) if _kind(n) and n not in recorded_files}
            recorded = set(self.store.validations(entry_id)) if found.known else set()
            summary_path = Path(directory) / "validation" / SUMMARY_NAME
            summary = _read_json(summary_path) if summary_path.is_file() else {}
            for step, record in summary.items():
                if step not in recorded and isinstance(record, dict) and "status" in record:
                    found.results[step] = "summary"
            for step in steps:
                if (step.name not in recorded and step.name not in found.results
                        and step.existing_output(Path(directory), entry_id)):
                    found.results[step.name] = "output"
            if not found.known or found.files or found.results:
                scan.found.append(found)
        return scan

    def _describe(self, scan: Scan) -> str:
        """What reading the scan would add, for the user to confirm."""
        new = [f for f in scan.found if not f.known]
        lines = [f"The data root {scan.root} holds what this database does not have yet:"]
        if new:
            matched = sum(f.matches_layout for f in new)
            lines.append(f"  {len(new)} entry folders: {matched} follow the layout {self.layout_template!r}"
                         + (f", {len(new) - matched} do not" if matched < len(new) else ""))
            queries = Counter(f.values.get("query") for f in new if f.values.get("query"))
            if queries:
                named = {q: n for q, n in queries.items() if _query_names(q, self.queries)}
                labels = {q: n for q, n in queries.items() if q not in named}
                if named:
                    lines.append("  queries from the folders: " + _counts(named))
                if labels:
                    lines.append("  folder names that are no query of this database, kept as labels: "
                                 + _counts(labels))
            pdb_like = sum(bool(PDB_ID.fullmatch(f.id)) for f in new)
            lines.append(f"  {pdb_like} look like PDB IDs and are looked up at RCSB; the others"
                         + (" and any RCSB does not know" if pdb_like else "")
                         + " are read as local files (metadata from the model file)")
        known = [f for f in scan.found if f.known]
        if known:
            lines.append(f"  {len(known)} entries of the database with files or results it has not recorded")
        files = Counter(kind for f in scan.found for kind in f.files.values())
        if files:
            lines.append("  files: " + _counts(files))
        summary = Counter(step for f in scan.found for step, how in f.results.items() if how == "summary")
        outputs = Counter(step for f in scan.found for step, how in f.results.items() if how == "output")
        if summary:
            lines.append("  results in validation_summary.json: " + _counts(summary))
        if outputs:
            lines.append("  results read from program output files: " + _counts(outputs))
        if scan.skipped:
            lines.append(_skipped_text(scan))
        lines.append("Nothing in the data root is changed; entry folders read in keep their place.")
        return "\n".join(lines)

    # -- reading -------------------------------------------------------------------------------------

    def _read_found(self, scan: Scan) -> dict:
        """Add the scanned entries, files and results to the database."""
        new = [f for f in scan.found if not f.known]
        lookup = sorted(f.id for f in new if PDB_ID.fullmatch(f.id))
        rows, _ = self.rcsb.entries(lookup) if lookup else ([], {})  # before anything is written
        at_rcsb = {row["id"]: row for row in rows}
        counts = {"entries": 0, "local": 0, "files": 0, "results": 0}
        for found in tqdm(scan.found, desc="Reading the data root", unit="entry"):
            directory = scan.root / found.folder
            header = _model_header(directory, found.files) if not found.known else None
            if not found.known:
                self._add_found_entry(found, at_rcsb.get(found.id), header)
                counts["entries"] += 1
                counts["local"] += found.id not in at_rcsb
            entry = self.store.entries([found.id], include_superseded=True)[0]
            revision = _files_revision(entry, header, directory, found)
            for name, kind in found.files.items():
                self.store.set_file(found.id, name, kind, status="ok", revision=revision,
                                    size=(directory / name).stat().st_size)
                counts["files"] += 1
            counts["results"] += self._add_found_results(found, entry, directory, revision)
        self.fetch_attributes()
        return counts

    def _add_found_entry(self, found: Found, row: dict | None, header: dict) -> None:
        """Store a new entry: RCSB's metadata if RCSB has it, else the model file's; its entities and queries."""
        if row is not None:
            self.store.upsert_entries([row])
            self.store.set_metrics(found.id, "deposited", row["deposited"])
            entity_ids = row["entity_ids"]
        else:
            self.store.upsert_entries([{"id": found.id, "emdb_ids": [], "has_experimental_data": None,
                                        **{k: header.get(k) for k in ("title", "method", "release_date",
                                                                      "revision_date", "version")}}])
            entity_ids = [f"{found.id}_{n}" for n in header.get("entities") or []]
        self.store.set_origin(found.id, "rcsb" if row is not None else "local")
        self.store.set_path(found.id, found.folder)
        queries = []
        if text := found.values.get("query"):
            queries = _query_names(text, self.queries)
            if not queries:
                self.store.add_label(text)
                queries = [text]
        self.store.add_entities([{"id": e, "entry_id": found.id} for e in entity_ids], queries)
        if row is None:  # local: attributes from the folder names where the layout has them, the rest unknown
            for name, attribute in self.attributes.items():
                level, value = level_of(attribute), found.values.get(name)
                ids = entity_ids if level == "entity" else [found.id]
                if value is not None:
                    self.store.set_attributes(name, level, {i: [value] if many_of(attribute) else value for i in ids})
                else:
                    self.store.mark_attributes_done(level, ids, [name])

    def _add_found_results(self, found: Found, entry: dict, directory: Path, revision: str | None) -> int:
        """Record the results found for an entry as made for the files' ``revision`` (``None``: unknown, stale)."""
        from tfvp.validate.base import SUMMARY_NAME, relative, succeeded
        from tfvp.validate.registry import LICENSED, STEPS

        classes = {**STEPS, **LICENSED}
        summary = _read_json(directory / "validation" / SUMMARY_NAME) if "summary" in found.results.values() else {}
        steps = {step.name: step for step in _step_objects()}
        added = 0
        for name, how in found.results.items():
            cls = classes.get(name)
            if how == "summary":
                record = summary[name]
                status, version = record["status"], record.get("version") or 1
                result = record.get("data") if succeeded(status) else None
            else:
                try:
                    step = steps[name]
                    result = relative(step.recover(step.existing_output(directory, found.id), directory, found.id),
                                      directory)
                except Exception as exc:  # noqa: BLE001 - an unreadable output is reported, not fatal
                    status, result = f"error: reading the existing output failed: {exc}", None
                else:
                    status = "done"
                version = cls.version
            self.store.set_validation(found.id, name, step_version=version,
                                      entry_version=revision,
                                      status=status, result=result)
            if cls is not None and result is not None:
                self.store.set_metrics(found.id, name, {m: spec.value(m, result) for m, spec in cls.metrics.items()})
            added += 1
        return added


def _files_revision(entry: dict, header: dict | None, directory: Path, found: Found) -> str | None:
    """The entry version the folder's files belong to; ``None`` if older or unknown (downloaded again).

    From the model file's revision history; without one, the files count as
    current if all are newer than the day after the entry's last revision
    (as files downloaded by tfvp are).
    """
    if found.known or entry["origin"] == "local":
        return entry["version"]
    if (header or {}).get("version"):
        return header["version"]
    revised = entry["revision_date"] or entry["release_date"]
    if not revised or not found.files:
        return None
    since = (datetime.fromisoformat(revised).replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp()
    newer = all((directory / name).stat().st_mtime >= since for name in found.files)
    return entry["version"] if newer else None


def _step_objects() -> list:
    """One object per built-in step, to ask where existing output is."""
    from tfvp.validate.registry import LICENSED, STEPS

    objects = []
    for cls in {**STEPS, **LICENSED}.values():
        try:
            objects.append(cls())
        except Exception:  # noqa: BLE001, S112 - a step that cannot be made here has no output to read
            continue
    return objects


def _layout_pattern(template: str) -> re.Pattern | None:
    """The layout as a regular expression over folder paths: simple fields become named groups."""
    parts, named = [], set()
    for literal, name, spec, conversion in string.Formatter().parse(template):
        parts.append(re.escape(literal))
        if name is None:
            continue
        simple = name.isidentifier() and not spec and not conversion
        if simple and name in named:
            parts.append(f"(?P={name})")
        elif simple:
            parts.append(f"(?P<{name}>[^/]+)")
            named.add(name)
        else:
            parts.append("[^/]+")
    return re.compile("".join(parts)) if parts else None


def _query_names(text: str, queries) -> list[str]:
    """The queries whose names, sorted and ``-``-joined, give a folder's query part."""
    if text in queries:
        return [text]
    names = sorted(queries)
    for size in range(2, min(len(names), 4) + 1):
        for combination in itertools.combinations(names, size):
            if "-".join(combination) == text:
                return list(combination)
    return []


def _model_header(directory: Path, files: dict[str, str]) -> dict:
    """Title, method, dates, version and polymer entity numbers from an entry's model file."""
    import gemmi

    cif = next((directory / n for n, kind in files.items() if kind == "cif"), None)
    header: dict = {}
    if cif is not None:
        try:
            block = gemmi.cif.read(str(cif)).sole_block()
        except (RuntimeError, ValueError):
            return header
        header["title"] = _cif_value(block.find_value("_struct.title"))
        methods = [_cif_value(m) for m in block.find_values("_exptl.method")]
        header["method"] = "; ".join(m for m in methods if m) or None
        history = block.find("_pdbx_audit_revision_history.", ["major_revision", "minor_revision", "revision_date"])
        rows = [(int(r[0]), int(r[1]), _cif_value(r[2])) for r in history if r[0].isdigit() and r[1].isdigit()]
        if rows:
            major, minor, _ = max(rows)
            header["version"] = f"{major}.{minor}"
            header["release_date"] = min(rows)[2]
            header["revision_date"] = max(rows)[2]
        polymers = block.find("_entity.", ["id", "type"])
        header["entities"] = [_cif_value(r[0]) for r in polymers if _cif_value(r[1]) == "polymer"]
        return header
    pdb = next((directory / n for n, kind in files.items() if kind == "pdb"), None)
    if pdb is not None:
        try:
            structure = gemmi.read_structure(str(pdb))
        except (RuntimeError, ValueError):
            return header
        structure.setup_entities()
        header["title"] = structure.info.get("_struct.title")
        header["method"] = structure.info.get("_exptl.method")
        header["entities"] = [e.name for e in structure.entities if e.entity_type == gemmi.EntityType.Polymer]
    return header


def _cif_value(value) -> str | None:
    if value is None:
        return None
    text = str(value)
    if text in ("?", "."):
        return None
    import gemmi

    return gemmi.cif.as_string(text) or None


def _kind(name: str) -> str | None:
    lower = name.lower()
    if lower.startswith("emd-") and lower.endswith(".xml"):
        return "em_header"
    return next((kind for suffix, kind in FILE_KINDS if lower.endswith(suffix)), None)


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0]


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _counts(counter) -> str:
    items = sorted(dict(counter).items(), key=lambda item: (-item[1], str(item[0])))
    return ", ".join(f"{name} {count}" for name, count in items)


def _skipped_text(scan: Scan) -> str:
    shown = "; ".join(f"{folder}: {reason}" for folder, reason in scan.skipped[:3])
    more = f" (and {len(scan.skipped) - 3} more)" if len(scan.skipped) > 3 else ""
    return f"  not read: {len(scan.skipped)} folders, e.g. {shown}{more}"


__all__ = ["ExistingDataMixin"]
