"""Stand-ins shared by the tests: a fake RCSB, a fake downloader, small steps and attributes, models.

Nothing here touches the network. ``FakeRcsb`` answers searches and data
requests from dicts, ``FakeDownloader`` writes each URL as the file's
content (or a small mmCIF, ``ModelDownloader``), and the steps and
attributes are minimal examples of the documented extension points.
"""

import math
from pathlib import Path

import gemmi

from tfvp import Database
from tfvp.download.downloader import NotAvailable
from tfvp.search.base import Attribute
from tfvp.search.fasta_match import FastaMatch
from tfvp.search.rcsb_attribute import RcsbAttribute
from tfvp.search.runner import MemoryCache
from tfvp.validate.base import Metric, Validator, status_text
from tfvp.validate.runner import EntryData

#: The search node of the test query ``q`` (any query: the fake RCSB ignores it).
QUERY = {"type": "terminal", "service": "text",
         "parameters": {"attribute": "rcsb_entity_source_organism.taxonomy_lineage.id",
                        "operator": "exact_match", "value": "2697049"}}

ATTRIBUTE_PATHS = {"rcsb_entity_source_organism.ncbi_scientific_name": "organism",
                   "entry.rcsb_primary_citation.journal_abbrev": "journal",
                   "rcsb_primary_citation.journal_abbrev": "journal",
                   "rcsb_polymer_entity.pdbx_description": "protein",
                   "struct.title": "title"}

#: A definition without attributes, with folders ``{query}/{entry}``.
PLAIN = dict(attributes=[], layout="{query}/{entry}")

#: The file types most tests download.
FILES = ["cif", "pdb"]

#: Run options of most validation runs: the ``fake`` step, no READMEs.
VALIDATE = dict(steps=["fake"], readme=False)


class FakeRcsb:
    """RCSB without network: ``add(entry_id, release, ...)`` makes an entry with one protein entity; searches filter by date."""
    def __init__(self):
        self.entry_data, self.entity_data, self.replacements, self.searches = {}, {}, {}, []
        self.alignments, self.values, self.requests = {}, {}, []

    def add(self, entry_id, release, revision=None, version="1.0", method="X-RAY DIFFRACTION", description=None):
        self.entry_data[entry_id] = dict(id=entry_id, title="t", method=method, resolution=2.0,
                                         release_date=release, revision_date=revision or release, version=version,
                                         emdb_ids=[], has_experimental_data=1)
        self.entity_data[f"{entry_id}_1"] = dict(polymer_type="Protein", sequence="AAA")
        if description:
            self.values[("rcsb_polymer_entity.pdbx_description", f"{entry_id}_1")] = [description]

    def search(self, node, start, end):
        self.searches.append((start, end))

        def inside(day):
            return (start is None or day >= start) and day <= end

        return [k for k in self.entity_data
                if inside(self.entry_data[k.rsplit("_", 1)[0]]["release_date"])
                or inside(self.entry_data[k.rsplit("_", 1)[0]]["revision_date"])]

    def entries(self, ids):
        rows = []
        for i in ids:
            if i not in self.entry_data:  # like RCSB: unknown IDs are left out
                continue
            row = dict(self.entry_data[i])
            row["deposited"] = {name: row.pop(name, None) for name in ("resolution", "r_work", "r_free")}
            row["entity_ids"] = sorted(k for k in self.entity_data if k.rsplit("_", 1)[0] == i)
            rows.append(row)
        return rows, {o: n for o, n in self.replacements.items() if n in ids}

    def polymers(self, ids):
        return {i: dict(self.entity_data[i]) for i in ids if i in self.entity_data}

    def attributes(self, level, ids, paths):
        self.requests.append((level, sorted(ids)))
        return {i: {name: self.values.get((path, i), [f"{ATTRIBUTE_PATHS[path]} of {i[:4]}"])
                    for name, path in paths.items()} for i in ids}

    def uniprot_alignments(self, ids):
        return {i: self.alignments[i] for i in ids if i in self.alignments}


