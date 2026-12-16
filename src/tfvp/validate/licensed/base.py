"""``LicensedValidator``: a validation step that runs a licensed program on your computer.

A licensed step is named after its package (``phenix_molprobity``), writes
into ``validation/licensed/<package>/``, runs the commands of the database's
``tools`` (see ``tfvp.validate.tools``) and never falls back to an open-source
program. Its result records the program, its version and the commands as
run, and the README labels its numbers with them.

Its inputs are the placeholders of its commands: ``phenix.molprobity
{cif_path}`` makes ``cif_path`` a required parameter, so an entry without
that file is ``no_input: needs cif_path`` and ``update`` downloads ``cif``
files for it. ``parameters()`` therefore depends on the step's tool (whose
commands may replace the defaults), and ``run`` takes ``**inputs``::

    step = PhenixMolprobity(tool=Tool("/Applications/phenix-1.21.2-5419"))
    step.run(entry_id="5rvt", cif_path=Path("5rvt.cif"), entry_dir=Path("."), out_dir=Path("out"))
"""

from __future__ import annotations

import inspect
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from tfvp.validate.tools import PACKAGES, Tool, placeholders, run
from tfvp.validate.base import SUMMARY_NAME, Validator, relative

_KEYWORD = inspect.Parameter.KEYWORD_ONLY

#: Parameters every licensed step takes (``method`` optional: ``None`` when unknown).
COMMON_INPUTS = ("entry_id", "method", "entry_dir", "out_dir")


