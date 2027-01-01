"""Check the version 3 traces without the scoring, against the second solver and Kirchhoff's current law."""

import glob
import json

import numpy as np

import phase_solver


def main():
    """Print the largest differences of each run in percent of the peak."""
    d_plan = json.load(open("sealed_v3/stage3_sealed.json", encoding="utf-8"))
    (s_rows,) = glob.glob("lab_results/main_v3/*_rows.ndjson")
    for d_row, s_line in zip(d_plan["rows"], open(s_rows, encoding="utf-8")):
        d_record = json.loads(s_line)
        a_trace = np.array(d_record["trace"])
        a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)][1:]
        d = {c["channel"]: a_trace[:, i + 1] for i, c in enumerate(d_record["channels"])}
        d["coil_ka"] = d.get("coil_ka", 0 * a_trace[:, 0])
        a_time, f_fault = a_trace[:, 0], d_row["fault_s"]
        a_solver = phase_solver.simulate(d_row, d_plan["step_s"], d_plan["stop_s"], f_fault)
        l_names = ["grounding_ka", "resistor_ka", "coil_ka", "neutral_kv", "voltage_a_kv", "voltage_b_kv",
                   "voltage_c_kv", "fault_ka"]
        l_out = []
        for i, s_name in enumerate(l_names, 1):
            a_ref = np.interp(a_time, a_solver[:, 0], a_solver[:, i])
            if not a_ref.any():
                continue
            a_late = a_time > f_fault + (.02 if s_name == "fault_ka" else .001)
            if s_name == "voltage_a_kv":
                a_late = a_time < f_fault - 2e-5
            f_sign = np.sign((d[s_name] * a_ref)[a_late].sum()) if s_name.endswith("_ka") else 1
            a_error = f_sign * d[s_name] - a_ref
            # The mean of neighbouring samples removes the alternating error of the integration.
            a_error = (a_error[1:] + a_error[:-1]) / 2
            f_peak = np.abs(a_ref[a_late]).max()
            l_out.append(f"{s_name.split('_k')[0]} {100 * np.abs(a_error[a_late[1:]]).max() / f_peak:.3f}")
        a_kcl = min((np.abs(d["grounding_ka"] - s * (d["resistor_ka"] + d["coil_ka"])).max() for s in (1, -1)))
        print(d_row["id"], "|", ", ".join(l_out), f"| NEC minus resistor and coil "
              f"{100 * a_kcl / np.abs(d['grounding_ka']).max():.1e} % | coil DC "
              f"{1000 * abs(d['coil_ka'][a_time > d_plan['stop_s'] - 1 / d_row['type_fields']['frnom']].mean()):.2f} A "
              f"(sealed {1000 * abs(d_row['prediction']['coil_direct_current_ka']):.2f}) "
              f"| load flow {d_record['readback']['load_flow']}")


if __name__ == "__main__":
    main()
