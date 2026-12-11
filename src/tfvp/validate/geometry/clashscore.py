"""MolProbity all-atom clashscore validation for one model.

Follows the defaults of the ``phenix.clashscore`` / ``phenix.molprobity``
releases that produced the original Task Force results (cctbx 2021):
existing hydrogens are discarded and rebuilt, histidine protonation states
are optimised, and Asn/Gln/His side chains are not flipped (legacy
``reduce -oh -his -flip -keep -allalt -pen9999``). Current cctbx uses
Reduce2/Probe2 instead of the legacy programs; see
docs/source/validation/differences.md and each step page for how the numbers compare.
"""

import contextlib
import io
from pathlib import Path

from tfvp.validate.base import Entry, chem_data_missing, Metric, ValidationStep, _all_atom_input



def reduce2_probe_parameters():
    """Reduce2's current default scoring for hydrogen optimisation.

    Returns:
        The ``probe`` scope of Reduce2's default parameters.

    mmtbx.reduce.Optimizers._philLike (a test helper) still has the pre-2025
    weights (bump 10, H-bond 4) with a 0.25 A probe radius, a combination
    Reduce2 notes breaks hydrogen bonds (cctbx issue #1072). Reduce2's own
    defaults (bump 100, H-bond 40) reproduced the legacy clashscores better.
    """
    from libtbx.phil import parse
    from mmtbx.programs.reduce2 import Program

    return parse(Program.master_phil_str).extract().probe


def add_hydrogens(model, *, do_flips=False, nuclear=False, with_report=False, preference_magnitude=1.0,
                  unknown=None):
    """Rebuild hydrogens as the legacy clashscore did, using Reduce2.

    clashscore2's own hydrogen addition creates no flip movers unless flips
    are allowed, so every histidine keeps both HD1 and HE2. Here flip movers
    are always created; without ``do_flips`` they are held in place, which
    still lets Reduce2 choose each histidine's protonation state.

    Args:
        model: mmtbx model manager; its hydrogens are replaced.
        do_flips: Allow Asn/Gln/His flips (legacy ``reduce -BUILD``/``-flip``).
        nuclear: Use nuclear instead of electron-cloud X-H distances.
        with_report: Also return Reduce2's optimiser report.
        preference_magnitude: Scale of Reduce2's preference energies. At the
            default 1, a histidine often keeps both HD1 and HE2 (that form
            is penalised by only 0.05); 9999, Reduce2's documented ``-noflip``
            setting, gives the single forms legacy reduce chose but also locks
            rotatable groups such as Lys NH3.
        unknown: A list to collect the residues cctbx's restraint library does
            not know (such as ligands with five-character codes, which cctbx
            2025.11's ``chem_data`` lacks); they get no hydrogens and are
            left out of the returned model, because Probe2 has no radii for
            them. ``None``: keep them, without hydrogens.

    Returns:
        The re-processed model with hydrogens, or ``(model, report)`` when
        ``with_report`` is true.
    """
    from mmtbx.hydrogens.reduce_hydrogen import place_hydrogens
    from mmtbx.model import manager as model_manager
    from mmtbx.reduce import Optimizers

    with contextlib.redirect_stdout(io.StringIO()):
        placer = place_hydrogens(
            model=model,
            use_neutron_distances=nuclear,
            n_terminal_charge="residue_one",
            exclude_water=True,
            stop_for_unknowns=False,
            keep_existing_H=False,
        )
        placer.run()
        model = placer.get_model()
        missing = sorted(set(placer.no_H_placed_mlq))
        if missing and unknown is not None:
            unknown.extend(missing)
            model = _without_residues(model, missing)
        optimizer = None
        # Without any hydrogen (CA-only models) there is nothing to optimise, and
        # Reduce2's riding-H manager would be None.
        if model.get_hierarchy().atoms().extract_element().strip().count("H") > 0:
            saved_find = Optimizers._FindFlipState
            Optimizers._FindFlipState = _find_flip_state  # cctbx 2025.11 bug for multi-model files
            try:
                optimizer = Optimizers.Optimizer(
                    reduce2_probe_parameters(),
                    True,
                    model,
                    modelIndex=None,
                    flipStates="" if do_flips else _unflipped_states(model),
                    preferenceMagnitude=preference_magnitude,
                    fillAtomDump=False,
                )
            finally:
                Optimizers._FindFlipState = saved_find
    # Re-process without restraints, as clashscore2 does after optimising.
    params = model_manager.get_default_pdb_interpretation_params()
    interpretation = params.pdb_interpretation
    interpretation.allow_polymer_cross_special_position = True
    interpretation.clash_guard.nonbonded_distance_threshold = None
    interpretation.use_neutron_distances = nuclear
    interpretation.proceed_with_excessive_length_bonds = True
    interpretation.disable_uc_volume_vs_n_atoms_check = True
    interpretation.flip_symmetric_amino_acids = False

    def process(model):
        model.get_hierarchy().sort_atoms_in_place()
        model.get_hierarchy().atoms().reset_serial()
        # Ligands missing from the restraint library get no hydrogens (as with
        # clashscore2's own hydrogen addition) but stay in the model for Probe2.
        model.set_stop_for_unknowns(False)
        model.process(make_restraints=False, pdb_interpretation_params=params)
        return model

    model = process(model)
    if unknown is not None:
        # Residues whose atom names do not match their library entry (1mag: the
        # ethanolamine's atom "C" is "CB" in the library) leave atoms without a
        # type, for which Probe2 has no radius and stops. Leave them out too,
        # with the same test Probe2's Helpers use to give an atom its radius.
        untyped = sorted({atom.parent().resname.strip() for atom in model.get_hierarchy().atoms()
                          if model.get_specific_h_bond_type(atom.i_seq) not in ("A", "B", "D", "N", "H")})
        if untyped:
            unknown.extend(name for name in untyped if name not in unknown)
            model = process(_without_residues(model, untyped))
    report = optimizer.getInfo() if optimizer is not None else ""
    return (model, report) if with_report else model


