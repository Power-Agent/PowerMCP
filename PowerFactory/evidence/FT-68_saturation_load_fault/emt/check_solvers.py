"""Compare the time-step reference with the winding solver for the eight runs of the matrix."""

from concurrent.futures import ProcessPoolExecutor
import sys
import time

import numpy as np

import load_fault_matrix
import loaded_reference as lr
import winding_solver

F_STOP_S = .13


def compare(i_row):
    """Return one text line with the largest differences between both calculations."""
    d_row = load_fault_matrix.rows()[i_row]
    f_begin = time.perf_counter()
    o = lr.LoadedTransformer(d_row)
    d_start = o.start()
    a_lv = lr.A_PHASE[:, :2] @ d_start["load"]
    d_runs = {f: o.simulate(f, F_STOP_S) for f in (5e-5, 2.5e-5)}
    a_time = d_runs[5e-5][0][:, 0]
    d_type = o.d_type
    # The winding solver takes a delta winding in limb values.
    a_turn = lr.A_LIMB if o.b_delta_hv else np.eye(3)
    t_start = a_turn @ d_start["flux"], a_turn @ d_start["voltage"], a_turn @ a_lv
    d_second = winding_solver.simulate(dict(d_row, type_fields=d_type), o.f_curve, a_time, o.c_source, t_start, 1e-6)
    l_text = []
    for f_step, (a_all, f_end) in d_runs.items():
        a = a_all[::round(5e-5 / f_step)]
        # Samples next to the clearing are left out of the fault current only.
        l_text.append(f"{1e6 * f_step:.0f} us: flux {np.abs(a[:, 1:7:2] - d_second['flux']).max():.1e} "
                      f"im {np.abs(a[:, 2:7:2] - d_second['magnetising']).max():.1e} "
                      f"line {np.abs(a[:, 10:13] - d_second['line']).max():.1e} "
                      f"fault {np.abs(a[:, 13] - d_second['fault']).max():.1e} "
                      f"end {1e6 * (f_end - d_second['end_s']):+.2f} us")
    a = d_runs[5e-5][0]
    return (f"{d_row['id'][:14]:14} {d_row['id'].split(' | ')[-1]:12} peak im {np.abs(a[:, 2:7:2]).max():.3f} | " + " | ".join(l_text)
            + f" | {time.perf_counter() - f_begin:.0f} s")


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as o_pool:
        for s_line in o_pool.map(compare, range(8)):
            print(s_line, flush=True)
