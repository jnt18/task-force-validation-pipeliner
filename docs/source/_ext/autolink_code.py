"""Link every piece of in-text code in the user guide.

Inline code (text between backticks) becomes a link, unless it already is
one. Code blocks are left alone. The reading order is the user guide first,
then the API reference, so:

1. The code is matched to an API object (``db.update(...)`` ->
   ``tfvp.Database.update``, ``molprobity`` -> its step class, ``tools`` ->
   the ``tools`` argument of ``tfvp.Database``; see ``_resolve``). A package
   or folder (``tfvp.search``, ``search/``) is its API page, a file
   (``run.py``, ``search/base.py``) its module. A member named on its own
   (``download``) is the member of the class named before it in the same
   paragraph or table column (``FileType``). On an API page, a name on its
   own is the object of that name on the page: a ``Database`` method first,
   then a base class's (``compute``, ``run``), unless it is a parameter of
   the function being documented.
2. If a guide page explains that object, the code links to that page. A page
   explains an object when its title is that code (the step pages, the
   Database argument pages) or when its front matter lists it::

       ---
       owns:
         - tfvp.Database.update            # the whole page
         - tfvp.Database.sql#sql            # a section of it
         - tfvp.steps.*#choosing-the-steps  # everything in a module
       ---

3. On that page itself, and wherever no page explains the object, the code
   links to the API reference. The explaining page therefore always links to
   the API, so the guide page comes first and the API second.

Code that names no API object links to the closest related thing:
- a step whose name it contains (``molprobity.out``, ``phenix.molprobity``)
  or one of whose metrics it is (``rama_outliers_percent``);
- a page for its kind of text (``FALLBACKS``): rcsb-api's documentation for
  query syntax, attribute search and its classes (``TextQuery``), RCSB's
  field list for field paths, the licensed commands for ``{cif_path}``, ...;
- otherwise, the nearest linked code in the same section, or the object the
  page explains.

The API pages link only to the API. Code left unlinked, and code linked only
by the nearest-code fallback, is listed in ``autolink_report.txt`` in the
build folder, to review.
"""

import ast
import builtins
import re
from collections import defaultdict
from pathlib import Path

from docutils import nodes
from sphinx import addnodes
from sphinx.ext.intersphinx import missing_reference
from sphinx.transforms.post_transforms import SphinxPostTransform

SRC = Path(__file__).resolve().parents[3] / "src" / "tfvp"
VALIDATE = SRC / "validate"
DOCS = Path(__file__).resolve().parents[1]
ARGUMENT = re.compile(r"^([a-z_]+)(=.*)?$", re.S)
CODE = re.compile(r"^([A-Za-z_][\w.]*)(\(.*\))?(\[.*\])?$", re.S)
FILE = re.compile(r"^(?:src/)?(?:tfvp/)?((?:\w+/)*)(\w+)\.py$")  # run.py, search/base.py
FOLDER = re.compile(r"^(?:src/)?(tfvp|(?:tfvp/)?(?:\w+/)*\w+)/$")  # search/, src/tfvp/
# The API reference has one page per package.
PACKAGE_PAGES = {"tfvp": "api/tfvp", "tfvp.database": "api/database", "tfvp.search": "api/search",
                 "tfvp.download": "api/download", "tfvp.validate": "api/validate/index", "tests": "api/tests/index"}
PACKAGE_PAGES |= {f"tfvp.validate.{path.stem}": f"api/validate/{path.stem}"
                  for path in (DOCS / "api" / "validate").glob("*.md") if path.stem != "index"}
PAGE_PACKAGES = {page: package for package, page in PACKAGE_PAGES.items()}
# The tables of the SQLite file, explained on the database file's page: "the `download` table".
TABLES = set(re.findall(r"CREATE TABLE (\w+)", (SRC / "database" / "store.py").read_text()))
# " table", " and file tables", " rows", " columns"
TABLE_AFTER = re.compile(r"\s*(?:(?:,|and|or)\s+[\w ]{1,20}?\s*)*(?:tables?|rows?|columns?)\b")
# "an attribute's `compute`": the member of the base class.
POSSESSIVE = {"attribute": "tfvp.search.base.Attribute", "file type": "tfvp.download.base.FileType",
              "validator": "tfvp.validate.base.Validator", "step": "tfvp.validate.base.Validator"}
