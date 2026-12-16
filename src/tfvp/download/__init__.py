"""The download stage, laid out like the search and validation stages (``tfvp.search``, ``tfvp.validate``).

===================== =========================================== ================================
                      Download                                    Validate
===================== =========================================== ================================
What you write        ``filetypes.FileType``: ``download``,       ``base.Validator``: ``run``
                      ``find``
Use on its own        ``file_type.download(id=..., folder=...)``  ``step.run(cif_path=...)``
One unit of work      ``runner.download_type``                    ``runner.validate_step``
One entry             ``runner.download_entry``                   ``runner.validate_entry``
Many entries at once  threads sharing one                         ``workers.Workers`` (processes)
                      ``downloader.Downloader``
===================== =========================================== ================================

The database (``tfvp.database.files`` and ``tfvp.database.validation``)
only decides what each entry needs and records what comes back.
"""
