# `tfvp/validate/docker`

The Dockerfiles of the steps that run in containers, built on your
machine by `tfvp.build_containers()` (`tfvp.validate.install`) and run by
`tfvp.validate.docker_service`.

| File | Contents |
|---|---|
| `Dockerfile.auspex`, `auspex-environment.yml` | AUSPEX and its conda environment |
| `Dockerfile.haruspex`, `Dockerfile.haruspex-gpu` | Haruspex, on CPU or GPU |
| `haruspex_compat.py` | Runs Haruspex's trained network on TensorFlow 2 inside the container |
