"""Saturation rules and a small time-domain solver for the stage 3 EMT runs.

The rules follow the PowerFactory 2026 technical reference of the two-winding transformer,
equations 134 to 146, section 6.2.2 and section 6.3 (printed pages 43 to 52). The solver is a
separate calculation and does not use PowerFactory.
"""

import math

import numpy as np


F_WINDOW_START_S = .04
F_RELATIVE_TOLERANCE = .01
F_ABSOLUTE_TOLERANCE_PU = 1e-5
F_RULE_FACTOR = 10.
# Clarke transform from phase values to the alpha, beta and zero components.
A_CLARKE = np.array([[2 / 3, -1 / 3, -1 / 3], [0, 1 / math.sqrt(3), -1 / math.sqrt(3)], [1 / 3, 1 / 3, 1 / 3]])


def nonlinear_current(a_flux, d_type):
    """
    Evaluate the native polynomial saturation curve with its linear continuation.

    Inputs:
        - a_flux (ndarray): Core flux in pu.
        - d_type (dict): Type fields psi0, ksat, xmair and xmlin.

    Outputs:
        - ndarray: Magnetising current in pu without the loss current.

    Formula:
        knee = (ksat + 1) / ksat * psi0, i = psi / xmlin * (1 + (|psi| / psi_i)^ksat) below the knee
    """
    f_k, f_ratio = d_type["ksat"], d_type["xmlin"] / d_type["xmair"]
    f_knee = (f_k + 1) / f_k * d_type["psi0"]
    f_inner = f_knee * ((f_k + 1) / (f_ratio - 1)) ** (1 / f_k)
    a_size = np.abs(a_flux)
    a_below = np.minimum(a_size, f_knee)
    a_current = a_below / d_type["xmlin"] * (1 + (a_below / f_inner) ** f_k)
    return np.sign(a_flux) * (a_current + np.maximum(a_size - f_knee, 0) / d_type["xmair"])


def rules(d_type):
    """
    List the documented current rules and the wrong ones that serve as controls.

    Inputs:
        - d_type (dict): Type fields tr2cn_h, tr2cn_l and iLimb.

    Outputs:
        - tuple: Accepted rules and control rules.

    Notes:
        - Dyn5 (text): PowerFactory reports flux and current per limb of the delta winding. The pilot showed
          this, and version 1 had assumed phase flux. The line current is the control. A core without delta
          winding is found by the comparison in the time domain.
    """
    if d_type["tr2cn_h"] == "D":
        return ("delta_limb",), ("delta_line",)
    s_right, s_wrong = ("full", "projected") if d_type["iLimb"] == 5 else ("projected", "full")
    return (s_right,), (s_wrong,)


def limb_values(a_phase):
    """
    Return the values per limb of a delta winding from phase values.

    Formula:
        a' = (a - b) / sqrt(3), b' = (b - c) / sqrt(3), c' = (c - a) / sqrt(3)
    """
    return (a_phase - np.roll(a_phase, -1, -1)) / math.sqrt(3)


def rule_current(s_rule, a_flux, a_voltage, d_type):
    """
    Predict the magnetising current of all phases from flux and voltage.

    Inputs:
        - s_rule (str): projected, full, delta_line or delta_limb.
        - a_flux (ndarray), a_voltage (ndarray): Flux and magnetising voltage in pu as PowerFactory reports them,
          phases in the last axis. The delta rules need the values per limb.
        - d_type (dict): Transformer type fields.

    Outputs:
        - ndarray: Predicted phase current in pu.
    """
    if s_rule == "projected":
        a_flux = a_flux - a_flux.mean(-1, keepdims=True)
    a_current = nonlinear_current(a_flux, d_type) + d_type["gm1"] * a_voltage
    return (a_current - np.roll(a_current, 1, -1)) / math.sqrt(3) if s_rule == "delta_line" else a_current


