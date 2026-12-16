---
# API objects this page explains: in-text code naming them links here (see _ext/autolink_code.py).
owns:
  - tfvp.validate.licensed.base.LicensedValidator
  - tfvp.validate.tools.render#commands
---

# Licensed software

The task force ran Phenix, CCP-EM, CCP4 (Privateer) and NetNGlyc. The
licensed steps run these programs from your installation, so the numbers
are made the way the task force made them. They are recommended where you
have the programs; the open-source steps are there to try `tfvp` out or to
work without licences (see [Licensed or open source](../index.md)).

```{note}
The licensed steps' default commands are the original pipeline's, and their
parsers were checked against the task force's outputs where those were kept,
but the steps have not yet been run against current versions of the
programs. Each step's page says what was checked, how to compare its
command with your version, and how to change it. Run `db.check_tools()`
before a long run.
```

| Step | Program | Check | Page |
|---|---|---|---|
| `phenix_xtriage` | Phenix | diffraction data analysis | [phenix_xtriage](phenix_xtriage.md) |
| `phenix_reduce` | Phenix | model with hydrogens | [phenix_reduce](phenix_reduce.md) |
| `phenix_clashscore` | Phenix | all-atom contacts | [phenix_clashscore](phenix_clashscore.md) |
| `phenix_cablam` | Phenix | backbone conformation | [phenix_cablam](phenix_cablam.md) |
| `phenix_molprobity` | Phenix | MolProbity summary | [phenix_molprobity](phenix_molprobity.md) |
| `phenix_charts` | Phenix | Ramachandran page and multichart | [phenix_charts](phenix_charts.md) |
| `ccpem_em_map_fit` | CCP-EM | cryo-EM model-map fit | [ccpem_em_map_fit](ccpem_em_map_fit.md) |
| `ccp4_privateer` | CCP4 | carbohydrates | [ccp4_privateer](ccp4_privateer.md) |
| NetNGlyc | NetNGlyc | N-glycosylation sites, per protein folder | [netnglyc](netnglyc.md) |

```{toctree}
:hidden:

phenix_xtriage
phenix_reduce
phenix_clashscore
phenix_cablam
phenix_molprobity
phenix_charts
ccpem_em_map_fit
ccp4_privateer
netnglyc
```

## Names

A licensed step's name starts with its package: `phenix_molprobity` runs
Phenix, `molprobity` is the open-source step doing the same check.
`tfvp` enforces this rule: a step whose name starts with `phenix`, `ccpem`,
`ccp4` or `netnglyc` runs that package, and every other built-in step is
open source. So `phenix_molprobity.clashscore` and `molprobity.clashscore`
are never confused, and both can be computed for the same entries to
compare them.

## Running them

Give the database the programs' locations (see
[Licensed programs](../../database/tools.md)), check the setup, then name the
steps:

```python
import tfvp
from tfvp import steps

db = tfvp.Database.open("covid.sqlite", tools={
    "phenix": "/Applications/phenix-1.21.2-5419",
    "ccpem": tfvp.Tool("/opt/ccpem-2.0.1", version="2.0.1"),
})
db.check_tools()                                   # folders, versions, programs, one trial run each
db.validate(steps=steps.PHENIX + steps.CCPEM)
```

The lists are `tfvp.steps.PHENIX`, `CCPEM`, `CCP4` and `LICENSED` (all of
them); see [Choosing the steps](../index.md).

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
    ccpem/  AtomicModelValidation/job001/global_report.txt ...
    ccp4/   privateer/privateer.log
```

Each result records the program, its version and the commands as run (the
`provenance` of the step's result in the `validation` table and
`validation_summary.json`). The entry's README shows the licensed results in
their own section, "Results from licensed software", per program and
version, with the commands. NetNGlyc's predictions go into the protein
folders instead (see [its page](netnglyc.md)).

## Commands

Each step runs the original pipeline's command lines by default; its page
shows them. Any step's commands can be replaced in its tool:

```python
tools = {"phenix": tfvp.Tool("/Applications/phenix-1.21.2-5419", commands={
    "phenix_molprobity": "phenix.molprobity {cif_path} {mtz_path}",   # with data: R values recalculated
    "phenix_charts": ["rama_chart_pdf {id}.H.pdb"],            # a list for several commands
})}
```

- **Placeholders:** the entry's files by [file type](../../configuration/download.md),
  named as step parameters: `{cif_path}`, `{pdb_path}`, `{mtz_path}`,
  `{sf_cif_path}`, `{em_map_path}`, `{em_header_path}` (and your own types'),
  and `{id}`; for
  `ccpem_em_map_fit` also `{resolution}` and `{contour}`, for NetNGlyc
  `{fasta}`. The files a step's commands name are what `update` downloads
  for it; an entry without one gets `no_input: needs <placeholder>`. The
  old names (`{model}`, `{pdb}`, `{cif}`, `{mtz}`, `{map}`)
  are refused with their replacement.
- **Running:** a command is split like a shell line but run without a shell,
  in the step's output folder. The program is looked up in the tool's
  folder (`build/bin/`, `bin/`, then the folder itself), or given as a full
  path. `> name` at the end writes the program's output to `name`; without
  it, the output is kept in `<program>.log`.
- **Expected outputs:** a custom command must still write the file the step
  reads (named on its page); otherwise the result is an error naming it.
- **Finding the right command:** each program lists its options
  (`phenix.molprobity --help`, `phenix.molprobity --show-defaults`,
  `privateer -h`, `pipeliner --help`); each step's page says where to look.

The commands are part of the database's definition: changing them is a
structural change (`accept_changes=True`), and the steps concerned are
redone.

## Versions

`tfvp` stores each package's version with the database and with every
result, so results of two versions are never mixed: opening the database
with another version is a structural change that redoes the package's
steps.

| Package | How `tfvp` gets the version | How to find it yourself |
|---|---|---|
| Phenix | runs `phenix.version` | `phenix.version`; the folder name (`phenix-1.21.2-5419`) |
| CCP-EM | give it: `Tool(path, version="2.0.1")` | the About dialog or download name; the pipeliner's version, see [its page](ccpem_em_map_fit.md) |
| CCP4 | give it: `Tool(path, version="9.0")` | the folder name (`ccp4-9`), CCP4i2's About dialog; Privateer prints its version in its log |
| NetNGlyc | give it: `Tool(path, version="1.0d")` | the distribution's name (`netNglyc-1.0d`) |

## Licences

`tfvp` does not distribute any licensed program. You obtain and license them
yourself: Phenix (<https://phenix-online.org>), CCP-EM
(<https://www.ccpem.ac.uk>), CCP4 (<https://www.ccp4.ac.uk>) and NetNGlyc
(<https://services.healthtech.dtu.dk/services/NetNGlyc-1.0/>). `tfvp` only
runs the programs at the path you give. Please cite them as their licences
ask; the READMEs credit Phenix, CCP-EM, Privateer and NetNGlyc where their results are shown.
