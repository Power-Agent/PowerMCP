"""Write the draft matrix of the EMT main launch for the saturation table and predict every run.

The pilot matrix was written by the version in the folder scoring_v1 and is sealed.
"""

from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path

import table_reference as table


P_HERE = Path(__file__).resolve().parent
P_STAGE2 = P_HERE.parent / "stage2" / "sealed" / "launch_1_sealed.json"
F_STEP_S = 5e-5
F_STOP_S = .1
# Same stiff source as in FT-65.
F_SOURCE_RATIO = 5000.
F_SOURCE_R_X = .1
# The voltage of phase A crosses zero at these times, which are multiples of the time step, as in FT-65.
D_CLOSING_S = {50.: .015, 60.: .0125}
T_KINDS = ("1.0", "1.15", "inrush")
# Recorded in the pilot with the same type, voltage and smoothing factor, so not repeated.
T_IN_PILOT = ((0, "1.15"), (3, "1.15"))
D_ACCEPTANCE = dict(
    current_relative=table.ref.F_RELATIVE_TOLERANCE, current_absolute_pu=table.ref.F_ABSOLUTE_TOLERANCE_PU,
    time_domain_relative_to_peak=.01, no_load_relative=.01, samples_per_phase=10, control_error_over_limit=3.,
    controls_that_must_miss={"1.0": ["polynomial", "flux_rms_base", "current_rms_base"],
                             "1.15": ["polynomial", "equation4", "flux_rms_base", "current_rms_base"],
                             "inrush": ["flux_rms_base", "current_rms_base", "held", "wrong_limb_rule"]},
    smoothing_factor_to_expected=10., smoothing_controls={"1.15": ["table", "double_range"]})


def predict(d_row):
    """Solve one run with the expected curve and analyse it like a measurement. Return the row and the trace."""
    d_type, d_curve, d_source = d_row["type_fields"], d_row["curve_parameters"], d_row["source"]
    a_trace = table.simulate("rounded", d_type, d_curve, d_source, F_STEP_S, F_STOP_S)
    d_row["prediction"] = table.analyse(a_trace, d_type, d_curve, table.window_start(d_source))
    if d_row["kind"] == "1.0":
        d_row["prediction"]["no_load_over_table11"] = (
            table.no_load_current(a_trace, d_type) / (d_type["curmg"] / 100)).tolist()
    return d_row, a_trace


def rows():
    """Combine the eight sealed stage 2 types with the three kinds of run, without the two pilot runs."""
    l_rows, f_x = [], 1 / F_SOURCE_RATIO
    for i, d_plan in enumerate(json.loads(P_STAGE2.read_bytes())["rows"]):
        d_type = d_plan["type_readback"]
        for s_kind in T_KINDS:
            if (i, s_kind) in T_IN_PILOT:
                continue
            d_source = dict(voltage_pu=1.15 if s_kind == "1.15" else 1., angle_deg=0.,
                            r_pu=F_SOURCE_R_X * f_x, x_pu=f_x)
            if s_kind == "inrush":
                d_source["closing_s"] = D_CLOSING_S[d_type["frnom"]]
            s_label = "energised at 1.0 pu" if s_kind == "inrush" else f"{s_kind} pu"
            l_rows.append(dict(
                id=f"{d_plan['id'].removesuffix(' | author table')} | {s_label}", kind=s_kind, stage2_id=d_plan["id"],
                type_fields=d_type, curve_parameters=d_plan["curve_parameters"],
                element_fields=dict(d_plan["element_readback"], outserv=0), source=d_source,
                source_snss_mva=F_SOURCE_RATIO * d_type["strn"]))
    return l_rows


def main():
    """Predict all runs, write the draft and print the figures that separate the curves."""
    with ProcessPoolExecutor(6) as o_pool:
        l_done = list(o_pool.map(predict, rows()))
    l_rows = [d_row for d_row, _ in l_done]
    d_matrix = dict(status="draft", creator_commit="cb04268b850485259370dbdf8b87783d6e1a793b", step_s=F_STEP_S,
                    stop_s=F_STOP_S, acceptance=D_ACCEPTANCE, rows=l_rows)
    (P_HERE / "main_draft.json").write_bytes((json.dumps(d_matrix, indent=1, allow_nan=False) + "\n").encode())
    for d_row in l_rows:
        d = d_row["prediction"]
        print(d_row["id"][:62], f"| flux {max(d['flux_peak_pu']):.4f} current {max(d['current_peak_pu']):.4f}",
              "samples", min(d["samples_above_1_11"]), max(d["samples_above_last_point"]),
              {s: float(f"{f:.3g}") for s, f in d["error_over_limit"].items()},
              *(f"{f:.4f}" for f in d.get("no_load_over_table11", ())))
    i_size = sum(len(gzip.compress(json.dumps([[float(f"{f:.10g}") for f in a] for a in a_trace.tolist()]).encode()))
                 for _, a_trace in l_done)
    print("runs", len(l_rows), "compressed traces in MB", round(i_size / 1e6, 2))


if __name__ == "__main__":
    main()
