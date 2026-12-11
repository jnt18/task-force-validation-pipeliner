"""Link in-text code to the API reference.

Inline code such as ``db.update(...)``, ``tfvp.steps.PHENIX``, ``ValidationStep``
or a step name such as ``molprobity`` becomes a link to the documented class,
function or attribute, unless it already is a link. Code blocks are left alone.

What links:

- a documented Python name, written in full (``tfvp.steps.describe()``) or by
  its last parts (``steps.PHENIX``, ``Database.update``);
- ``db.<method>`` for the methods of ``tfvp.Database``, and the methods
  ``update`` and those with an underscore (``check_tools``) on their own;
- a class name on its own (``LicensedStep``), and a function or method on its
  own when written as a call (``check_tools()``), if the name is unambiguous;
- a validation step's name (``molprobity``, ``phenix_molprobity``), linked to
  its class; the names are read from the ``name = "..."`` lines in
  ``src/tfvp/validate/``.

- an argument of ``tfvp.Database``, alone or as ``name=value``
  (``data_root``, ``accept_changes=True``), linked to its page in the
  Database section;
- an argument of ``Database.update`` written as ``name=value``
  (``validate=True``), or alone if it has an underscore (``keep_files``),
  linked to ``Database.update``;
- ``tfvp.<name>`` for names re-exported by the package (``tfvp.Tool``,
  ``tfvp.install_chem_data()``).

Other plain words (``validate``, ``status``) are not linked: they are too
often ordinary words or the names of other things.
"""

import ast
import re
from pathlib import Path

from docutils import nodes
from sphinx import addnodes
from sphinx.transforms.post_transforms import SphinxPostTransform

SRC = Path(__file__).resolve().parents[3] / "src" / "tfvp"
VALIDATE = SRC / "validate"
ARGUMENT = re.compile(r"^([a-z_]+)(=.*)?$", re.S)
CODE = re.compile(r"^([A-Za-z_][\w.]*)(\(.*\))?$", re.S)


def step_classes() -> dict[str, str]:
    """Step name -> full class name, from the step modules' source."""
    found = {}
    for path in VALIDATE.rglob("*.py"):
        module = "tfvp." + ".".join(path.relative_to(VALIDATE.parent).with_suffix("").parts)
        current = None
        for line in path.read_text().splitlines():
            if m := re.match(r"class (\w+)", line):
                current = m.group(1)
            elif current and (m := re.match(r'    name = "(\w+)"', line)):
                found[m.group(1)] = f"{module}.{current}"
    return found


def arguments(path: Path, function: str) -> list[str]:
    """The keyword arguments of ``function`` in the module at ``path``."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            args = node.args
            return [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs if a.arg not in ("self", "cls")]
    raise LookupError(f"{function} not found in {path}")


class AutolinkCode(SphinxPostTransform):
    default_priority = 20  # after Sphinx has resolved the explicit cross-references

    def run(self, **kwargs) -> None:
        if not hasattr(self.app.builder, "get_relative_uri"):
            return
        objects = self.env.get_domain("py").objects
        steps = STEPS
        for literal in list(self.document.findall(nodes.literal)):
            if self._inside_link(literal):
                continue
            text = literal.astext().strip()
            uri, target = self._argument(text), text
            if uri is None:
                target = self._target(text, objects, steps)
                if target is None:
                    continue
                entry = objects[target]
                uri = self.app.builder.get_relative_uri(self.env.docname, entry.docname) + "#" + entry.node_id
            link = nodes.reference("", "", internal=True, refuri=uri, reftitle=target)
            link += literal.deepcopy()
            literal.replace_self(link)

    def _argument(self, text: str) -> str | None:
        """The page for an argument of ``tfvp.Database`` or ``Database.update``."""
        m = ARGUMENT.match(text)
        if not m:
            return None
        name, value = m.group(1), m.group(2)
        if name in DATABASE_ARGUMENTS:
            page = "database/" + name
            if page == self.env.docname:
                return None
            return self.app.builder.get_relative_uri(self.env.docname, page)
        if name in UPDATE_ARGUMENTS and (value or "_" in name):
            entry = self.env.get_domain("py").objects.get("tfvp.Database.update")
            if entry is None:
                return None
            return self.app.builder.get_relative_uri(self.env.docname, entry.docname) + "#" + entry.node_id
        return None

    @staticmethod
    def _inside_link(node) -> bool:
        parent = node.parent
        while parent is not None:
            if isinstance(parent, (nodes.reference, addnodes.pending_xref, addnodes.desc_signature)):
                return True
            parent = parent.parent
        return False

    @staticmethod
    def _target(text: str, objects, steps) -> str | None:
        if text in steps:
            return steps[text] if steps[text] in objects else None
        m = CODE.match(text)
        if not m:
            return None
        name, call = m.group(1), m.group(2)
        if not call and (name == "update" or "_" in name) and "tfvp.Database." + name in objects:
            return "tfvp.Database." + name  # a Database method named on its own: update, check_tools
        if name.startswith("db."):
            name = "tfvp.Database." + name[3:]
        if name in objects:
            return name
        if name.count(".") == 1 and name.startswith("tfvp."):
            exported = [full for full in objects if full.startswith("tfvp.") and full.endswith("." + name[5:])
                        and full.count(".") == 2]
            if len(exported) == 1:
                return exported[0]
        dotted = "." in name
        if not (dotted or call or name[:1].isupper()):
            return None
        candidates = [full for full, entry in objects.items()
                      if full.endswith("." + name) and entry.objtype != "module" and not entry.aliased]
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        preferred = [c for c in candidates if c.startswith("tfvp.Database.") or c.count(".") == 1]
        return preferred[0] if len(preferred) == 1 else None


STEPS = step_classes()
# The Database section has one page per definition argument (database/<name>.md).
DATABASE_ARGUMENTS = {name for name in arguments(SRC / "database" / "definition.py", "__init__")
                      if (Path(__file__).parents[1] / "database" / f"{name}.md").exists()}
UPDATE_ARGUMENTS = set(arguments(SRC / "database" / "run.py", "update"))


def setup(app):
    app.add_post_transform(AutolinkCode)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
