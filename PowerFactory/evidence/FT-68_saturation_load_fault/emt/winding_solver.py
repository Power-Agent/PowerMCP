"""Second calculation of the runs with load and fault, with real windings and without a fixed time step.

It shares only the saturation curve with loaded_reference.py. The currents and fluxes are phase and winding values, the
delta windings are closed loops, and an implicit Runge-Kutta method of order five chooses its own time steps.
"""

import math

import numpy as np
from scipy.integrate import solve_ivp


A_ONE, A_THIRD = np.eye(3), np.full((3, 3), 1 / 3)
# Voltage across a delta winding from the phase voltages, in per unit of the winding.
A_DELTA = (np.eye(3) - np.roll(np.eye(3), 1, 1)) / math.sqrt(3)
A_FAULT = np.array([1., 0., 0.])
# Replaces an ideal open circuit and an ideal short circuit of the zero sequence.
F_OPEN, F_SHORT = 1e6, 1e-5


def coupled(f_one, f_zero):
    """Return the phase matrix for a positive-sequence and a zero-sequence value."""
    return f_one * A_ONE + (f_zero - f_one) * A_THIRD


def simulate(d_row, f_curve, a_time, c_source, t_start, f_rtol=1e-7):
    """
    Calculate one run.

    Inputs:
        - d_row (dict): Row of the matrix.
        - f_curve (function): Saturation curve with flux and type fields as inputs.
        - a_time (ndarray): Output times in s.
        - c_source (complex): Peak phasor of the source voltage of phase A.
        - t_start (tuple): Flux and voltage of the three cores and current of the low-voltage windings at time zero.
        - f_rtol (float): Relative tolerance of the integration.

    Outputs:
        - dict: Flux, magnetising current, winding current and fault current at the output times, and the time of the
          fault current zero.

    Raises:
        RuntimeError: If the integration fails or the fault current has no zero.

    Notes:
        - zero sequence (text): Three limbs give the zero-sequence flux its own linear path. A small iron loss of this
          path replaces the algebraic equation, and it is 1 % of the loss of the limbs.
    """
    d_type, d_line, d_source = d_row["type_fields"], d_row["line"], d_row["source"]
    f_w = 2 * math.pi * d_type["frnom"]
    f_x_supply = 1 / (d_source["ratio"] * math.hypot(1, d_source["r_x"]))
    a_r_grid = coupled(d_line["r1_pu"], d_line["r0_pu"]) + d_source["r_x"] * f_x_supply * A_ONE
    a_l_grid = (coupled(d_line["x1_pu"], d_line["x0_pu"]) + f_x_supply * A_ONE) / f_w
    b_delta_hv, b_delta_lv = d_type["tr2cn_h"] == "D", d_type["tr2cn_l"] == "D"
    b_projected = not b_delta_hv and d_type["iLimb"] != 5
    f_hr, f_hx, f_hr0, f_hx0 = (d_type[s] for s in ("itrdr", "itrdl", "itrdr0", "itrdl0"))
    a_r_hv = coupled(f_hr * d_type["r1pu"], F_SHORT if b_delta_hv else f_hr0 * d_type["r0pu"])
    a_l_hv = coupled(f_hx * d_type["x1pu"], F_SHORT if b_delta_hv else f_hx0 * d_type["x0pu"]) / f_w
    a_r_lv = coupled((1 - f_hr) * d_type["r1pu"], (1 - f_hr0) * d_type["r0pu"])
    a_l_lv = coupled((1 - f_hx) * d_type["x1pu"], (1 - f_hx0) * d_type["x0pu"]) / f_w
    # Between the terminals of a delta winding the load carries no circulating current. A star point without a path to
    # earth in the load blocks the zero sequence.
    a_load = coupled(1 / d_row["load_pu"], 0. if b_delta_lv else F_OPEN)
    a_to_winding = A_DELTA if b_delta_hv else A_ONE
    f_gm, f_b0 = d_type["gm1"], 0.
    a_split = A_ONE - A_THIRD if b_projected else A_ONE
    if b_projected and not b_delta_lv:
        f_b0 = 1 / (d_type["zx0hl_n"] * math.hypot(d_type["r0pu"], d_type["x0pu"]))
    a_inverse_loss = np.linalg.inv(coupled(f_gm, .01 * f_gm)) if b_projected else A_ONE / f_gm

    def core_voltage(a_x):
        """Return the voltage of the three cores from the current balance."""
        a_flux = a_x[4:7]
        a_rest = a_x[:3] - a_x[7:] - f_curve(a_split @ a_flux, d_type) - f_b0 * a_flux.mean()
        return a_inverse_loss @ a_rest

    def system(b_fault):
        """Return the right-hand side of the differential equations for one switching state."""
        a_mass = np.zeros((4, 4))
        a_mass[:3, :3] = a_to_winding @ a_l_grid @ a_to_winding.T + a_l_hv
        a_mass[:3, 3] = a_to_winding @ a_l_grid @ A_FAULT
        a_mass[3, :3] = a_l_grid[0] @ a_to_winding.T
        a_mass[3, 3] = a_l_grid[0, 0]
        if not b_fault:
            a_mass[3], a_mass[:, 3] = 0., 0.
            a_mass[3, 3] = 1.
        a_inverse, a_inverse_lv = np.linalg.inv(a_mass), np.linalg.inv(a_l_lv)

        def slope(f_time, a_x):
            """Return the time derivative of the ten states."""
            a_e = abs(c_source) * np.cos(f_w * f_time + np.angle(c_source) + np.radians([0, -120, 120]))
            a_u = core_voltage(a_x)
            a_drive = a_e - a_r_grid @ (a_to_winding.T @ a_x[:3] + A_FAULT * a_x[3])
            a_right = np.append(a_to_winding @ a_drive - a_r_hv @ a_x[:3] - a_u, a_drive[0] if b_fault else 0.)
            return np.concatenate((a_inverse @ a_right, f_w * a_u, a_inverse_lv @ (a_u - (a_r_lv + a_load) @ a_x[7:])))

        return slope

    def current_zero(f_time, a_x):
        """Return the fault current for the search of its zero."""
        return a_x[3]

    current_zero.terminal = True
    a_flux, a_voltage, a_lv = t_start
    a_first = (f_curve(a_split @ a_flux, d_type) + f_gm * a_split @ a_voltage + f_b0 * a_flux.mean() + a_lv)
    a_x, f_from, l_parts, f_zero = np.concatenate((a_first, [0.], a_flux, a_lv)), 0., [], None
    for b_fault, f_to, l_events in ((False, d_row["fault_s"], None), (True, d_row["clear_s"], None),
                                    (True, d_row["clear_s"] + 1.2 / d_type["frnom"], current_zero),
                                    (False, a_time[-1], None)):
        a_part = a_time[(a_time > f_from) & (a_time <= f_to)] if f_from else a_time[a_time <= f_to]
        o = solve_ivp(system(b_fault), (f_from, f_to), a_x, "Radau", dense_output=True, events=l_events, rtol=f_rtol,
                      atol=f_rtol * 1e-2, max_step=1e-3)
        if not o.success:
            raise RuntimeError(o.message)
        if l_events:
            if not len(o.t_events[0]):
                raise RuntimeError("The fault current has no zero")
            f_zero = f_to = float(o.t_events[0][0])
            a_part = a_part[a_part <= f_zero]
        l_parts.append(o.sol(a_part))
        a_x, f_from = o.y[:, -1].copy(), f_to
        if l_events:
            a_x[3] = 0.
    a_x = np.concatenate(l_parts, 1)
    a_u = np.apply_along_axis(core_voltage, 0, a_x)
    a_magnetising = np.apply_along_axis(lambda a: f_curve(a_split @ a, d_type), 0, a_x[4:7]) + f_gm * a_split @ a_u
    return dict(flux=a_x[4:7].T, magnetising=a_magnetising.T, winding=a_x[:3].T,
                line=(a_to_winding.T @ a_x[:3]).T, fault=a_x[3], end_s=f_zero)
