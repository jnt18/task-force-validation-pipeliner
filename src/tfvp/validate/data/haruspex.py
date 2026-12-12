"""Haruspex secondary-structure annotation of cryo-EM maps (``validation/haruspex``).

Haruspex is a neural network that splits a cryo-EM map into helix, sheet and
RNA/DNA maps. The original pipeline ran a local Haruspex installation and its
README linked the resulting maps on Zenodo and showed an image of them
rendered in ChimeraX (``{id}_haruspex.jpg``). Here Haruspex runs from a Docker
image (see ``docker_service.py``), its maps are stored in the entry folder,
and the image (``haruspex_render.jpg``) is rendered with PyVista. The maps are
identical to the original ones (6nur); the image uses the same colours and
viewing direction, but its contour levels are approximations, because the
original thresholds were not recorded.
"""

from __future__ import annotations

import logging
import os
import platform
from pathlib import Path

from tfvp.validate.base import Entry, ValidationStep
from tfvp.validate.docker_service import image_missing, run_tool

logger = logging.getLogger(__name__)

# Images are built by tfvp.build_containers(). Set HARUSPEX_GPU=1
# to use the NVIDIA GPU image (Linux only); HARUSPEX_IMAGE/HARUSPEX_PLATFORM
# override the image and platform.
HARUSPEX_GPU = os.environ.get("HARUSPEX_GPU", "").lower() in ("1", "true", "yes")
_NATIVE = "linux/arm64" if platform.machine().lower() in ("arm64", "aarch64") else "linux/amd64"
HARUSPEX_IMAGE = os.environ.get("HARUSPEX_IMAGE", "haruspex:gpu" if HARUSPEX_GPU else "haruspex:cpu")
HARUSPEX_PLATFORM = os.environ.get("HARUSPEX_PLATFORM", "linux/amd64" if HARUSPEX_GPU else _NATIVE)
HARUSPEX_RUN_ARGS = ["--gpus", "all"] if HARUSPEX_GPU else []
MAP_SUFFIXES = (".mrc", ".map", ".ccp4")
SKIP_IN_NAME = ("half", "mask", "msk")  # prefer the full map over half maps and masks
RENDER_NAME = "haruspex_render.jpg"
LOG_NAMES = {"haruspex_stdout.log", "haruspex_stderr.log", RENDER_NAME}
# Map class -> (file-name keywords, colour, contour level). Haruspex writes
# probability-like maps (0..~0.2); fixed low levels, tuned on 6nur against the
# original pipeline's ChimeraX image, show the same detail. The nucleotide map
# has a much lower maximum, so it needs its own, lower level.
RENDER_CLASSES = {
    "helix": (("helix",), "#c8202e", 0.014),
    "sheet": (("sheet", "strand"), "#2a78b5", 0.003),
    "nucleotide": (("npair", "nuc", "rna", "dna"), "#e08a00", 0.001),
}


class HaruspexStep(ValidationStep):
    """Run Haruspex on an EM entry's primary map and render the result.

    Args:
        skip_existing: Skip entries that already have Haruspex maps.
        service: Shared ``ContainerService`` for the Haruspex image, or
            ``None`` to start a container per entry.
        **options: ``timeout`` (seconds, default 3600), ``extra_args`` and
            ``render`` (default True).
    """

    name = "haruspex"
    file_types = ("em_map",)

    @classmethod
    def missing_requirements(cls) -> str | None:
        return image_missing(HARUSPEX_IMAGE, f"tfvp.build_containers(haruspex={'gpu' if HARUSPEX_GPU else 'cpu'!r})")

    def __init__(self, *, skip_existing=True, service=None, **options):
        super().__init__(skip_existing=skip_existing, **options)
        self.service = service
        self.map_path = None

    def check_input(self, entry: Entry):
        if not entry.is_em:
            return f"not_applicable: exp_method is {entry.exp_method!r}"
        self.map_path = find_map(entry.path)
        return None if self.map_path else "no_input: no .mrc/.map/.ccp4 file found"

    def output_dir(self, entry: Entry) -> Path:
        return entry.haruspex_dir

    def is_complete(self, entry: Entry) -> bool:
        directory = entry.haruspex_dir
        return directory.is_dir() and any(p.is_file() and p.name not in LOG_NAMES for p in directory.iterdir())

    def execute(self, entry: Entry) -> list[Path]:
        in_map, out_dir = Path(self.map_path).resolve(), entry.haruspex_dir.resolve()
        args = ["-d", "map-predict", str(in_map), "-o", str(out_dir), *(self.options.get("extra_args") or [])]
        process, written = run_tool(self.service, HARUSPEX_IMAGE, HARUSPEX_PLATFORM, args, out_dir,
                                    inputs=[in_map], timeout=self.options.get("timeout", 3600), ignore=LOG_NAMES,
                                    run_args=HARUSPEX_RUN_ARGS)
        (out_dir / "haruspex_stdout.log").write_text(process.stdout or "")
        (out_dir / "haruspex_stderr.log").write_text(process.stderr or "")
        if not written:
            raise RuntimeError("Haruspex exited cleanly but wrote no output (see haruspex_stdout.log)")
        if self.options.get("render", True):
            image = render_maps(written, out_dir / RENDER_NAME)
            written += [image] if image else []
        return written

    def format_result(self, result: list[Path]) -> str:
        return f"done ({len(result)} files)"

    def summarize(self, entry: Entry, result: list[Path]) -> dict:
        render = next((p for p in result if p.name == RENDER_NAME), None)
        return {
            "directory": entry.rel(entry.haruspex_dir),
            "map": entry.rel(self.map_path),
            "files": [entry.rel(p) for p in result if p.name != RENDER_NAME],
            "render": entry.rel(render) if render else None,
        }


