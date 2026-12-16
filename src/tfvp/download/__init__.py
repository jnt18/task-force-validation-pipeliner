"""The download stage, laid out like the validation stage (``tfvp.validate``).

=========================== ===================================== =====================================
                            Download                              Validate
=========================== ===================================== =====================================
What you write              ``filetypes.FileType``: ``plan``,     ``base.ValidationStep``: ``run``
                            ``find``
Use on its own              ``file_type.download(entry, folder)`` ``step.run(cif_path=...)``
One unit of work            ``runner.download_group``             ``runner.validate_step``
One entry                   ``runner.download_entry``             ``runner.validate_entry``
Many entries at once        ``downloader.Downloader`` (shared     ``workers.Workers`` (processes)
                            connections)
=========================== ===================================== =====================================

The database (``tfvp.database.files`` and ``tfvp.database.validation``)
only decides what each entry needs and records what comes back.
"""
