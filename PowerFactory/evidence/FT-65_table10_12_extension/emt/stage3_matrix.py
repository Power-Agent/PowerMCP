"""Write the stage 3 draft matrix for the EMT saturation runs and predict every run."""

from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path

import numpy as np

import emt_reference as ref


P_HERE = Path(__file__).resolve().parent
P_STAGE2 = P_HERE.parent / "powermcp_stage2"
F_STEP_S = 5e-5
F_STOP_S = .1
# Source power per transformer power. FT-61 used 100,000 MVA for 20 MVA.
F_SOURCE_RATIO = 5000.
F_SOURCE_R_X = .1
# The voltage of phase A crosses zero at these times, which are multiples of the time step.
D_CLOSING_S = {50.: .015, 60.: .0125}
# Pilot runs as position of the type in the stage 2 readback launch and kind of run.
T_PILOT = ((0, "steady_1.6"), (1, "steady_1.6"), (3, "steady_1.6"), (5, "steady_1.6"), (6, "steady_1.6"),
           (2, "inrush_1.0"))
T_KINDS = ("steady_0.8", "steady_1.6", "inrush_1.0")


def source(d_type, s_kind):
    """Return the source data of one run in pu of the transformer rating."""
    f_x = 1 / F_SOURCE_RATIO
    d_source = dict(voltage_pu=float(s_kind.split("_")[1]), angle_deg=0., r_pu=F_SOURCE_R_X * f_x, x_pu=f_x)
    if s_kind.startswith("inrush"):
        d_source["closing_s"] = D_CLOSING_S[d_type["frnom"]]
    return d_source


def window_start(d_source):
    """Return the start of the compared window in s."""
    return d_source["closing_s"] + 3 * F_STEP_S if "closing_s" in d_source else ref.F_WINDOW_START_S


def predict(t_run):
    """
    Predict one run with every accepted rule and analyse the result like a measurement.

    Inputs:
        - t_run (tuple): Matrix row and the measured type fields of stage 2.

    Outputs:
        - tuple: Completed matrix row and the trace of the first accepted rule.

    Raises:
        ValueError: If the analysis does not recover the rule that produced the trace.
    """
    d_row, d_type = t_run
    d_source = d_row["source"]
    t_accepted, t_control = ref.rules(d_type)
    d_row.update(accepted_rules=list(t_accepted), control_rules=list(t_control), prediction={})
    a_first = None
    for s_rule in t_accepted:
        a_trace = ref.simulate(d_type, d_source, F_STEP_S, F_STOP_S, s_rule)
        a_first = a_trace if a_first is None else a_first
        d_result = ref.analyse(a_trace, d_type, window_start(d_source))
        if d_result["best_rule"] != s_rule or s_rule not in d_result["within_tolerance"]:
            raise ValueError(f"{d_row['id']}: rule {s_rule} not recovered")
        d_row["prediction"][s_rule] = {s: d_result[s] for s in (
            "flux_peak_pu", "current_peak_pu", "samples_above_knee", "zero_flux_peak_pu", "next_rule_factor")}
        d_row["prediction"][s_rule]["analysis_error_pu"] = max(d_result["error_pu"][s_rule])
    return d_row, a_first


def rows():
    """
    Combine the eight stored saturation types with the three kinds of run.

    Outputs:
        - list: Pairs of matrix row and measured type fields.
    """
    p_result = next((P_STAGE2 / "native" / "launch_2").glob("*_result.json"))
    l_types = json.loads(p_result.read_bytes())["rows"]
    l_sealed = json.loads((P_STAGE2 / "sealed" / "launch_2_sealed.json").read_bytes())["rows"]
    l_rows = []
    for i, (d_type, d_plan) in enumerate(zip(l_types, l_sealed, strict=True)):
        assert d_type["fixture"] == d_plan["id"] and d_type["success"]
        for s_kind in T_KINDS:
            d_row = dict(id=f"{d_plan['id'].removesuffix(' | saturation')} | {s_kind}",
                         launch="pilot" if (i, s_kind) in T_PILOT else "main", stage2_fixture=d_plan["id"],
                         type_fields=d_plan["type_readback"], element_fields=d_plan["element_readback"],
                         source=source(d_type["type_readback"], s_kind),
                         source_snss_mva=F_SOURCE_RATIO * d_plan["type_readback"]["strn"])
            l_rows.append((d_row, d_type["type_readback"]))
    return l_rows


def main():
    """Predict all runs in parallel, write the draft matrix and print a summary."""
    with ProcessPoolExecutor(6) as o_pool:
        l_done = list(o_pool.map(predict, rows()))
    l_rows = [d_row for d_row, _ in l_done]
    d_matrix = dict(
        status="draft", creator_commit="cd1c394d5eba57066d2e0b6a339b2dc516fba47f", step_s=F_STEP_S, stop_s=F_STOP_S,
        launches={s: [d for d in l_rows if d["launch"] == s] for s in ("pilot", "main")},
        acceptance=dict(rule_relative=ref.F_RELATIVE_TOLERANCE, rule_absolute_pu=ref.F_ABSOLUTE_TOLERANCE_PU,
                        next_rule_factor_steady_1_6=ref.F_RULE_FACTOR, time_domain_relative_to_peak=.01,
                        samples_above_knee_steady_1_6=10))
    (P_HERE / "stage3_matrix_draft.json").write_text(json.dumps(d_matrix, indent=1, allow_nan=False) + "\n", "utf-8")
    for d_row in l_rows:
        for s_rule, d in d_row["prediction"].items():
            print(f"{d_row['launch']:5} {d_row['id'][:62]:62} {s_rule:10} flux {max(d['flux_peak_pu']):.3f}"
                  f" i {max(d['current_peak_pu']):.4f} psi0 {d['zero_flux_peak_pu']:.4f} above knee"
                  f" {min(d['samples_above_knee'])}..{max(d['samples_above_knee'])} factor {d['next_rule_factor']:.3g}"
                  f" own error {d['analysis_error_pu']:.2g}")
    i_size = sum(len(gzip.compress(json.dumps([[float(f"{f:.10g}") for f in a] for a in a_trace.tolist()]).encode()))
                 for _, a_trace in l_done)
    print("runs", len(l_rows), "compressed traces in MB", round(i_size / 1e6, 2))


if __name__ == "__main__":
    main()
