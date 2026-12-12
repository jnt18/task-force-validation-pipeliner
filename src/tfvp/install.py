"""One-time setup of the data and containers some validation steps need.

``pip install 'tfvp[validate]'`` installs the Python packages. Two things
cannot come from pip and are set up by these functions:

* ``install_chem_data``: cctbx's reference data, for the steps clashscore,
  reduce, molprobity, cablam and charts.
* ``build_containers``: the Docker images of AUSPEX (step "auspex") and
  Haruspex (step "haruspex").

Both download a lot, so they ask before starting (pass ``yes=True`` to skip
the question). ``remove_chem_data`` and ``remove_containers`` delete again
what they downloaded or built, for example after trying tfvp out.
Downloads go to ``~/.cache/tfvp`` unless the environment variable
``TFVP_CACHE`` names another folder. The other validation steps need neither.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

CCTBX_VERSION = "2025.11"
CHEM_DATA_FILE = "chem_data-2025.11-pyhe0d8492_0.conda"
CHEM_DATA_URL = f"https://github.com/cctbx/cctbx_project/releases/download/v{CCTBX_VERSION}/{CHEM_DATA_FILE}"
CHEM_DATA_SHA256 = "b157567eeb89a7228c2aa9f9c6a4e6fa4a04250ff063d733950fa6b0d1b5e8f9"
CABLAM_TABLES = [f"cablam.8000.expected.{kind}.stat" for kind in ("general", "gly", "transpro", "cispro")]

DOCKER_FILES = Path(__file__).parent / "validate" / "docker"
AUSPEX_REPOSITORY = "https://github.com/YunyunGao/AUSPEX.git"
HARUSPEX_REPOSITORY = "https://github.com/thorn-lab/haruspex.git"


def cache_dir() -> Path:
    """Folder for downloads: ``$TFVP_CACHE``, else ``~/.cache/tfvp``."""
    return Path(os.environ.get("TFVP_CACHE") or Path.home() / ".cache" / "tfvp").expanduser()


def _confirm(message: str, yes: bool) -> bool:
    print(message)
    if yes:
        return True
    try:
        return input("Go ahead? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# --------------------------------------------------------------------------
# chem_data
# --------------------------------------------------------------------------


def install_chem_data(path: str | Path | None = None, *, yes: bool = False) -> Path:
    """Install cctbx's ``chem_data`` and make the installed cctbx find it.

    chem_data holds the monomer and ligand restraint libraries (used to add
    hydrogens), the Top8000 Ramachandran and rotamer tables and the CaBLAM
    tables. It is a 1.1 GB download (a few minutes) and 4.6 GB on disk.

    Runs in four stages, each skipped when already done: download the
    chem_data package of cctbx's release and check its SHA256; unpack it to
    ``path``; link ``site-packages/chem_data`` of this Python environment to
    ``path`` (where cctbx looks for it); build CaBLAM's cache. Run it again in
    every new environment: only the link is redone there.

    Args:
        path: Where chem_data goes; default ``<cache>/chem_data``. A folder
            that already holds chem_data (e.g. from an earlier setup) is used
            as it is, without downloading.
        yes: Download without asking.

    Returns:
        The chem_data folder.

    Raises:
        ImportError: If cctbx is not installed (``pip install 'tfvp[validate]'``).
        RuntimeError: If the download is declined or fails its checksum, or a
            different ``site-packages/chem_data`` is in the way.
    """
    from tfvp.validate.base import cctbx_missing

    reason = cctbx_missing()
    if reason:
        raise ImportError(reason)
    path = Path(path).expanduser().resolve() if path else cache_dir() / "chem_data"
    if not all((path / "cablam_data" / table).is_file() for table in CABLAM_TABLES):
        if path.exists() and any(path.iterdir()):
            raise RuntimeError(f"{path} exists but holds no chem_data; choose another folder or empty it")
        archive = cache_dir() / CHEM_DATA_FILE
        if not archive.is_file():
            question = (f"chem_data (cctbx {CCTBX_VERSION} reference data) is needed by the steps clashscore,\n"
                        f"reduce, molprobity, cablam and charts. Download: 1.1 GB; 4.6 GB on disk in\n  {path}")
            if not _confirm(question, yes):
                raise RuntimeError("chem_data download declined")
            _download(CHEM_DATA_URL, archive)
        _check_sha256(archive, CHEM_DATA_SHA256)
        _unpack_chem_data(archive, path)
    _link_into_site_packages(path)
    # The package holds only the .data tables; MolProbity's rotamer and Ramachandran checks and CaBLAM
    # read pickled caches of them, built here (and rebuilt if out of date).
    for name, module in (("rotamer and Ramachandran", "rebuild_rotarama_cache"), ("CaBLAM", "rebuild_cablam_cache")):
        print(f"Building the {name} cache...")
        subprocess.run([sys.executable, "-m", f"mmtbx.command_line.{module}"], check=True, stdout=subprocess.DEVNULL)
    from tfvp.validate.base import chem_data_missing

    reason = chem_data_missing()
    if reason:
        raise RuntimeError(f"chem_data was installed but cctbx cannot use it: {reason}")
    print(f"chem_data ready: {path}")
    return path


def _download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    print(f"Downloading {url}")
    urllib.request.urlretrieve(url, partial)
    partial.replace(destination)


def _check_sha256(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        path.unlink()
        raise RuntimeError(f"{path.name} has the wrong SHA256 and was removed; run again to download it anew")


def _unpack_chem_data(archive: Path, destination: Path) -> None:
    """Copy ``site-packages/chem_data`` out of a ``.conda`` package (a ZIP holding a ``.tar.zst``)."""
    import zstandard

    print(f"Unpacking to {destination}...")
    with tempfile.TemporaryDirectory(dir=cache_dir()) as scratch:
        scratch = Path(scratch)
        with zipfile.ZipFile(archive) as package:
            payload = next(name for name in package.namelist()
                           if name.startswith("pkg-") and name.endswith(".tar.zst"))
            with package.open(payload) as source, zstandard.ZstdDecompressor().stream_reader(source) as stream, \
                    tarfile.open(fileobj=stream, mode="r|") as tar:
                # The "data" filter refuses unsafe paths; older Python 3.10/3.11 releases lack it.
                tar.extractall(scratch, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        source = scratch / "site-packages" / "chem_data"
        if not (source / "cablam_data").is_dir():
            raise RuntimeError(f"{archive.name} has no site-packages/chem_data/cablam_data")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            destination.rmdir()  # empty, checked by the caller
        shutil.move(str(source), destination)


def _link_into_site_packages(path: Path) -> None:
    link = Path(sysconfig.get_paths()["purelib"]) / "chem_data"
    if link.is_symlink():
        if link.resolve() == path:
            return
        link.unlink()
    elif link.exists():
        raise RuntimeError(f"{link} exists and is not a link; remove it to use {path}")
    link.symlink_to(path, target_is_directory=True)
    print(f"Linked {link} -> {path}")


# --------------------------------------------------------------------------
# Docker images
# --------------------------------------------------------------------------


def build_containers(*, auspex: bool = False, haruspex: str | None = None, yes: bool = False) -> None:
    """Build the Docker images of the AUSPEX and Haruspex validation steps.

    Needs Git and a running Docker. The tools' sources are cloned to
    ``<cache>/validation-tools`` and built with the Dockerfiles shipped in
    ``tfvp/validate/docker``. Sizes (November 2026):

    * ``auspex:amd64``: ~0.9 GB downloaded, ~2.9 GB on disk, about 3 minutes
      to build on Apple Silicon (emulated). For the "auspex" step (X-ray).
    * ``haruspex:cpu``: ~0.4 GB downloaded, ~1.6 GB on disk. For the
      "haruspex" step (cryo-EM).
    * ``haruspex:gpu``: ~2.8 GB downloaded, ~7 GB on disk; needs Linux with an
      NVIDIA GPU and the NVIDIA Container Toolkit. Used when the environment
      variable ``HARUSPEX_GPU=1`` is set.

    Args:
        auspex: Build ``auspex:amd64``.
        haruspex: ``"cpu"`` or ``"gpu"`` to build that Haruspex image.
        yes: Build without asking.

    Raises:
        ValueError: If nothing or an unknown Haruspex variant is chosen.
        RuntimeError: If Git or Docker is missing, or a build fails.
    """
    if haruspex not in (None, "cpu", "gpu"):
        raise ValueError("haruspex must be 'cpu' or 'gpu'")
    if not auspex and not haruspex:
        raise ValueError("Choose what to build: auspex=True and/or haruspex='cpu' or 'gpu'")
    for tool in ("git", "docker"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} is not installed")
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        raise RuntimeError("Docker is not running (start Docker Desktop on macOS)")
    tools = cache_dir() / "validation-tools"
    if haruspex:
        _build_haruspex(tools / "haruspex", haruspex, yes)
    if auspex:
        _build_auspex(tools / "auspex", yes)


def _clone(repository: str, directory: Path, ref: str) -> None:
    if (directory / ".git").is_dir():
        return
    if directory.exists():
        raise RuntimeError(f"{directory} exists but is not a Git checkout")
    directory.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--depth", "1", "--branch", ref, repository, str(directory)], check=True)


def _docker_build(dockerfile: Path, tag: str, platform_name: str, context: Path) -> None:
    subprocess.run(["docker", "build", "--platform", platform_name, "-f", str(dockerfile), "-t", tag,
                    str(context)], check=True)
    subprocess.run(["docker", "run", "--rm", "--platform", platform_name, tag, "--help"], check=True,
                   capture_output=True)
    print(f"{tag} built.")


def _build_haruspex(directory: Path, variant: str, yes: bool) -> None:
    if variant == "gpu":
        platform_name = "linux/amd64"
        question = ("Haruspex (GPU) for the 'haruspex' step: ~2.8 GB download, ~7 GB on disk.\n"
                    "Needs Linux with an NVIDIA GPU and the NVIDIA Container Toolkit.")
        if platform.system() != "Linux":
            print(f"Warning: Docker on {platform.system()} cannot use an NVIDIA GPU.")
    else:
        native = platform.machine().lower() in ("arm64", "aarch64")
        platform_name = "linux/arm64" if native else "linux/amd64"
        question = f"Haruspex (CPU, {platform_name}) for the 'haruspex' step: ~0.4 GB download, ~1.6 GB on disk."
    if not _confirm(question, yes):
        return
    _clone(HARUSPEX_REPOSITORY, directory, os.environ.get("HARUSPEX_REF", "master"))
    dockerfile = DOCKER_FILES / ("Dockerfile.haruspex-gpu" if variant == "gpu" else "Dockerfile.haruspex")
    (directory / "docker").mkdir(exist_ok=True)
    for file in (dockerfile, DOCKER_FILES / "haruspex_compat.py"):
        shutil.copy(file, directory / "docker" / file.name)
    _docker_build(directory / "docker" / dockerfile.name, f"haruspex:{variant}", platform_name, directory)


def _build_auspex(directory: Path, yes: bool) -> None:
    if not _confirm("AUSPEX for the 'auspex' step (linux/amd64): ~0.9 GB download, ~2.9 GB on disk.", yes):
        return
    _clone(AUSPEX_REPOSITORY, directory, os.environ.get("AUSPEX_REF", "main"))
    shutil.copy(DOCKER_FILES / "auspex-environment.yml", directory / "auspex-environment.yml")
    (directory / ".dockerignore").write_text(".git\n__pycache__\n*.pyc\n")
    _docker_build(DOCKER_FILES / "Dockerfile.auspex", "auspex:amd64", "linux/amd64", directory)


# --------------------------------------------------------------------------
# Removal
# --------------------------------------------------------------------------

IMAGES = ("auspex:amd64", "haruspex:cpu", "haruspex:gpu")


def _size(path: Path) -> str:
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink()) \
        if path.is_dir() else path.stat().st_size
    return f"{total / 1e9:.1f} GB"


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def remove_chem_data(*, yes: bool = False) -> None:
    """Undo ``install_chem_data``: unlink chem_data and delete what was downloaded.

    Removes the ``site-packages/chem_data`` link of this Python environment,
    and deletes the chem_data folder and the downloaded archive only where
    they are in the cache (``$TFVP_CACHE`` or ``~/.cache/tfvp``). A folder
    passed to ``install_chem_data(path)`` is only unlinked, never deleted.
    Other environments linked to the deleted folder lose chem_data too; the
    steps then report it missing until ``install_chem_data`` runs again.

    Args:
        yes: Delete without asking.
    """
    link = Path(sysconfig.get_paths()["purelib"]) / "chem_data"
    cache = cache_dir().resolve()
    target = link.resolve() if link.is_symlink() else None
    delete = [path for path in (cache / "chem_data", cache / CHEM_DATA_FILE) if path.exists()]
    if target and target != cache / "chem_data":
        print(f"{target} was not downloaded by tfvp and is kept; only the link to it is removed.")
    if link.exists() and not link.is_symlink():
        print(f"{link} is not a link made by tfvp and is kept.")
    if not delete and not link.is_symlink():
        print("Nothing to remove.")
        return
    listing = ([f"  link {link}"] if link.is_symlink() else []) + [f"  {path} ({_size(path)})" for path in delete]
    if not _confirm("Remove:\n" + "\n".join(listing), yes):
        return
    if link.is_symlink():
        link.unlink()
    for path in delete:
        _remove(path)
    print("chem_data removed.")


def remove_containers(*, yes: bool = False) -> None:
    """Undo ``build_containers``: delete the AUSPEX and Haruspex images and their sources.

    Deletes the images ``auspex:amd64``, ``haruspex:cpu`` and ``haruspex:gpu``
    (those that exist) and the cloned sources in ``<cache>/validation-tools``.
    Docker's build cache is left alone, as other projects share it; ``docker
    builder prune`` clears it.

    Args:
        yes: Delete without asking.

    Raises:
        RuntimeError: If Docker cannot delete an image, e.g. because a container still uses it.
    """
    images = []
    if shutil.which("docker") and subprocess.run(["docker", "info"], capture_output=True).returncode == 0:
        for tag in IMAGES:
            found = subprocess.run(["docker", "images", "--format", "{{.Size}}", tag], capture_output=True, text=True)
            if found.stdout.strip():
                images.append((tag, found.stdout.split()[0]))
    elif shutil.which("docker"):
        print("Docker is not running, so its images cannot be removed; start it and run this again.")
    tools = cache_dir() / "validation-tools"
    if not images and not tools.exists():
        print("Nothing to remove.")
        return
    listing = [f"  Docker image {tag} ({size})" for tag, size in images]
    if tools.exists():
        listing.append(f"  {tools} ({_size(tools)})")
    if not _confirm("Remove:\n" + "\n".join(listing), yes):
        return
    for tag, _ in images:
        removed = subprocess.run(["docker", "rmi", tag], capture_output=True, text=True)
        if removed.returncode != 0:
            raise RuntimeError(f"Could not remove {tag}: {removed.stderr.strip()}")
    if tools.exists():
        shutil.rmtree(tools)
    print("Validation containers removed.")
