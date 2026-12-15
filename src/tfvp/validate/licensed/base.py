"""``LicensedStep``: a validation step that runs a licensed program on your computer.

A licensed step is named after its package (``phenix_molprobity``), writes
into ``validation/licensed/<package>/``, runs the commands of the database's
``tools`` (see ``tfvp.tools``) and never falls back to an open-source
program. Its result records the program, its version and the commands as
run, and the README labels its numbers with them.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tfvp.tools import PACKAGES, Tool, run
from tfvp.validate.base import SUMMARY_NAME, Entry, ValidationStep
from tfvp.validate.data.haruspex import find_map


class LicensedStep(ValidationStep):
    """Base class of the licensed steps.

    Subclasses set ``name`` (starting with ``package``), ``package``,
    ``commands`` (the default command templates, run in order), ``folder``
    (below ``validation/licensed/<package>/``) and ``read`` (the numbers
    from the program's output files).

    Args:
        tool: The package's installation, from the database's ``tools``.
        **options: ``timeout`` (seconds per command, default 3600) and the
            common step options.
    """

    package = ""
    commands: tuple[str, ...] = ()
    folder = ""
    #: Empty the output folder before running (for programs that refuse to overwrite their outputs).
    fresh = False
    #: Not run per entry by ``validate``/``update``, but by ``write_protein_folders`` per protein folder (NetNGlyc).
    per_protein = False

    def __init__(self, *, tool: Tool | None = None, **options):
        super().__init__(**options)
        self.tool = tool

    @classmethod
    def label(cls, tool: Tool | None) -> str:
        """The program for people, e.g. ``"Phenix 1.21.2-5419"``."""
        name = PACKAGES[cls.package].label
        return f"{name} {tool.version}" if tool and tool.version else name

    @classmethod
    def needed_file_types(cls, tool: Tool | None = None) -> tuple[str, ...]:
        """The file types the commands' placeholders name (``{model}``: both model formats)."""
        text = " ".join(cls.templates(tool))
        found = []
        for placeholder, types in (("{model}", ("cif", "pdb")), ("{pdb}", ("pdb",)), ("{cif}", ("cif",)),
                                   ("{mtz}", ("mtz",)), ("{map}", ("em_map",))):
            if placeholder in text:
                found += [t for t in types if t not in found]
        return tuple(found) or cls.file_types

    @classmethod
    def templates(cls, tool: Tool | None) -> list[str]:
        """The command templates this step runs: the tool's own for it, else the defaults."""
        own = (tool.commands if tool else {}).get(cls.name)
        if own is None:
            return list(cls.commands)
        return [own] if isinstance(own, str) else list(own)

    @classmethod
    def provenance(cls, tool: Tool | None) -> dict:
        """What made a result: program, version and command templates (a change means redoing it)."""
        return {"program": PACKAGES[cls.package].label, "version": tool.version if tool else None,
                "commands": cls.templates(tool)}

    #: The file ``read`` needs (``{id}``: the entry ID), to find existing output.
    output_name: str = ""
    #: Where the task force's repository kept this output, relative to ``validation/`` (``None``: nowhere).
    original_dir: str | None = None

    def existing_output(self, entry: Entry) -> Path | None:
        if not self.output_name:
            return None
        name = self.output_name.format(id=entry.pdb_id)
        places = [self.output_dir(entry)]
        if self.original_dir is not None and original_layout(entry):
            places.append(entry.validation_dir / self.original_dir if self.original_dir else entry.validation_dir)
        return next((place for place in places if (place / name).is_file()), None)

    def recover(self, entry: Entry, out_dir: Path) -> dict:
        return {**self.read(entry, out_dir), "directory": entry.rel(out_dir),
                "provenance": {"recovered": entry.rel(out_dir)}}

    def output_dir(self, entry: Entry) -> Path:
        directory = entry.validation_dir / "licensed" / self.package
        return directory / self.folder if self.folder else directory

    def placeholders(self, entry: Entry) -> dict[str, str]:
        """Values for the command templates; only the files the entry has."""
        values = {"id": entry.pdb_id}
        model = entry.files.get("pdb") or entry.files.get("cif")
        for key, path in (("model", model), ("pdb", entry.files.get("pdb")), ("cif", entry.files.get("cif")),
                          ("mtz", entry.files.get("mtz")), ("map", find_map(entry.path))):
            if path:
                values[key] = str(Path(path).resolve())
        return values

    def execute(self, entry: Entry) -> dict:
        if self.tool is None:
            raise RuntimeError(f"{self.name} needs the {PACKAGES[self.package].label} tool of the database")
        out_dir = self.output_dir(entry)
        if self.fresh:
            shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        values = self.placeholders(entry)
        self.prepare_run(entry, out_dir, values)
        ran = [run(self.tool, template, values, out_dir, self.options.get("timeout", 3600))
               for template in self.templates(self.tool)]
        result = self.read(entry, out_dir)
        result["provenance"] = {**self.provenance(self.tool), "run": [" ".join(command) for command in ran]}
        return result

    def prepare_run(self, entry: Entry, out_dir: Path, values: dict) -> None:
        """Write input files the commands need and add placeholders to ``values``; nothing by default."""

    def read(self, entry: Entry, out_dir: Path) -> dict:
        """The step's findings from the program's output files in ``out_dir``.

        Raises:
            RuntimeError: If an expected output is missing (a custom command must write it).
        """
        return {}

    def summarize(self, entry: Entry, result: dict) -> dict:
        return {**result, "directory": entry.rel(self.output_dir(entry))}

    @staticmethod
    def expect(out_dir: Path, name: str) -> Path:
        """An output file the step reads; an error naming it if the commands did not write it."""
        path = out_dir / name
        if not path.is_file():
            raise RuntimeError(f"{name} was not written in {out_dir}; a custom command must write it")
        return path


def original_layout(entry: Entry) -> bool:
    """Whether an entry's ``validation/`` folder may be the task force's original one.

    The original repository kept the programs' output there without a
    ``validation_summary.json``. tfvp always writes one, and its open-source
    steps use some of the same places (``validation/molprobity/cablam.out``),
    so where it exists, output found there is not a licensed program's.
    """
    return not (entry.validation_dir / SUMMARY_NAME).is_file()
