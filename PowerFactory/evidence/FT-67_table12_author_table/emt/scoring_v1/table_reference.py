"""Saturation table of the authors as reference for the EMT runs of the saturation table option.

The limb rules and the time-domain solver are those of FT-65 (emt_reference.py) and are not copied. This file
only replaces the curve. The solver is a separate calculation and does not use PowerFactory.
"""

import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "powermcp_stage3"))
import emt_reference as ref  # noqa: E402


F_POLYNOMIAL = ref.nonlinear_current
F_LAST_LINEAR_PU = 1.11
# The curves that the runs have to tell apart from the table.
T_CONTROLS = ("polynomial", "equation4", "flux_rms_base", "current_rms_base", "held")


def table_current(a_flux, d_type):
    """
    Evaluate the table with straight lines and continue the last line above the last point.

    Inputs:
        - a_flux (ndarray): Core flux in pu, peak base.
        - d_type (dict): Type fields satcur and satflux.

    Outputs:
        - ndarray: Magnetising current in pu without the loss current.
    """
    a_x, a_y = np.array(d_type["satflux"]), np.array(d_type["satcur"])
    a_size = np.abs(a_flux)
    f_slope = (a_y[-1] - a_y[-2]) / (a_x[-1] - a_x[-2])
    return np.sign(a_flux) * (np.interp(a_size, a_x, a_y) + np.maximum(a_size - a_x[-1], 0) * f_slope)


def rounded_current(a_flux, d_type):
    """
    Evaluate the table with rounded corners.

    Inputs:
        - a_flux (ndarray), d_type (dict): Core flux in pu, and type fields with smoothfac in percent.

    Outputs:
        - ndarray: Magnetising current in pu without the loss current.

    Formula:
        r = smoothfac / 100 * shorter neighbouring segment, t = (flux - corner) / r for -1 < t < 1
        slope = left + (right - left) * (1 + sin(pi * t / 2)) / 2
        rise above the left line = (right - left) * r * ((1 + t) / 2 - cos(pi * t / 2) / pi)

    Notes:
        - source (text): The PowerFactory reference of the induction machine describes corners that are rounded with
          a trigonometric function in a range given in percent. The transformer reference does not describe the
          smoothing of the table, so the shape and the range are a hypothesis and not a pass mark.
    """
    a_x, a_y = np.array(d_type["satflux"]), np.array(d_type["satcur"])
    a_size, a_current = np.abs(a_flux), np.abs(table_current(a_flux, d_type))
    a_width, a_slope = np.diff(a_x), np.diff(a_y) / np.diff(a_x)
    for k in range(1, len(a_x) - 1):
        f_range = d_type["smoothfac"] / 100 * min(a_width[k - 1], a_width[k])
        if f_range <= 0:
            continue
        a_t = (a_size - a_x[k]) / f_range
        a_rise = (a_slope[k] - a_slope[k - 1]) * f_range * ((1 + a_t) / 2 - np.cos(np.pi * a_t / 2) / np.pi)
        a_current = np.where(np.abs(a_t) < 1, a_y[k] + a_slope[k - 1] * (a_size - a_x[k]) + a_rise, a_current)
    return np.sign(a_flux) * a_current


def corner_range(a_flux, d_type):
    """Return True for flux values inside the corner ranges given by the smoothing factor."""
    a_x = np.array(d_type["satflux"])
    a_size, f_part = np.abs(a_flux), d_type["smoothfac"] / 100
    a_inside = np.zeros(a_size.shape, bool)
    for k in range(1, len(a_x) - 1):
        a_inside |= ((a_size > a_x[k] - f_part * (a_x[k] - a_x[k - 1]))
                     & (a_size < a_x[k] + f_part * (a_x[k + 1] - a_x[k])))
    return a_inside


def curve(s_curve, d_curve):
    """
    Return one saturation curve as a function of flux and type fields.

    Inputs:
        - s_curve (str): table, rounded or one of the controls.
        - d_curve (dict): Table 12 values psi0, ksat and xmair, which a table type does not store.

    Outputs:
        - function: Current in pu for flux in pu.
    """
    def polynomial(a_flux, d_type):
        """Evaluate the native polynomial with the Table 12 values."""
        return F_POLYNOMIAL(a_flux, dict(d_type, **d_curve))

    def equation4(a_flux, d_type):
        """Evaluate Equation 4 of the paper, which jumps at 1.11 pu."""
        return np.where(np.abs(a_flux) <= F_LAST_LINEAR_PU, a_flux / d_type["xmlin"], polynomial(a_flux, d_type))

    def held(a_flux, d_type):
        """Keep the last current above the last point."""
        return np.sign(a_flux) * np.minimum(np.abs(table_current(a_flux, d_type)), d_type["satcur"][-1])

    return dict(table=table_current, rounded=rounded_current, polynomial=polynomial, equation4=equation4, held=held,
                flux_rms_base=lambda a, d: table_current(a * math.sqrt(2), d),
                current_rms_base=lambda a, d: table_current(a, d) * math.sqrt(2))[s_curve]


