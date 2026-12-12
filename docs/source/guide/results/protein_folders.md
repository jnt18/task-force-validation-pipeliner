---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.Database.write_protein_folders
---

# Protein folders

The task force described each protein's folder (`pdb/<protein>`) with a
README, the reference sequences, NCBI's proteome information and NetNGlyc's
predicted glycosylation sites. `tfvp` writes the same kind of description
from the database:

```python
db.write_protein_folders()        # every folder the layout names after "protein"
db.write_protein_folders(by="gene", folders=["pdb/HA"])
```

`validate()` and `update()` do it for the folders of the entries they
validated (`write_readmes()` for all of them), if the database has a `protein` attribute and the
layout a `{protein}` folder, such as `pdb/{protein}/{query}/{entry}`. Only
folders that exist in the data root are written.

Each folder gets:

- **`sequence_info.fasta`**: the reference sequences its structures were
  named after. With `FastaMatch`, the FASTA records (accession, name and the
  file they come from, e.g. `SARS-CoV-2`); with `UniProtMatch`, the UniProt
  sequences, cut to the mature product for polyproteins. Where the
  `sequence` step aligned a structure, the reference it chose is used: a
  sequence search also matches the same protein of related organisms.
- **`glycosylation.csv`**: per reference sequence, every N-glycosylation
  sequon (N-X-S/T with X not P, in the reference's numbering) and every
  asparagine with a glycan, with how many of the folder's structures model a
  glycan there (from the `sequence` step, which reads the glycan links from
  the mmCIF files).
- **`README.md`**: the number of structures per query; the references with
  links (NCBI, UniProt) and the sequence identity between references of the
  same protein (SARS-CoV and SARS-CoV-2 spike: 77.9 %); the glycosylation
  table; links to the structures and the RMSD heatmaps; and the related
  folders, those with one of the same proteins (`exonuclease-nsp10` and
  `methyltransferase-nsp10`).

Differences from the original:

- **NetNGlyc** is not run: the server has no programmatic access. Its
  candidates are the same sequons; it adds a neural-network score per site.
  What the structures show (where a glycan is modelled) is listed instead.
- **`proteome_information.txt`** (the NCBI GenBank feature of each protein)
  is replaced by the links to each reference's NCBI or UniProt page.
- Blog links and domain tables were written by hand and are not produced.