def find_map(directory):
    """Primary density map in an entry folder.

    Full maps are preferred over half maps and masks; compressed maps (.gz)
    are ignored, so gunzip them first.

    Args:
        directory: Entry folder.

    Returns:
        Path of the map, or ``None`` if the folder has none.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return None
    maps = sorted(p for p in directory.iterdir() if p.is_file() and p.name.lower().endswith(MAP_SUFFIXES))
    primary = [p for p in maps if not any(word in p.name.lower() for word in SKIP_IN_NAME)]
    return (primary or maps or [None])[0]


def render_maps(maps, out_path, size=(2000, 2000), smooth_sigma=0.3, levels=None,
                min_blob_voxels=8, view="xy", zoom=1.1):
    """Render Haruspex's class maps as coloured surfaces on black in one image.

    The defaults approximate the original pipeline's images (rendered in
    ChimeraX at hand-picked thresholds that were not recorded): fine,
    barely smoothed surfaces with some loose specks, the camera looking down
    the map's z axis. The levels were tuned on 6nur (EMD-0520).

    Args:
        maps: Files written by Haruspex; the ``.mrc`` maps are used.
        out_path: Image to write (format from the suffix).
        size: Image size in pixels.
        smooth_sigma: Gaussian smoothing in voxels before contouring (0 = none).
        levels: Contour level per class (``"helix"``, ``"sheet"``,
            ``"nucleotide"``); missing classes use the ``RENDER_CLASSES`` level.
        min_blob_voxels: Drop disconnected specks smaller than this. The
            camera is fitted to each map's largest connected region, so
            remaining specks never shrink the structure in the image.
        view: Camera direction: ``"xy"``, ``"xz"``, ``"yz"`` or ``"iso"``.
        zoom: Camera zoom after fitting the scene.

    Returns:
        ``out_path``, or ``None`` if nothing could be rendered. Never raises:
        rendering is optional.
    """
    try:
        import mrcfile
        import numpy as np
        import pyvista as pv
        from scipy.ndimage import gaussian_filter, label
    except ImportError as exc:
        logger.warning("Skipping Haruspex render (missing dependency): %s", exc)
        return None
    levels = levels or {}
    try:
        pv.OFF_SCREEN = True
        plotter = pv.Plotter(off_screen=True, window_size=list(size))
        plotter.set_background("black")
        meshes, fit = 0, []
        for name, (keywords, color, default_level) in RENDER_CLASSES.items():
            map_file = next((p for p in maps if p.suffix.lower() == ".mrc"
                             and any(k in p.stem.lower() for k in keywords)), None)
            if map_file is None:
                continue
            with mrcfile.open(str(map_file), permissive=True) as mrc:
                data = np.asarray(mrc.data, dtype=np.float32)
                spacing = tuple(float(v) or 1.0 for v in (mrc.voxel_size.x, mrc.voxel_size.y, mrc.voxel_size.z))
            if smooth_sigma:
                data = gaussian_filter(data, sigma=smooth_sigma)
            level = levels.get(name, default_level)
            if not float(data.min()) < level < float(data.max()):
                logger.warning("Haruspex render: %s map has nothing above %g, skipping", name, level)
                continue
            labels, count = label(data > level)
            if count:
                sizes = np.bincount(labels.ravel())
                sizes[0] = 0  # label 0 is background
                core = np.nonzero(labels == sizes.argmax())  # (z, y, x) indices
                fit.append([(index.min() * step, index.max() * step)
                            for index, step in zip(core[::-1], spacing)])
                if min_blob_voxels:  # remove small disconnected specks before contouring
                    small = sizes < min_blob_voxels
                    small[0] = False
                    data = data.copy()
                    data[small[labels]] = data.min()
            # mrcfile arrays are (z, y, x); PyVista wants (x, y, z) with x fastest.
            grid = pv.ImageData(dimensions=data.shape[::-1], spacing=spacing)
            grid.point_data["density"] = data.ravel()
            surface = grid.contour([level], scalars="density")
            if surface.n_points:
                plotter.add_mesh(surface, color=color, smooth_shading=True,
                                 ambient=0.25, diffuse=0.75, specular=0.4, specular_power=25)
                meshes += 1
        if not meshes:
            plotter.close()
            logger.warning("Haruspex render: no surfaces to draw")
            return None
        try:  # soft depth shading, like ChimeraX "lighting soft", where supported
            bounds = plotter.bounds
            extent = max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])
            plotter.enable_ssao(radius=0.03 * extent, bias=0.005 * extent)
            plotter.enable_anti_aliasing("fxaa")
        except Exception as exc:  # noqa: BLE001
            logger.info("Haruspex render: shading effects unavailable (%s)", exc)
        plotter.camera_position = view
        plotter.reset_camera(bounds=[f(edge[i] for edge in axis) for axis in zip(*fit)
                                     for i, f in ((0, min), (1, max))] if fit else None)
        plotter.camera.zoom(zoom)
        plotter.screenshot(str(out_path))
        plotter.close()
        return Path(out_path)
    except Exception as exc:  # noqa: BLE001 - rendering must never break the pipeline
        logger.warning("Haruspex render failed: %s", exc)
        return None
