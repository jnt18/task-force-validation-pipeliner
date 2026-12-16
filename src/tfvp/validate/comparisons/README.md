# `tfvp.validate.comparisons`

Open-source steps that compare an entry with references and with other
entries. They take the database (`db`, a `tfvp.database.context.StepContext`)
and run in the main thread, after the entry's other steps.

| Module | Step | What it does |
|---|---|---|
| `sequence.py` | `sequence` | Aligns the deposited sequence with its reference sequence, and with what was modelled |
| `rmsd.py` | `rmsd` | Cα/P RMSD to the other entries in the same folder |
