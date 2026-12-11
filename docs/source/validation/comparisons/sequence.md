# `sequence`: sequence alignment

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** all entries (mmCIF model) · **Needs:** nothing extra ·
**Output:** `validation/sequence_alignment.txt`

## What it checks

A downstream user should check whether a structure contains all the
domains they need, whether it was mutated, and which parts were not
modelled [1]. The task force aligned the sequence of each
structure with the known genome "to highlight misidentified residues"
[2], and its protein folders listed the reference sequences and
their potential N-glycosylation sites [3].

## What `tfvp` does

Per polymer entity of the mmCIF model:

- **Reference vs deposited.** The entity's sequence is aligned with the
  reference sequence of its name: a global alignment with free end gaps
  (Biopython [4], BLOSUM62 [5]), so a construct aligns with the
  part of the protein it covers. The report gives the identity and the
  residues that differ, in the reference's numbering (e.g. `N501Y`).
  Modified residues count as their parent amino acid (selenomethionine as
  M, phosphoserine as S), so they are not reported as mutations.
  Expression tags and linkers at a construct's ends (His tags, `GSHM`) are
  not mutations: with free end gaps they align with whatever reference
  residues lie next to the construct. Only the part from the first to the
  last run of five identical residues counts, extended over isolated
  differences (a real mutation near an end) but not over a stretch of them
  (a tag). Differences outside it are listed as terminal differences.
- **Deposited vs modelled.** Per chain, the deposited residues without
  coordinates, as ranges.
- **Glycans.** Asparagines with an N-linked glycan in the model, in the
  reference's numbering, read from the model's covalent links with gemmi
  [6]; the [protein folders' pages](../../guide/results/protein_folders.md)
  compare them with the sequons of the reference.

The reference sequences come from the attribute named by `reference`
(default `"protein"`): `FastaMatch` gives the FASTA sequences that matched
the entity in RCSB's sequence search, `UniProtMatch` the UniProt sequence
[7] that RCSB maps the entity to (via SIFTS [8]), cut to the
mature product for polyproteins. Both cached this while naming the
entities, so nothing is searched again.

| Metric | Meaning | Better |
|---|---|---|
| `identity` | Lowest identity of an entity to its reference (%) | higher |
| `mutations` | Residues that differ from the references | — |
| `unmodelled` | Deposited polymer residues without coordinates (%) | lower |

Option: `reference` (an attribute name; `""` for no reference alignment).

## References

1. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Coronavirus Structural Task Force. *coronavirus_structural_task_force* (repository; scripts in `utils/`). <https://github.com/thorn-lab/coronavirus_structural_task_force> (MIT licence).
4. Cock, P. J. A. et al. (2009). Biopython: freely available Python tools for computational molecular biology and bioinformatics. *Bioinformatics* 25, 1422–1423. <https://doi.org/10.1093/bioinformatics/btp163>
5. Henikoff, S. & Henikoff, J. G. (1992). Amino acid substitution matrices from protein blocks. *Proc. Natl Acad. Sci. USA* 89, 10915–10919. <https://doi.org/10.1073/pnas.89.22.10915>
6. Wojdyr, M. (2022). GEMMI: a library for structural biology. *J. Open Source Softw.* 7(73), 4200. <https://doi.org/10.21105/joss.04200>
7. The UniProt Consortium (2023). UniProt: the Universal Protein Knowledgebase in 2023. *Nucleic Acids Res.* 51, D523–D531. <https://doi.org/10.1093/nar/gkac1052>
8. Dana, J. M. et al. (2019). SIFTS: updated Structure Integration with Function, Taxonomy and Sequences resource allows 40-fold increase in coverage of structure-based annotations for proteins. *Nucleic Acids Res.* 47, D482–D489. <https://doi.org/10.1093/nar/gky1114>
