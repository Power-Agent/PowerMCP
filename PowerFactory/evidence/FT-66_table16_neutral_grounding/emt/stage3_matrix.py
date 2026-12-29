"""Write the stage 3 draft matrix for the EMT runs of the Table 16 grounding and predict every run."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

import reference as ref


P_HERE = Path(__file__).resolve().parent
P_STAGE2 = P_HERE.parent / "stage2"
F_STEP_S, F_STOP_S = 1e-5, .12
# Supply power per transformer power and load, as pure resistance, per transformer power.
F_SOURCE_RATIO, F_SOURCE_R_X, F_LOAD_PU = 5000., .1, .375
# Stage 2 case and the instant of the fault in the voltage of phase A. The last two runs go beyond the plan.
T_RUNS = (
    ("A | 20 kV | resonant | -10 A, 2 % | 50 Hz", "maximum"), ("A | 110 kV | resonant | +10 A, 3 % | 60 Hz", "maximum"),
    ("A | 20 kV | resistive | 9.62 ohm | 60 Hz", "maximum"), ("A | 110 kV | resistive | 6.35 ohm | 50 Hz", "maximum"),
    ("A | 20 kV | solid | 0.1 ohm | 50 Hz", "maximum"), ("A | 110 kV | solid | 2 ohm | 60 Hz", "maximum"),
    ("A | 20 kV | resonant | -10 A, 2 % | 50 Hz", "zero"), ("A | 110 kV | resonant | +10 A, 3 % | 60 Hz", "zero"),
)
T_STRUCTURAL = ("nt2ph", "frnom", "itrmt", "itrdr", "itrdl", "it0mt", "tr2cn_h", "tr2cn_l", "nt2ag")
D_ACCEPTANCE = dict(
    waveform_relative_to_peak=.01, waveform_from_s=.001, fault_current_from_s=.02, phasor_relative=.005,
    healthy_relative_to_peak=.001, smallest_control_factor=2., fault_instants_in_steps=[0., .5, 1.])
# Channels that have to follow the reference. The voltage of phase A is zero after the fault.
T_SCORED = ("grounding_ka", "resistor_ka", "coil_ka", "neutral_kv", "voltage_b_kv", "voltage_c_kv", "fault_ka")
# At the voltage zero the direct current hides the small resistor current, so that model is not a control there.
D_CONTROLS = dict(maximum=("single", "series", "no_resistor", "no_coil"), zero=("single", "series", "no_coil"))
# A wrong model is judged by these channels only. The current of an element that it does not have proves nothing.
T_CONTROL_CHANNELS = ("grounding_ka", "neutral_kv", "voltage_b_kv", "voltage_c_kv", "fault_ka")


def smooth(a_values):
    """
    Average neighbouring samples.

    Notes:
        - reason (text): A bolted fault discharges a capacitance at once. The integration rule answers with an error
          that changes its sign at every step, and the mean of two samples removes it.
    """
    return (a_values[1:] + a_values[:-1]) / 2


def deviations(a_time, a_actual, a_expected, f_fault_s, a_peak):
    """
    Return the largest difference of every channel after the fault, relative to the peak.

    Inputs:
        - a_time (ndarray), a_actual (ndarray), a_expected (ndarray): Smoothed samples in the columns of T_CHANNELS.
        - f_fault_s (float): Fault time.
        - a_peak (ndarray): Peak of every channel after the fault.

    Outputs:
        - dict: Channel to relative difference. Channels without a signal are left out.
    """
    d_result = {}
    for i, s_channel in enumerate(ref.T_CHANNELS):
        if s_channel in T_SCORED and a_peak[i] > 0:
            s_start = "fault_current_from_s" if s_channel == "fault_ka" else "waveform_from_s"
            a_window = a_time >= f_fault_s + D_ACCEPTANCE[s_start]
            d_result[s_channel] = float(np.abs(a_actual - a_expected)[a_window, i].max() / a_peak[i])
    return d_result


def peaks(a_time, a_values, f_fault_s):
    """Return the peak of every channel in the compared window. The fault current has its own window."""
    a_peak = np.abs(a_values[a_time >= f_fault_s + D_ACCEPTANCE["waveform_from_s"]]).max(0)
    a_late = a_time >= f_fault_s + D_ACCEPTANCE["fault_current_from_s"]
    a_peak[-1] = np.abs(a_values[a_late, -1]).max()
    return a_peak


def creator_plan(p_repository, d_stage2):
    """
    Read the write order and the values of the creator without PowerFactory.

    Inputs:
        - p_repository (Path): Clean checkout of the creator.
        - d_stage2 (dict): Sealed stage 2 case.

    Outputs:
        - tuple: Field groups of the transformer type and the grounding elements in creation order.

    Raises:
        RuntimeError: If a value differs from the one that PowerFactory confirmed in stage 2.
    """
    if str(p_repository) not in sys.path:
        sys.path[:0] = [str(p_repository), str(p_repository / "PowerFactory")]
    from Agent_DIgSILENT import DIgSILENTAgent

    d_item = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Type", **d_stage2["options"])
    d_all = d_item["powerfactory_attributes"]
    f_r1 = d_all["pcutr"] / (1000 * d_all["strn"])
    l_stages = [{s: v for s, v in d_all.items() if s in T_STRUCTURAL},
                {s: d_all[s] for s in ("strn", "utrn_h", "utrn_l")},
                dict(r1pu=f_r1, x1pu=math.sqrt((d_all["uktr"] / 100) ** 2 - f_r1 ** 2), pfe=d_all["pfe"],
                     curmg=d_all["curmg"]), d_item["zero_sequence"]["type_attributes"]]
    for d_stage in l_stages:
        for s_field, value in d_stage.items():
            expected = d_stage2["type_readback"][s_field]
            if not (value == expected or math.isclose(value, expected, rel_tol=1e-9)):
                raise RuntimeError(f"{s_field} of the creator differs from stage 2")
    d_options = dict(d_stage2["grounding"]["options"])
    d_ground = DIgSILENTAgent._evemtbench_grounding_plan(
        d_options.pop("voltage_kv"), d_options.pop("grounding_type"), "Grounding", 42, **d_options)[1]
    l_elements = [dict(role=d["role"], class_name=d["class_name"], fields={
        **d.get("structural_attributes", {}), **d["attributes"], **d.get("required_native_state", {})})
        for d in d_ground["powerfactory_elements"]]
    for d in l_elements:
        s_field = dict(resistor="R1", coil="X1").get(d["role"])
        if s_field and not math.isclose(d["fields"][s_field], d_stage2["grounding"][d["role"] + "_ohm"], rel_tol=1e-9):
            raise RuntimeError(f"{d['role']} of the creator differs from stage 2")
    return l_stages, l_elements


def build(p_repository):
    """
    Build and predict all runs.

    Inputs:
        - p_repository (Path): Clean checkout of the creator.

    Outputs:
        - list: Rows of the matrix.

    Raises:
        ValueError: If a wrong model is too close to the prediction.
    """
    d_cases = {d["id"]: d for d in json.loads((P_STAGE2 / "sealed" / "launch_1_sealed.json").read_bytes())["rows"]}
    l_rows = []
    for s_case, s_instant in T_RUNS:
        d_stage2 = d_cases[s_case]
        f_kv = d_stage2["grounding"]["options"]["voltage_kv"]
        l_stages, l_elements = creator_plan(p_repository, d_stage2)
        # The 110 kV star point is isolated in the 110 kV runs, so the grounding is the only earthing.
        d_element = dict(d_stage2["element_readback"], cgnd_h=int(d_stage2["receiving"] == "HV"))
        d_element.pop("outserv")
        d_row = dict(
            id=f"{s_case.removeprefix('A | ')} | fault at voltage {s_instant}", stage2_case=s_case,
            instant=s_instant, voltage_kv=f_kv, feed=d_stage2["feed"], receiving=d_stage2["receiving"],
            type_fields=d_stage2["type_readback"], type_write_stages=l_stages, element_fields=d_element,
            line=d_stage2["line"], grounding_elements=l_elements,
            resistor_ohm=d_stage2["grounding"]["resistor_ohm"], coil_ohm=d_stage2["grounding"]["coil_ohm"],
            source_ratio=F_SOURCE_RATIO, source_r_x=F_SOURCE_R_X, load_p_pu=F_LOAD_PU,
            # Clock number 5 shifts the low-voltage side by -150 degrees against the high-voltage side.
            bus_angle_deg=-150. if d_stage2["receiving"] == "LV" else 150.)
        o_net = ref.Network(d_row)
        f_fault_s = o_net.voltage_maximum(1, F_STEP_S)
        if s_instant == "zero":
            f_fault_s = round((f_fault_s + .25 / d_row["type_fields"]["frnom"]) / F_STEP_S) * F_STEP_S
        d_row["fault_s"] = round(f_fault_s, 9)
        a_time = np.arange(round(F_STOP_S / F_STEP_S) + 1) * F_STEP_S
        a_mean = smooth(a_time)
        a_own = smooth(o_net.simulate(a_time, f_fault_s))
        a_peak = peaks(a_mean, a_own, f_fault_s)
        d_controls = {}
        for s_model in D_CONTROLS[s_instant]:
            try:
                a_wrong = smooth(ref.Network(d_row, s_model).simulate(a_time, f_fault_s))
            except ValueError:
                continue
            d_error = {s: f for s, f in deviations(a_mean, a_wrong, a_own, f_fault_s, a_peak).items()
                       if s in T_CONTROL_CHANNELS}
            s_worst = max(d_error, key=d_error.get)
            f_factor = d_error[s_worst] / D_ACCEPTANCE["waveform_relative_to_peak"]
            if f_factor < D_ACCEPTANCE["smallest_control_factor"]:
                raise ValueError(f"{d_row['id']}: {s_model} would nearly pass")
            d_controls[s_model] = dict(channel=s_worst, times_the_limit=round(f_factor, 1),
                                       grounding_current=round(d_error["grounding_ka"], 4))
        l_free = o_net.modes(f_fault_s)
        # The direct current in the coil hardly decays, all other modes that reach 0.1 % of the peak do.
        f_slow = max(f_tau for f_tau, f_hz, a in l_free if f_tau < 1 and a[0] > .001 * a_peak[0])
        d_row["prediction"] = dict(
            peak={s: float(f) for s, f in zip(ref.T_CHANNELS, a_peak)},
            steady_state_rms={s: float(abs(c) / math.sqrt(2)) for s, c in zip(ref.T_CHANNELS, o_net.phasors())},
            coil_direct_current_ka=float(sum(a[2] for f_tau, f_hz, a in l_free if f_tau > 1)),
            slowest_decay_s=float(f_slow), controls=d_controls)
        l_rows.append(d_row)
    return l_rows


def main():
    """Write stage3_matrix_draft.json next to this file and print a summary."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("repository", type=Path, help="Clean creator checkout")
    p_repository = o_parser.parse_args().repository.resolve()

    def git(*t_args):
        """Return the output of one Git command in the creator checkout."""
        return subprocess.check_output(["git", "-C", str(p_repository), *t_args], text=True).strip()

    if git("status", "--porcelain"):
        raise RuntimeError("The creator checkout must be clean")
    d_matrix = dict(status="draft", creator_commit=git("rev-parse", "HEAD"), step_s=F_STEP_S, stop_s=F_STOP_S,
                    acceptance=D_ACCEPTANCE, rows=build(p_repository))
    (P_HERE / "stage3_matrix_draft.json").write_bytes((json.dumps(d_matrix, indent=1, allow_nan=False) + "\n").encode())
    for d_row in d_matrix["rows"]:
        d = d_row["prediction"]
        print(f"{d_row['id']:62} fault {1000 * d_row['fault_s']:.2f} ms, "
              f"slowest decay {1000 * d['slowest_decay_s']:.1f} ms, "
              f"grounding peak {1000 * d['peak']['grounding_ka']:.2f} A, "
              f"coil DC {1000 * d['coil_direct_current_ka']:.2f} A")
        for s_model, d_control in d["controls"].items():
            print("   ", s_model, d_control)


if __name__ == "__main__":
    main()
