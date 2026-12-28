"""Score the raw stage 3 traces with the pass marks that were fixed before the run."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

import emt_reference as ref
import stage3_matrix as matrix


P_SEALED = matrix.P_HERE / "sealed"
T_CHANNELS = ("s:psim_a", "s:im_a", "s:psim_b", "s:im_b", "s:psim_c", "s:im_c")
F_READBACK_TOLERANCE = 1e-6


def verdict(a_trace, d_row, d_type, a_own, d_marks):
    """
    Apply the pass marks to one trace.

    Inputs:
        - a_trace (ndarray): Trace to be judged.
        - d_row (dict), d_type (dict): Matrix row and type fields.
        - a_own (dict): Separately calculated trace per accepted rule.
        - d_marks (dict): Pass marks of the sealed matrix.

    Outputs:
        - tuple: Set of failed pass marks, which is empty for a pass, and the measured figures.
    """
    d_result = ref.analyse(a_trace, d_type, matrix.window_start(d_row["source"]))
    s_rule, set_failed = d_result["best_rule"], set()
    if s_rule not in d_result["within_tolerance"]:
        set_failed.add("rule tolerance")
    if d_row["id"].endswith("steady_1.6"):
        if d_result["next_rule_factor"] < d_marks["next_rule_factor_steady_1_6"]:
            set_failed.add("rule identification")
        if min(d_result["samples_above_knee"]) < d_marks["samples_above_knee_steady_1_6"]:
            set_failed.add("saturation reached")
    # The first sample is left out, because PowerFactory prints it before it solves the first step.
    a_want = a_own[s_rule][1:]
    a_clean = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
    a_current = np.column_stack([np.interp(a_want[:, 0], a_clean[:, 0], a_clean[:, i]) for i in (2, 4, 6)])
    f_peak = np.abs(a_want[:, 2::2]).max()
    d_result["time_domain_relative"] = float(np.abs(a_current - a_want[:, 2::2]).max() / f_peak)
    d_result["peak_relative"] = float(abs(np.abs(a_current).max() / f_peak - 1))
    if d_result["time_domain_relative"] > d_marks["time_domain_relative_to_peak"]:
        set_failed.add("time domain")
    return set_failed, d_result


def score(t_run):
    """
    Score one recorded run with its own readback.

    Inputs:
        - t_run (tuple): Sealed row, recorded row and pass marks.

    Outputs:
        - dict: Result of the run.
    """
    d_row, d_record, d_marks = t_run
    l_problems = []
    if d_record["id"] != d_row["id"] or not d_record["success"]:
        l_problems.append("run not recorded")
    for s_scope in ("type", "element"):
        d_want = dict(d_row[f"{s_scope}_fields"], **({"outserv": 0} if s_scope == "element" else {}))
        d_read = d_record.get(f"{s_scope}_readback", {})
        for s_field, expected in d_want.items():
            value = d_read.get(s_field)
            b_equal = value == expected if value is None or isinstance(expected, str) else (
                abs(value - expected) <= max(F_READBACK_TOLERANCE * abs(expected), 1e-9))
            if not b_equal:
                l_problems.append(f"readback {s_field}")
    if "trace" not in d_record:
        return dict(id=d_row["id"], success=False, problems=[*l_problems, "no trace"])
    d_type = d_record["type_readback"]
    a_own = {s: ref.simulate(d_type, d_row["source"], s_current_rule=s) for s in d_row["accepted_rules"]}
    set_failed, d_result = verdict(np.array(d_record["trace"]), d_row, d_type, a_own, d_marks)
    l_problems += sorted(set_failed)
    return dict(id=d_row["id"], success=not l_problems, problems=l_problems, **d_result)


def score_launch(p_results, s_launch):
    """
    Score all runs of one launch.

    Inputs:
        - p_results (Path): Folder with the summary and the raw rows.
        - s_launch (str): pilot or main.

    Outputs:
        - dict: Checks of the launch and the result of each run.

    Raises:
        ValueError: If the folder does not hold one record of this launch.
    """
    p_matrix = P_SEALED / "stage3_sealed.json"
    d_plan = json.loads(p_matrix.read_bytes())
    (p_summary,), (p_rows,) = p_results.glob("*_summary.json"), p_results.glob("*_rows.ndjson")
    d_summary = json.loads(p_summary.read_bytes())
    l_records = [json.loads(s) for s in p_rows.read_text("utf-8").splitlines()]
    l_plan = d_plan["launches"][s_launch]
    d_checks = dict(
        launch=d_summary["launch"] == s_launch,
        matrix=d_summary["matrix_sha256"] == hashlib.sha256(p_matrix.read_bytes()).hexdigest(),
        runner=d_summary["runner_sha256"] == hashlib.sha256((P_SEALED / "emt_runner.py").read_bytes()).hexdigest(),
        rows=d_summary["rows_sha256"] == hashlib.sha256(p_rows.read_bytes()).hexdigest(),
        complete=[d["id"] for d in l_records] == [d["id"] for d in l_plan],
        channels=d_summary["channels"] == ["time_s", *T_CHANNELS],
        project_unchanged=d_summary["success"] and not d_summary["project_differences"])
    with ProcessPoolExecutor(6) as o_pool:
        l_runs = list(o_pool.map(score, [(a, b, d_plan["acceptance"]) for a, b in zip(l_plan, l_records)]))
    # Exactly one reading of the delta current may be right, so all Dyn5 runs of both launches must agree.
    p_pilot = matrix.P_HERE / "stage3_score_pilot.json"
    l_pilot = json.loads(p_pilot.read_bytes())["runs"] if s_launch == "main" and p_pilot.is_file() else []
    set_delta = {d["best_rule"] for d in l_runs + l_pilot if d["id"].startswith("Dyn5") and "best_rule" in d}
    d_checks["one_delta_reading"] = len(set_delta) <= 1
    return dict(success=all(d_checks.values()) and all(d["success"] for d in l_runs), checks=d_checks, runs=l_runs)


def main():
    """Score one result folder, print a table and store the scores next to this script."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("launch", choices=("pilot", "main"))
    o_parser.add_argument("results", type=Path)
    o_args = o_parser.parse_args()
    d_score = score_launch(o_args.results, o_args.launch)
    print(d_score["checks"])
    for d in d_score["runs"]:
        s_rule = d.get("best_rule")
        s_figures = "" if s_rule is None else (
            f"{s_rule:10} error {max(d['error_pu'][s_rule]):.2g} pu, "
            f"next rule {d['next_rule_factor']:.3g} times worse, "
            f"waveform {100 * d['time_domain_relative']:.2g} %, peak {100 * d['peak_relative']:.2g} %")
        print("pass" if d["success"] else "FAIL", d["id"], s_figures, d["problems"] or "")
    print("launch passed:", d_score["success"])
    p_score = matrix.P_HERE / f"stage3_score_{o_args.launch}.json"
    p_score.write_text(json.dumps(d_score, indent=1, allow_nan=False) + "\n", "utf-8")


if __name__ == "__main__":
    main()