PYTHON = {"True", "False", "None"}
# Base classes: a method named without its class (``compute``, ``run``) means theirs.
BASES = ("tfvp.validate.base.Validator.", "tfvp.validate.base.Metric.", "tfvp.search.base.Attribute.")

RCSBAPI = "https://rcsbapi.readthedocs.io/en/latest/"
# (pattern, target): a target is an API object, "doc:<page>[#<section>]", "url:<address>" or
# "inv:<name>" (an object in another project's documentation, through intersphinx; {0} is the match).
FALLBACKS = [
    (r"^tfvp$", "doc:api/index"),
    (r"^(\[validate\]|tfvp\[validate\])$", "doc:guide/installation"),
    (r"^chem_data$", "tfvp.validate.install.install_chem_data"),
    (r"^\{(model|pdb|cif|mtz|map|id|resolution|contour|fasta)\}$", "doc:validation/licensed/index#commands"),
    (r"phenix|ccp4|ccpem|pipeliner|privateer|netnglyc", "doc:validation/licensed/index#versions"),
    # rcsb-api, which writes the queries: its own documentation
    (r"^(rcsbapi|rcsb-api)$", "url:" + RCSBAPI),
    (r"^(TextQuery|AttributeQuery|NestedAttributeQuery|Attr|SeqSimilarityQuery|StructSimilarityQuery)\b",
     "inv:rcsbapi.search.{0}"),
    (r"^(DataQuery|DataSchema)\b", "inv:rcsbapi.data.{0}"),
    (r"^(search_attributes|attrs)$|^attrs\.(search|get_attribute)", "url:" + RCSBAPI + "search_api/attributes.html"),
    (r"^(==|!=|<=|>=|<|>|&|\||~)$|^\(?attrs\.|\.contains_|\.in_\(|\.exists\(|^\(lineage",
     "url:" + RCSBAPI + "search_api/query_construction.html#operator-syntax"),
    (r"^results_content_type|^return_type", "url:" + RCSBAPI + "search_api/query_construction.html#request-options"),
    (r"^(rcsb_|uniprots\.|exptl\.|struct\.|entry\.rcsb_)", "url:https://data.rcsb.org/data-attributes.html"),
    (r"\{(query|protein|entry|taxonomy)\}|<(query|protein|entry|taxonomy)>|^pdb/|^data/pdb/", "doc:database/layout"),
    (r"^\.(sqlite|db)$", "doc:database/database_path"),
    (r"TFVP_CACHE|\.cache/tfvp", "tfvp.validate.install.cache_dir"),
    (r"^uv (sync|run pytest)", "doc:api/tests/index"),
    (r"^validation/licensed", "doc:validation/licensed/index#where-results-go"),
    (r"^validation/$", "doc:database/layout"),  # an entry folder's results
    (r"^README\.md$", "doc:guide/results/reading#entry-readmes"),
    (r"^tfvp\.presets", "doc:guide/quickstart#11-presets"),
    (r"^deposited\.", "doc:database/attributes"),
]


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


def step_metrics(steps: dict[str, str]) -> dict[str, str]:
    """Metric name -> step name, from the ``"name": Metric(`` lines of the step modules."""
    by_module = defaultdict(list)
    for step, cls in steps.items():
        by_module[cls.rsplit(".", 1)[0]].append(step)
    found = {}
    for path in VALIDATE.rglob("*.py"):
        module = "tfvp." + ".".join(path.relative_to(VALIDATE.parent).with_suffix("").parts)
        if len(by_module[module]) != 1:  # several steps in one module: the metric's step is unclear
            continue
        for metric in re.findall(r'"(\w+)": Metric\(', path.read_text()):
            found.setdefault(metric, by_module[module][0])
    return found


