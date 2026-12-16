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

from tfvp.methods import EM_METHOD
from tfvp.validate.base import NotApplicable, ValidationStep, is_em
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
    """Run Haruspex on an EM entry's primary map and render the result (``validation/haruspex``).

    Parameters of ``run``:

        method: The entry's experimental method(s); cryo-EM only.
        em_map_path: The map (the primary one: full maps before half maps and masks).
        out_dir: ``validation/haruspex``.

    Args:
        service: Shared ``ContainerService`` for the Haruspex image, or
            ``None`` to start a container per entry.
        **options: ``timeout`` (seconds, default 3600), ``extra_args`` and
            ``render`` (default True).
    """

    name = "haruspex"
    applies_to = (EM_METHOD,)

    @classmethod
    def missing_requirements(cls) -> str | None:
        return image_missing(HARUSPEX_IMAGE, f"tfvp.build_containers(haruspex={'gpu' if HARUSPEX_GPU else 'cpu'!r})")

    def __init__(self, *, service=None, **options):
        super().__init__(**options)
        self.service = service

    def run(self, method: str, em_map_path: Path, out_dir: Path) -> dict:
        if not is_em(method):
            raise NotApplicable(f"method is {method!r}")
        in_map, work_dir = Path(em_map_path).resolve(), Path(out_dir).resolve()
        args = ["-d", "map-predict", str(in_map), "-o", str(work_dir), *(self.options.get("extra_args") or [])]
        process, written = run_tool(self.service, HARUSPEX_IMAGE, HARUSPEX_PLATFORM, args, work_dir,
                                    inputs=[in_map], timeout=self.options.get("timeout", 3600), ignore=LOG_NAMES,
                                    run_args=HARUSPEX_RUN_ARGS)
        (work_dir / "haruspex_stdout.log").write_text(process.stdout or "")
        (work_dir / "haruspex_stderr.log").write_text(process.stderr or "")
        if not written:
            raise RuntimeError("Haruspex exited cleanly but wrote no output (see haruspex_stdout.log)")
        render = render_maps(written, work_dir / RENDER_NAME) if self.options.get("render", True) else None
        return {
            "directory": Path(out_dir),
            "map": Path(em_map_path),
            "files": written,
            "render": render,
        }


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
