# Task Force Validation Pipeliner

Validate every PDB entry that matches your RCSB searches, and keep the results up to date.

`tfvp` rests entirely on the work of the
[Coronavirus Structural Task Force](https://github.com/thorn-lab/coronavirus_structural_task_force),;`tfvp` turns that validation pipeline into a Python package.

## What is this?

`tfvp` searches the PDB with your RCSB queries, downloads the files and validates every structure, as the
Coronavirus Structural Task Force did for SARS-CoV and SARS-CoV-2
([Croll et al. 2021](https://doi.org/10.1038/s41594-021-00593-7)). It works
for any query, any folder layout and any set of validation steps:

* **Search:** queries written with [rcsb-api](https://rcsbapi.readthedocs.io/en/latest/),
  the RCSB PDB's Python toolkit, or the JSON from rcsb.org's Advanced Search,
  run in batches for any date range; later runs continue where the last
  one ended.
* **Names and folders:** each polymer entity is named after its UniProt
  protein or your own reference sequences, and stored with any other RCSB
  field you choose. A folder template such as `pdb/{protein}/{query}/{entry}`
  places every entry.
* **Validation:** the task force's checks, with the programs it used where
  you have them: Phenix (xtriage, MolProbity, clashscore, CaBLAM,
  Ramachandran charts), CCP-EM (cryo-EM model-map fit), CCP4 (Privateer)
  and NetNGlyc, run from your installation. Each of these checks also has an
  open-source implementation (cctbx, servalcat, BioTEMPy), to try `tfvp` out
  or to work without licences; its numbers differ slightly, and the
  documentation says by how much. PDB-REDO, AUSPEX and Haruspex (Docker) and
  CheckMyMetal run as in the original. You choose every step by name, and
  your own steps plug in as Python classes.
* **Results:** everything is recorded in one SQLite file, read as polars
  DataFrames or with SQL, with a `README.md` per entry and the
  insidecorona.net table.

Runs can be interrupted and resumed; only new or revised entries, missing
files and missing results are processed.

## Why?

During the COVID-19 pandemic, the Coronavirus Structural Task Force
collected, validated and improved every SARS-CoV and SARS-CoV-2 structure in
the PDB, week after week, with a pipeline of scripts written for those two
viruses. `tfvp` makes that pipeline reusable, so that the next virus, or
any other set of structures, can be followed the same way from the first
week on.

## Installation

`tfvp` needs Python 3.10 or newer:

```bash
pip install "tfvp[validate] @ https://github.com/jnt18/task-force-validation-pipeliner/archive/refs/heads/master.zip"
```

Without `[validate]` you get searching, downloading and the database, and
only the validation steps that need no local tools. Some steps also need
reference data or Docker images; `tfvp` sets them up after asking, and
removes them again:

```python
import tfvp

tfvp.install_chem_data()                            # cctbx reference data: 1.1 GB
tfvp.build_containers(auspex=True, haruspex="cpu")  # AUSPEX and Haruspex: ~4.5 GB
tfvp.remove_chem_data(); tfvp.remove_containers()   # to undo both
```

## Usage

```python
import tfvp
from rcsbapi.search import search_attributes as attrs

h3n2 = attrs.rcsb_entity_source_organism.taxonomy_lineage.name == "H3N2"
db = tfvp.Database("influenza.sqlite", queries={"H3N2": h3n2},
                   layout="pdb/{protein}/{query}/{entry}")
found = db.search(start="2026-10-28", end="2026-11-25")  # the IDs of the entries found
db.entries(found)                                 # their attributes, as a polars DataFrame

db = tfvp.Database.open("influenza.sqlite", data_root="data",
                        tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.check_tools()                                  # is Phenix set up? one trial run per step
db.download(file_types=["cif", "pdb", "mtz"], entries=found)
db.validate(steps=tfvp.steps.PHENIX, entries=found)
db.metrics()                                      # one row per entry, one column per number
```

`search`, `download` and `validate` are the three stages; `update` runs all
three in one call, and is the fastest way to: it validates each entry as
soon as its files are there, while the next ones download, and downloads
only the file types the steps read. A weekly run is
`db.update(steps=tfvp.steps.PHENIX)`.

No step runs unless you name it. `tfvp.steps.describe()` lists them all:
the licensed steps (`phenix_molprobity`, `ccpem_em_map_fit`, ...),
recommended where you have the programs, and the open-source steps
(`molprobity`, `em_map_fit`, ...). `tfvp.steps` also groups them, by kind of
check (`DATA`, `FIT`, `GEOMETRY`, `COMPARISONS`) and by software (`PHENIX`,
`CCPEM`, `CCP4`, `LICENSED`, `OPEN_SOURCE`). The licensed steps run the
original pipeline's command lines, which you can change per step; they have
not yet been tested against current versions of the programs, so check
yours with `db.check_tools()` first.

To validate a few particular entries once, keep the database in memory and
query them by ID:

```python
entry_id = attrs.rcsb_entry_container_identifiers.entry_id
db = tfvp.Database(queries={"mine": entry_id.in_(["5rvt", "5rvu"])}, data_root="checks")
db.update(steps=["reduce", "clashscore", "cablam"], start="beginning")   # about half a minute
db.metrics()
```

Queries are [rcsb-api](https://rcsbapi.readthedocs.io/en/latest/) search
queries: its [query construction](https://rcsbapi.readthedocs.io/en/latest/search_api/query_construction.html)
and [attribute search](https://rcsbapi.readthedocs.io/en/latest/search_api/attributes.html)
pages are the best guide to writing them and finding the fields you need.

The task force's own definitions are presets:
`tfvp.Database("covid.sqlite", **tfvp.presets.covid())`.

## Documentation

The documentation is at
<https://coronavirus-structural-task-force.readthedocs.io/en/latest/>, in
four sections: the user guide (installation, a quickstart, the
workflow, a page each for search, download and validate, also
usable on their own, and the results), Database (one page per
`Database` argument), Validation (choosing the steps, a page per step, the
licensed programs and how the open-source steps differ from them) and the
reference (the API, how `tfvp` works under the hood, the tests and the
credits).

## Credits and licences

`tfvp` runs other people's programs and uses public data. It distributes
none of them: pip installs the libraries, `tfvp.install_chem_data()`
downloads cctbx's reference data unchanged, and `tfvp.build_containers()`
builds AUSPEX and Haruspex on your machine from their repositories. Each
keeps its own licence. If you publish results made with `tfvp`, please cite
the tools whose results you use:

| Tool or data | Used for | Licence | Cite |
|---|---|---|---|
| Coronavirus Structural Task Force | the pipeline `tfvp` reimplements | MIT | Croll et al. (2021) *Nat. Struct. Mol. Biol.* 28, 404–408, [doi:10.1038/s41594-021-00593-7](https://doi.org/10.1038/s41594-021-00593-7) |
| cctbx: xtriage, MolProbity, CaBLAM, Reduce2/Probe2 | `xtriage`, `molprobity`, `clashscore`, `reduce`, `cablam`, `charts` | cctbx licence (BSD-style) | Grosse-Kunstleve et al. (2002) *J. Appl. Cryst.* 35, 126–136; Williams et al. (2018) *Protein Sci.* 27, 293–315; Prisant et al. (2020) *Protein Sci.* 29, 315–329; Zwart et al. (2005) *CCP4 Newsletter* 43 |
| servalcat | `em_map_fit` | MPL 2.0 | Yamashita et al. (2021) *Acta Cryst.* D77, 1282–1291 |
| BioTEMPy (TEMPy 2) | `em_map_fit` (run as separate programs) | GPL 3.0 | Cragnolini et al. (2021) *Acta Cryst.* D77, 41–47 |
| AUSPEX | `auspex` | LGPL 3.0+ | Thorn et al. (2017) *Acta Cryst.* D73, 729–737 |
| Haruspex | `haruspex` | MIT | Mostosi et al. (2020) *Angew. Chem. Int. Ed.* 59, 14788–14795 |
| PDB-REDO databank | `pdb_redo` | free; attribute PDB-REDO ([policy](https://pdb-redo.eu/license)) | Joosten et al. (2012) *Acta Cryst.* D68, 484–496 |
| CheckMyMetal web server | `checkmymetal` | web service | Gucwa et al. (2024) *IUCrJ* 11, 871–877 |
| gemmi | `sequence`, `rmsd`, file conversion | MPL 2.0 | Wojdyr (2022) *J. Open Source Softw.* 7, 4200 |
| Biopython | `sequence`, FASTA | Biopython / BSD-3-Clause | Cock et al. (2009) *Bioinformatics* 25, 1422–1423 |
| matplotlib, PyVista | charts, heatmaps, Haruspex image | PSF-based, MIT | Hunter (2007); Sullivan & Kaszynski (2019) |
| rcsb-api | queries, search, metadata (attributes) | MIT | Piehl et al. (2025) *J. Mol. Biol.*, [doi:10.1016/j.jmb.2025.168970](https://doi.org/10.1016/j.jmb.2025.168970); Rose et al. (2021) *J. Mol. Biol.* 433, 166704 |
| RCSB PDB / wwPDB, EMDB | search, metadata, structures, maps | CC0 | Berman et al. (2000) *Nucleic Acids Res.* 28, 235–242 |
| UniProt | `UniProtMatch`, H3N2 reference sequences | CC BY 4.0 | UniProt Consortium (2023) *Nucleic Acids Res.* 51, D523–D531 |
| NCBI RefSeq | SARS-CoV and SARS-CoV-2 reference sequences | no restrictions | NC_004718.3, NC_045512.2 |

The [credits page](https://coronavirus-structural-task-force.readthedocs.io/en/latest/api/credits.html)
lists every dependency with its licence and full references, and each
validation step's page in the documentation cites its sources. The bundled
reference sequences are attributed in [`src/tfvp/fasta/README.md`](src/tfvp/fasta/README.md),
and every entry's `README.md` credits the programs whose results it holds.

## Development

```bash
git clone https://github.com/jnt18/task-force-validation-pipeliner
cd task-force-validation-pipeliner
uv sync          # tfvp with all extras, pytest and Jupyter
uv run pytest
```

[`tests/README.md`](tests/README.md) explains what the tests cover and how to
write new ones.

## License

MIT; see [LICENSE](LICENSE).

## Contributors

This is a collaborative effort. These are the current and past contributors to the Coronavirus Structural Task Force and the effort to package their validation pipeline (in order of joining):<br><br>
Thorn Lab,, Germany -<br>
[Andrea Thorn - Group leader](https://thorn-lab.com/team-member/andrea-thorn/)<br>
Yunyun Gao - Primary researcher in the AUSPEX project <br>
Kristopher Nolte - Biochemistry B.Sc. student<br>
Ferdinand Kirsten - Biochemistry B.Sc. student<br>
Sabrina Stäb - Biochemistry M.Sc. student<br>
Florian Mischke<br>
Charlotte Kirn<br>
Jan Thiel<br>
<br>
European Synchrotron Facility, Grenoble, France -<br>
Gianluca Santoni - Serial crystallography data scientist<br>
<br>
CIMR, University of Cambridge, UK -<br>
[Tristan Croll - Research associate](https://isolde.cimr.cam.ac.uk/what-isolde/)<br><br>
Duke University -<br>
[The Richardson Laboratory](http://kinemage.biochem.duke.edu/)<br><br>
Diamond Light Source, UK -<br>
Sam Horrell - Postdoctoral Researcher<br>
CCP_EM, STFC, UK -<br>
Agnel Praveen Joseph - Researcher<br>



We would also like to thank: Manfred Weiss *(HBZ BESSY, Berlin, Germany)* , James Holton *(ALS/Lawrence Berkeley National Laboratory, Berkeley, USA)*, Gerard Bricogne *(Global Phasing, Cambridge, UK)*, Clemens Vonrhein *(Global Phasing, Freiburg, Germany)*, Robbie P. Joosten *(The Netherlands Cancer Institute, Amsterdam, Netherlands)*, Sameer Velankar *(European Potein Data Bank, Cambridge, UK)*.

## References
**PDB-REDO**: Joosten, R.P., Long, F., Murshudov, G.N., Perrakis, A. (2014) The PDB_REDO server for macromolecular structure model optimization. *IUCrJ* 1, 213-220. <br>
**ISOLDE**: Croll, T.I. (2018) ISOLDE: a physically realistic environment for model building into low-resolution electron-density maps. *Acta Cryst. D*74, 519-530. <br>
**ChimeraX**:  Goddard, T.D., Huang, C.C., Meng, E.C., Pettersen, E.F., Couch, G.S., Morris, J.H., Ferrin, T.E. (2018) UCSF ChimeraX: Meeting modern challenges in visualization and analysis. *Protein Sci.* 27, 14-25.
**Coot**: Emsley, P., Lohkamp, B., Scott, W.G., Cowtan, K. (2010) Features and Development of Coot. *Acta Cryst. D*66, 486-501.<br>
**phenix.xtriage**: Zwart, P.H., Grosse-Kunstleve, R.W., Adams, P.D. (2005) XTRIAGE: Xtriage   and   Fest:   automatic   assessment   of   X-ray   data   and substructure structure factor estimation. *CCP4 newsletter* 43 <br>
WHATCHECK: Hooft, R.W.W., Vriend, G., Sander, C., Abola, E.E. WHATCHECK: Errors in protein structures. (1996) Nature 381, 272-272.<br>
**phenix.refine**: Afonine, P.V., Grosse-Kunstleve, R.W., Echols, N., Headd, J.J., Moriarty, N.W., Mustyakimov, M., Terwilliger, T.C., Urzhumtsev, A., Zwart, P.H., Adams, P.D. (2012) Towards automated crystallographic structure refinement with phenix.refine. *Acta Cryst. D*68, 352-367.<br>
**AUSPEX**: Thorn, A., Parkhurst, J.M., Emsley, P., Nicholls, R., Evans, G., Vollmar, M., Murshudov, G.N. (2017) AUSPEX: a graphical tool for X-ray diffraction data analysis, *Acta Cryst D*73, 729-737. <br> 
**HARUSPEX**: Mostosi, P., Schindelin, H., Kollmannsberger, P., Thorn, A. (2020) Haruspex: A Neural Network for the Automatic Identification of Oligonucleotides and Protein Secondary Structure in Cryo‐EM Maps. *Angew. Chem. (Int. Ed.)* https://doi.org/10.1002/ange.202000421<br>
**CCP-EM**: Burnley. T., Palmer, C.M., Winn, M.D. (2017) Recent developments in the CCP-EM software suite. *Acta Cryst. D*73, 469 - 477. <br>
**REFMAC**: Murshudov, G.N., Vagin, A.A., Dodson, E.J. (1997) Refinement of Macromolecular Structures by the Maximum-Likelihood method. *Acta Cryst. D*53, 240-255. <br> 
**COOT**: Emsley, P., Lohkamp, B., Scott, W.G., Cowtan, K. (2010) Features and Development of Coot. *Acta Cryst D*66, 486-501 <br>
**LOCSCALE**: Jakobi, A. J., Wilmann, M., Sachse, C. (2017) Model-based local density sharpening of cryo-EM maps. *Elife* 6:e27131 doi: 10.7554/eLife.27131
<br>
## Contact information

If you would like to contact us, please write to:
<br>
Dr. Andrea Thorn<br>
andrea.thorn@uni-hamburg.de<br>
HARBOR (Institute for Nanostructure and Solid State Physics), Universität Hamburg<br>
Luruper Chaussee 149 / Bldg. 610 | 22761 Hamburg | Germany<br>
Tel. +49 (0)40 42838 3651<br>
www.thorn-lab.de | www.insidecorona.de<br>
<br>
The contents of this repository website are for research and educational purposes only. As a general rule, we do not render any medical advice.