def analyse(a_trace, d_type, f_start_s=F_WINDOW_START_S):
    """
    Compare the measured magnetising current with every rule.

    Inputs:
        - a_trace (ndarray): Columns time, flux a, current a, flux b, current b, flux c and current c.
        - d_type (dict): Transformer type fields.
        - f_start_s (float): Start of the compared window.

    Outputs:
        - dict: Largest error per rule and phase, tolerance, flux peak and the fitting rules.

    Notes:
        - voltage (text): The branch voltage is the central difference of the phase flux, as in FT-41.
    """
    # PowerFactory can print two samples for one time, for example at the end or at a switching event.
    a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
    a_time, a_flux, a_current = a_trace[:, 0], a_trace[:, 1::2], a_trace[:, 2::2]
    a_h0, a_h1 = np.diff(a_time)[:-1, None], np.diff(a_time)[1:, None]
    a_slope = (-a_h1 / (a_h0 * (a_h0 + a_h1)) * a_flux[:-2] + (a_h1 - a_h0) / (a_h0 * a_h1) * a_flux[1:-1]
               + a_h0 / (a_h1 * (a_h0 + a_h1)) * a_flux[2:])
    a_voltage = a_slope / (2 * math.pi * d_type["frnom"])
    a_window = a_time[1:-1] >= f_start_s
    a_flux, a_current, a_voltage = a_flux[1:-1][a_window], a_current[1:-1][a_window], a_voltage[a_window]
    t_accepted, t_control = rules(d_type)
    d_error, l_fit, d_tolerance = {}, [], {}
    for s_rule in t_accepted + t_control:
        a_predicted = rule_current(s_rule, a_flux, a_voltage, d_type)
        d_error[s_rule] = np.abs(a_current - a_predicted).max(0)
        d_tolerance[s_rule] = F_ABSOLUTE_TOLERANCE_PU + F_RELATIVE_TOLERANCE * np.abs(a_predicted).max(0)
        if (d_error[s_rule] <= d_tolerance[s_rule]).all():
            l_fit.append(s_rule)
    f_knee = (d_type["ksat"] + 1) / d_type["ksat"] * d_type["psi0"]
    s_best = min(t_accepted, key=lambda s: d_error[s].max())
    f_second = min(d_error[s].max() for s in d_error if s != s_best)
    a_core = a_flux if s_best == "full" else a_flux - a_flux.mean(-1, keepdims=True)
    return dict(best_rule=s_best, within_tolerance=l_fit, error_pu={s: a.tolist() for s, a in d_error.items()},
                tolerance_pu=d_tolerance[s_best].tolist(), next_rule_factor=float(f_second / d_error[s_best].max()),
                flux_peak_pu=np.abs(a_core).max(0).tolist(), current_peak_pu=np.abs(a_current).max(0).tolist(),
                samples_above_knee=(np.abs(a_core) > 1.02 * f_knee).sum(0).tolist(),
                zero_flux_peak_pu=float(np.abs(a_flux.mean(-1)).max()))


