"""The built-in validation steps, in the order they run, and the Docker images some of them run in.

Each step is a ``ValidationStep`` (see ``tfvp.validate.base``) and writes to
the entry folder:

    step          output in the entry folder                            applies to
    pdb_redo      validation/pdb-redo/                                  X-ray
    auspex        validation/auspex/amplitudes.jpg, intensities.jpg     X-ray
    haruspex      validation/haruspex/                                  EM
    em_map_fit    validation/em_validation/model_map_validation.json    EM
    xtriage       validation/Xtriage_output.log                         X-ray
    cablam        validation/molprobity/cablam.out                      all
    clashscore    validation/molprobity/clashscore.txt                  all
    reduce        validation/molprobity/{id}.H.pdb                      all
    molprobity    validation/molprobity/molprobity.out                  all
    charts        validation/molprobity/{id}_rama.pdf, _multichart.pdf  all
    checkmymetal  validation/checkmymetal/                              metals
    sequence      validation/sequence_alignment.txt                     all (mmCIF)
    rmsd          validation/rmsd.csv; heatmap.png in the compared folder  all (mmCIF)

Every step also records its findings in ``validation/validation_summary.json``,
from which the entry's ``README.md`` is written. ``tfvp.Database.update`` runs
them and starts one container per Docker-based tool for the whole run.

These steps use open-source software only. Steps that run licensed programs
(``LICENSED``, e.g. ``phenix_molprobity``) are named after their package,
write into ``validation/licensed/<package>/`` and run only when named; see
``tfvp.tools``. The naming rule, checked below: a step whose name starts with
a licensed package's name runs that package; every other built-in step is
open source.
"""

from tfvp.validate import auspex, haruspex
from tfvp.validate.auspex import AuspexStep
from tfvp.validate.checkmymetal import CheckMyMetalStep
from tfvp.validate.em_map_fit import EMMapFitStep
from tfvp.validate.haruspex import HaruspexStep
from tfvp.validate.licensed.ccp4 import CCP4_STEPS
from tfvp.validate.licensed.ccpem import CCPEM_STEPS
from tfvp.validate.licensed.netnglyc import NETNGLYC_STEPS
from tfvp.validate.licensed.phenix import PHENIX_STEPS
from tfvp.validate.pdb_redo import PDBRedoStep
from tfvp.validate.phenix_replication.cablam import CablamStep
from tfvp.validate.phenix_replication.charts import ChartsStep
from tfvp.validate.phenix_replication.clashscore import ClashscoreStep
from tfvp.validate.phenix_replication.molprobity import MolprobityStep
from tfvp.validate.phenix_replication.reduce import ReduceStep
from tfvp.validate.phenix_replication.xtriage import XtriageStep
from tfvp.validate.rmsd import RmsdStep
from tfvp.validate.sequence import SequenceStep

#: ``{name: ValidationStep class}`` in run order (charts reuse MolProbity's result).
STEPS = {
    "pdb_redo": PDBRedoStep,
    "auspex": AuspexStep,
    "haruspex": HaruspexStep,
    "em_map_fit": EMMapFitStep,
    "xtriage": XtriageStep,
    "cablam": CablamStep,
    "clashscore": ClashscoreStep,
    "reduce": ReduceStep,
    "molprobity": MolprobityStep,
    "charts": ChartsStep,
    "checkmymetal": CheckMyMetalStep,
    "sequence": SequenceStep,
    "rmsd": RmsdStep,
}
#: Steps that run in Docker: ``{name: (image, platform, extra docker run arguments)}``.
CONTAINERS = {
    "auspex": (auspex.AUSPEX_IMAGE, auspex.AUSPEX_PLATFORM, []),
    "haruspex": (haruspex.HARUSPEX_IMAGE, haruspex.HARUSPEX_PLATFORM, haruspex.HARUSPEX_RUN_ARGS),
}

#: Licensed steps (they run only when named), in run order.
LICENSED = {**PHENIX_STEPS, **CCPEM_STEPS, **CCP4_STEPS, **NETNGLYC_STEPS}

#: Step lists to pass as ``update(steps=...)``.
OPEN_SOURCE = tuple(STEPS)
PHENIX = tuple(PHENIX_STEPS)
CCPEM = tuple(CCPEM_STEPS)
CCP4 = tuple(CCP4_STEPS)
# NetNGlyc runs per protein folder, in write_protein_folders, not as an update() step.


def check_names(open_source=STEPS, licensed=LICENSED) -> None:
    """Enforce the naming rule: licensed steps start with their package's name, open-source ones with none.

    Raises:
        ValueError: Naming the step that breaks it.
    """
    from tfvp.tools import PACKAGES

    for name, cls in licensed.items():
        if cls.package not in PACKAGES or not (name == cls.package or name.startswith(cls.package + "_")):
            raise ValueError(f"Licensed step {name!r} must be named after its package "
                             f"({cls.package!r}), e.g. {cls.package}_{name}")
    for name in open_source:
        clash = [p for p in PACKAGES if name == p or name.startswith(p + "_")]
        if clash:
            raise ValueError(f"Open-source step {name!r} must not start with the licensed package name {clash[0]!r}")


check_names()
