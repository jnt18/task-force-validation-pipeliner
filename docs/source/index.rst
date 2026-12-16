Task Force Validation Pipeliner
===============================

Validate every PDB entry that matches your RCSB searches, and keep the results up to date.

``tfvp`` rests entirely on the work of the `Coronavirus Structural Task Force
<https://github.com/thorn-lab/coronavirus_structural_task_force>`_: its curated structures, its
validation pipeline and its website. ``tfvp`` turns that pipeline into a Python package that
works for any organism, any folder layout and any set of validation steps.

Start with the :doc:`guide/installation` and the :doc:`guide/quickstart`. The user guide also
explains the :doc:`workflow <guide/workflow>` (:doc:`search <guide/search>`, :doc:`download <guide/download>`,
:doc:`validate <guide/validate>`, each also usable on its own) and the
:doc:`results <guide/results/index>`. :doc:`Database <database/index>` explains each argument of
``tfvp.Database``, :doc:`Validation <validation/index>` each validation step: which to
choose, the licensed programs and their open-source counterparts, and
:doc:`Configuration <configuration/index>` how to add your own attributes, files and
validation steps, and how ``tfvp`` uses them. The :doc:`api/index` lists every
class and function, and :doc:`api/internals` explains how ``tfvp`` works, for contributors;
:doc:`api/credits` lists the software and data ``tfvp`` uses, with their licences and what to cite.

.. toctree::
   :caption: User guide
   :maxdepth: 2

   guide/installation
   guide/quickstart
   guide/workflow
   guide/search
   guide/download
   guide/validate
   guide/results/index

.. toctree::
   :caption: Database
   :maxdepth: 2

   database/index
   database/database_path
   database/queries
   database/data_root
   database/read_existing
   database/attributes
   database/layout
   database/tools
   database/accept_changes

.. toctree::
   :caption: Validation
   :maxdepth: 2

   validation/index
   validation/setup
   validation/licensed/index
   validation/data/index
   validation/fit/index
   validation/geometry/index
   validation/comparisons/index
   validation/differences
   validation/own_steps

.. toctree::
   :caption: Configuration
   :maxdepth: 2

   configuration/index
   configuration/search
   configuration/download
   configuration/validate

.. toctree::
   :caption: Reference
   :maxdepth: 1

   api/index
   api/internals
   api/tests/index
   api/credits
