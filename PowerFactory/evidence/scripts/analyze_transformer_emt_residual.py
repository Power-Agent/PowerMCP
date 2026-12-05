"""Read-only offline reproduction of the saved YNd11 EMT characteristic traces.

Requires lab_transformer_emt_saturation_check.py in the same folder.
Does not import PowerFactory, alter evidence or change the Lab test script.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from lab_transformer_emt_saturation_check import reference_current, analyze as response_analyze

START = .04
REPRODUCTION_ABS_TOL = 1e-8


def analyze(data):
    if not data.get("restored") or not data.get("cleanup_ok") or data.get("remaining_objects"):
        raise ValueError("Input does not confirm restoration and cleanup")
    rows = data.get("rows", [])
    expected_cases = {(mode, voltage, step) for mode in ("linear", "polynomial")
                      for voltage in (.8, 1.6) for step in (50e-6, 25e-6)}
    actual_cases = {(r["model"], r["voltage_setpoint_pu"], r["time_step_s"]) for r in rows}
    if len(rows) != 8 or actual_cases != expected_cases:
        raise ValueError("Expected the complete eight-run diagnostic matrix")
    results = []
    for row in rows:
        typ = row["retained_type"]
        if not (typ["tr2cn_h"] == "YN" and typ["tr2cn_l"] == "D" and typ["nt2ag"] == 11
                and typ["iLimb"] == 3 and typ["iIntDelta"] == 0 and typ["iHyster"] == 0
                and typ["pfe"] == 0 and typ["itrmt"] in (0, 2)):
            raise ValueError("Outside the observed lossless three-limb YNd11 diagnostic scope")
        trace = row["trace"]
        if not trace or trace[0][0] > 1e-6 or trace[-1][0] < .1 - 1e-6:
            raise ValueError("Incomplete trace interval")
        if any(len(r) != 7 or not all(math.isfinite(v) for v in r) for r in trace):
            raise ValueError("Invalid or nonfinite trace values")
        if any(b[0] <= a[0] for a, b in zip(trace, trace[1:])):
            raise ValueError("Trace times not strictly increasing")
        points = [r for r in trace if r[0] >= START]
        if len(points) < 100:
            raise ValueError("Insufficient comparison samples")
        comparisons = []
        zero = [(r[1] + r[3] + r[5]) / 3 for r in points]
        for phase in range(3):
            args = (typ["xmlin"], typ["xmair"], typ["psi0"], typ["ksat"], typ["itrmt"])
            raw_errors, projected_errors, peaks = [], [], []
            for r, common in zip(points, zero):
                flux, current = r[1 + 2 * phase], r[2 + 2 * phase]
                raw = reference_current(flux, *args)
                projected = reference_current(flux - common, *args)
                raw_errors.append(current - raw)
                projected_errors.append(current - projected)
                peaks.append(abs(projected))
            comparisons.append(dict(phase="ABC"[phase],
                raw_reference_max_abs_error_pu=max(map(abs, raw_errors)),
                projected_reference_max_abs_error_pu=max(map(abs, projected_errors)),
                projected_reference_rms_error_pu=math.sqrt(sum(e * e for e in projected_errors) / len(points)),
                reference_peak_pu=max(peaks),
                reproduced=max(map(abs, projected_errors)) <= REPRODUCTION_ABS_TOL))
        results.append(dict(model=row["model"], voltage_setpoint_pu=row["voltage_setpoint_pu"],
            time_step_s=row["time_step_s"], samples=len(points),
            maximum_abs_common_flux_pu=max(map(abs, zero)), phases=comparisons,
            updated_response_checker=response_analyze(trace, typ, typ["itrmt"])))
    return dict(scope="Offline reproduction of one saved lossless three-limb YNd11 experiment",
        flux_projection="psi_j_positive_negative = psi_j - (psi_a + psi_b + psi_c)/3",
        reason="Test whether the nonlinear comparison must exclude the measured common/zero-sequence flux component",
        fitted_parameters=False, time_shift=False, trace_resampling=False,
        reproduction_absolute_tolerance_pu=REPRODUCTION_ABS_TOL,
        all_response_checks_passed=all(r["updated_response_checker"]["reference_passed"] for r in results),
        all_traces_reproduced=all(p["reproduced"] for r in results for p in r["phases"]), rows=results,
        limitations=["Original Lab JSON and its original pass/fail analysis remain unchanged.",
            "Projection evaluated on recorded data; not a new simulation or independent time-trajectory solution.",
            "Do not extend this channel interpretation to five-limb, YNyn, internal-delta or lossy configurations without validation.",
            "No proof of full paper-model equivalence, inrush, remanence or hysteresis behavior."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    original_bytes = args.source.read_bytes()
    report = analyze(json.loads(original_bytes))
    report["source_filename"] = args.source.name
    report["source_sha256"] = hashlib.sha256(original_bytes).hexdigest()
    report["analysis_script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["reference_script_sha256"] = hashlib.sha256(Path(__file__).with_name("lab_transformer_emt_saturation_check.py").read_bytes()).hexdigest()
    if args.source.read_bytes() != original_bytes:
        raise RuntimeError("Source evidence changed during analysis")
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(dict(all_traces_reproduced=report["all_traces_reproduced"], output=str(args.output))))


if __name__ == "__main__":
    main()
