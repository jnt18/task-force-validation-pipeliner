# Licensed software

The task force ran some of its validations with licensed programs: Phenix
(xtriage, MolProbity, clashscore, reduce, CaBLAM and the charts), CCP-EM
(cryo-EM model-map fit), CCP4 (Privateer) and NetNGlyc. `tfvp`'s default
steps reproduce them with open-source programs. If you have a licence, the
licensed steps run the original programs instead. They are named, stored and
shown so that it is always clear which program made a number.

## Names: a licensed step starts with its package

| Check | Open source | Licensed |
|---|---|---|
| X-ray data analysis | `xtriage` | `phenix_xtriage` |
| CaBLAM | `cablam` | `phenix_cablam` |
| Clashscore | `clashscore` | `phenix_clashscore` |
| Hydrogenated model | `reduce` | `phenix_reduce` |
| MolProbity summary | `molprobity` | `phenix_molprobity` |
| Ramachandran page and multichart | `charts` | `phenix_charts` |
| Cryo-EM model-map fit | `em_map_fit` | `ccpem_em_map_fit` |
| Glycan validation | — | `ccp4_privateer` |
| N-glycosylation sites | sequons in the protein folders | `netnglyc` (per protein folder, see below) |

The rule, checked by `tfvp`: a step whose name starts with a licensed
package's name (`phenix`, `ccpem`, `ccp4`, `netnglyc`) runs that package;
every other built-in step is open source. So the metrics
`phenix_molprobity.clashscore` and `molprobity.clashscore` can never be
confused, and both can be computed for the same entries to compare them.

## Running them

Give the database the program's location (see
[Licensed programs](../database/tools.md)), then name the steps:

```python
db = tfvp.Database.open("covid.sqlite", tools={"phenix": "/Applications/phenix-1.21.2-5419"})
db.update(validate=True, steps=tfvp.validate.steps.PHENIX)          # every Phenix step
db.update(validate=True, steps=[*tfvp.validate.steps.OPEN_SOURCE, "phenix_molprobity"])
```

The step lists are `tfvp.validate.steps.PHENIX`, `CCPEM` and `CCP4`.

Licensed steps never run unless named: the default `steps` are the
open-source ones (`tfvp.validate.steps.OPEN_SOURCE`).

To check the setup first, `db.check_tools()` checks that each package's
folder exists, that it reports the version the database was defined with and
that every program of the commands is there, then runs each licensed step on
a copy of one entry and shows the numbers it read (or the error). Nothing is
stored. See "Checking the setup before a run" in the [overview](overview.md).

## No fallback

- **Program missing** (no `tools` entry, or a program not found in the
  folder): the step is skipped once per run with the reason, and
  `db.status()` shows it. It is not replaced by the open-source step.
- **Program fails:** the entry's result is `error: phenix.molprobity exited
  with code 1: …`, like any failed step (rerun with `retry_failed=True`).
  Nothing else is run in its place.

## Where results go

Everything a licensed program writes goes to `validation/licensed/<package>/`,
with the file names of the original pipeline:

```text
validation/
  Xtriage_output.log  molprobity/  ...        open source
  licensed/
    phenix/
      Xtriage_output.log
      molprobity/  molprobity.out  clashscore.txt  cablam.out  {id}.H.pdb  {id}.H-rama.pdf  ...
```

Each result records the program, its version and the commands as run (the
`provenance` of the step's result in the `validation` table and
`validation_summary.json`). The entry's README shows the licensed results in
their own section, "Results from licensed software", per program and
version, with the commands; its Data Summary says that its numbers come from
open-source programs.

## Commands

Each licensed step runs the command lines of the original pipeline by
default:

| Step | Default command | Reads |
|---|---|---|
| `phenix_xtriage` | `phenix.xtriage {model} {mtz}` | `Xtriage_output.log` (from `logfile.log`) |
| `phenix_cablam` | `phenix.cablam {model} > cablam.out` | `cablam.out` |
| `phenix_clashscore` | `phenix.clashscore {model} > clashscore.txt` | `clashscore.txt` |
| `phenix_reduce` | `phenix.reduce -NOFLIP {model} > {id}.H.pdb` | `{id}.H.pdb` |
| `phenix_molprobity` | `phenix.molprobity {model}` | `molprobity.out` |
| `phenix_charts` | `rama_chart_pdf {id}.H.pdb`, then `multichart {id}.H.pdb` | the PDFs written |
| `ccpem_em_map_fit` | `pipeliner --new_project`, then `pipeliner --run_job job.star` | `global_report.txt` (anywhere below the folder) |
| `ccp4_privateer` | `privateer -pdbin {model} -mtzin {mtz} > privateer.log` | `privateer.log` |
| `netnglyc` | `netNglyc {fasta} > netnglyc.out` | `netnglyc.out` |

Programs change between versions, so any step's command can be replaced:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_molprobity": "phenix.molprobity {model} {mtz}",   # with data: R values recalculated
    "phenix_charts": ["rama_chart_pdf {id}.H.pdb"],            # a list for several commands
})}
```