class FakeDownloader:
    """A downloader that writes each URL as the file's content; ``missing`` files give 404, ``fail`` files an error."""
    def __init__(self):
        self.calls, self.missing, self.fail = [], set(), set()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def get(self, url, dest, gunzip):
        self.calls.append(url)
        name = url.rsplit("/", 1)[-1].removesuffix(".gz")
        if name in self.missing:
            raise NotAvailable(url)
        if name in self.fail:
            raise RuntimeError("connection reset")
        dest.write_text(url)
        return len(url)


class FakeValidator(Validator):
    """A minimal validation step (``fake``): records its calls and reports ``value`` 42 and its half."""
    name = "fake"
    version = 1
    metrics = {"value": Metric("A number", better="higher"), "half": Metric("Half", extract=lambda r: r["value"] / 2)}
    calls: list = []

    def run(self, entry_id: str, cif_path: Path) -> dict:
        type(self).calls.append(entry_id)
        return {"value": 42}


class NeedsPdb(FakeValidator):
    """Like the X-ray steps: needs a file type that may not have been downloaded."""

    name = "needs_pdb"
    metrics = {}
    calls: list = []

    def run(self, entry_id: str, cif_path: Path, pdb_path: Path) -> dict:
        type(self).calls.append(entry_id)
        return {"value": 42}


class Shout(Attribute):
    """A computed attribute defined at module level, so it can be rebuilt."""

    name = "shout"

    calls = 0

    def __init__(self, suffix=""):
        self.suffix = suffix

    def settings(self):
        return {"suffix": self.suffix}

    def compute(self, description: list) -> list:
        Shout.calls += 1
        return [(" ".join(v) if isinstance(v, list) else v or "").upper() + self.suffix for v in description]

class _Attributes:
    """A list of attributes made on first use, for ``[*DESCRIPTION, ...]``.

    Lazy: the docs build imports this module without rcsb-api, where making
    an RcsbAttribute fails.
    """

    def __init__(self, make):
        self._make, self._made = make, None

    def _items(self):
        if self._made is None:
            self._made = self._make()
        return self._made

    def __getitem__(self, key):
        return self._items()[key]

    def __iter__(self):
        return iter(self._items())

    def __len__(self):
        return len(self._items())

    def __repr__(self):
        return "[RcsbAttribute('description', 'rcsb_polymer_entity.pdbx_description')]"


#: ``[RcsbAttribute("description", ...)]``, the entities' descriptions.
DESCRIPTION = _Attributes(lambda: [RcsbAttribute("description", "rcsb_polymer_entity.pdbx_description")])


def reopen(root, rcsb):
    """``Database.open`` of the test database with the fake RCSB."""
    return Database.open(root / "db.sqlite", rcsb=lambda: rcsb)


class Journals(Attribute):
    """An entry-level attribute that reads an entity attribute, an entry attribute and an entry column."""

    name = "summary"
    level = "entry"
    seen: dict = {}

    def compute(self, id: list, description: list, journal: list, title: list) -> list:
        Journals.seen = {"id": id, "description": description, "journal": journal, "title": title}
        return [f"{len(d)} in {j}" for d, j in zip(description, journal)]


class CustomValidator(Validator):
    """Not registered anywhere: passed to the run as a class."""

    name = "custom"
    metrics = {"value": Metric("Another number")}

    def run(self, cif_path: Path) -> dict:
        return {"value": 7}


class NeedsTool(FakeValidator):
    """A step whose tool is not installed (``missing_requirements`` says so)."""
    name = "needs_tool"

    @classmethod
    def missing_requirements(cls):
        return "the tool is not installed; install it with X"


class Antibody(Attribute):
    """A category of your own, as in the docs: reads the description attribute."""

    name = "kind"
    level = "entity"

    def compute(self, description: list) -> list:
        return ["antibody" if "Fab" in (d or "") else "other" for d in description]

POLYPROTEIN = ("MKTAYIAKQRQISFVKSHFSRQ" * 3 + "GSWNEVLKEALAKHPDGTLLSVEN" * 3 + "DDLTPRWYCQLLVAERNHGKEFTA" * 3
               + "PQRSTVWYACDEFGHIKLMNPQRS" * 5)

RECEPTOR = "MSSSSWLLLSLVAVTAAQSTIEEQAKTFLDKFNHEAEDLFYQSSLASWNYNTNITEENVQNMNNAGDKWSAFLKEQSTLAQMYPLQEIQNLTVKLQLQ"


