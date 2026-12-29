"""Matrix, pass marks and offline separation for saturation under load and during a cleared earth fault.

Without PowerFactory. The script writes load_fault_draft.json and prints the figures for the matrix document.
"""

from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path

import numpy as np

import loaded_reference as lr

P_HERE = Path(__file__).resolve().parent
P_TYPES = P_HERE.parent / "stage2" / "sealed" / "launch_1_sealed.json"
F_STEP_S, F_STOP_S, F_CYCLES = 5e-5, .16, 3
# Type, X0/X1 of the line. Dyn5 reaches only 1.21 pu flux with a ratio of 3.
T_RUNS = (("Dyn5 | Dyn5", 1.), ("110/20 3 limbs", 3.), ("380/110 3 limbs", 3.), ("380/110 5 limbs", 3.))
F_LINE_X_PU, F_LINE_R_X, F_LOAD_PU = .1, .1, .8
D_MARKS = dict(relative=.01, current_absolute_pu=1e-5, clearing_steps=1, control_error_over_limit=3.,
               samples_above_1_2=10)
# Planted wrong behaviour, checked against the pass marks.
T_CONTROLS = ("other curve", "wrong limb rule", "current with a factor of root 2", "no iron loss", "no load",
              "load 10 % too high", "fault 1 ms late", "cleared immediately", "fault not cleared", "wrong phase",
              "line X0 equal to X1 or 3 times X1", "flux not frozen, fault 90 degrees later",
              "no linear zero-sequence branch")


def rows():
    """
    Return the eight runs, four transformers with both curves.

    Outputs:
        - list: Rows with type fields, line in per unit and ohm, load and event times.

    Raises:
        ValueError: If a transformer is missing or not unique.
    """
    l_types, l_rows = json.loads(P_TYPES.read_bytes())["rows"], []
    for s_start, f_zero in T_RUNS:
        (d_plan,) = [d for d in l_types if d["id"].startswith(s_start)]
        d_type = d_plan["type_readback"]
        f_ohm = d_type["utrn_h"] ** 2 / d_type["strn"]
        d_line = dict(r1_pu=F_LINE_R_X * F_LINE_X_PU, x1_pu=F_LINE_X_PU, r0_pu=F_LINE_R_X * F_LINE_X_PU * f_zero,
                      x0_pu=F_LINE_X_PU * f_zero)
        d_line |= {s.replace("_pu", "_ohm"): f * f_ohm for s, f in list(d_line.items())}
        for s_curve, i_curve in (("polynomial", 2), ("author table", 3)):
            d_row = dict(id=f"{d_plan['id'].replace(' | author table', '')} | {s_curve}", stage2_id=d_plan["id"],
                         type_fields=dict(d_type, itrmt=i_curve), curve_parameters=d_plan["curve_parameters"],
                         line=d_line, source=dict(voltage_pu=1., ratio=5000., r_x=.1), load_pu=F_LOAD_PU)
            # The event times lie on the time steps.
            f_fault = lr.LoadedTransformer(d_row).voltage_zero(1)
            d_row["fault_s"] = round(round(f_fault / F_STEP_S) * F_STEP_S, 8)
            d_row["clear_s"] = round(round((d_row["fault_s"] + F_CYCLES / d_type["frnom"]) / F_STEP_S) * F_STEP_S, 8)
            l_rows.append(d_row)
    return l_rows


def curve_error(o, a_trace, a_keep, s_control=None):
    """
    Compare the recorded current with the curve at the recorded flux.

    Inputs:
        - o (LoadedTransformer), a_trace (ndarray), a_keep (ndarray): Model, trace and the steps that count.
        - s_control (str or None): "other curve" or "wrong limb rule" replaces the expected behaviour.

    Outputs:
        - float: Largest error divided by the limit.

    Formula:
        (i1 + i2) / 2 = (curve(psi1) + curve(psi2)) / 2 + gm * (psi2 - psi1) / (w * h)
    """
    a_flux, a_current, d_type = a_trace[:, 1:7:2], a_trace[:, 2:7:2], o.d_type
    b_projected = lr.ref.rules(d_type)[0][0] == "projected"
    if s_control == "wrong limb rule":
        b_projected = not b_projected and not o.b_delta_hv
    a_core = a_flux - a_flux.mean(-1, keepdims=True) if b_projected else a_flux
    f_curve = o.f_curve if s_control != "other curve" else lr.table.curve(
        "polynomial" if d_type["itrmt"] == 3 else "rounded", o.d_row["curve_parameters"])
    a_curve = f_curve(a_core, d_type)
    a_want = (a_curve[1:] + a_curve[:-1]) / 2 + d_type["gm1"] * np.diff(a_core, axis=0) / (
        o.f_w * np.diff(a_trace[:, 0])[:, None])
    if s_control == "wrong limb rule" and o.b_delta_hv:
        a_want = (a_want - np.roll(a_want, 1, -1)) / math.sqrt(3)
    a_want, a_mean = a_want[a_keep], ((a_current[1:] + a_current[:-1]) / 2)[a_keep]
    a_limit = D_MARKS["relative"] * np.abs(a_want).max(0) + D_MARKS["current_absolute_pu"]
    return float((np.abs(a_mean - a_want) / a_limit).max())


