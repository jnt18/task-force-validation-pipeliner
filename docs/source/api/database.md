# `tfvp.Database`

`Database` and its exceptions; how to use it is in the [Database](../database/index.md) section. The class is assembled from one mixin per part in `tfvp.database` (definition, search, files, validation, run, results, compare, reports, protein folders, website).

```{eval-rst}
.. autoclass:: tfvp.Database
   :members:
   :inherited-members:

.. autoexception:: tfvp.MissingDataRoot

.. autoexception:: tfvp.SettingsChanged

.. autodata:: tfvp.database.DEFAULT_ATTRIBUTES

.. autodata:: tfvp.database.DEFAULT_LAYOUT
```

## `tfvp.database.reports`

```{eval-rst}
.. autofunction:: tfvp.database.reports.release_week

.. autofunction:: tfvp.database.reports.render_report
```

## `tfvp.database.protein_folders`

```{eval-rst}
.. autofunction:: tfvp.database.protein_folders.sequons

.. autofunction:: tfvp.database.protein_folders.folder_template
```

## `tfvp.database.readme`

```{eval-rst}
.. automodule:: tfvp.database.readme
   :members:
```
