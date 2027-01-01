"""Score the raw stage 3 traces of the Table 16 grounding with the pass marks of the sealed matrix."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

import reference as ref
import stage3_matrix as matrix


P_SEALED = matrix.P_HERE / "sealed_v3"
F_READBACK_TOLERANCE = 1e-6
A_CURRENT = np.array([s.endswith("_ka") for s in ref.T_CHANNELS])


def phasor(a_time, a_values, f_hz, f_stop_s):
    """
    Return the peak phasor of every channel in the last full cycle.

    Inputs:
        - a_time (ndarray), a_values (ndarray): Samples in rows.
        - f_hz (float), f_stop_s (float): Nominal frequency and end time.

    Outputs:
        - ndarray: Complex phasor per channel.

    Notes:
        - method (text): Least squares with a constant, so a direct current does not disturb the result.
    """
    a_window = a_time > f_stop_s - 1 / f_hz
    a_angle = 2 * math.pi * f_hz * a_time[a_window]
    a_base = np.column_stack([np.cos(a_angle), -np.sin(a_angle), np.ones(a_window.sum())])
    a_fit = np.linalg.lstsq(a_base, a_values[a_window], rcond=None)[0]
    return a_fit[0] + 1j * a_fit[1]


def verdict(a_trace, l_channels, d_row, d_plan):
    """
    Apply the pass marks to one trace.

    A solver with fixed steps can switch anywhere inside the step after the event time. The comparison therefore
    tries the start, the middle and the end of this step and keeps the best one, which is stored.

    Inputs:
        - a_trace (ndarray): Time in s and the recorded channels.
        - l_channels (list): Channel names of the columns after the time.
        - d_row (dict), d_plan (dict): Sealed row and matrix.

    Outputs:
        - tuple: List of failed pass marks, which is empty for a pass, and the measured figures.

    Notes:
        - sign (text): PowerFactory counts the current of a single-phase source from the source to the terminal. The
          sign of every current is therefore taken from the comparison and stored. It is no pass mark. Voltages have
          no free sign.
    """
    d_marks, f_hz = d_plan["acceptance"], d_row["type_fields"]["frnom"]
    t_wanted = [s for s in ref.T_CHANNELS if s != "coil_ka" or d_row["coil_ohm"] is not None]
    if list(l_channels) != t_wanted:
        return ["channels"], {}
    # PowerFactory prints the first sample before it solves the first step, and it can print two samples for one time,
    # for example at the fault or at the end.
    a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)][1:]
    a_time = a_trace[:, 0]
    a_actual = np.zeros((len(a_time), len(ref.T_CHANNELS)))
    a_actual[:, [ref.T_CHANNELS.index(s) for s in l_channels]] = a_trace[:, 1:]
    l_failed = []
    f_step_s = float(np.diff(a_time).max())
    if f_step_s > 1.02 * d_plan["step_s"]:
        l_failed.append("step")
    a_mean = matrix.smooth(a_time)
    a_smooth = matrix.smooth(a_actual)
    l_tries = []
    for f_part in d_marks["fault_instants_in_steps"]:
        f_fault_s = d_row["fault_s"] + f_part * d_plan["step_s"]
        a_own = matrix.smooth(ref.Network(d_row).simulate(a_time, f_fault_s))
        a_late = a_mean > f_fault_s + d_marks["fault_current_from_s"]
        a_sign = np.where(A_CURRENT & ((a_smooth * a_own)[a_late].sum(0) < 0), -1., 1.)
        a_actual = a_smooth * a_sign
        a_peak = matrix.peaks(a_mean, a_own, f_fault_s)
        d_waveform = matrix.deviations(a_mean, a_actual, a_own, f_fault_s, a_peak)
        l_tries.append((max(d_waveform.values()), f_part, f_fault_s, a_own, a_sign, a_actual, a_peak, d_waveform))
    _, f_part, f_fault_s, a_own, a_sign, a_actual, a_peak, d_waveform = min(l_tries, key=lambda t: t[0])
    l_failed += [f"waveform {s}" for s, f in d_waveform.items() if not f <= d_marks["waveform_relative_to_peak"]]

    # Before the fault there is no earth current, and the bolted fault holds phase A at zero afterwards.
    a_before, a_after = a_mean < f_fault_s - f_step_s, a_mean > f_fault_s + d_marks["waveform_from_s"]
    a_scale = a_peak.copy()
    a_scale[4] = np.abs(a_own[a_before, 4]).max()
    a_scale[a_scale == 0] = 1.
    f_healthy = float((np.abs(a_actual - a_own)[a_before].max(0) / a_scale).max())
    f_bolted = float(np.abs(a_actual[a_after, 4]).max() / a_scale[4])
    l_failed += [s for s, f in (("healthy network", f_healthy), ("phase A after the fault", f_bolted))
                 if not f <= d_marks["healthy_relative_to_peak"]]

    a_phasor = [phasor(a_mean, a, f_hz, d_plan["stop_s"]) for a in (a_actual, a_own)]
    d_phasor = {s: float(abs(a_phasor[0][i] - a_phasor[1][i]) / abs(a_phasor[1][i]))
                for i, s in enumerate(ref.T_CHANNELS) if s in d_waveform}
    l_failed += [f"phasor {s}" for s, f in d_phasor.items() if not f <= d_marks["phasor_relative"]]

    d_controls = {}
    for s_model in d_row["prediction"]["controls"]:
        a_wrong = matrix.smooth(ref.Network(d_row, s_model).simulate(a_time, f_fault_s))
        d_error = matrix.deviations(a_mean, a_actual, a_wrong, f_fault_s, a_peak)
        d_controls[s_model] = max(d_error[s] for s in matrix.T_CONTROL_CHANNELS)
        if d_controls[s_model] <= d_marks["waveform_relative_to_peak"]:
            l_failed.append(f"control {s_model}")
    return l_failed, dict(
        waveform=d_waveform, phasor=d_phasor, healthy=f_healthy, bolted_phase=f_bolted, wrong_models=d_controls,
        fault_instant_in_steps=f_part, largest_step_s=f_step_s,
        current_sign={s: float(a_sign[ref.T_CHANNELS.index(s)]) for s in l_channels if s.endswith("_ka")})


def readback_problems(d_row, d_record):
    """Return the names of all fields of the type and the grounding that differ from the sealed values."""
    l_problems = []
    d_read = d_record.get("readback", {})
    l_wanted = [("transformer_type", d_row["type_fields"]), ("transformer", d_row["element_fields"])]
    l_wanted += [(d["role"], d["fields"]) for d in d_row["grounding_elements"]]
    for s_record, d_fields in l_wanted:
        for s_field, expected in d_fields.items():
            value = d_read.get(s_record, {}).get(s_field)
            b_equal = value == expected if value is None or isinstance(expected, str) else (
                abs(value - expected) <= max(F_READBACK_TOLERANCE * abs(expected), 1e-9))
            if not b_equal:
                l_problems.append(f"readback {s_record} {s_field}")
    return l_problems


def score_launch(p_results):
    """
    Score all runs of the main launch.

    Inputs:
        - p_results (Path): Folder with the summary and the raw rows.

    Outputs:
        - dict: Checks of the launch and the result of each run.
    """
    p_matrix = P_SEALED / "stage3_sealed.json"
    d_plan = json.loads(p_matrix.read_bytes())
    (p_summary,), (p_rows,) = p_results.glob("*_summary.json"), p_results.glob("*_rows.ndjson")
    d_summary = json.loads(p_summary.read_bytes())
    l_records = [json.loads(s) for s in p_rows.read_text("utf-8").splitlines()]

    def sha256(p_file):
        """Return the SHA-256 of a file."""
        return hashlib.sha256(p_file.read_bytes()).hexdigest()

    d_checks = dict(
        launch=d_summary["launch"] == "main", matrix=d_summary["matrix_sha256"] == sha256(p_matrix),
        runner=d_summary["runner_sha256"] == sha256(P_SEALED / "emt_runner.py"),
        rows=d_summary["rows_sha256"] == sha256(p_rows),
        complete=[d["id"] for d in l_records] == [d["id"] for d in d_plan["rows"]],
        project_unchanged=d_summary["success"] and not d_summary["project_differences"])
    l_runs = []
    for d_row, d_record in zip(d_plan["rows"], l_records):
        l_problems = readback_problems(d_row, d_record)
        if d_record["id"] != d_row["id"] or not d_record["success"]:
            l_problems.append("run not recorded")
        d_figures = {}
        if "trace" in d_record:
            l_failed, d_figures = verdict(np.array(d_record["trace"]), [d["channel"] for d in d_record["channels"]],
                                          d_row, d_plan)
            l_problems += l_failed
        else:
            l_problems.append("no trace")
        l_runs.append(dict(id=d_row["id"], success=not l_problems, problems=l_problems, **d_figures))
    return dict(success=all(d_checks.values()) and all(d["success"] for d in l_runs), checks=d_checks, runs=l_runs)


def main():
    """Score one result folder, print a table and store the scores next to this script."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("results", type=Path)
    d_score = score_launch(o_parser.parse_args().results)
    print(d_score["checks"])
    for d in d_score["runs"]:
        s_figures = "" if "waveform" not in d else (
            f"waveform {100 * max(d['waveform'].values()):.2g} %, phasor {100 * max(d['phasor'].values()):.2g} %, "
            f"closest wrong model {100 * min(d['wrong_models'].values()):.3g} %")
        print("pass" if d["success"] else "FAIL", d["id"], s_figures, d["problems"] or "")
    print("launch passed:", d_score["success"])
    (matrix.P_HERE / "stage3_score.json").write_bytes((json.dumps(d_score, indent=1, allow_nan=False) + "\n").encode())


if __name__ == "__main__":
    main()
