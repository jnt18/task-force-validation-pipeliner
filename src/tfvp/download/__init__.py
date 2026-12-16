"""The download stage, laid out like the search and validation stages (``tfvp.search``, ``tfvp.validate``).

===================== =========================================== ================================
                      Download                                    Validate
===================== =========================================== ================================
What you write        ``base.FileType``: ``download``,            ``base.Validator``: ``run``
                      ``find``
Use on its own        ``file_type.download(id=..., folder=...)``  ``step.run(cif_path=...)``
One unit of work      ``runner.download_type``                    ``runner.validate_step``
One entry             ``runner.download_entry``                   ``runner.validate_entry``
Many entries at once  the task pool (``tfvp.database.tasks``):    the task pool: worker processes
                      threads sharing one                         (``workers.AffinityPool``),
                      ``downloader.Downloader``                   threads or the main thread
===================== =========================================== ================================

The database (``tfvp.database.files`` and ``tfvp.database.validation``)
only decides what each entry needs and records what comes back.
"""
