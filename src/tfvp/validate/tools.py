"""Licensed programs on your computer, for the licensed validation steps.

The original task force pipeline ran Phenix, CCP-EM, CCP4 and NetNGlyc, which
each user has to obtain and license. A licensed step (``phenix_molprobity``)
runs the licensed program from the database's ``tools``; it is recommended
where you have the program. ``tfvp`` also redoes these checks with
open-source programs (steps such as ``molprobity``), whose numbers differ
slightly::

    db = tfvp.Database("covid.sqlite", ..., tools={"phenix": "/Applications/phenix-1.21.2-5419"})
    db.update(steps=tfvp.steps.PHENIX)

A licensed step never falls back to an open-source program: if its program
is missing it is skipped (with the reason), and if the program fails the
entry's result is an error.

**Commands.** Each licensed step has default command lines, those of the
original pipeline (e.g. ``phenix.clashscore {cif_path} > clashscore.txt``).
Programs change between versions, so a command can be replaced per step:
``Tool(path, commands={"phenix_clashscore": "phenix.clashscore {cif_path} keep_hydrogens=False > clashscore.txt"})``.
A command is split like a shell line but run without a shell; ``> name`` at
the end writes the program's output to ``name``; the program is looked up in
the tool's folder. Placeholders have the names of step parameters (see
``tfvp.validate.runner``): a file ``{<kind>_path}`` (``{cif_path}``,
``{pdb_path}``, ``{mtz_path}``, ``{sf_cif_path}``, ``{em_map_path}``,
``{em_header_path}``, or a file type of your own), ``{entry_id}``,
``{entry_dir}``, ``{out_dir}``, ``{method}`` or a column of
``Database.entries()`` (``{title}``, an attribute's name, ...); and ``{id}`` (the PDB ID), ``{resolution}`` and ``{contour}`` for
CCP-EM, ``{fasta}`` for NetNGlyc. The placeholders a step's commands use are
what it reads: an entry without such a file is ``no_input: needs
<kind>_path``, and ``update`` downloads the file kinds the commands name.
Commands run in the step's output folder, ``validation/licensed/<package>/...``.

**Versions.** A tool's version is read from the program when the database is
defined or opened (or given as ``Tool(path, version=...)`` where it cannot be
read). The version and the commands are part of the database's definition:
changing them is a structural change (``accept_changes=True``), and results
made with another version or command are redone. The path may change freely
(another computer), as long as the version stays the same.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType


@dataclass(frozen=True)
class Package:
    """A licensed package that licensed steps can use.

    Attributes:
        name: The prefix of its steps' names, e.g. ``"phenix"``.
        label: Its name for people, e.g. ``"Phenix"``.
        version_command: A command printing the version, or ``()`` if there is none.
        version_pattern: Regular expression whose first group is the version.
        url: Where to obtain it.
    """

    name: str
    label: str
    version_command: tuple[str, ...] = ()
    version_pattern: str = ""
    url: str = ""


#: The licensed packages, by the prefix of their steps' names.
PACKAGES: Mapping[str, Package] = MappingProxyType({
    "phenix": Package("phenix", "Phenix", ("phenix.version",), r"Version:\s*(\S+)(?:.*?Release tag:\s*(\S+))?",
                      "https://phenix-online.org"),
    "ccpem": Package("ccpem", "CCP-EM", url="https://www.ccpem.ac.uk"),
    "ccp4": Package("ccp4", "CCP4", url="https://www.ccp4.ac.uk"),
    "netnglyc": Package("netnglyc", "NetNGlyc", url="https://services.healthtech.dtu.dk/services/NetNGlyc-1.0/"),
})


@dataclass(frozen=True)
class Tool:
    """Where a licensed package is installed, its version, and command lines replacing the defaults.

    Args:
        path: The package's folder (e.g. ``/Applications/phenix-1.21.2-5419``)
            or the folder its programs are in.
        version: The version; read from the program when omitted (an error
            where it cannot be read).
        commands: ``{step name: command or list of commands}`` replacing a
            step's default command lines (see the module docstring).
    """

    path: str
    version: str | None = None
    commands: Mapping[str, str | list[str]] = field(default_factory=dict)

    def folders(self) -> list[Path]:
        """Folders searched for the package's programs, first match wins."""
        root = Path(self.path).expanduser()
        return [root / "build" / "bin", root / "bin", root]

    def find(self, program: str) -> Path | None:
        """A program of the package, or ``None`` if it is not there.

        Args:
            program: Its name (e.g. ``phenix.molprobity``) or a path.
        """
        candidate = Path(program).expanduser()
        if candidate.is_absolute():
            return candidate if candidate.is_file() else None
        for folder in self.folders():
            path = folder / program
            if path.is_file() and os.access(path, os.X_OK):
                return path
        return None