def evaluate(d_row, a_trace, d_reference):
    """
    Return every error of one trace divided by its limit.

    Inputs:
        - d_row (dict), a_trace (ndarray): Row and trace with the columns of T_CHANNELS.
        - d_reference (dict): Reference trace and clearing time for the rules "zero" and "next_step".

    Outputs:
        - dict: Errors over limit of the better clearing rule, with its name.

    Notes:
        - windows (text): Busbar voltage and line current are compared before, during and after the fault, each with
          its own peak. The fault current is larger than the inrush current and would hide it otherwise.
        - steps at the events (text): The two steps next to the fault and the clearing are left out of the curve
          and of the voltage, because the voltage jumps there.
    """
    o = lr.LoadedTransformer(d_row)
    l_results = []
    for s_rule, (a_want, f_end) in d_reference.items():
        a_time = a_want[:, 0]
        a_middle = (a_time[1:] + a_time[:-1]) / 2
        a_keep = np.all([np.abs(a_middle - f) > 1.6 * F_STEP_S for f in (d_row["fault_s"], f_end)], 0)
        # PowerFactory prints the first sample before it solves the first step.
        a_keep[0] = False
        d_error = {}
        for s_name, l_columns in (("flux", [1, 3, 5]), ("magnetising current", [2, 4, 6]), ("fault current", [13])):
            a_gap = np.abs(a_trace[1:, l_columns] - a_want[1:, l_columns]).max()
            d_error[s_name] = float(a_gap / (D_MARKS["relative"] * np.abs(a_want[:, l_columns]).max()))
        for s_window, f_from, f_to in (("before", 0, d_row["fault_s"]), ("during", d_row["fault_s"], f_end),
                                       ("after", f_end, math.inf)):
            a_w = a_keep & (a_middle > f_from) & (a_middle < f_to)
            for s_name, i_from in (("voltage", 7), ("line current", 10)):
                a_all = [a[:, i_from:i_from + 3] for a in (a_trace, a_want)]
                # The reference holds step means of the voltage. The currents are averaged for both.
                a_have, a_need = [(a[1:] + a[:-1])[a_w] / 2 if i_from == 10 else a[1:][a_w] for a in a_all]
                d_error[f"{s_name} {s_window}"] = float(np.abs(a_have - a_need).max() / (
                    D_MARKS["relative"] * np.abs(a_need).max()))
        d_error["curve"] = curve_error(o, a_trace, a_keep)
        l_results.append((max(d_error.values()), s_rule, d_error))
    return dict(zip(("largest", "clearing", "errors"), min(l_results, key=lambda t: t[0])))


