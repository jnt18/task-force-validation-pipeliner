# `auspex`: diffraction data diagnostics

*Open source, with no licensed counterpart: the original pipeline also used open-source tools or a web service for this check.*

**Applies to:** entries with deposited structure factors (X-ray, neutron, MicroED) · **Needs:**
the `validate` extra, the AUSPEX Docker image · **Output:**
`validation/auspex/amplitudes.jpg`, `intensities.jpg`

## What it checks

Problems in the diffraction experiment, such as ice crystals in the sample
(ice rings) or diffraction spots behind the beam stop that were integrated
anyway, cannot be fixed after the experiment, but data treated accordingly
give a better model [2]. AUSPEX plots the intensities and
amplitudes, their uncertainties and their ratio against resolution. Ice rings
show up as a bias of the distribution at characteristic resolutions, and
AUSPEX flags them automatically; other pathologies, such as a bad beam-stop
mask, are recognised in the plots [1, 2, 3]. The task
force's examples include ice rings in a SARS-CoV main protease entry (2hob)
[2].

## What `tfvp` does

Converts the deposited structure factors (`{id}-sf.cif`) to MTZ and runs
AUSPEX with `--single-figure`, as the task force did, which gives one
three-panel image per data type: `amplitudes.jpg` and, where intensities
were deposited, `intensities.jpg`. AUSPEX's ice-ring scores and its count of
beamstop-shadow outliers (NEMOs) are read from its output and shown in the
entry's README. AUSPEX runs in a Docker image built from its source
(`tfvp.build_containers(auspex=True)`, ~2.9 GB), one container per run.

| Metric | Meaning | Better |
|---|---|---|
| `ice_ring_score_max` | Highest ice-ring score (Helcaraxe: 0 no ice ring, 1 significant) | lower |
| `nemo_count` | Reflections flagged as beamstop-shadow outliers | lower |

Options: `timeout` (seconds, default 1800), `extra_args` (more AUSPEX
arguments).

Differences from the task force: the MTZ is not copied into the AUSPEX
folder, and there are no hand-written comments; the plots are the same (5rl4).

## Software and licence

AUSPEX (<https://github.com/YunyunGao/AUSPEX>, <https://auspex.physnet.uni-hamburg.de>)
is free software under the GNU LGPL 3.0 or later. `tfvp` does not
distribute it: `build_containers` builds the image on your machine from
AUSPEX's repository, with a smaller environment file
(`tfvp/validate/docker/auspex-environment.yml`), and runs the unchanged
program.

## References

1. Thorn, A., Parkhurst, J., Emsley, P., Nicholls, R. A., Vollmar, M., Evans, G. & Murshudov, G. N. (2017). AUSPEX: a graphical tool for X-ray diffraction data analysis. *Acta Cryst.* D73, 729–737. <https://doi.org/10.1107/S205979831700969X>
2. Coronavirus Structural Task Force. *The procedure.* insidecorona.net. <https://insidecorona.net/the-procedure/>
3. Kirn, C. (2026). *Validation pipeline.* Unpublished summary of the Coronavirus Structural Task Force's validation scripts, 12 November 2026.
