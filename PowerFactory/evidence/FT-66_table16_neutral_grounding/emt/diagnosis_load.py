"""Explain the failed first EMT launch of FT-66 with the size of the test load. This is an analysis after the launch."""

import gzip
import json
import math
from pathlib import Path

import numpy as np

import reference as ref


P_HERE = Path(__file__).resolve().parent
S_RECORD = "lab_results/main_v2/main_20261229T141600Z_rows_every_10th_sample.ndjson.gz"


def load_of_the_first_launch(d_row):
    """
    Return the row with the load that PowerFactory used without voltage dependency.

    Inputs:
        - d_row (dict): Sealed row. Its load has the power load_p_pu at nominal voltage.

    Outputs:
        - dict: Row whose load has this power at the actual voltage of the healthy network.

    Formula:
        - G = P / u ** 2, with u from the healthy network. It is solved by repetition.
    """
    d_changed, f_voltage = dict(d_row), 1.
    for _ in range(50):
        d_changed["load_p_pu"] = d_row["load_p_pu"] / f_voltage ** 2
        a_healthy = ref.Network(d_changed).a_steady[0]
        f_voltage = abs(a_healthy[ref.T_STATES.index("ub_a")]) / (math.sqrt(2 / 3) * d_row["voltage_kv"])
    return d_changed


def largest_errors(d_row, d_record):
    """
    Compare one record with the reference.

    Inputs:
        - d_row (dict): Row for the reference.
        - d_record (dict): Recorded run.

    Outputs:
        - dict: Largest difference of the phase voltages before the fault and of the fault current from 20 ms after the
          fault, relative to their peaks.
    """
    a_trace = np.array(d_record["trace"])[1:]
    l_channels = [d["channel"] for d in d_record["channels"]]
    a_time, f_fault_s = a_trace[:, 0], d_row["fault_s"]
    a_own = ref.Network(d_row).simulate(a_time, f_fault_s)
    d_errors = {}
    for s_name, a_window in (("voltage_a_kv", a_time < f_fault_s - 2e-5), ("voltage_b_kv", a_time < f_fault_s - 2e-5),
                             ("voltage_c_kv", a_time < f_fault_s - 2e-5), ("fault_ka", a_time > f_fault_s + .02)):
        a_expected = a_own[a_window, ref.T_CHANNELS.index(s_name)]
        a_actual = a_trace[a_window, 1 + l_channels.index(s_name)]
        s_key = "healthy" if s_name.startswith("voltage") else "fault_current"
        d_errors[s_key] = max(d_errors.get(s_key, 0.),
                              float(np.abs(a_actual - a_expected).max() / np.abs(a_expected).max()))
    return d_errors


def main():
    """Print the errors of all eight runs for the sealed load and for the load that PowerFactory used."""
    d_plan = json.loads((P_HERE / "sealed_v3" / "stage3_sealed.json").read_bytes())
    l_records = [json.loads(s) for s in gzip.decompress((P_HERE / S_RECORD).read_bytes()).splitlines()]
    for d_row, d_record in zip(d_plan["rows"], l_records):
        for s_name, d_used in (("sealed load", d_row), ("load at actual voltage", load_of_the_first_launch(d_row))):
            d_errors = largest_errors(d_used, d_record)
            print(d_row["id"], "|", s_name, {s: f"{100 * f:.4f} %" for s, f in d_errors.items()})


if __name__ == "__main__":
    main()