def _without_residues(model, names):
    """The model without the residues of these names."""
    # Reduce2's hydrogen placement can leave a riding-H manager that no longer
    # matches the model's atoms (6lu7, with a covalently linked unknown ligand:
    # 4863 vs 4859 atoms); select() would then fail with "atom_selection array
    # too short". Reduce2's Optimizer sets up a new manager.
    model.unset_riding_h_manager()
    return model.select(model.selection("not ({})".format(" or ".join(f"resname {name}" for name in names))))


def _find_flip_state(atom, flip_states):
    """Which held flip state applies to an atom, ignoring the model number.

    cctbx 2025.11's ``Optimizers._FindFlipState`` compares the model ID (a
    string such as ``'   1'``) with an integer, so in files with several
    models (NMR) no held state ever matches and Asn/Gln/His are flipped
    although flips are off. Here the states of the first model apply to every
    model, and chain IDs compare case-insensitively (Reduce2's parser
    upper-cases them; chains ``A`` and ``a`` then share their held states,
    which only keeps both unflipped).
    """
    group = atom.parent()
    residue = group.parent()
    chain = residue.parent()
    for state in flip_states:
        if (chain.id.strip().upper() == str(state.chain).strip().upper() and residue.resseq_as_int() == state.resId
                and residue.icode.strip() == str(state.iCode).strip()
                and (group.altloc.strip() == "" or str(state.altId).strip() in (".", "")
                     or group.altloc.strip().lower() == str(state.altId).strip().lower())):
            return state
    return None


def _unflipped_states(model) -> str:
    """Reduce2 ``flipStates`` that hold every Asn/Gln/His in its deposited orientation.

    This is the exact equivalent of legacy ``reduce -NOFLIP``/``-pen9999``:
    Reduce2 then creates placement-only movers, which still choose each
    histidine's protonation state but never flip. The alternatives are both
    wrong: ``non_flip_preference=9999`` also blocks the protonation choice
    (every His keeps HD1 and HE2), and ``preference_magnitude=9999`` (Reduce2's
    documented ``-noflip`` mapping) also locks rotatable groups such as Lys NH3.
    """
    states = []
    for chain in model.get_hierarchy().models()[0].chains():
        for group in chain.residue_groups():
            for conformer in group.atom_groups():
                if conformer.resname in ("ASN", "GLN", "HIS"):
                    states.append("0 {} {} {} {}{} Unflipped".format(
                        conformer.altloc.strip() or ".", chain.id, conformer.resname,
                        group.resseq_as_int(), group.icode.strip()))
    return ",".join(states)