def uniprot_entries():
    """Two UniProt entries: a polyprotein P1 with products nsp1-nsp4 and a receptor Q1."""
    from tfvp.search.uniprot_match import Product, Reference

    return [Reference("P1", "Polyprotein", POLYPROTEIN, (
                Product("Polyprotein", 1, 336), Product("nsp1", 1, 66), Product("nsp2", 67, 138),
                Product("nsp3", 139, 216), Product("nsp4", 217, 336))),
            Reference("Q1", "Receptor", RECEPTOR, (Product("Receptor", 18, 100), Product("Processed receptor", 18, 80)))]


#: The attribute cache in a dict (what attributes get without a database).
FakeCache = MemoryCache


def validated_database(setup):
    """Two entries (X-ray and EM), searched, downloaded and validated with ``fake``."""
    make, rcsb, _, root = setup
    rcsb.add("1abc", "2026-01-10")
    rcsb.add("2def", "2026-01-11", method="ELECTRON MICROSCOPY")
    rcsb.entry_data["1abc"].update(r_work=0.19, r_free=0.24)
    db = make(attributes=[RcsbAttribute("protein", "rcsb_polymer_entity.pdbx_description")],
                   layout="{protein}/{query}/{entry}")
    db.update(start="beginning", end="2026-01-31", file_types=FILES)
    db.validate(**VALIDATE)
    return db, root


class Flaky(FakeValidator):
    """The ``fake`` step, failing while ``Flaky.fail`` is set."""
    name = "fake"
    fail = False
    def run(self, entry_id: str, cif_path: Path) -> dict:
        if type(self).fail:
            raise RuntimeError("boom")
        return {"value": 42}

REFERENCE = "ACDEFGHIKLMNPQRSTVWY"

MUTANT = "ACDEYGHIKLMNPQRSTVWY"  # F5Y

DESCRIPTION_PATH = "rcsb_polymer_entity.pdbx_description"

GLYCOPROTEIN = "MKNVTLLAGSNPSDEQRKWY"  # sequon N3 (NVTL); N11 is followed by P, so not a sequon


def mmcif(entry: str, entities: list[tuple[str, dict]], shift: float = 0.0, glycans=()) -> str:
    """A minimal mmCIF: per entity its sequence and ``{chain: modelled residue numbers}``, Cα atoms only.

    ``glycans``: ``(chain, residue number)`` of asparagines (of the first entity) with a NAG attached.
    """
    lines = [f"data_{entry}", "loop_", "_entity.id", "_entity.type"]
    lines += [f"{i} polymer" for i in range(1, len(entities) + 1)] + [f"{len(entities) + 1} non-polymer"]
    lines += ["loop_", "_entity_poly.entity_id", "_entity_poly.type"]
    lines += [f"{i} polypeptide(L)" for i in range(1, len(entities) + 1)]
    lines += ["loop_", "_entity_poly_seq.entity_id", "_entity_poly_seq.num", "_entity_poly_seq.mon_id"]
    for i, (sequence, _) in enumerate(entities, 1):
        lines += [f"{i} {n} {gemmi.expand_one_letter(c, gemmi.ResidueKind.AA)}" for n, c in enumerate(sequence, 1)]
    lines += ["loop_"] + [f"_atom_site.{k}" for k in (
        "group_PDB", "id", "type_symbol", "label_atom_id", "label_comp_id", "label_asym_id", "label_entity_id",
        "label_seq_id", "label_alt_id", "pdbx_PDB_ins_code", "occupancy", "B_iso_or_equiv", "Cartn_x", "Cartn_y",
        "Cartn_z", "auth_seq_id", "auth_asym_id", "pdbx_PDB_model_num")]
    serial = 0
    for i, (sequence, chains) in enumerate(entities, 1):
        for chain, numbers in chains.items():
            for n in numbers:
                serial += 1
                x, y, z = 2.3 * math.cos(n * 1.745), 2.3 * math.sin(n * 1.745), 1.5 * n + (shift if n % 2 else 0)
                name = gemmi.expand_one_letter(sequence[n - 1], gemmi.ResidueKind.AA)
                lines.append(f"ATOM {serial} C CA {name} {chain} {i} {n} . ? 1.0 20.0 {x:.3f} {y:.3f} {z:.3f} "
                             f"{n} {chain} 1")
    sugar = len(entities) + 1
    for k, (chain, n) in enumerate(glycans):
        lines.append(f"HETATM {serial + k + 1} C C1 NAG G{k} {sugar} . . ? 1.0 20.0 0.000 0.000 {1.5 * n:.3f} "
                     f"{900 + k} {chain} 1")
    if glycans:
        lines += ["loop_"] + [f"_struct_conn.{k}" for k in (
            "id", "conn_type_id", "ptnr1_label_asym_id", "ptnr1_label_comp_id", "ptnr1_label_seq_id",
            "ptnr1_label_atom_id", "ptnr1_auth_asym_id", "ptnr1_auth_seq_id", "ptnr2_label_asym_id",
            "ptnr2_label_comp_id", "ptnr2_label_seq_id", "ptnr2_label_atom_id", "ptnr2_auth_asym_id",
            "ptnr2_auth_seq_id")]
        lines += [f"covale{k} covale {chain} ASN {n} ND2 {chain} {n} G{k} NAG . C1 {chain} {900 + k}"
                  for k, (chain, n) in enumerate(glycans)]
    return "\n".join(lines) + "\n"


