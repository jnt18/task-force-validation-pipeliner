# `haruspex`: secondary structure in cryo-EM maps

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** cryo-EM entries · **Needs:** the Haruspex Docker image;
the `render` extra for the image · **Output:** `validation/haruspex/`

## What it checks

Haruspex is a neural network that annotates a cryo-EM reconstruction: it
assigns each part of the map to α-helix, β-sheet or nucleic acid
[1]. The task force ran it on every cryo-EM map "to evaluate which
secondary structures can be recognized automatically in the map": where the
model has a helix but Haruspex finds none, the map may not support it
[2, 3].

## What `tfvp` does

Runs Haruspex on the entry's primary map and keeps the helix, sheet and
RNA/DNA maps in `validation/haruspex/`. With the `render` extra (PyVista
[4]) it also draws them in the task force's colours as
`haruspex_render.jpg`. Haruspex runs in a Docker image built from its source
(`tfvp.build_containers(haruspex="cpu")`, ~1.6 GB; `"gpu"` on Linux with an
NVIDIA GPU, used with `HARUSPEX_GPU=1`). The maps are identical to the task
force's (6nur); the image's contour levels only approximate the original
ChimeraX thresholds, which were not recorded.

Options: `timeout` (seconds, default 3600), `extra_args`, `render` (default
`True`).

Haruspex rescales a map to its working voxel size and back; rounding could
leave its prediction a voxel larger than the map (12sn: 385 vs 384 voxels per
axis), and Haruspex then failed. `tfvp`'s shim makes the scaling back land
on the map's shape exactly. Images built before this change need rebuilding:
`tfvp.build_containers(haruspex="cpu")`.

## Software and licence

Haruspex (<https://github.com/thorn-lab/haruspex>) is MIT-licensed,
including its trained network. `tfvp` builds the image on your machine from
that repository. Haruspex was written for TensorFlow 1; `tfvp` adds a small
shim (`haruspex_compat.py`, part of `tfvp`) that runs the unchanged code on
TensorFlow 2.8 and fixes the rescaling described above.

## References

1. Mostosi, P., Schindelin, H., Kollmannsberger, P. & Thorn, A. (2020). Haruspex: a neural network for the automatic identification of oligonucleotides and protein secondary structure in cryo-electron microscopy maps. *Angew. Chem. Int. Ed.* 59, 14788–14795. <https://doi.org/10.1002/anie.202000421>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
4. Sullivan, C. B. & Kaszynski, A. A. (2019). PyVista: 3D plotting and mesh analysis through a streamlined interface for the Visualization Toolkit (VTK). *J. Open Source Softw.* 4(37), 1450. <https://doi.org/10.21105/joss.01450>