- **Placeholders:** `{model}` (the `.pdb` file if there is one, else the
  `.cif`), `{pdb}`, `{cif}`, `{mtz}`, `{map}` and `{id}`; for
  `ccpem_em_map_fit` also `{resolution}` and `{contour}`, for `netnglyc`
  `{fasta}`. A placeholder
  without a file for an entry is an error for that entry.
- **Running:** a command is split like a shell line but run without a shell,
  in the step's output folder, with the program looked up in the tool's
  folder. `> name` at the end writes the program's output to `name`.
- **Expected outputs:** a custom command must still write the file the step
  reads (last column above); otherwise the result is an error naming it.

The commands are part of the database's definition: changing them is a
structural change, and the steps concerned are redone (see
[Licensed programs](../database/tools.md)).

## Numbers

The Phenix steps report the same metrics as their open-source counterparts,
under their own names (`phenix_molprobity.molprobity_score`, ...). Their
parsers were checked against the original pipeline's Phenix outputs of 5rvt.
`phenix.molprobity` ran without reflection data in the original pipeline, so
its R values are those in the model's header; add `{mtz}` to its command to
recalculate them. How the open-source steps compare with Phenix is described
in [Comparison with Phenix](xray_geometry.md).

## CCP-EM: `ccpem_em_map_fit`

The task force ran CCP-EM 1.5's model validation task from its graphical
interface; its outputs were in `validation/ccpem-validation`. This step runs
the same task in CCP-EM 2, the pipeliner job `pipeliner.atomic_model_validation`,
from the command line. Before the commands run it writes `job.star` with the
model, the primary map, the resolution and the contour level, chosen as for
the open-source `em_map_fit` (the EMDB-recommended level, else 1.5 sigma
above the background peak), with MolProbity, FSC, TEMPy global scores and
SMOC switched on. The output folder is emptied first, because a pipeliner
project cannot be started twice. It reads `global_report.txt` in the CCP-EM
1.5 format or the pipeliner's: FSCavg, CCC and MI within the contour, the
MolProbity score, the clashscore, and Ramachandran and CaBLAM outliers. The
parser was checked against the original report of 6vsb.

CCP-EM has no version command, so give its version:
`tools={"ccpem": tfvp.Tool("/opt/ccpem", version="2.0.1")}`.

## CCP4: `ccp4_privateer`

As in the original pipeline (`run_privateer.sh`), Privateer runs on entries
with reflection data, and here only on those whose model has a sugar. It
reads the counts in Privateer's summary: wrong anomer, wrong configuration,
unphysical puckering amplitude and higher-energy ring conformations, plus
`issues`, their sum. No original Privateer output was kept to check this
parser against, so compare the first results with `privateer.log`. Give the
CCP4 version, as for CCP-EM.

## NetNGlyc: per protein folder

The original repository had a `NetNGlyc_<protein>` file in each protein
folder, made with the NetNGlyc 1.0 server. With
`tools={"netnglyc": tfvp.Tool("/opt/netNglyc-1.0", version="1.0d")}`,
`write_protein_folders` (and `update`, which calls it) runs the standalone
NetNGlyc on each folder's `sequence_info.fasta` in
`<protein folder>/licensed/netnglyc/`. The folder's README then lists the
predicted sites in the section "N-glycosylation predicted by NetNGlyc
(licensed software)", with the version and the command, next to the
open-source sequon table. NetNGlyc runs again only when the sequences, the
version or the command change. If it fails, the README says so. `netnglyc`
is not an `update` step, since it runs per protein folder, not per entry.

## Licences

`tfvp` does not distribute any licensed program. You obtain and license them
yourself: Phenix (<https://phenix-online.org>), CCP-EM
(<https://www.ccpem.ac.uk>), CCP4 (<https://www.ccp4.ac.uk>) and NetNGlyc
(<https://services.healthtech.dtu.dk/services/NetNGlyc-1.0/>). `tfvp` only
runs the programs at the path you give. Please cite them as their licences
ask; the READMEs credit Phenix, CCP-EM, Privateer and NetNGlyc where their results are shown.
