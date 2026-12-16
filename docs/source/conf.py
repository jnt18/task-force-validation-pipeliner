# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import sys
import os

sys.path.insert(0, os.path.abspath("../../src"))
# The test modules are documented too (Reference > Tests); they import their fakes from tests/.
sys.path.insert(0, os.path.abspath("../../tests"))
# Local extensions: autolink_code links in-text code to the API reference; code_breaks lets
# inline code break between the parts of a name only.
sys.path.insert(0, os.path.abspath("_ext"))

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = "Task Force Validation Pipeliner"
copyright = "2026, ThornLab"
author = "ThornLab"
release = "0.1.0"

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
    "myst_parser",
    "sphinx_copybutton",
    "sphinx_autodoc_typehints",
    "autolink_code",
    "code_breaks",
]

# The docs are built without installing the package's dependencies (cctbx needs wxPython, which
# has no Linux wheels, so Read the Docs would have to compile it). Sphinx reads tfvp from src/ and
# these imports are replaced by stand-ins while the modules are documented.
autodoc_mock_imports = ["Bio", "PIL", "aiohttp", "gemmi", "iotbx", "libtbx", "matplotlib", "mmtbx", "mrcfile",
                        "numpy", "pandas", "pytest", "pyvista", "rcsbapi", "requests", "scipy", "tqdm", "zstandard"]

autodoc_typehints = "description"
autodoc_typehints_format = "short"
python_use_unqualified_type_names = True
add_module_names = False
autodoc_member_order = "bysource"
myst_enable_extensions = ["colon_fence"]
myst_heading_anchors = 3  # links to sections, e.g. index.md#commands

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "pandas": ("https://pandas.pydata.org/pandas-docs/version/2.3", None),
    "scipy": ("https://docs.scipy.org/doc/scipy/", None),
    "aiohttp": ("https://docs.aiohttp.org/en/stable/", None),
    "seaborn": ("https://seaborn.pydata.org/", None),
    "rcsbapi": ("https://rcsbapi.readthedocs.io/en/latest/", None),
}


templates_path = ["_templates"]
exclude_patterns = []

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}


# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = "sphinx_rtd_theme"
html_static_path = ["_static"]
html_css_files = ["agreement.css",  # colours of the agreement boxes on the step pages
                  "tables.css"]  # wrapping in tables and inline code


def _only_tests(app, what, name, obj, skip, options):
    """In the test modules' pages, document the tests only (helpers live in fakes)."""
    module = getattr(obj, "__module__", "") or ""
    if what == "module" and module.startswith("test_") and not name.startswith("test_"):
        return True
    return None


def setup(app):
    app.connect("autodoc-skip-member", _only_tests)
