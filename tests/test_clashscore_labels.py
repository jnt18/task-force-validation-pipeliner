"""Probe2's atom labels, which tfvp reads instead of cctbx 2025.11's fixed-width parser.

Probe2 describes each atom of a clash as a label such as
``" A 622 GLY  C   "``. cctbx 2025.11 cuts these labels at fixed columns, which
breaks for some models. Needs the validate extra.

Failures guarded against:

- **Crashes on RNA and DNA:** one-letter nucleotide names make the label two
  characters short (32qc: "string index out of range").
- **Clashes on residues that do not exist:** chain IDs over two characters or
  residue numbers above 9999 shift every field (7oay, chains ``AAA``-``LLL``).
- **Changed results for ordinary proteins** through the workaround itself.
"""

import pytest

pytest.importorskip("mmtbx")

from tfvp.validate.phenix_replication.clashscore import decode_atom_string  # noqa: E402


def test_protein_labels_read_as_cctbx_reads_them():
    """Probe2 labels of protein atoms are read exactly as cctbx reads them.

    Protects against the RNA workaround changing results for proteins. Example:
    ``" A  49 LEU HD11B"`` is LEU, atom HD11, alternate conformation B."""
    atom = decode_atom_string(" A 622 GLY  C   ")
    assert (atom.chain_id, atom.resseq, atom.resname, atom.name, atom.altloc) == (" A", " 622", "GLY", " C  ", " ")
    atom = decode_atom_string(" A  49 LEU HD11B")
    assert (atom.resname, atom.name, atom.altloc) == ("LEU", "HD11", "B")


def test_one_letter_nucleotide_labels_are_read():
    # Probe2 writes the residue name unpadded: 14 characters for RNA, which cctbx 2025.11 fails on.
    """Probe2 labels of one-letter nucleotides are read, which cctbx 2025.11 fails on.

    Protects against clashscore and MolProbity failing on every structure with
    RNA or DNA ("string index out of range", 32qc). Example: the 14-character
    label ``" E   9 U  H2* "`` is residue U 9, atom H2*."""
    atom = decode_atom_string(" E   9 U  H2* ")
    assert (atom.chain_id, atom.resseq, atom.icode, atom.resname, atom.name, atom.altloc) == \
        (" E", "   9", " ", "  U", " H2*", " ")
    assert decode_atom_string(" E  12 A  O5' ").name == " O5'"


def test_labels_with_long_chain_ids_and_residue_numbers_are_looked_up():
    """Probe2 labels are matched to the model's atoms, whatever the length of chain IDs and numbers.

    Protects against clashes being put on residues that do not exist (7oay with
    chains ``AAA``…``LLL``), which emptied the multichart's clash row. Example:
    ``"AAA10106 ILE  CA  "`` is chain AAA, residue 10106."""
    import iotbx.pdb

    from tfvp.validate.phenix_replication import clashscore

    model = """data_x
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_entity_id
_atom_site.label_seq_id
_atom_site.auth_seq_id
_atom_site.auth_asym_id
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.pdbx_PDB_model_num
ATOM 1 C CA . ILE A 1 1 10106 AAA 0.0 0.0 0.0 1.0 10.0 1
"""
    hierarchy = iotbx.pdb.input(source_info=None, lines=model.splitlines()).construct_hierarchy()
    with clashscore._probe_labels_fixed(hierarchy):
        atom = clashscore.decode_atom_string("AAA10106 ILE  CA  ")
    assert (atom.chain_id, atom.resseq.strip(), atom.resname.strip(), atom.name.strip()) == ("AAA", "10106", "ILE", "CA")
