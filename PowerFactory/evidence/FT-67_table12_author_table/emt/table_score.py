"""Score the raw EMT traces of the saturation table with the pass marks that were fixed before the run.

Version 2 judges the smoothing with the rule from the pilot, approved on 2026-12-29. Version 1 and its pilot score
are kept in the folder scoring_v1.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

import table_reference as table


P_HERE = Path(__file__).resolve().parent
P_SEALED = P_HERE / "sealed"
T_CHANNELS = ("s:psim_a", "s:im_a", "s:psim_b", "s:im_b", "s:psim_c", "s:im_c")


def equal(value, expected):
    """Compare a read value or list with the sealed one, relative 1e-6 and absolute 1e-9."""
    if isinstance(expected, list):
        return isinstance(value, list) and len(value) == len(expected) and all(map(equal, value, expected))
    if isinstance(expected, str) or value is None:
        return value == expected
    return abs(value - expected) <= max(1e-6 * abs(expected), 1e-9)


def time_domain(a_trace, d_row, d_type, s_curve):
    """
    Compare the recorded currents with the separate solver.

    Inputs:
        - a_trace (ndarray), d_row (dict), d_type (dict), s_curve (str): Trace, matrix row, type fields and curve.

    Outputs:
        - float: Largest difference relative to the current peak. The first sample is left out, because PowerFactory
          prints it before it solves the first step.
    """
    a_want = table.simulate(s_curve, d_type, d_row["curve_parameters"], d_row["source"])[1:]
    a_clean = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
    a_current = np.column_stack([np.interp(a_want[:, 0], a_clean[:, 0], a_clean[:, i]) for i in (2, 4, 6)])
    return float(np.abs(a_current - a_want[:, 2::2]).max() / np.abs(a_want[:, 2::2]).max())


def verdict(a_trace, d_row, d_type, d_marks):
    """
    Apply the pass marks to one trace.

    Inputs:
        - a_trace (ndarray), d_row (dict), d_type (dict): Trace, matrix row and read type fields.
        - d_marks (dict): Pass marks of the sealed matrix.

    Outputs:
        - tuple: List of failed pass marks and the measured figures.

    Notes:
        - curve (text): The table with rounded corners is expected. Without smoothing it is the table itself.
    """
    d = table.analyse(a_trace, d_type, d_row["curve_parameters"], table.window_start(d_row["source"]))
    d_error, l_failed = d["error_over_limit"], []
    s_kind = d_row.get("kind", str(d_row["source"]["voltage_pu"]))
    if d_error["rounded"] > 1:
        l_failed.append("table")
    l_failed += [f"control {s} not separated" for s in d_marks["controls_that_must_miss"].get(s_kind, ())
                 if d_error[s] < d_marks["control_error_over_limit"]]
    l_failed += [f"smoothing {s} not separated" for s in d_marks.get("smoothing_controls", {}).get(s_kind, ())
                 if d_error[s] < d_marks["smoothing_factor_to_expected"] * d_error["rounded"]]
    # An energisation saturates mainly one phase, the other runs saturate all three.
    i_samples = dict([("1.15", min(d["samples_above_1_11"])), ("1.6", min(d["samples_above_last_point"])),
                      ("inrush", max(d["samples_above_last_point"]))]).get(s_kind)
    if i_samples is not None and i_samples < d_marks["samples_per_phase"]:
        l_failed.append("saturation reached")
    if s_kind == "1.0":
        d["no_load_over_table11"] = (table.no_load_current(a_trace, d_type) / (d_type["curmg"] / 100)).tolist()
        if max(abs(f - 1) for f in d["no_load_over_table11"]) > d_marks["no_load_relative"]:
            l_failed.append("no-load current")
    d["time_domain_relative"] = time_domain(a_trace, d_row, d_type, "rounded")
    if d["time_domain_relative"] > d_marks["time_domain_relative_to_peak"]:
        l_failed.append("time domain")
    return l_failed, d


def score(t_run):
    """Score one recorded run with its own readback. The input holds sealed row, record and pass marks."""
    d_row, d_record, d_marks = t_run
    l_problems = [] if d_record["id"] == d_row["id"] and d_record["success"] else ["run not recorded"]
    for s_scope in ("type", "element"):
        d_read = d_record.get(f"{s_scope}_readback", {})
        l_problems += [f"readback {s}" for s, want in d_row[f"{s_scope}_fields"].items()
                       if not equal(d_read.get(s), want)]
    if "trace" not in d_record:
        return dict(id=d_row["id"], success=False, problems=[*l_problems, "no trace"])
    l_failed, d_result = verdict(np.array(d_record["trace"]), d_row, d_record["type_readback"], d_marks)
    return dict(id=d_row["id"], success=not l_problems + l_failed, problems=l_problems + l_failed, **d_result)


def score_launch(p_results, s_launch, p_sealed=P_SEALED, f_map=map):
    """
    Score all runs of one launch.

    Inputs:
        - p_results (Path), s_launch (str), p_sealed (Path): Result folder, launch and sealed package.
        - f_map (function): Function that applies the scoring to all runs.

    Outputs:
        - dict: Checks of the launch and the result of each run.

    Raises:
        ValueError: If the folder does not hold one record of this launch.
    """
    p_matrix = p_sealed / f"{s_launch}_sealed.json"
    d_plan = json.loads(p_matrix.read_bytes())
    (p_summary,), (p_rows,) = p_results.glob("*_summary.json"), p_results.glob("*_rows.ndjson")
    d_summary = json.loads(p_summary.read_bytes())
    l_records = [json.loads(s) for s in p_rows.read_text("utf-8").splitlines()]
    d_checks = dict(
        launch=d_summary["launch"] == s_launch,
        matrix=d_summary["matrix_sha256"] == hashlib.sha256(p_matrix.read_bytes()).hexdigest(),
        runner=d_summary["runner_sha256"] == hashlib.sha256((p_sealed / "emt_runner.py").read_bytes()).hexdigest(),
        rows=d_summary["rows_sha256"] == hashlib.sha256(p_rows.read_bytes()).hexdigest(),
        complete=[d["id"] for d in l_records] == [d["id"] for d in d_plan["rows"]],
        channels=d_summary["channels"] == ["time_s", *T_CHANNELS],
        project_unchanged=d_summary["success"] and not d_summary["project_differences"])
    l_runs = list(f_map(score, [(*t, d_plan["acceptance"]) for t in zip(d_plan["rows"], l_records)]))
    return dict(success=all(d_checks.values()) and all(d["success"] for d in l_runs), checks=d_checks, runs=l_runs)


def main():
    """Score one result folder, print a table and store the scores next to this script."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("launch", choices=("pilot", "main"))
    o_parser.add_argument("results", type=Path)
    o_args = o_parser.parse_args()
    with ProcessPoolExecutor(6) as o_pool:
        d_score = score_launch(o_args.results, o_args.launch, f_map=o_pool.map)
    print(d_score["checks"])
    for d in d_score["runs"]:
        print("pass" if d["success"] else "FAIL", d["id"], d["problems"] or "")
        if "error_over_limit" in d:
            print("   error over limit", {s: float(f"{f:.3g}") for s, f in d["error_over_limit"].items()},
                  f"waveform {100 * d['time_domain_relative']:.2g} %",
                  *(f"no-load current / Table 11 {f:.4f}" for f in d.get("no_load_over_table11", ())))
    print("launch passed:", d_score["success"])
    s_text = json.dumps(d_score, indent=1, allow_nan=False) + "\n"
    (P_HERE / f"score_v2_{o_args.launch}.json").write_bytes(s_text.encode())


if __name__ == "__main__":
    main()