def decode_atom_string(atom_str, use_segids=False, model_id=""):
    """Read an atom label of Probe2's raw output, whatever the residue name's length.

    Probe2 writes ``chain(2) resseq(4) icode(1) resname atom(4) altloc(1)``
    with the residue name unpadded, so one-letter nucleotide names (``A``,
    ``U``) give labels two characters short of the 16 that cctbx 2025.11's
    ``clashscore2.decode_atom_string`` slices, and it fails with "string
    index out of range" on every structure with RNA or DNA. The fields are
    read here from both ends instead. (cctbx after 2025.11 parses Probe2's
    JSON output instead, but is not on PyPI.)
    """
    from mmtbx.validation.clashscore2 import atom_info

    fields = _LABELS.get(atom_str)
    if fields is not None:  # exact, whatever the length of the chain ID or residue number
        chain_id, resseq, icode, resname, name, altloc = fields
        return atom_info(model_id=model_id, chain_id=chain_id, resseq=resseq, icode=icode,
                         resname=resname, altloc=altloc, name=name)
    if use_segids and len(atom_str) != 16:
        from mmtbx.validation import clashscore2

        return _CCTBX_DECODE(atom_str, use_segids, model_id) if _CCTBX_DECODE else \
            clashscore2.decode_atom_string(atom_str, use_segids, model_id)
    rest = atom_str[7:]
    return atom_info(model_id=model_id, chain_id=atom_str[0:2], resseq=atom_str[2:6], icode=atom_str[6],
                     resname=rest[:-6].rjust(3), altloc=rest[-1], name=rest[-5:-1])


_CCTBX_DECODE = None
_LABELS: dict = {}


def _probe_label_table(hierarchy) -> dict:
    """Probe2's raw atom labels of a model, mapped to the atoms' fields.

    Probe2 pads the chain ID to at least 2 and the residue number to at least
    4 characters, so longer ones (chain ``AAA``, residue 10001) shift every
    later field and slicing the label puts the clash on a residue that does
    not exist; a label can even be ambiguous (a chain ending in a digit). The
    labels are therefore looked up in a table made from the model itself.
    """
    labels = {}
    for model in hierarchy.models():
        for chain in model.chains():
            for group in chain.residue_groups():
                resid = str(group.resseq_as_int())
                icode = group.icode or " "
                for conformer in group.atom_groups():
                    resname = conformer.resname.strip().upper()
                    for atom in conformer.atoms():
                        fields = (chain.id, resid.rjust(4), icode, resname.rjust(3), atom.name, conformer.altloc or " ")
                        for name in (atom.name, "{:<3s}".format(atom.name)):  # source and target formatting
                            labels.setdefault("{:>2s}{:>4s}{}{} {}{:1s}".format(
                                chain.id, resid, icode, resname, name, conformer.altloc), fields)
    return labels


@contextlib.contextmanager
def _probe_labels_fixed(hierarchy=None):
    """Use ``decode_atom_string`` in cctbx's clashscore2 while a clashscore runs."""
    global _CCTBX_DECODE
    from mmtbx.validation import clashscore2

    original = clashscore2.decode_atom_string
    _CCTBX_DECODE = original
    _LABELS.clear()
    if hierarchy is not None:
        _LABELS.update(_probe_label_table(hierarchy))
    clashscore2.decode_atom_string = decode_atom_string
    try:
        yield
    finally:
        clashscore2.decode_atom_string = original
        _LABELS.clear()