class LicensedValidator(Validator):
    """Base class of the licensed steps.

    Subclasses set ``name`` (starting with ``package``), ``package``,
    ``commands`` (the default command templates, run in order), ``folder``
    (below ``validation/licensed/<package>/``) and ``read`` (the numbers
    from the program's output files). Optionally ``inputs`` (parameters that
    ``check`` or ``prepare_run`` read besides the commands' placeholders),
    ``provides`` (placeholders ``prepare_run`` fills), ``check`` (raise
    ``NotApplicable``/``NoInput``) and ``prepare_run`` (input files the
    commands need).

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
    #: Parameters read by ``check``/``prepare_run`` besides the placeholders: ``{name: required}``.
    inputs: Mapping[str, bool] = MappingProxyType({})
    #: Placeholders ``prepare_run`` fills (not parameters); ``{id}`` is always filled.
    provides: tuple[str, ...] = ()

    def __init__(self, *, tool: Tool | None = None, **options):
        super().__init__(**options)
        self.tool = tool

    @classmethod
    def label(cls, tool: Tool | None) -> str:
        """The program for people, e.g. ``"Phenix 1.21.2-5419"``."""
        name = PACKAGES[cls.package].label
        return f"{name} {tool.version}" if tool and tool.version else name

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

    def parameters(self) -> dict[str, inspect.Parameter]:
        """The inputs the step reads: ``entry_id``, ``method`` (optional), ``entry_dir``, ``out_dir``,
        ``inputs`` and the placeholders of its tool's commands (required).

        Raises:
            ValueError: For a command with a placeholder of earlier versions (``{model}``, ...).
        """
        found = {name: inspect.Parameter(name, _KEYWORD, default=None if name == "method" else inspect.Parameter.empty)
                 for name in COMMON_INPUTS}
        for name, required in self.inputs.items():
            found[name] = inspect.Parameter(name, _KEYWORD, default=inspect.Parameter.empty if required else None)
        for template in self.templates(self.tool):
            for name in placeholders(template):
                if name != "id" and name not in self.provides:
                    found[name] = inspect.Parameter(name, _KEYWORD)
        return found

    def output_dir(self, entry_dir: Path) -> Path:
        directory = Path(entry_dir) / "validation" / "licensed" / self.package
        return directory / self.folder if self.folder else directory

    def run(self, **inputs) -> dict:
        """Run the step's commands in ``out_dir`` and read their output.

        Args:
            **inputs: The values of ``parameters()``.

        Returns:
            ``read``'s findings, ``directory`` (``out_dir``) and ``provenance``
            (program, version, command templates and the commands as run).

        Raises:
            NotApplicable, NoInput: From ``check``.
            RuntimeError: Without the tool, if a program fails or an output is missing.
        """
        if self.tool is None:
            raise RuntimeError(f"{self.name} needs the {PACKAGES[self.package].label} tool of the database")
        self.check(inputs)
        out_dir = Path(inputs["out_dir"])
        if self.fresh:
            shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        values = placeholder_values(inputs)
        self.prepare_run(inputs, values, out_dir)
        ran = [run(self.tool, template, values, out_dir, self.options.get("timeout", 3600))
               for template in self.templates(self.tool)]
        result = self.read(out_dir, inputs["entry_id"])
        result["directory"] = out_dir
        result["provenance"] = {**self.provenance(self.tool), "run": [" ".join(command) for command in ran]}
        return result

    def check(self, inputs: dict) -> None:
        """Raise ``NotApplicable`` or ``NoInput`` if the step does not run on these inputs; nothing by default."""

    def prepare_run(self, inputs: dict, values: dict, out_dir: Path) -> None:
        """Write input files the commands need into ``out_dir`` and add ``provides`` placeholders to ``values``.

        Args:
            inputs: ``run``'s inputs.
            values: The placeholder values (strings), changed in place.
            out_dir: The output folder (exists).
        """

    def read(self, out_dir: Path, entry_id: str) -> dict:
        """The step's findings from the program's output files in ``out_dir`` (paths as ``Path``).

        Raises:
            RuntimeError: If an expected output is missing (a custom command must write it).
        """
        return {}

    #: The file ``read`` needs (``{id}``: the entry ID), to find existing output.
    output_name: str = ""
    #: Where the task force's repository kept this output, relative to ``validation/`` (``None``: nowhere).
    original_dir: str | None = None

    def existing_output(self, entry_dir: Path, entry_id: str) -> Path | None:
        if not self.output_name:
            return None
        name = self.output_name.format(id=entry_id)
        return next((place for place in self._places(entry_dir) if (place / name).is_file()), None)

    def _places(self, entry_dir: Path) -> list[Path]:
        """Where output may be: the step's folder, and the original one in an original layout."""
        places = [self.output_dir(entry_dir)]
        if self.original_dir is not None and original_layout(entry_dir):
            validation = Path(entry_dir) / "validation"
            places.append(validation / self.original_dir if self.original_dir else validation)
        return places

    def recover(self, out_dir: Path, entry_dir: Path, entry_id: str) -> dict:
        return relative({**self.read(out_dir, entry_id), "directory": out_dir,
                         "provenance": {"recovered": out_dir}}, entry_dir)

    @staticmethod
    def expect(out_dir: Path, name: str) -> Path:
        """An output file the step reads; an error naming it if the commands did not write it."""
        path = out_dir / name
        if not path.is_file():
            raise RuntimeError(f"{name} was not written in {out_dir}; a custom command must write it")
        return path


def placeholder_values(inputs: Mapping[str, object]) -> dict[str, str]:
    """Placeholder values from a step's inputs: paths absolute, ``{id}`` the entry ID; lists, dicts and ``None`` left out."""
    values = {}
    for name, value in inputs.items():
        if isinstance(value, os.PathLike):
            values[name] = str(Path(value).resolve())
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            values[name] = str(value)
    if "entry_id" in values:
        values["id"] = values["entry_id"]
    return values


def original_layout(entry_dir: Path) -> bool:
    """Whether an entry's ``validation/`` folder may be the task force's original one.

    The original repository kept the programs' output there without a
    ``validation_summary.json``. tfvp always writes one, and its open-source
    steps use some of the same places (``validation/molprobity/cablam.out``),
    so where it exists, output found there is not a licensed program's.
    """
    return not (Path(entry_dir) / "validation" / SUMMARY_NAME).is_file()