class ModelDownloader(FakeDownloader):
    """Writes a model for each .cif: ``models[entry] = (entities, shift)``."""

    def __init__(self, models):
        super().__init__()
        self.models = models

    async def get(self, url, dest, gunzip):
        name = url.rsplit("/", 1)[-1].removesuffix(".gz")
        if not name.endswith(".cif"):
            return await super().get(url, dest, gunzip)
        self.calls.append(url)
        entry = name.removesuffix(".cif")
        entities, shift, *glycans = self.models[entry]
        dest.write_text(mmcif(entry, entities, shift, glycans[0] if glycans else ()))
        return dest.stat().st_size


def database(setup, models, descriptions, layout="{query}/{protein}/{entry}", attributes=()):  # noqa: F811
    """A database over the given models (``{entry: (entities, shift[, glycans])}``), searched and downloaded."""
    from tfvp import Database

    make, rcsb, _, root = setup
    for entry, description in descriptions.items():
        rcsb.add(entry, "2026-01-07", description=description)
    downloader = ModelDownloader(models)
    db = Database(root / "db.sqlite", data_root=root, queries={"q": {"query": {"type": "terminal", "service": "text"}}},
                  attributes=list(attributes) or [RcsbAttribute("protein", DESCRIPTION_PATH)], layout=layout,
                  rcsb=lambda: rcsb, downloader=lambda connections: downloader)
    db.update(start="beginning", end="2026-01-31", file_types=["cif"])
    return db, root


def fasta_match(tmp_path, monkeypatch, hits):
    """A FastaMatch over a small FASTA file, whose RCSB sequence search answers from ``hits``."""
    fasta = tmp_path / "ref.fasta"
    fasta.write_text(f">sp|P1|SPIKE Spike OS=Virus\n{REFERENCE}\n>sp|P2|SPIKE2 Spike OS=Virus\n{'W' * 20}\n"
                     f">sp|P3|NUC Nucleoprotein OS=Virus\n{'K' * 30}\n")
    monkeypatch.setattr(FastaMatch, "_search", lambda self, sequence, ids: set(hits.get(sequence, ())) & set(ids))
    return FastaMatch([fasta])


def _d(text):
    """A one-element tuple of the date ``text`` (to build expected rows)."""
    from datetime import date

    return (date.fromisoformat(text),)


class FakeLinks:
    """Link checker that accepts only the URLs it was given."""

    def __init__(self, existing=()):
        self.existing = set(existing)
        self.checked = []

    def exists(self, url, probe=None):
        self.checked.append(probe or url)
        return (probe or url) in self.existing


class Score(Validator):
    """A step that reports ``value`` (or raises when ``fail``)."""
    name = "score"

    def __init__(self, value=None, fail=False, **kw):
        super().__init__(**kw)
        self.value, self.fail = value, fail

    def run(self, entry_id: str) -> dict:
        if self.fail:
            raise RuntimeError("boom")
        return {"value": self.value}


