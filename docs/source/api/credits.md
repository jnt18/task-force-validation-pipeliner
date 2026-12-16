# Credits and licences

`tfvp` (MIT licence, see `LICENSE`) is built on the work of others. This page
lists every program, library, web service and data source it uses, what
for, under which licence, and what to cite. If you publish results made
with `tfvp`, please cite the tools whose results you use, and the
Coronavirus Structural Task Force [1].

## The Coronavirus Structural Task Force

`tfvp` reimplements the task force's validation pipeline, scripts and READMEs
(<https://github.com/thorn-lab/coronavirus_structural_task_force>, MIT
licence) [2], described in [1] and on insidecorona.net [3] [4];
its documentation also draws on an unpublished summary of the pipeline [5].
The reference sequences in `tfvp/fasta/` are the task force's (see
[Data](#data)).

## Programs run by the validation steps

| Program | Step(s) | Licence | How `tfvp` uses it | Cite |
|---|---|---|---|---|
| cctbx (`mmtbx`: xtriage, MolProbity, CaBLAM, Reduce2, Probe2) | `xtriage`, `molprobity`, `clashscore`, `reduce`, `cablam`, `charts` | cctbx licence (BSD-3-Clause-LBNL); bundled parts under BSD-3-Clause, BSL-1.0, LGPL | Python package `cctbx-base`, installed by pip with the `validate` extra | [6] [7] [8] [9] [10] [11] [12] [13] |
| cctbx `chem_data` (monomer library, Top8000, CaBLAM data) | same | cctbx licence; the CCP4 monomer library under LGPL 2.1 (licences in the package's `info/licenses/`) | Downloaded unchanged from cctbx's GitHub release by `tfvp.install_chem_data()` | [10] |
| servalcat | `em_map_fit` | MPL 2.0 | PyPI package, `validate` extra; run as a separate program | [14] |
| BioTEMPy (TEMPy 2) | `em_map_fit` | GPL 3.0 | PyPI package, `validate` extra; run as separate programs (`TEMPy.scores`, `TEMPy.smoc`), not imported by `tfvp` | [15] [16] [17] |
| AUSPEX | `auspex` | LGPL 3.0 or later | Docker image built on your machine from <https://github.com/YunyunGao/AUSPEX> by `tfvp.build_containers()`; unchanged | [18] |
| Haruspex (code and trained network) | `haruspex` | MIT | Docker image built on your machine from <https://github.com/thorn-lab/haruspex>; unchanged, run on TensorFlow 2 (Apache 2.0) through `tfvp`'s `haruspex_compat.py` | [19] |
| gemmi | `sequence`, `rmsd`, file conversion | MPL 2.0 | PyPI dependency | [20] [21] |
| Biopython | `sequence`, FASTA reading | Biopython License Agreement / BSD-3-Clause | PyPI dependency | [22] [23] |
| matplotlib | `charts`, `rmsd` heatmaps | matplotlib licence (PSF-based) | PyPI package, `validate` extra | [24] |
| PyVista (VTK) | `haruspex` image | MIT (VTK: BSD-3-Clause) | PyPI package, `render` extra | [25] |
| RDKit | hydrogens for ligands missing from the monomer library (via cctbx) | BSD-3-Clause | PyPI package, `validate` extra | RDKit: Open-source cheminformatics, <https://www.rdkit.org> |
| NumPy, SciPy, mrcfile, Pillow, zstandard | numeric work, maps, images | BSD-3-Clause; Pillow: MIT-CMU | PyPI packages, `validate` extra | — |

Phenix, CCP-EM and the legacy `reduce`/`probe` programs, which the task
force ran, are not used by the open-source steps: these reproduce their
validations with the programs above (see
[Validation](../validation/index.md)) [7] [26]. The optional
[licensed steps](../validation/licensed/index.md) (`phenix_*`, `ccpem_*`,
`ccp4_*`, NetNGlyc) run programs that you install and license yourself;
`tfvp` does not distribute them. READMEs credit them where their results
are shown: Phenix (Liebschner et al. (2019) Acta Cryst. D75, 861–877),
CCP-EM (Burnley et al. (2017) Acta Cryst. D73, 469–477), Privateer (Agirre
et al. (2015) Nat. Struct. Mol. Biol. 22, 833–834) with CCP4 (Agirre et al.
(2023) Acta Cryst. D79, 449–461), and NetNGlyc (Gupta & Brunak (2002) Pac.
Symp. Biocomput. 310–322).

## Web services

| Service | Used by | Terms | Cite |
|---|---|---|---|
| RCSB PDB Search and Data APIs, file downloads (through rcsb-api, MIT) | search, metadata, downloads | PDB data are free of copyright restrictions (CC0 1.0); <https://www.rcsb.org/pages/usage-policy>, <https://www.wwpdb.org/about/usage-policies> | [27] [28] [38] [39] |
| RCSB sequence search (MMseqs2) | `FastaMatch` | as above | [29] |
| RCSB/SIFTS UniProt mappings | `UniProtMatch`, `sequence` | as above | [30] |
| UniProt REST API | `UniProtMatch` (entries cached in the database) | CC BY 4.0, <https://www.uniprot.org/help/license> | [31] |
| EMDB (maps, headers) | `em_map_fit`, `haruspex` | CC0 | [32] |
| PDB-REDO databank | `pdb_redo` | Free of copyright restrictions; attribute PDB-REDO and the structure's authors; modified files only with the parent attributed (<https://pdb-redo.eu/license>) | [33] [34] |
| CheckMyMetal web server (<https://cmm.minorlab.org>) | `checkmymetal` | Service of the Minor lab; only the PDB ID is sent | [35] [36] |
| PDBe and EMDB pages | links in entry READMEs (checked to exist) | — | — |

## Python libraries

**rcsb-api** (MIT), the RCSB PDB's Python toolkit for its APIs [38], is
how `tfvp` talks to RCSB: queries are written with it, and `tfvp` uses it
for every search, its field checks and the Data API requests behind
attributes. Please cite it, and the RCSB APIs it uses [39], when you
publish results found with `tfvp`. Its documentation is at
<https://rcsbapi.readthedocs.io/en/latest/>.

Searching, downloading and the database also use aiohttp (Apache 2.0 and
MIT), pandas (BSD 3-Clause), requests (Apache 2.0) and tqdm (MPL 2.0 and MIT); building the documentation uses Sphinx and its extensions (BSD and
MIT licences).

## Data

- **PDB entries and EMDB maps** are downloaded from the wwPDB archives (CC0) [28] [32].
- **Reference sequences** shipped in `tfvp/fasta/`: SARS-CoV and SARS-CoV-2
  from NCBI RefSeq (NC_004718.3, NC_045512.2; no use restrictions, NCBI asks
  to cite the source), influenza H3N2 from UniProt (CC BY 4.0) [31]; the
  attribution is in `tfvp/fasta/README.md`. `sequence_info.fasta` in protein
  folders names the source of each sequence.
- **NetNGlyc** [37], which the task force used for glycosylation sites, is not
  run; the protein folders list N-X-S/T sequons and modelled glycans instead.

## How `tfvp` keeps to the licences

- `tfvp` distributes no third-party code or program: pip installs the
  libraries from their own packages, `install_chem_data()` downloads
  cctbx's release unchanged, and `build_containers()` builds AUSPEX and
  Haruspex on your machine from their repositories.
- GPL-licensed BioTEMPy runs in separate processes; `tfvp`'s own code stays
  under the MIT licence.
- AUSPEX and Haruspex run unchanged; `tfvp`'s additions (Dockerfiles, a
  smaller AUSPEX environment file and the Haruspex TensorFlow shim) are
  `tfvp`'s own, under the MIT licence.
- Each entry's `README.md` credits the programs whose results its folder
  holds, including PDB-REDO as its usage policy asks, so published entry
  folders keep the attribution.

## References

1. Croll, T., Diederichs, K., Fischer, F., Fyfe, C., Gao, Y., Horrell, S., Joseph, A. P., Kandler, L., Kippes, O., Kirsten, F., Müller, K., Nolte, K., Payne, A., Reeves, M. G., Richardson, J., Santoni, G., Stäb, S., Tronrud, D., Williams, C. & Thorn, A. (2021). Making the invisible enemy visible. *Nat. Struct. Mol. Biol.* 28, 404–408. <https://doi.org/10.1038/s41594-021-00593-7>
2. Coronavirus Structural Task Force. *coronavirus_structural_task_force* (repository; scripts in `utils/`). <https://github.com/thorn-lab/coronavirus_structural_task_force> (MIT licence).
3. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
4. Coronavirus Structural Task Force. *Quality indicators: using corona virus structures in downstream computational projects.* insidecorona.net. <https://insidecorona.net/quality-indicators/>
5. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
6. Grosse-Kunstleve, R. W., Sauter, N. K., Moriarty, N. W. & Adams, P. D. (2002). The Computational Crystallography Toolbox: crystallographic algorithms in a reusable software framework. *J. Appl. Cryst.* 35, 126–136. <https://doi.org/10.1107/S0021889801017824>
7. Liebschner, D. et al. (2019). Macromolecular structure determination using X-rays, neutrons and electrons: recent developments in Phenix. *Acta Cryst.* D75, 861–877. <https://doi.org/10.1107/S2059798319011471>
8. Zwart, P. H., Grosse-Kunstleve, R. W. & Adams, P. D. (2005). Xtriage and Fest: automatic assessment of X-ray data and substructure structure factor estimation. *CCP4 Newsletter on Protein Crystallography* 43, contribution 7.
9. Chen, V. B. et al. (2010). MolProbity: all-atom structure validation for macromolecular crystallography. *Acta Cryst.* D66, 12–21. <https://doi.org/10.1107/S0907444909042073>
10. Williams, C. J. et al. (2018). MolProbity: more and better reference data for improved all-atom structure validation. *Protein Sci.* 27, 293–315. <https://doi.org/10.1002/pro.3330>
11. Prisant, M. G., Williams, C. J., Chen, V. B., Richardson, J. S. & Richardson, D. C. (2020). New tools in MolProbity validation: CaBLAM for CryoEM backbone, UnDowser to rethink "waters," and NGL Viewer to recapture online 3D graphics. *Protein Sci.* 29, 315–329. <https://doi.org/10.1002/pro.3786>
12. Word, J. M., Lovell, S. C., Richardson, J. S. & Richardson, D. C. (1999). Asparagine and glutamine: using hydrogen atom contacts in the choice of side-chain amide orientation. *J. Mol. Biol.* 285, 1735–1747. <https://doi.org/10.1006/jmbi.1998.2401>
13. Word, J. M. et al. (1999). Visualizing and quantifying molecular goodness-of-fit: small-probe contact dots with explicit hydrogen atoms. *J. Mol. Biol.* 285, 1711–1733. <https://doi.org/10.1006/jmbi.1998.2400>
14. Yamashita, K., Palmer, C. M., Burnley, T. & Murshudov, G. N. (2021). Cryo-EM single-particle structure refinement and map calculation using Servalcat. *Acta Cryst.* D77, 1282–1291. <https://doi.org/10.1107/S2059798321009475>
15. Cragnolini, T. et al. (2021). TEMPy2: a Python library with improved 3D electron microscopy density-fitting and validation workflows. *Acta Cryst.* D77, 41–47. <https://doi.org/10.1107/S2059798320014928>
16. Vasishtan, D. & Topf, M. (2011). Scoring functions for cryoEM density fitting. *J. Struct. Biol.* 174, 333–343. <https://doi.org/10.1016/j.jsb.2011.01.012>
17. Joseph, A. P. et al. (2016). Refinement of atomic models in high resolution EM reconstructions using Flex-EM and local assessment. *Methods* 100, 42–49. <https://doi.org/10.1016/j.ymeth.2016.03.007>
18. Thorn, A., Parkhurst, J., Emsley, P., Nicholls, R. A., Vollmar, M., Evans, G. & Murshudov, G. N. (2017). AUSPEX: a graphical tool for X-ray diffraction data analysis. *Acta Cryst.* D73, 729–737. <https://doi.org/10.1107/S205979831700969X>
19. Mostosi, P., Schindelin, H., Kollmannsberger, P. & Thorn, A. (2020). Haruspex: a neural network for the automatic identification of oligonucleotides and protein secondary structure in cryo-electron microscopy maps. *Angew. Chem. Int. Ed.* 59, 14788–14795. <https://doi.org/10.1002/anie.202000421>
20. Wojdyr, M. (2022). GEMMI: a library for structural biology. *J. Open Source Softw.* 7(73), 4200. <https://doi.org/10.21105/joss.04200>
21. Theobald, D. L. (2005). Rapid calculation of RMSDs using a quaternion-based characteristic polynomial. *Acta Cryst.* A61, 478–480. <https://doi.org/10.1107/S0108767305015266>
22. Cock, P. J. A. et al. (2009). Biopython: freely available Python tools for computational molecular biology and bioinformatics. *Bioinformatics* 25, 1422–1423. <https://doi.org/10.1093/bioinformatics/btp163>
23. Henikoff, S. & Henikoff, J. G. (1992). Amino acid substitution matrices from protein blocks. *Proc. Natl Acad. Sci. USA* 89, 10915–10919. <https://doi.org/10.1073/pnas.89.22.10915>
24. Hunter, J. D. (2007). Matplotlib: a 2D graphics environment. *Comput. Sci. Eng.* 9, 90–95. <https://doi.org/10.1109/MCSE.2007.55>
25. Sullivan, C. B. & Kaszynski, A. A. (2019). PyVista: 3D plotting and mesh analysis through a streamlined interface for the Visualization Toolkit (VTK). *J. Open Source Softw.* 4(37), 1450. <https://doi.org/10.21105/joss.01450>
26. Burnley, T., Palmer, C. M. & Winn, M. (2017). Recent developments in the CCP-EM software suite. *Acta Cryst.* D73, 469–477. <https://doi.org/10.1107/S2059798317007859>
27. Berman, H. M. et al. (2000). The Protein Data Bank. *Nucleic Acids Res.* 28, 235–242. <https://doi.org/10.1093/nar/28.1.235>
28. wwPDB consortium (2019). Protein Data Bank: the single global archive for 3D macromolecular structure data. *Nucleic Acids Res.* 47, D520–D528. <https://doi.org/10.1093/nar/gky949>
29. Steinegger, M. & Söding, J. (2017). MMseqs2 enables sensitive protein sequence searching for the analysis of massive data sets. *Nat. Biotechnol.* 35, 1026–1028. <https://doi.org/10.1038/nbt.3988>
30. Dana, J. M. et al. (2019). SIFTS: updated Structure Integration with Function, Taxonomy and Sequences resource allows 40-fold increase in coverage of structure-based annotations for proteins. *Nucleic Acids Res.* 47, D482–D489. <https://doi.org/10.1093/nar/gky1114>
31. The UniProt Consortium (2023). UniProt: the Universal Protein Knowledgebase in 2023. *Nucleic Acids Res.* 51, D523–D531. <https://doi.org/10.1093/nar/gkac1052>
32. wwPDB Consortium (2024). EMDB—the Electron Microscopy Data Bank. *Nucleic Acids Res.* 52, D456–D465. <https://doi.org/10.1093/nar/gkad1019>
33. Joosten, R. P., Joosten, K., Murshudov, G. N. & Perrakis, A. (2012). PDB_REDO: constructive validation, more than just looking for errors. *Acta Cryst.* D68, 484–496. <https://doi.org/10.1107/S0907444911054515>
34. Joosten, R. P., Long, F., Murshudov, G. N. & Perrakis, A. (2014). The PDB_REDO server for macromolecular structure model optimization. *IUCrJ* 1, 213–220. <https://doi.org/10.1107/S2052252514009324>
35. Zheng, H. et al. (2017). CheckMyMetal: a macromolecular metal-binding validation tool. *Acta Cryst.* D73, 223–233. <https://doi.org/10.1107/S2059798317001061>
36. Gucwa, M., Bijak, V., Zheng, H., Murzyn, K. & Minor, W. (2024). CheckMyMetal (CMM): validating metal-binding sites in X-ray and cryo-EM data. *IUCrJ* 11, 871–877. <https://doi.org/10.1107/S2052252524007073>
37. Gupta, R. & Brunak, S. (2002). Prediction of glycosylation across the human proteome and the correlation to protein function. *Pac. Symp. Biocomput.* 2002, 310–322. NetNGlyc 1.0: <https://services.healthtech.dtu.dk/services/NetNGlyc-1.0/>
38. Piehl, D. W., Vallat, B., Truong, I., Morsy, H., Bhatt, R., Blaumann, S., Biswas, P., Rose, Y., Bittrich, S., Duarte, J. M., Segura, J., Bi, C., Myers-Turnbull, D., Hudson, B. P., Zardecki, C. & Burley, S. K. (2025). rcsb-api: Python toolkit for streamlining access to RCSB Protein Data Bank APIs. *J. Mol. Biol.* <https://doi.org/10.1016/j.jmb.2025.168970>
39. Rose, Y. et al. (2021). RCSB Protein Data Bank: architectural advances towards integrated searching and efficient access to macromolecular structure data from the PDB archive. *J. Mol. Biol.* 433, 166704. <https://doi.org/10.1016/j.jmb.2020.11.003>