def run_clashscore(
    data_manager,
    *,
    keep_hydrogens=False,
    do_flips=False,
    nuclear=False,
    fast=False,
    condensed_probe=True,
    unknown=None,
):
    """Probe2 clashscore with phenix.clashscore's hydrogen handling.

    Args:
        data_manager: ``iotbx.data_manager.DataManager`` holding the model.
        keep_hydrogens: Keep hydrogens already in the model instead of
            rebuilding them (only if it has any).
        do_flips: Allow Asn/Gln/His flips while adding hydrogens.
        nuclear: Use nuclear instead of electron-cloud X-H distances.
        fast: Only compute the score, not the clash list.
        condensed_probe: Use Probe2's condensed output.
        unknown: A list to collect the residue names left out because cctbx's
            restraint library does not know them (see ``add_hydrogens``).

    Returns:
        A ``mmtbx.validation.clashscore2.clashscore2`` result.
    """
    from iotbx.data_manager import DataManager
    from mmtbx.validation.clashscore2 import clashscore2

    model = data_manager.get_model()
    has_hydrogens = model.get_hierarchy().atoms().extract_element().strip().count("H") > 0
    unknown = [] if unknown is None else unknown
    if not (keep_hydrogens and has_hydrogens):
        data_manager = DataManager()
        data_manager.add_model("hydrogenated", add_hydrogens(model, do_flips=do_flips, nuclear=nuclear,
                                                             unknown=unknown))
    with _probe_labels_fixed(data_manager.get_model().get_hierarchy()):
        result = clashscore2(
            probe_parameters=reduce2_probe_parameters(),
            data_manager=data_manager,
            keep_hydrogens=True,  # hydrogens are already in place
            nuclear=nuclear,
            fast=fast,
            condensed_probe=condensed_probe,
        )
    return result


class ClashscoreStep(ValidationStep):
    """Calculate the all-atom clashscore and save its text report.

    Options: ``keep_hydrogens`` (default False: rebuild hydrogens),
    ``do_flips`` (default False: no Asn/Gln/His flips), ``nuclear``, ``fast``.
    """

    name = "clashscore"

    def check_input(self, entry: Entry):
        return _all_atom_input(entry)

    @classmethod

    def missing_requirements(cls) -> str | None:
        return chem_data_missing()
    metrics = {"clashscore": Metric("Clashscore", better="lower")}

    def output_dir(self, entry: Entry) -> Path:
        return entry.molprobity_dir

    def target(self, entry: Entry) -> Path:
        return entry.molprobity_dir / "clashscore.txt"

    def execute(self, entry: Entry):
        from iotbx.data_manager import DataManager

        data_manager = DataManager()
        data_manager.process_model_file(str(entry.model_path))
        self.unscored: list[str] = []
        result = run_clashscore(
            data_manager,
            keep_hydrogens=self.options.get("keep_hydrogens", False),
            do_flips=self.options.get("do_flips", False),
            nuclear=self.options.get("nuclear", False),
            fast=self.options.get("fast", False),
            unknown=self.unscored,
        )
        self.target(entry).write_text(self._format_report(result, entry.model_path) + "\n")
        entry.results[self.name] = result
        return result

    def summarize(self, entry: Entry, result) -> dict:
        summary = {
            "report": entry.rel(self.target(entry)),
            "clashscore": float(result.get_clashscore()),
        }
        if getattr(self, "unscored", None):
            summary["unscored_residues"] = self.unscored
        return summary

    def _format_report(self, result, model_path):
        """Text in the layout of the original ``phenix.clashscore`` output."""
        distances = "nuclear" if self.options.get("nuclear", False) else "electron cloud"
        lines = [f"Using {distances} x-H distances and vdW radii", "",
                 "Adding H/D atoms with Reduce2...", "", "Bad Clashes >= 0.4 Angstrom:"]
        lines.extend(clash.format_old() for clash in result.results)
        lines.append(f"clashscore = {result.get_clashscore():.2f}")
        if getattr(self, "unscored", None):
            lines.append("Left out (no restraints in cctbx's library, so no hydrogens): "
                         + ", ".join(self.unscored))
        return "\n".join(lines)