class EmOnly(Validator):
    """A step that applies to cryo-EM entries only: it needs a map."""
    name = "em_only"

    def run(self, em_map_path: Path) -> dict:
        return {}


def make_entry(tmp_path: Path) -> EntryData:
    """An X-ray entry folder ``pdb/some_protein/SARS-CoV-2/1abc`` with an empty model."""
    path = tmp_path / "pdb" / "some_protein" / "SARS-CoV-2" / "1abc"
    path.mkdir(parents=True)
    (path / "1abc.pdb").write_text("")
    return EntryData.from_folder("1abc", path, "X-RAY DIFFRACTION")


def rows(table) -> list[tuple]:
    """A DataFrame's rows as tuples of plain values: ``None`` for missing, ``date`` for dates."""
    import pandas as pd

    from tfvp.database.frames import plain

    def cell(value):
        return value.date() if isinstance(value, pd.Timestamp) else plain(value)

    return [tuple(cell(v) for v in r) for r in table.itertuples(index=False, name=None)]


def row(table, i: int = 0, named: bool = False):
    """Row ``i`` of a DataFrame as a tuple of plain values, or a dict with ``named``."""
    values = rows(table)[i]
    return dict(zip(table.columns, values, strict=True)) if named else values


def run_and_record(step: Validator, data: EntryData) -> str:
    """Run a step on an entry as the database does, store its outcome in the summary, and return its status."""
    from tfvp.validate.base import write_summary
    from tfvp.validate.runner import validate_step

    outcome = validate_step(step, data)
    status, result = status_text(outcome), outcome["result"]
    write_summary(data.entry_dir, {step.name: {"status": status, "data": result, "version": step.version}})
    return status


def record(data: EntryData, step: str, result: dict, status: str = "done") -> None:
    """Store a step's outcome in an entry's summary, as if it had run."""
    from tfvp.validate.base import write_summary

    write_summary(data.entry_dir, {step: {"status": status, "data": result}})


def readme_entry(data: EntryData):
    """The README's view of an entry."""
    from tfvp.validate.readme import ReadmeEntry

    return ReadmeEntry(data.entry_id, data.entry_dir, data.method)


class WhichProcess(Validator):
    """Reports the process it ran in, to see which steps ran in worker processes."""
    name = "which_process"

    def run(self, entry_id: str, cif_path: Path) -> dict:
        import os

        return {"pid": os.getpid()}


class _Timed(Validator):
    """Sleeps ``seconds`` and reports when it ran, in which process and thread (for the task pool tests)."""
    seconds = 0.4

    def timed(self) -> dict:
        import os
        import threading
        import time

        start = time.time()
        time.sleep(self.seconds)
        return {"start": start, "end": time.time(), "pid": os.getpid(), "thread": threading.get_ident()}


class SlowA(_Timed):
    name = "slow_a"
    seconds = 1.0  # long enough to overlap however long the worker processes take to start

    def run(self, cif_path: Path) -> dict:
        return self.timed()


class SlowB(_Timed):
    name = "slow_b"
    seconds = 1.0

    def run(self, cif_path: Path) -> dict:
        return self.timed()


class AfterBoth(_Timed):
    """Reads the results of slow_a and slow_b, so runs after both."""
    name = "after_both"
    seconds = 0.0

    def run(self, slow_a: dict, slow_b: dict) -> dict:
        return self.timed()


class InContainer(_Timed):
    """Like auspex and haruspex: uses a container (``service``), so runs in a thread of the main process."""
    name = "in_container"
    seconds = 1.0
    service = "a container"

    def run(self, cif_path: Path) -> dict:
        return self.timed()


class SharedFolderA(_Timed):
    """Writes validation/shared/, as the geometry steps share validation/molprobity/."""
    name = "shared_a"
    folder = "shared"

    def run(self, out_dir: Path) -> dict:
        return self.timed()


class SharedFolderB(SharedFolderA):
    name = "shared_b"


class ComparesA(_Timed):
    """Takes ``db``, as sequence and rmsd do: runs after the entry's other steps, in the main process."""
    name = "compares_a"
    seconds = 0.0

    def run(self, db, slow_a: dict) -> dict:
        return self.timed()


class ComparesB(ComparesA):
    name = "compares_b"

    def run(self, db, cif_path: Path) -> dict:
        return self.timed()