def as_tool(value) -> Tool:
    """A ``Tool`` from a ``Tool``, a path, or the stored dict.

    Args:
        value: ``Tool``, ``str``/``Path`` (the path) or ``{"path", "version", "commands"}``.
    """
    if isinstance(value, Tool):
        return Tool(str(Path(value.path).expanduser().resolve()), value.version, dict(value.commands))
    if isinstance(value, (str, os.PathLike)):
        return Tool(str(Path(value).expanduser().resolve()))
    if isinstance(value, Mapping):
        return Tool(str(Path(value["path"]).expanduser().resolve()), value.get("version"),
                    dict(value.get("commands") or {}))
    raise TypeError(f"A tool is a path or tfvp.validate.tools.Tool(path, version=..., commands=...), got {value!r}")


def detect_version(package: Package, tool: Tool, timeout: float = 60) -> str | None:
    """The version a package's program reports, or ``None`` if it cannot be read.

    Args:
        package: The package.
        tool: Where it is installed.
        timeout: Seconds to wait for the version command.
    """
    if not package.version_command:
        return None
    program = tool.find(package.version_command[0])
    if program is None:
        return None
    try:
        process = subprocess.run([str(program), *package.version_command[1:]], capture_output=True, text=True,
                                 timeout=timeout, env=tool_environment(tool))
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(package.version_pattern, process.stdout + process.stderr, re.S)
    if not match:
        return None
    return "-".join(group for group in match.groups() if group)


def tool_environment(tool: Tool) -> dict[str, str]:
    """The environment programs of a tool run with: its folders first on ``PATH``."""
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([*(str(f) for f in tool.folders() if f.is_dir()), env.get("PATH", "")])
    return env


#: Placeholders of earlier versions, and the parameter names that replaced them.
RENAMED_PLACEHOLDERS: Mapping[str, str] = MappingProxyType({
    "model": "{cif_path} or {pdb_path}", "pdb": "{pdb_path}", "cif": "{cif_path}", "mtz": "{mtz_path}",
    "map": "{em_map_path}"})


def placeholders(template: str) -> list[str]:
    """The placeholder names a command template uses, in order: ``"x {cif_path} {id}"`` → ``["cif_path", "id"]``.

    Raises:
        ValueError: For a placeholder of earlier versions (``{model}``, ``{pdb}``, ...),
            naming the one that replaced it, or a template that is not valid.
    """
    import string

    names = []
    try:
        fields = [field for _, field, _, _ in string.Formatter().parse(template) if field is not None]
    except ValueError as exc:
        raise ValueError(f"The command {template!r} is not a valid template: {exc}") from None
    for field_name in fields:
        name = re.split(r"[.\[]", field_name, maxsplit=1)[0]
        if not name:
            raise ValueError(f"The command {template!r} has an empty placeholder {{}}")
        if name in RENAMED_PLACEHOLDERS:
            raise ValueError(f"The command {template!r} uses {{{name}}}, which is now {RENAMED_PLACEHOLDERS[name]}")
        if name not in names:
            names.append(name)
    return names


def render(template: str, values: Mapping[str, object]) -> tuple[list[str], str | None]:
    """Split a command template and fill in its placeholders.

    Args:
        template: E.g. ``"phenix.clashscore {cif_path} > clashscore.txt"``.
        values: Placeholder values (paths as strings, the PDB ID).

    Returns:
        ``(arguments, output file or None)``; the output file is the name
        after a final ``>``.

    Raises:
        ValueError: For an unknown placeholder, or one with no value for this entry.
    """
    tokens = shlex.split(template)
    output = None
    if len(tokens) >= 2 and tokens[-2] == ">":
        output = tokens[-1]
        tokens = tokens[:-2]
    arguments = []
    for token in [*tokens, *([output] if output else [])]:
        try:
            arguments.append(token.format_map(values))
        except KeyError as exc:
            raise ValueError(f"The command {template!r} uses {{{exc.args[0]}}}, which has no value here "
                             f"(placeholders: {', '.join(sorted(values))})") from None
    return (arguments[:-1], arguments[-1]) if output else (arguments, None)


def run(tool: Tool, template: str, values: Mapping[str, object], cwd: Path, timeout: float) -> list[str]:
    """Run one command of a licensed step.

    Args:
        tool: The package's installation.
        template: The command template.
        values: Placeholder values.
        cwd: The folder to run in (the step's output folder).
        timeout: Seconds before the program is stopped.

    Returns:
        The command as run (arguments, plus ``>`` and the output file).

    Raises:
        RuntimeError: If the program is not found or exits with an error.
    """
    arguments, output = render(template, values)
    program = tool.find(arguments[0])
    if program is None:
        raise RuntimeError(f"{arguments[0]} not found in {tool.path}")
    command = [str(program), *arguments[1:]]
    options = dict(cwd=cwd, stderr=subprocess.PIPE, text=True, timeout=timeout, env=tool_environment(tool))
    if output:
        with open(cwd / output, "w") as stdout:
            process = subprocess.run(command, stdout=stdout, **options)
    else:
        process = subprocess.run(command, stdout=subprocess.PIPE, **options)
        (cwd / f"{Path(arguments[0]).name}.log").write_text(process.stdout or "")
    if process.returncode != 0:
        tail = " ".join((process.stderr or "").split()[-60:])
        raise RuntimeError(f"{arguments[0]} exited with code {process.returncode}: {tail}")
    return [*arguments, *([">", output] if output else [])]