def arguments(path: Path, function: str) -> list[str]:
    """The keyword arguments of ``function`` in the module at ``path``."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            args = node.args
            return [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs if a.arg not in ("self", "cls")]
    raise LookupError(f"{function} not found in {path}")


STEPS = step_classes()
METRICS = step_metrics(STEPS)
# The Database section has one page per definition argument (database/<name>.md).
DATABASE_ARGUMENTS = {name for name in arguments(SRC / "database" / "database.py", "__init__")
                      if (DOCS / "database" / f"{name}.md").exists()}
UPDATE_ARGUMENTS = set(arguments(SRC / "database" / "database.py", "update"))
# Database methods whose bare name (`search`) means the method; other one-word names (`metrics`, `entries`)
# are also arguments, columns or step members, so they link only as db.<name> or <name>().
DATABASE_VERBS = {"search", "download", "validate", "update", "remove"}


class AutolinkCode(SphinxPostTransform):
    default_priority = 20  # after Sphinx has resolved the explicit cross-references

    def run(self, **kwargs) -> None:
        if not hasattr(self.app.builder, "get_relative_uri"):
            return
        self.objects = self.env.get_domain("py").objects
        self.modules = {"tfvp"} | {full for full, entry in self.objects.items() if entry.objtype == "module"}
        self.owners = self._owners()
        docname = self.env.docname
        in_api = docname.startswith("api/")
        literals = [lit for lit in self.document.findall(nodes.literal) if not self._inside_link(lit)]
        resolved = {}
        for literal in literals:
            text = literal.astext().strip()
            following = literal.next_node(nodes.Text, descend=False, siblings=True)
            if following is not None and str(following).lstrip().startswith("extra"):
                key = "doc:guide/installation"  # "the `validate` extra", an optional dependency
            elif text in TABLES and TABLE_AFTER.match(self._text_after(literal)):
                key = TABLE_PAGE  # "the `download` table", a table of the SQLite file
            elif in_api and text in self._parameters(literal):
                continue  # a parameter of the function documented here
            else:
                key = self._member_of_context(text, literal, docname) or self._resolve(text, docname)
            if key is None and not in_api:
                key = self._related(text, literal)
            if key is not None:
                resolved[id(literal)] = self._uri(key, docname, in_api)
        nearest = []
        for literal in literals:
            if id(literal) in resolved or in_api:
                continue
            uri = self._page_object(docname) or self._nearest(literal, literals, resolved)
            if uri:
                resolved[id(literal)] = uri
                nearest.append(literal.astext())
            else:
                REPORT["unlinked"].add((docname, literal.astext()))
        for text in nearest:
            REPORT["nearest"].add((docname, text))
        for literal in literals:
            uri = resolved.get(id(literal))
            if uri:
                external = "://" in uri[0] and not uri[0].startswith(".")
                link = nodes.reference("", "", internal=not external, refuri=uri[0], reftitle=uri[1])
                link += literal.deepcopy()
                literal.replace_self(link)

    # -- matching code to an object ---------------------------------------------------------------

    def _resolve(self, text: str, docname: str | None = None) -> str | None:
        """The API object (or ``arg:<name>`` for a Database argument) the code names."""
        if (found := self._package_or_file(text, docname)) is not None:
            return found
        if docname and docname.startswith("api/") and (found := self._on_page(text, docname)) is not None:
            return found
        if text in STEPS:
            return STEPS[text] if STEPS[text] in self.objects else None
        if m := ARGUMENT.match(text):
            name, value = m.group(1), m.group(2)
            if name in DATABASE_ARGUMENTS:
                return "arg:" + name
            if name in UPDATE_ARGUMENTS and (value or "_" in name or name not in STEPS):
                return "tfvp.Database.update"
        m = CODE.match(text)
        if not m:
            return None
        name, call = m.group(1), m.group(2)
        objects = self.objects
        if not call and "tfvp.Database." + name in objects and (name in DATABASE_VERBS or "_" in name):
            return "tfvp.Database." + name  # a Database method named on its own: search, update, check_tools
        if name.startswith("db."):
            name = "tfvp.Database." + name[3:]
        if name in objects:
            return name
        if name.count(".") == 1 and name.startswith("tfvp."):
            exported = [full for full in objects if full.startswith("tfvp.") and full.endswith("." + name[5:])
                        and full.count(".") == 2]
            if len(exported) == 1:
                return exported[0]
        if (found := self._attribute_path(name, docname)) is not None:
            return found
        candidates = [full for full, entry in objects.items()
                      if full.endswith("." + name) and entry.objtype != "module" and not entry.aliased]
        # Closest first: members of what this page explains, then of the base classes, then tfvp.Database.
        here = [c for c in candidates if docname and self._owner_page(c.rsplit(".", 1)[0]) == docname]
        explicit = "." in name or call or name[:1].isupper()
        bases = [c for c in candidates if c.startswith(BASES)]
        top = [c for c in candidates if c.startswith("tfvp.Database.") or c.count(".") == 1]
        for group in (here, candidates if explicit else [], bases if explicit or here else [], top if explicit else []):
            if len(group) == 1:
                return group[0]
        return None

    def _package_or_file(self, text: str, docname: str | None) -> str | None:
        """``tfvp.search`` or ``search/`` -> its API page; ``run.py`` or ``search/base.py`` -> its module."""
        if text in PACKAGE_PAGES and text != "tfvp":
            return "doc:" + PACKAGE_PAGES[text]
        if m := FOLDER.match(text):
            package = m.group(1).replace("/", ".")
            package = package if package.startswith("tfvp") or package == "tests" else "tfvp." + package
            return "doc:" + PACKAGE_PAGES[package] if package in PACKAGE_PAGES else None
        if not (m := FILE.match(text)):
            return None
        folders, stem = m.group(1).strip("/").replace("/", "."), m.group(2)
        here = PAGE_PACKAGES.get(docname or "", "tfvp")
        packages = ["tfvp." + folders] if folders else [here, "tfvp"]
        for package in packages:
            if stem == "__init__" and package in PACKAGE_PAGES:
                return "doc:" + PACKAGE_PAGES[package]
            if package + "." + stem == "tfvp.database.database":
                return "tfvp.Database"  # database.py holds the Database class
            if package + "." + stem in self.objects:
                return package + "." + stem
        return None

    def _on_page(self, text: str, docname: str) -> str | None:
        """On an API page, a name on its own is the object of that name documented on the page."""
        m = CODE.match(text)
        if not m or "." in m.group(1):
            return None
        name = m.group(1)
        if name in STEPS or name in DATABASE_ARGUMENTS:
            return None  # the step (rmsd) or the argument (queries), wherever it is named
        here = [full for full, entry in self.objects.items()
                if entry.docname == docname and full.rsplit(".", 1)[-1] == name and not entry.aliased]
        top_level = [full for full in here if full.rsplit(".", 1)[0] in self.modules]
        for group in (["tfvp.Database." + name] if "tfvp.Database." + name in here else [],
                      [full for full in here if ".base." in full], top_level):
            if len(group) == 1:  # not a member of some other class: queries is a column more often than Store.queries
                return group[0]
        return None

    def _member_of_context(self, text: str, literal, docname: str) -> str | None:
        """``download`` after ``FileType`` in the same paragraph or table column: ``FileType.download``.

        Also "a file type's ``download``". Only the base classes and ``Database`` count: a paragraph
        naming ``UrlFile`` and then "a file type's ``download``" means file types in general.
        """
        m = CODE.match(text)
        if not m or "." in m.group(1) or m.group(1)[:1].isupper():
            return None
        index = literal.parent.index(literal)
        before = literal.parent[index - 1] if index else None
        if isinstance(before, nodes.Text) and (said := re.search(r"(attribute|file type|validator|step)['’]s\s*$",
                                                                 str(before))):
            member = POSSESSIVE[said.group(1)] + "." + m.group(1)
            return member if member in self.objects else None
        found = set()
        for other in self._context_literals(literal):
            named = other.astext().strip()
            if not named.rsplit(".", 1)[-1][:1].isupper():
                continue  # a class written as one (FileType, base.FileType), not a step named in lower case
            key = self._resolve(named, docname)
            entry = self.objects.get(key or "")
            if entry is not None and entry.objtype == "class" and (".base." in key or key == "tfvp.Database") \
                    and key + "." + m.group(1) in self.objects:
                found.add(key + "." + m.group(1))
        return found.pop() if len(found) == 1 else None

    @staticmethod
    def _text_after(literal, length: int = 60) -> str:
        """The text that follows ``literal`` in its paragraph, code included."""
        text = ""
        siblings = literal.parent.children[literal.parent.index(literal) + 1:]
        for node in siblings:
            text += node.astext()
            if len(text) >= length:
                break
        return text

    @staticmethod
    def _context_literals(literal) -> list:
        """The code before ``literal`` in its paragraph, and in the cells above it in its table column."""
        before = []
        paragraph = literal.parent
        while paragraph is not None and not isinstance(paragraph, (nodes.paragraph, nodes.entry)):
            paragraph = paragraph.parent
        if paragraph is None:
            return before
        for other in paragraph.findall(nodes.literal):
            if other is literal:
                break
            before.append(other)
        entry = paragraph.parent if isinstance(paragraph.parent, nodes.entry) else paragraph
        if isinstance(entry, nodes.entry) and isinstance(entry.parent, nodes.row):
            column = entry.parent.index(entry)
            rows = [row for row in entry.parent.parent.parent.findall(nodes.row)]
            for row in rows[:rows.index(entry.parent)]:
                if column < len(row.children):
                    before.extend(row.children[column].findall(nodes.literal))
        return before

    @staticmethod
    def _parameters(literal) -> set[str]:
        """The parameter names of the function or class whose documentation holds ``literal``."""
        parent = literal.parent
        while parent is not None and not isinstance(parent, addnodes.desc_content):
            parent = parent.parent
        if parent is None:
            return set()
        names = set()
        for signature in parent.parent.findall(addnodes.desc_signature):
            if signature.parent is not parent.parent:
                continue
            for parameter in signature.findall(addnodes.desc_parameter):
                for name in parameter.findall(addnodes.desc_sig_name):
                    names.add(name.astext())
                    break
        return names

    def _attribute_path(self, name: str, docname: str | None) -> str | None:
        """``self.store`` -> ``tfvp.Database.store``: a variable named after its class.

        ``self`` is the class the page explains. The link goes to the deepest part that is documented.
        """
        first, *rest = name.split(".")
        if not rest or not first.islower() or rest[0].startswith("rcsb_"):
            return None  # entry.rcsb_entry_info...: an RCSB field path, not tfvp's Entry
        if first == "self":
            classes = [key for key, (page, _) in getattr(self, "owners", {}).items()
                       if page == docname and self.objects.get(key) and self.objects[key].objtype == "class"]
        else:
            classes = [full for full, entry in self.objects.items()
                       if entry.objtype == "class" and full.rsplit(".", 1)[-1].lower() == first]
        if len(classes) != 1:
            return None
        found = classes[0]
        for part in rest:
            if found + "." + part not in self.objects:
                break
            found += "." + part
        return found

    def _owner_page(self, key: str) -> str | None:
        owner = getattr(self, "owners", {}).get(key)
        return owner[0] if owner else None

    def _related(self, text: str, literal) -> str | None:
        """The closest related object or page for code that names no object."""
        if text in PYTHON or (text[:1].isupper() and hasattr(builtins, text)):
            return "python:" + text  # True, None, ValueError
        words = [w for w in re.split(r"[^A-Za-z0-9]+", text.lower()) if w]
        best = None
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                name = "_".join(words[i:j])
                if name in STEPS and (best is None or len(name) > len(best)):
                    best = name
        if best:
            return STEPS[best]
        if text in METRICS:
            return STEPS[METRICS[text]]
        for metric in METRICS:
            if text.endswith("." + metric) and text.split(".")[0] in STEPS:
                return STEPS[text.split(".")[0]]
        for pattern, target in FALLBACKS:
            if m := re.search(pattern, text):
                return target.format(m.group(0)) if target.startswith("inv:") else target
        return None

    # -- where the link goes ----------------------------------------------------------------------

    def _owners(self) -> dict[str, tuple[str, str]]:
        """Object -> (page, section) of the guide page that explains it."""
        if getattr(self.env, "_autolink_owners", None) is not None:
            return self.env._autolink_owners
        owners, wildcards, main = {}, [], {}
        for docname, title in self.env.titles.items():
            if docname.startswith("api/"):
                continue
            for literal in title.findall(nodes.literal):
                key = self._resolve(literal.astext().strip())
                if key:
                    owners.setdefault(key, (docname, ""))
                    main.setdefault(docname, key)
            for item in self._owned(docname):
                key, _, section = item.partition("#")
                if key.endswith(".*"):
                    wildcards.append((key[:-1], docname, section))
                else:
                    owners[key] = (docname, section)
                    main.setdefault(docname, key)
        for prefix, docname, section in wildcards:
            for full in self.objects:
                if full.startswith(prefix):
                    owners.setdefault(full, (docname, section))
        self.env._autolink_owners = owners
        self.env._autolink_main = main
        return owners

    def _owned(self, docname: str) -> list[str]:
        value = self.env.metadata.get(docname, {}).get("owns", [])
        if isinstance(value, str):
            value = re.findall(r"[\w.*#-]+", value)
        return list(value)

    def _uri(self, key: str, docname: str, in_api: bool) -> tuple[str, str] | None:
        builder = self.app.builder
        if key.startswith("doc:"):
            page, _, section = key[4:].partition("#")
            return builder.get_relative_uri(docname, page) + ("#" + section if section else ""), page
        if key.startswith("url:"):
            return key[4:], key[4:]
        if key.startswith(("python:", "inv:")):
            name = key.partition(":")[2]
            ref = addnodes.pending_xref("", refdomain="py", reftype="obj", reftarget=name, refexplicit=False)
            found = missing_reference(self.app, self.env, ref, nodes.literal(name, name))
            return (found["refuri"], name) if found is not None else None
        owner = self.owners.get(key)
        if owner and owner[0] != docname and not in_api:
            page, section = owner
            return builder.get_relative_uri(docname, page) + ("#" + section if section else ""), page
        api = "tfvp.Database" if key.startswith("arg:") else key
        entry = self.objects.get(api)
        if entry is None:
            return None
        return builder.get_relative_uri(docname, entry.docname) + "#" + entry.node_id, api

    def _nearest(self, literal, literals, resolved):
        """The link of the nearest linked code in the same section."""
        section = self._section(literal)
        index = literals.index(literal)
        best = None
        for other_index, other in enumerate(literals):
            if (id(other) in resolved and self._section(other) is section
                    and resolved[id(other)][1] not in ("api/index", TABLE_PAGE[4:])):
                distance = abs(other_index - index)
                if best is None or distance < best[0]:
                    best = (distance, resolved[id(other)])
        return best[1] if best else None

    @staticmethod
    def _section(node):
        parent = node.parent
        while parent is not None and not isinstance(parent, nodes.section):
            parent = parent.parent
        return parent

    def _page_object(self, docname: str):
        """The API link of the object the page explains: its title's, or the first in its front matter."""
        key = self.env._autolink_main.get(docname)
        return self._uri(key, docname, True) if key else None

    @staticmethod
    def _inside_link(node) -> bool:
        parent = node.parent
        while parent is not None:
            if isinstance(parent, (nodes.reference, addnodes.pending_xref, addnodes.desc_signature,
                                   nodes.literal_block)):
                return True
            parent = parent.parent
        return False


TABLE_PAGE = "doc:database/database_path"
REPORT = {"nearest": set(), "unlinked": set()}  # code linked by the last fallbacks, to review


def write_report(app, exception) -> None:
    if exception is not None or not hasattr(app.builder, "get_relative_uri"):
        return
    lines = ["Code linked to what its page explains, or to the nearest linked code in its section (review these):"]
    lines += [f"  {doc}: {text}" for doc, text in sorted(REPORT["nearest"])]
    lines += ["", "Code left unlinked:"]
    lines += [f"  {doc}: {text}" for doc, text in sorted(REPORT["unlinked"])]
    (Path(app.outdir) / "autolink_report.txt").write_text("\n".join(lines) + "\n")


def reset(app, env, docnames) -> None:
    env._autolink_owners = None  # front matter or titles may have changed


def setup(app):
    app.add_post_transform(AutolinkCode)
    app.connect("env-before-read-docs", reset)
    app.connect("build-finished", write_report)
    return {"parallel_read_safe": True, "parallel_write_safe": False}
