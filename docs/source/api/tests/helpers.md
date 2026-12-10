# Test helpers

The fakes the tests share (`tests/fakes.py`) and the fixtures pytest finds in
`tests/conftest.py`: `setup` returns `(make, rcsb, downloader, root)`, where
`make(**definition)` defines a database in a temporary folder with a fake RCSB
and a fake downloader, and `fake_uniprot` replaces UniProt downloads with two
small entries.

```{eval-rst}
.. automodule:: fakes
   :members:
```