def simulate(d_type, d_source, f_step_s=5e-5, f_stop_s=.1, s_current_rule=None):
    """
    Solve the no-load transformer behind a stiff source with the trapezoidal rule.

    Inputs:
        - d_type (dict): Transformer type fields.
        - d_source (dict): voltage_pu, angle_deg of phase A, r_pu and x_pu. With closing_s the transformer is
          switched on at that time without residual flux. Otherwise the run starts in the steady state.
        - f_step_s (float), f_stop_s (float): Time step and end time.
        - s_current_rule (str or None): Rule of the core. None takes the first documented rule.

    Outputs:
        - ndarray: Trace with the same columns as the PowerFactory result.

    Raises:
        RuntimeError: If one time step does not converge.

    Formula:
        v = r * i + x / w * di/dt + u, u = 1 / w * dpsi/dt, with the open low-voltage side
    """
    f_w = 2 * math.pi * d_type["frnom"]
    s_rule = s_current_rule or rules(d_type)[0][0]
    b_delta_hv, b_delta_lv = d_type["tr2cn_h"] == "D", d_type["tr2cn_l"] == "D"
    b_grounded = d_type["tr2cn_h"] == "YN"
    f_r1 = d_source["r_pu"] + d_type["itrdr"] * d_type["r1pu"]
    f_x1 = d_source["x_pu"] + d_type["itrdl"] * d_type["x1pu"]
    f_r0 = d_source["r_pu"] + d_type["itrdr0"] * d_type["r0pu"]
    f_x0 = d_source["x_pu"] + d_type["itrdl0"] * d_type["x0pu"]
    f_r0_lv, f_x0_lv = (1 - d_type["itrdr0"]) * d_type["r0pu"], (1 - d_type["itrdl0"]) * d_type["x0pu"]
    f_z0 = math.hypot(d_type["r0pu"], d_type["x0pu"])
    # The linear zero-sequence branch exists only for three limbs without a delta winding.
    f_b0 = 0. if b_delta_hv or b_delta_lv or d_type["iLimb"] == 5 else 1 / (d_type["zx0hl_n"] * f_z0)
    a_r, a_x = np.array([f_r1, f_r1, f_r0]), np.array([f_x1, f_x1, f_x0])
    f_close = d_source.get("closing_s", 0.)
    a_shift = np.radians(np.array([0, -120, 120]) + d_source["angle_deg"])

    def branch(a_unknown, a_old_flux, a_old_u):
        """Return magnetising voltage, reported current and the current components of the HV winding."""
        a_u = 2 * (a_unknown[:3] - a_old_flux) / (f_step_s * f_w) - a_old_u
        a_core, a_core_u = (limb_values(a_unknown[:3]), limb_values(a_u)) if b_delta_hv else (a_unknown[:3], a_u)
        a_reported = rule_current(s_rule, a_core, a_core_u, d_type)
        a_line = rule_current("delta_line", a_core, a_core_u, d_type) if b_delta_hv else a_reported
        a_hv = A_CLARKE @ a_line
        a_hv[2] += f_b0 * a_unknown[:3].mean() + a_unknown[3]
        return a_u, a_reported, a_hv

    def solve(f_residual, a_unknown):
        """Solve four equations with the Newton method."""
        for _ in range(60):
            a_value = f_residual(a_unknown)
            if np.abs(a_value).max() < 1e-13:
                return a_unknown
            a_jacobian = np.column_stack([(f_residual(a_unknown + a_e) - a_value) / 1e-7 for a_e in np.eye(4) * 1e-7])
            a_unknown = a_unknown - np.linalg.solve(a_jacobian, a_value)
        if np.abs(a_value).max() > 1e-9:
            raise RuntimeError("The time step does not converge")
        return a_unknown

    b_steady = "closing_s" not in d_source
    a_v = d_source["voltage_pu"] * np.cos(a_shift) * b_steady
    a_u, a_state = a_v, np.zeros(4)
    if b_steady:
        a_source_flux = d_source["voltage_pu"] * np.sin(a_shift)

        def balance(a_unknown):
            """Return the difference between source flux, leakage flux and core flux at the start."""
            a_result = np.zeros(4)
            a_hv = branch(a_unknown, a_unknown[:3], -a_v)[2]
            a_result[:3] = A_CLARKE @ (a_source_flux - a_unknown[:3]) - a_x * a_hv
            if b_delta_hv:
                a_result[2] = a_unknown[:3].mean()
            elif not b_grounded:
                a_result[2] = a_hv[2]
            a_result[3] = a_unknown[:3].mean() - f_x0_lv * a_unknown[3] if b_delta_lv else a_unknown[3]
            return a_result

        # Newton needs a start value close to the knee of the curve.
        a_state = solve(balance, np.append(.85 * a_source_flux, 0.))
    a_u, a_reported, a_hv = branch(a_state, a_state[:3], -a_v)
    a_drop = A_CLARKE @ (a_v - a_u) - a_r * a_hv
    f_lv_drop = a_u.mean() - f_r0_lv * a_state[3]
    a_flux = a_state[:3]
    l_trace = [[0., *np.column_stack((a_flux, a_reported)).ravel()]]
    for i in range(1, round(f_stop_s / f_step_s) + 1):
        f_time = i * f_step_s
        a_v = d_source["voltage_pu"] * np.cos(f_w * f_time + a_shift) * (f_time > f_close - 1e-12)
        a_old_flux, a_old_u, a_old_hv, a_old_drop, f_old_lv = a_state[:3].copy(), a_u, a_hv, a_drop, a_state[3]
        if not b_steady and f_time <= f_close + 1e-12:
            # At the switching instant the full voltage is already across the core and the flux is still zero.
            a_u, _, a_hv = branch(a_state, a_state[:3], -a_v)
            a_drop = A_CLARKE @ (a_v - a_u) - a_r * a_hv
            l_trace.append([f_time, *np.zeros(6)])
            continue

        def residual(a_unknown):
            """Return the voltage and zero-sequence equations of one time step."""
            a_new_u, _, a_new_hv = branch(a_unknown, a_old_flux, a_old_u)
            a_new_drop = A_CLARKE @ (a_v - a_new_u) - a_r * a_new_hv
            a_result = np.zeros(4)
            a_result[:3] = (a_new_drop + a_old_drop) / 2 * f_step_s * f_w - a_x * (a_new_hv - a_old_hv)
            if b_delta_hv:
                a_result[2] = a_unknown[:3].mean()
            elif not b_grounded:
                a_result[2] = a_new_hv[2]
            if b_delta_lv:
                f_new = a_new_u.mean() - f_r0_lv * a_unknown[3]
                a_result[3] = (f_new + f_lv_drop) / 2 * f_step_s * f_w - f_x0_lv * (a_unknown[3] - f_old_lv)
            else:
                a_result[3] = a_unknown[3]
            return a_result

        a_start = a_state.copy()
        a_start[:3] += a_u * f_step_s * f_w
        a_state = solve(residual, a_start)
        a_u, a_reported, a_hv = branch(a_state, a_old_flux, a_old_u)
        a_drop = A_CLARKE @ (a_v - a_u) - a_r * a_hv
        f_lv_drop = a_u.mean() - f_r0_lv * a_state[3]
        l_trace.append([f_time, *np.column_stack((a_state[:3], a_reported)).ravel()])
    a_trace = np.array(l_trace)
    if b_delta_hv:
        a_trace[:, 1::2] = limb_values(a_trace[:, 1::2])
    return a_trace