def planted(d_row, s_control):
    """Return the trace of a wrong behaviour, or None if the control does not apply to this transformer."""
    d_type, d = d_row["type_fields"], dict(d_row)
    s_curve, s_rule, b_loaded, s_clearing = None, None, True, "zero"
    if s_control == "other curve":
        s_curve = "polynomial" if d_type["itrmt"] == 3 else "rounded"
    elif s_control == "wrong limb rule":
        s_rule = lr.ref.rules(d_type)[1][0]
    elif s_control == "no iron loss":
        d["type_fields"] = dict(d_type, gm1=0.)
    elif s_control == "no load":
        b_loaded = False
    elif s_control == "load 10 % too high":
        d["load_pu"] = 1.1 * d_row["load_pu"]
    elif s_control == "fault 1 ms late":
        d["fault_s"] = d_row["fault_s"] + 1e-3
    elif s_control.startswith("flux not frozen"):
        d["fault_s"] = round(d_row["fault_s"] + round(.25 / d_type["frnom"] / F_STEP_S) * F_STEP_S, 8)
    elif s_control == "cleared immediately":
        s_clearing = "immediately"
    elif s_control == "fault not cleared":
        d["clear_s"] = 9.
    elif s_control.startswith("line X0"):
        f = 3. if d_row["line"]["x0_pu"] == d_row["line"]["x1_pu"] else 1.
        d["line"] = dict(d_row["line"], r0_pu=f * d_row["line"]["r1_pu"], x0_pu=f * d_row["line"]["x1_pu"])
    o = lr.LoadedTransformer(d, s_curve, s_rule, b_loaded)
    if s_control == "wrong limb rule" and o.b_delta_hv:
        # A core that ignores the delta winding sees the phase flux.
        o.a_core = o.a_line = np.eye(3) - lr.A_MEAN
    if s_control == "current with a factor of root 2":
        f_right = o.f_curve
        o.f_curve = lambda a_flux, d_fields: math.sqrt(2) * f_right(a_flux, d_fields)
    if s_control == "no linear zero-sequence branch":
        if not o.f_b0:
            return None
        o.f_b0 = 0.
    a_trace = o.simulate(F_STEP_S, F_STOP_S, s_clearing)[0]
    if s_control == "wrong phase":
        # The same run with the phases b, c, a, which is a fault in another phase.
        a_trace = np.column_stack([a_trace[:, 0], *(np.roll(a_trace[:, 1:7].reshape(-1, 3, 2), 1, 1)[:, i]
                                                    for i in range(3)), np.roll(a_trace[:, 7:10], 1, 1),
                                   np.roll(a_trace[:, 10:13], 1, 1), a_trace[:, 13]])
    return a_trace


def study(d_row):
    """Return row, prediction and the error over limit of every control for one run."""
    o = lr.LoadedTransformer(d_row)
    d_reference = {s: o.simulate(F_STEP_S, F_STOP_S, s) for s in ("zero", "next_step")}
    a_trace, f_end = d_reference["zero"]
    d_type = d_row["type_fields"]
    a_flux = a_trace[:, 1:7:2]
    a_core = a_flux - a_flux.mean(-1, keepdims=True) if lr.ref.rules(d_type)[0][0] == "projected" else a_flux
    a_fault = (a_trace[:, 0] > d_row["fault_s"]) & (a_trace[:, 0] <= f_end)
    a_keep = np.ones(len(a_trace) - 1, bool)
    d_out = dict(id=d_row["id"], clearing_s=f_end, flux_peak_pu=float(np.abs(a_core).max()),
                 magnetising_peak_pu=float(np.abs(a_trace[:, 2:7:2]).max()),
                 fault_peak_pu=float(np.abs(a_trace[:, 13]).max()),
                 voltage_a_during_pu=float(np.abs(a_trace[a_fault, 7]).max()),
                 samples_above_1_2=int((np.abs(a_core) > 1.2).sum(0).max()),
                 next_step=evaluate(d_row, d_reference["next_step"][0], {"zero": d_reference["zero"]})["largest"],
                 curve_controls={s: curve_error(o, a_trace, a_keep, s) for s in ("other curve", "wrong limb rule")},
                 controls={})
    for s_control in T_CONTROLS:
        a_wrong = planted(d_row, s_control)
        if a_wrong is not None:
            d_wrong = evaluate(d_row, a_wrong, d_reference)
            d_out["controls"][s_control] = dict(largest=d_wrong["largest"],
                                                mark=max(d_wrong["errors"], key=d_wrong["errors"].get))
    return d_out


def main():
    """Write the draft and print the figures."""
    l_rows = rows()
    with ProcessPoolExecutor(8) as o_pool:
        l_study = list(o_pool.map(study, l_rows))
    for d in l_study:
        print(d["id"], {s: round(v, 4) if isinstance(v, float) else v for s, v in d.items()
                        if s not in ("id", "controls")})
    print("\nsmallest and largest error over limit per control")
    for s in T_CONTROLS:
        l_found = [(d["controls"][s]["largest"], d["controls"][s]["mark"]) for d in l_study if s in d["controls"]]
        print(f"{s:45} {min(l_found)[0]:8.1f} {max(l_found)[0]:8.1f}  runs {len(l_found)}  weakest by {min(l_found)[1]}")
    d_draft = dict(status="draft, not approved", step_s=F_STEP_S, stop_s=F_STOP_S, channels=lr.T_CHANNELS,
                   acceptance=D_MARKS, rows=[dict(r, prediction=p) for r, p in zip(l_rows, l_study)])
    (P_HERE / "load_fault_draft.json").write_bytes((json.dumps(d_draft, indent=1) + "\n").encode())


if __name__ == "__main__":
    main()