def predicted_current(s_curve, s_rule, a_flux, a_voltage, d_type, d_curve):
    """Return the current of all phases for one curve and one limb rule of FT-65."""
    ref.nonlinear_current = curve(s_curve, d_curve)
    return ref.rule_current(s_rule, a_flux, a_voltage, d_type)


def simulate(s_curve, d_type, d_curve, d_source, f_step_s=5e-5, f_stop_s=.1, s_rule=None):
    """Run the time-domain solver of FT-65 with one curve."""
    ref.nonlinear_current = curve(s_curve, d_curve)
    return ref.simulate(d_type, d_source, f_step_s, f_stop_s, s_rule)


def samples(a_trace, d_type, f_start_s=ref.F_WINDOW_START_S):
    """
    Return flux, current and branch voltage of the compared window.

    Inputs:
        - a_trace (ndarray): Columns time, flux a, current a, flux b, current b, flux c and current c.
        - d_type (dict), f_start_s (float): Type fields and start of the window.

    Outputs:
        - tuple: Flux, current and voltage in pu with one column per phase.

    Notes:
        - voltage (text): Central difference of the flux, as in FT-41 and FT-65.
    """
    a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
    a_time, a_flux, a_current = a_trace[:, 0], a_trace[:, 1::2], a_trace[:, 2::2]
    a_h0, a_h1 = np.diff(a_time)[:-1, None], np.diff(a_time)[1:, None]
    a_slope = (-a_h1 / (a_h0 * (a_h0 + a_h1)) * a_flux[:-2] + (a_h1 - a_h0) / (a_h0 * a_h1) * a_flux[1:-1]
               + a_h0 / (a_h1 * (a_h0 + a_h1)) * a_flux[2:])
    a_window = a_time[1:-1] >= f_start_s
    return a_flux[1:-1][a_window], a_current[1:-1][a_window], a_slope[a_window] / (2 * math.pi * d_type["frnom"])


def analyse(a_trace, d_type, d_curve):
    """
    Compare the recorded current with the table, the hypothesis for the smoothing and all controls.

    Inputs:
        - a_trace (ndarray), d_type (dict), d_curve (dict): Trace, type fields and Table 12 values.

    Outputs:
        - dict: Largest error of each curve relative to its limit (above 1 is a miss), error inside and outside the
          corner ranges, peaks and the number of samples above 1.11 pu and above the last table point.
    """
    a_flux, a_current, a_voltage = samples(a_trace, d_type)
    (s_rule,), (s_wrong,) = ref.rules(d_type)
    a_core = a_flux - a_flux.mean(-1, keepdims=True) if s_rule == "projected" else a_flux
    a_inside = corner_range(a_core, d_type)
    d_ratio, a_table = {}, None
    for s_curve, s_limb in [(s, s_rule) for s in ("table", "rounded", *T_CONTROLS)] + [("table", s_wrong)]:
        a_want = predicted_current(s_curve, s_limb, a_flux, a_voltage, d_type, d_curve)
        a_limit = ref.F_ABSOLUTE_TOLERANCE_PU + ref.F_RELATIVE_TOLERANCE * np.abs(a_want).max(0)
        a_ratio = np.abs(a_current - a_want) / a_limit
        d_ratio[s_curve if s_limb == s_rule else "wrong_limb_rule"] = float(a_ratio.max())
        a_table = (a_want, a_ratio) if a_table is None else a_table
    a_want, a_ratio = a_table
    return dict(error_over_limit=d_ratio, outside_corners=float(np.where(a_inside, 0, a_ratio).max()),
                inside_corners=float(np.where(a_inside, a_ratio, 0).max()),
                largest_deviation_pu=float(np.abs(a_current - a_want).max()),
                largest_deviation_flux_pu=float(np.abs(a_core).ravel()[np.abs(a_current - a_want).argmax()]),
                flux_peak_pu=np.abs(a_core).max(0).tolist(), current_peak_pu=np.abs(a_current).max(0).tolist(),
                samples_above_1_11=(np.abs(a_core) > F_LAST_LINEAR_PU).sum(0).tolist(),
                samples_above_last_point=(np.abs(a_core) > d_type["satflux"][-1]).sum(0).tolist())
