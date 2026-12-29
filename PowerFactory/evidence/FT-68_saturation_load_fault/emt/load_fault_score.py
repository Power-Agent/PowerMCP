"""Score the raw EMT traces of the runs with load and fault with the approved pass marks."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
from pathlib import Path

import numpy as np

import load_fault_matrix as matrix
import loaded_reference as lr

P_HERE = Path(__file__).resolve().parent
P_SEALED = P_HERE / "sealed"
T_CHANNELS = ("flux_a", "magnetising_a", "flux_b", "magnetising_b", "flux_c", "magnetising_c", "hv_voltage_a_kv",
              "hv_voltage_b_kv", "hv_voltage_c_kv", "hv_current_a_ka", "hv_current_b_ka", "hv_current_c_ka", "fault_ka")


def same(value, expected):
    """Compare a read value or list with the sealed one, relative 1e-6 and absolute 1e-9."""
    if isinstance(expected, list):
        return isinstance(value, list) and len(value) == len(expected) and all(map(same, value, expected))
    if isinstance(expected, str) or not isinstance(value, (int, float)):
        return value == expected
    return math.isclose(value, expected, rel_tol=1e-6, abs_tol=1e-9)


def bases(d_type):
    """Return the peak values of rated phase voltage in kV and rated current in kA on the high-voltage side."""
    return d_type["utrn_h"] * math.sqrt(2 / 3), math.sqrt(2 / 3) * d_type["strn"] / d_type["utrn_h"]


def per_unit(l_trace, d_type, a_time):
    """
    Convert a recorded trace to the columns of the reference.

    Inputs:
        - l_trace (list): Recorded rows in per unit, kV and kA.
        - d_type (dict), a_time (ndarray): Type fields and time steps of the reference.

    Outputs:
        - ndarray: Trace with the columns of the reference.

    Notes:
        - double times (text): PowerFactory can print two samples for one time. The last one counts.
        - busbar voltage (text): The mean of two neighbouring samples, as in the reference.
        - fault current (text): PowerFactory does not document its sign, so the sign with the smaller error is
          chosen later, as in FT-66.
    """
    a = np.array(l_trace)
    a = a[np.append(np.diff(a[:, 0]) > 1e-9, True)]
    f_kv, f_ka = bases(d_type)
    a = np.column_stack([a_time] + [np.interp(a_time, a[:, 0], a[:, i]) for i in range(1, 14)])
    a[:, 7:10] /= f_kv
    a[:, 10:14] /= f_ka
    a[1:, 7:10] = (a[1:, 7:10] + a[:-1, 7:10]) / 2
    return a


def verdict(d_row, l_trace, d_type, d_marks, d_reference=None):
    """
    Apply the pass marks to one trace.

    Inputs:
        - d_row (dict), l_trace (list), d_type (dict): Sealed row, recorded trace and read type fields.
        - d_marks (dict): Sealed pass marks.
        - d_reference (dict or None): Reference traces, if they are already known.

    Outputs:
        - tuple: Failed pass marks and the measured figures.

    Raises:
        ValueError: If the pass marks differ from the ones of the matrix module.
    """
    if d_marks != matrix.D_MARKS:
        raise ValueError("The pass marks have changed since the approval")
    d_row = dict(d_row, type_fields=d_type)
    if d_reference is None:
        o = lr.LoadedTransformer(d_row)
        d_reference = {s: o.simulate(matrix.F_STEP_S, matrix.F_STOP_S, s) for s in ("zero", "next_step")}
    a_trace = per_unit(l_trace, d_type, d_reference["zero"][0][:, 0])
    l_results = []
    for i_sign in (1, -1):
        a_signed = a_trace.copy()
        a_signed[:, 13] *= i_sign
        l_results.append(dict(matrix.evaluate(d_row, a_signed, d_reference), fault_sign=i_sign))
    d_result = min(l_results, key=lambda d: d["largest"])
    a_flux = a_trace[:, 1:7:2]
    a_core = a_flux - a_flux.mean(-1, keepdims=True) if lr.ref.rules(d_type)[0][0] == "projected" else a_flux
    d_result.update(flux_peak_pu=float(np.abs(a_core).max()), samples_above_1_2=int((np.abs(a_core) > 1.2).sum(0).max()),
                    magnetising_peak_pu=float(np.abs(a_trace[:, 2:7:2]).max()))
    l_failed = [s for s, f in d_result["errors"].items() if not f <= 1]
    if d_result["samples_above_1_2"] < d_marks["samples_above_1_2"]:
        l_failed.append("saturation reached")
    return l_failed, d_result


def score(t_run):
    """Score one recorded run with its own readback. The input holds sealed row, record and pass marks."""
    d_row, d_record, d_marks = t_run
    l_problems = [] if d_record["id"] == d_row["id"] and d_record["success"] else ["run not recorded"]
    d_read = d_record.get("readback", {})
    l_problems += [f"readback {s_scope} {s}" for s_scope, d_want in dict(d_row["fields"], type=d_row["type_fields"]).items()
                   for s, want in d_want.items() if not same(d_read.get(s_scope, {}).get(s), want)]
    if "trace" not in d_record:
        return dict(id=d_row["id"], success=False, problems=[*l_problems, "no trace"])
    l_failed, d_result = verdict(d_row, d_record["trace"], d_read["type"], d_marks)
    return dict(id=d_row["id"], success=not l_problems + l_failed, problems=l_problems + l_failed, **d_result)


def score_launch(p_results, s_launch="main", p_sealed=P_SEALED, f_map=map):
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
    p_matrix = p_sealed / "load_fault_sealed.json"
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
    """Score one result folder, print the figures and store them next to this script."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("results", type=Path)
    with ProcessPoolExecutor(6) as o_pool:
        d_score = score_launch(o_parser.parse_args().results, f_map=o_pool.map)
    print(d_score["checks"])
    for d in d_score["runs"]:
        print("pass" if d["success"] else "FAIL", d["id"], d["problems"] or "")
        if "errors" in d:
            print("   error over limit", {s: float(f"{f:.3g}") for s, f in d["errors"].items()}, "clearing",
                  d["clearing"], "sign", d["fault_sign"], f"flux {d['flux_peak_pu']:.3f}")
    print("launch passed:", d_score["success"])
    (P_HERE / "load_fault_score.json").write_bytes((json.dumps(d_score, indent=1, allow_nan=False) + "\n").encode())


if __name__ == "__main__":
    main()
