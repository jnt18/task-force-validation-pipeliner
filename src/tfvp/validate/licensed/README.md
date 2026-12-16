# `tfvp.validate.licensed`

Steps that run licensed programs installed on your computer, as the
original pipeline did. They run only with the program given in the
database's `tools` (see `tfvp.validate.tools`), and are never replaced by
an open-source step.

| Module | Steps | Program |
|---|---|---|
| `base.py` | | `LicensedValidator`: running a program, its version and command line in the result |
| `phenix.py` | `phenix_*` | Phenix: the original pipeline's validations |
| `ccpem.py` | `ccpem_*` | CCP-EM: the cryo-EM model-map validation |
| `ccp4.py` | `ccp4_privateer` | CCP4's Privateer: glycan validation |
| `netnglyc.py` | `netnglyc` | NetNGlyc: predicted N-glycosylation sites of each protein folder's reference sequences (run by `write_protein_folders`, not per entry) |
