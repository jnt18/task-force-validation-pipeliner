Task Force Validation Pipeliner
===============================

Validate every PDB entry that matches your RCSB searches, and keep the results up to date.

``tfvp`` rests entirely on the work of the `Coronavirus Structural Task Force
<https://github.com/thorn-lab/coronavirus_structural_task_force>`_: its curated structures, its
validation pipeline and its website. ``tfvp`` turns that pipeline into a Python package that
works for any organism, any folder layout and any set of validation steps.

Start with the :doc:`guide/installation` and the :doc:`guide/quickstart`. The rest of the user
guide explains :doc:`each argument of tfvp.Database <guide/database/index>`, the
:doc:`search-download-validate workflow <guide/workflow>`, the
:doc:`validation steps <guide/validation/index>` and the :doc:`results <guide/results/index>`.
The :doc:`api/index` lists every class and function, and :doc:`api/internals` explains how
``tfvp`` works, for contributors; :doc:`api/credits` lists the software and data ``tfvp`` uses,
with their licences and what to cite.

.. toctree::
   :caption: User guide
   :maxdepth: 2

   guide/installation
   guide/quickstart
   guide/database/index
   guide/workflow
   guide/validation/index
   guide/results/index

.. toctree::
   :caption: Reference
   :maxdepth: 1

   api/index
   api/internals
   api/tests/index
   api/credits
