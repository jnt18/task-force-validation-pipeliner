"""X-ray data diagnostics (``validation/Xtriage_output.log``) for one entry.

Replaces ``phenix.xtriage $c.pdb $c.mtz`` from the original
``run_xtriage.sh`` with cctbx's ``mmtbx.scaling.xtriage``. Differences from
the original approach:

* The MTZ is converted from the deposited structure factors, so intensities
  are analysed whenever they were deposited. The original analysed REFMAC map
  coefficients from RCSB EDMaps, which carry amplitudes only. On the same MTZ
  the results are identical.
* The observed array is chosen explicitly (merged intensities, else
  amplitudes) and named on the first line of the log.
* The original README quoted resolution, completeness and I/sigma from the
  mmCIF header; here they come from this analysis.
"""

from __future__ import annotations

from pathlib import Path

from tfvp.validate.base import Entry, Metric, ValidationStep, cctbx_missing


class XtriageStep(ValidationStep):
    """Choose the observed data and run the xtriage analysis."""

    name = "xtriage"
    file_types = ("mtz",)
    version = 2  # 2: refinement resolution recorded next to the data's extent
    metrics = {
        "d_min": Metric("Resolution", better="lower", unit="Å"),
        "completeness": Metric("Completeness", better="higher", unit="%"),
        "i_over_sigma": Metric("I/sigma", better="higher"),
    }

    @classmethod
    def missing_requirements(cls) -> str | None:
        return cctbx_missing()

    def check_input(self, entry: Entry):
        if not entry.is_diffraction:
            return f"not_applicable: xtriage needs diffraction data, method is {entry.exp_method!r}"
        return None if entry.files.get("mtz") else "no_input: no .mtz file found"

    def output_dir(self, entry: Entry) -> Path:
        return entry.validation_dir

    def target(self, entry: Entry) -> Path:
        return entry.validation_dir / "Xtriage_output.log"

    def is_complete(self, entry: Entry) -> bool:
        target = self.target(entry)
        return target.is_file() and target.stat().st_size > 0

    @staticmethod
    def choose_observed_array(mtz_path):
        """Pick the observed data array to analyse.

        Intensities are preferred; files that only carry amplitudes (e.g.
        PanDDA group depositions with just FP,SIGFP) fall back to those, as
        xtriage itself does. A single candidate is used as is; otherwise the
        merged, non-anomalous array (e.g. IMEAN,SIGIMEAN rather than
        I(+),SIGI(+),I(-),SIGI(-)) wins.

        Args:
            mtz_path: Reflection file to inspect.

        Returns:
            ``(obs_label, label_string)``: the label to pass to xtriage and a
            description of the whole array.

        Raises:
            RuntimeError: If there is no usable array, or several merged ones.
        """
        from iotbx.reflection_file_reader import any_reflection_file

        arrays = [
            array
            for array in any_reflection_file(mtz_path).file_content().as_miller_arrays()
            if array.info() is not None and array.sigmas() is not None
        ]
        candidates = [a for a in arrays if a.is_xray_intensity_array()] or [
            a for a in arrays if a.is_xray_amplitude_array()
        ]
        if not candidates:
            raise RuntimeError(f"No observed X-ray intensity or amplitude arrays found in {mtz_path}")
        if len(candidates) > 1:
            merged = [array for array in candidates if not array.anomalous_flag()]
            if len(merged) != 1:
                labels = "\n  ".join(a.info().label_string() for a in candidates)
                raise RuntimeError(f"Several observed arrays in {mtz_path}, cannot choose:\n  {labels}")
            candidates = merged
        info = candidates[0].info()
        return info.labels[0], info.label_string()

    def execute(self, entry: Entry):
        from mmtbx.scaling.xtriage import run as run_xtriage

        mtz_path = str(entry.files["mtz"])
        labels, description = self.choose_observed_array(mtz_path)
        with self.target(entry).open("w") as stream:
            print(f"Xtriage observed data: {description}", file=stream)
            # Never pass data_file_name: xtriage writes a pickle of its data to
            # that path, so passing the MTZ would replace it.
            result = run_xtriage(args=[mtz_path, f"scaling.input.xray_data.obs_labels={labels}"],
                                 command_name="xtriage.py", return_result=True, out=stream)
        return result, description

    def summarize(self, entry: Entry, result) -> dict:
        analyses, description = result
        summary = analyses.data_summary
        d_max, d_min = summary.d_max_min
        return {
            "log": entry.rel(self.target(entry)),
            "observed_array": description,
            "d_min": float(d_min),
            "d_max": float(d_max),
            "completeness": None if summary.completeness is None else 100.0 * float(summary.completeness),
            "i_over_sigma": float(analyses.data_strength_and_completeness.overall_i_sig_i),
            "space_group": str(summary.space_group),
            # The deposited data may extend beyond the resolution the model was
            # refined to (1uk4: data to 2.21 Å, refined at 2.5 Å); the README shows both.
            "d_min_refinement": _refinement_resolution(entry.model_path),
        }


def _refinement_resolution(model_path) -> float | None:
    """The high-resolution limit of refinement from the model's header, if it has one."""
    import gemmi

    try:
        value = gemmi.read_structure(str(model_path)).resolution if model_path else 0
    except (OSError, RuntimeError, ValueError):
        return None
    return float(value) if value and value > 0 else None
