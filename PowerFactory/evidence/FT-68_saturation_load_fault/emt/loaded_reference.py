"""Reference for saturated transformers under load with an earth fault that is cleared.

The network is a stiff supply, a line, the high-voltage busbar with the fault, the transformer and a load. The time
steps use the trapezoidal rule. The calculation does not use PowerFactory. The curves come from table_reference.py of
stage 3 and the core rules from emt_reference.py of FT-65.
"""

import math
from pathlib import Path
import sys

import numpy as np

P_STAGE3 = Path(__file__).resolve().parent.parent / "stage3"
if str(P_STAGE3) not in sys.path:
    sys.path.append(str(P_STAGE3))
import table_reference as table  # noqa: E402


ref = table.ref
# Inverse of ref.A_CLARKE.
A_PHASE = np.array([[1, 0, 1], [-1 / 2, math.sqrt(3) / 2, 1], [-1 / 2, -math.sqrt(3) / 2, 1]])
# Phase values to limb values of a delta winding.
A_LIMB = (np.eye(3) - np.roll(np.eye(3), 1, 1)) / math.sqrt(3)
A_MEAN = np.full((3, 3), 1 / 3)
# Fault current of phase A in alpha, beta and zero components.
A_FAULT = np.array([2 / 3, 0, 1 / 3])
T_CHANNELS = ("time_s", "flux_a", "magnetising_a", "flux_b", "magnetising_b", "flux_c", "magnetising_c",
              "hv_voltage_a", "hv_voltage_b", "hv_voltage_c", "hv_current_a", "hv_current_b", "hv_current_c", "fault")
F_DIFFERENCE = 1e-6


def phases(f_angle):
    """Return the cosine of the three phases for the angle of phase A in rad."""
    return np.cos(f_angle + np.radians([0, -120, 120]))


class LoadedTransformer:
    """
    Equations of one run in per unit of the transformer, peak values.

    Inputs:
        - d_row (dict): type_fields, curve_parameters, line, source, load_pu, fault_s and clear_s.
        - s_curve (str or None): Saturation curve. None takes the curve of the type, polynomial or rounded table.
        - s_rule (str or None): Core rule. None takes the documented rule.
        - b_loaded (bool): False leaves the load out.

    Raises:
        ValueError: If the vector group is not supported.

    Notes:
        - low-voltage side (text): The load is balanced and has no path to earth, so the phase shift of the vector
          group cancels and the low-voltage side is calculated in the position of the high-voltage side.
        - iron loss (text): With three limbs the loss current leaves out the zero-sequence voltage, as measured in
          FT-67.
    """

    def __init__(self, d_row, s_curve=None, s_rule=None, b_loaded=True):
        self.d_row = d_row
        self.d_type = dict(d_row["type_fields"], **d_row["curve_parameters"])
        d_type, d_line, d_source = self.d_type, d_row["line"], d_row["source"]
        if d_type["tr2cn_h"] not in ("D", "YN"):
            raise ValueError("Only a delta or an earthed star winding is supported on the high-voltage side")
        self.b_delta_hv, self.b_delta_lv = d_type["tr2cn_h"] == "D", d_type["tr2cn_l"] == "D"
        self.f_w = 2 * math.pi * d_type["frnom"]
        s_curve = s_curve or ("rounded" if d_type["itrmt"] == 3 else "polynomial")
        self.f_curve = table.curve(s_curve, d_row["curve_parameters"])
        s_rule = s_rule or ref.rules(d_type)[0][0]
        self.a_core = A_LIMB if self.b_delta_hv else np.eye(3) - A_MEAN if s_rule == "projected" else np.eye(3)
        # The magnetising currents of a delta winding reach the line as differences of two limbs.
        self.a_line = A_LIMB.T if self.b_delta_hv else np.eye(3)
        f_supply_x = 1 / (d_source["ratio"] * math.hypot(1, d_source["r_x"]))
        self.c_supply = complex(d_source["r_x"], 1) * f_supply_x
        self.a_r_grid = self.c_supply.real + np.array([d_line["r1_pu"], d_line["r1_pu"], d_line["r0_pu"]])
        self.a_x_grid = self.c_supply.imag + np.array([d_line["x1_pu"], d_line["x1_pu"], d_line["x0_pu"]])
        f_r, f_x, f_r0, f_x0 = (d_type[s] for s in ("itrdr", "itrdl", "itrdr0", "itrdl0"))
        self.a_r_hv = np.array([f_r * d_type["r1pu"]] * 2 + [f_r0 * d_type["r0pu"]])
        self.a_x_hv = np.array([f_x * d_type["x1pu"]] * 2 + [f_x0 * d_type["x0pu"]])
        self.f_r_lv, self.f_x_lv = (1 - f_r) * d_type["r1pu"], (1 - f_x) * d_type["x1pu"]
        self.f_r0_lv, self.f_x0_lv = (1 - f_r0) * d_type["r0pu"], (1 - f_x0) * d_type["x0pu"]
        self.f_load = 1 / d_row["load_pu"] if b_loaded else 1e9
        b_linear_zero = not (self.b_delta_hv or self.b_delta_lv) and s_rule == "projected"
        self.f_b0 = 1 / (d_type["zx0hl_n"] * math.hypot(d_type["r0pu"], d_type["x0pu"])) if b_linear_zero else 0.
        self.steady()

    def steady(self):
        """Calculate the phasors before the fault with a linear core, as a load flow does."""
        d_type = self.d_type
        c_hv, c_lv = complex(self.a_r_hv[0], self.a_x_hv[0]), complex(self.f_r_lv, self.f_x_lv) + self.f_load
        c_core = 1 / (d_type["gm1"] - 1j / d_type["xmlin"])
        c_total = complex(self.a_r_grid[0], self.a_x_grid[0]) - self.c_supply + c_hv + c_core * c_lv / (c_core + c_lv)
        c_current = self.d_row["source"]["voltage_pu"] / c_total
        # The supply busbar is held at its set point, so the voltage behind the supply impedance is higher.
        self.c_source = self.d_row["source"]["voltage_pu"] + self.c_supply * c_current
        self.c_hv_voltage = self.d_row["source"]["voltage_pu"] - c_current * (
            complex(self.a_r_grid[0], self.a_x_grid[0]) - self.c_supply)
        self.c_core_voltage = self.c_hv_voltage - c_hv * c_current
        self.c_load_current = self.c_core_voltage / c_lv

    def voltage_zero(self, i_cycle):
        """Return the time at which the voltage of phase A at the busbar crosses zero downwards after i_cycle cycles."""
        return ((math.pi / 2 - np.angle(self.c_hv_voltage)) % (2 * math.pi) + 2 * math.pi * i_cycle) / self.f_w

    def source(self, f_time):
        """Return the source voltage in alpha, beta and zero components."""
        return ref.A_CLARKE @ (abs(self.c_source) * phases(self.f_w * f_time + np.angle(self.c_source)))

    def magnetising(self, a_flux, a_voltage):
        """
        Return the magnetising current per limb and its derivatives.

        Inputs:
            - a_flux (ndarray), a_voltage (ndarray): Flux and voltage of the three phases at the core.

        Outputs:
            - tuple: Current per limb, derivative to the flux and derivative to the voltage, both to phase values.
        """
        a_core = self.a_core @ a_flux
        a_both = self.f_curve(np.concatenate((a_core, a_core + F_DIFFERENCE)), self.d_type)
        a_slope = (a_both[3:] - a_both[:3]) / F_DIFFERENCE
        a_loss = self.d_type["gm1"] * self.a_core
        return a_both[:3] + a_loss @ a_voltage, a_slope[:, None] * self.a_core, a_loss

    def step(self, d_old, f_time, f_step_s, b_fault):
        """
        Calculate one time step.

        Inputs:
            - d_old (dict): State at the start of the step.
            - f_time (float), f_step_s (float): End and length of the step in s.
            - b_fault (bool): True connects phase A of the busbar to earth.

        Outputs:
            - dict: State at the end of the step.

        Raises:
            RuntimeError: If the step does not converge.

        Formula:
            0 = integral(e - r * i) - x / w * (i1 - i0) - (psi1 - psi0) / w for every loop, with
            integral(y) = h / 2 * (y0 + y1). The voltage of the core follows from u1 = 2 * (psi1 - psi0) / (h * w) - u0

        Notes:
            - unknowns (text): Flux of phases a, b and c, zero-sequence current of a low-voltage delta winding,
              load current in alpha and beta, fault current.
        """
        f_k = f_step_s * self.f_w / 2
        a_e = self.source(f_time)
        a_x_loop, a_r_loop = self.a_x_grid + self.a_x_hv, self.a_r_grid + self.a_r_hv
        a_y = np.concatenate((d_old["flux"] + d_old["voltage"] * 2 * f_k, d_old["delta"][None], d_old["load"],
                              d_old["fault"][None] * b_fault))
        for i in range(40):
            a_flux, f_delta, a_load, f_fault = a_y[:3], a_y[3], a_y[4:6], a_y[6]
            a_u = (a_flux - d_old["flux"]) / f_k - d_old["voltage"]
            a_limb, a_by_flux, a_by_voltage = self.magnetising(a_flux, a_u)
            a_hv = ref.A_CLARKE @ (self.a_line @ a_limb)
            a_hv_by_flux = ref.A_CLARKE @ self.a_line @ (a_by_flux + a_by_voltage / f_k)
            a_hv[:2] += a_load
            a_hv[2] += self.f_b0 * a_flux.mean() + f_delta
            a_hv_by_flux[2] += self.f_b0 / 3
            a_linked, a_old_linked = ref.A_CLARKE @ a_flux, ref.A_CLARKE @ d_old["flux"]
            a_value, a_jacobian = np.zeros(7), np.zeros((7, 7))
            # Loop from the source through the line and the high-voltage winding to the core.
            a_value[:3] = (f_k * (a_e + d_old["source"] - a_r_loop * (a_hv + d_old["hv"])
                                  - self.a_r_grid * A_FAULT * (f_fault + d_old["fault"]))
                           - a_x_loop * (a_hv - d_old["hv"]) - self.a_x_grid * A_FAULT * (f_fault - d_old["fault"])
                           - (a_linked - a_old_linked))
            a_z_loop, a_z_grid = f_k * a_r_loop + a_x_loop, f_k * self.a_r_grid + self.a_x_grid
            a_jacobian[:3, :3] = -a_z_loop[:, None] * a_hv_by_flux - ref.A_CLARKE
            a_jacobian[2, 3] = -a_z_loop[2]
            a_jacobian[0, 4], a_jacobian[1, 5] = -a_z_loop[0], -a_z_loop[1]
            a_jacobian[:3, 6] = -a_z_grid * A_FAULT
            if self.b_delta_hv:
                # A delta winding has no zero-sequence current in the line and no zero-sequence flux in the limbs.
                a_value[2], a_jacobian[2] = a_flux.mean(), np.r_[np.full(3, 1 / 3), np.zeros(4)]
            # Low-voltage delta winding in the zero sequence.
            if self.b_delta_lv:
                a_value[3] = (a_linked[2] - a_old_linked[2] - f_k * self.f_r0_lv * (f_delta + d_old["delta"])
                              - self.f_x0_lv * (f_delta - d_old["delta"]))
                a_jacobian[3, :3] = 1 / 3
                a_jacobian[3, 3] = -(f_k * self.f_r0_lv + self.f_x0_lv)
            else:
                a_value[3], a_jacobian[3, 3] = f_delta, 1.
            # Low-voltage winding and load.
            f_r = self.f_r_lv + self.f_load
            a_value[4:6] = ((a_linked - a_old_linked)[:2] - f_k * f_r * (a_load + d_old["load"])
                            - self.f_x_lv * (a_load - d_old["load"]))
            a_jacobian[4:6, :3] = ref.A_CLARKE[:2]
            a_jacobian[4, 4] = a_jacobian[5, 5] = -(f_k * f_r + self.f_x_lv)
            if b_fault:
                # Voltage of phase A at the busbar, integrated over the step.
                a_grid = (f_k * (a_e + d_old["source"] - self.a_r_grid * (
                    a_hv + d_old["hv"] + A_FAULT * (f_fault + d_old["fault"])))
                    - self.a_x_grid * (a_hv - d_old["hv"] + A_FAULT * (f_fault - d_old["fault"])))
                a_value[6] = A_PHASE[0] @ a_grid
                a_jacobian[6, :3] = -(A_PHASE[0] * a_z_grid) @ a_hv_by_flux
                a_jacobian[6, 3] = -a_z_grid[2]
                a_jacobian[6, 4] = -a_z_grid[0]
                a_jacobian[6, 6] = -(A_PHASE[0] * a_z_grid) @ A_FAULT
            else:
                a_value[6], a_jacobian[6, 6] = f_fault, 1.
            if self.b_delta_hv and b_fault:
                a_jacobian[6, 3] = 0.
            a_change = np.linalg.solve(a_jacobian, a_value)
            a_y = a_y - a_change
            if np.abs(a_change).max() < 1e-11:
                break
        else:
            raise RuntimeError(f"The time step at {f_time:.6f} s does not converge")
        return self.state(a_y, d_old, a_e, f_k, b_fault)

    def state(self, a_y, d_old, a_e, f_k, b_fault):
        """Return the full state for the solved unknowns, with the mean busbar voltage of the step."""
        a_flux, f_delta, a_load, f_fault = a_y[:3], a_y[3], a_y[4:6], a_y[6]
        a_u = (a_flux - d_old["flux"]) / f_k - d_old["voltage"]
        a_limb = self.magnetising(a_flux, a_u)[0]
        a_hv = ref.A_CLARKE @ (self.a_line @ a_limb)
        a_hv[:2] += a_load
        a_hv[2] += self.f_b0 * a_flux.mean() + f_delta
        a_grid, a_old_grid = a_hv + A_FAULT * f_fault, d_old["hv"] + A_FAULT * d_old["fault"]
        a_bus = ((a_e + d_old["source"]) / 2 - self.a_r_grid * (a_grid + a_old_grid) / 2
                 - self.a_x_grid * (a_grid - a_old_grid) / (2 * f_k))
        return dict(flux=a_flux, voltage=a_u, limb=a_limb, delta=f_delta, load=a_load, fault=f_fault, hv=a_hv,
                    source=a_e, bus_mean=A_PHASE @ a_bus)

    def start(self):
        """Return the state at time zero. The flux and the load current follow from the phasors before the fault."""
        c_u = self.c_core_voltage
        a_flux, a_u = abs(c_u) * phases(np.angle(c_u) - math.pi / 2), abs(c_u) * phases(np.angle(c_u))
        a_load = (ref.A_CLARKE @ (abs(self.c_load_current) * phases(np.angle(self.c_load_current))))[:2]
        a_limb = self.magnetising(a_flux, a_u)[0]
        a_hv = ref.A_CLARKE @ (self.a_line @ a_limb)
        a_hv[:2] += a_load
        return dict(flux=a_flux, voltage=a_u, limb=a_limb, delta=np.float64(0.), load=a_load, fault=np.float64(0.),
                    hv=a_hv, source=self.source(0.),
                    bus_mean=abs(self.c_hv_voltage) * phases(np.angle(self.c_hv_voltage)))

    def row(self, f_time, d_state):
        """Return one line of the trace. Flux and magnetising current are values per limb."""
        a_flux = A_LIMB @ d_state["flux"] if self.b_delta_hv else d_state["flux"]
        return [f_time, *np.column_stack((a_flux, d_state["limb"])).ravel(), *d_state["bus_mean"],
                *(A_PHASE @ d_state["hv"]), d_state["fault"]]

    def simulate(self, f_step_s, f_stop_s, s_clearing="zero"):
        """
        Calculate the run.

        Inputs:
            - f_step_s (float), f_stop_s (float): Time step and end time in s.
            - s_clearing (str): "zero" ends the fault exactly at the first current zero after clear_s, "next_step" at
              the first time step after this zero and "immediately" at clear_s.

        Outputs:
            - tuple: Trace with the columns of T_CHANNELS and the time at which the fault current ends.

        Raises:
            ValueError: If the clearing rule is unknown.

        Notes:
            - busbar voltage (text): Mean value of each step, because the voltage jumps at the fault and the clearing.
        """
        if s_clearing not in ("zero", "next_step", "immediately"):
            raise ValueError(f"Unknown clearing rule {s_clearing}")
        i_fault, i_clear = (round(self.d_row[s] / f_step_s) for s in ("fault_s", "clear_s"))
        d_state, b_fault, f_end = self.start(), False, None
        l_trace = [self.row(0., d_state)]
        for i in range(1, round(f_stop_s / f_step_s) + 1):
            f_time = i * f_step_s
            if i == i_fault + 1:
                b_fault = True
            if s_clearing == "immediately" and i == i_clear + 1:
                b_fault, f_end = False, (i - 1) * f_step_s
            d_new = self.step(d_state, f_time, f_step_s, b_fault)
            if b_fault and i > i_clear and d_state["fault"] * d_new["fault"] <= 0 and i > i_fault + 1:
                if s_clearing == "zero":
                    d_new, f_end = self.clear(d_state, d_new, f_time, f_step_s)
                    b_fault = False
                elif s_clearing == "next_step":
                    b_fault, f_end = False, f_time
            d_state = d_new
            l_trace.append(self.row(f_time, d_state))
        return np.array(l_trace), f_end

    def clear(self, d_old, d_new, f_time, f_step_s):
        """Split the step at the zero of the fault current. Return the state at the end of the step and the time."""
        f_low, f_high = 0., 1.
        f_part = float(d_old["fault"] / (d_old["fault"] - d_new["fault"]))
        d_zero = d_old
        for _ in range(30):
            if f_part * f_step_s < 1e-10 or (1 - f_part) * f_step_s < 1e-10:
                break
            d_zero = self.step(d_old, f_time - (1 - f_part) * f_step_s, f_part * f_step_s, True)
            if abs(d_zero["fault"]) < 1e-10:
                break
            if d_zero["fault"] * d_old["fault"] > 0:
                f_low = f_part
            else:
                f_high = f_part
            f_part = (f_low + f_high) / 2
        f_zero = f_time - (1 - f_part) * f_step_s
        if (1 - f_part) * f_step_s < 1e-10:
            return dict(d_new, fault=np.float64(0.)), f_time
        d_zero = dict(d_zero, fault=np.float64(0.))
        return self.step(d_zero, f_time, (1 - f_part) * f_step_s, False), f_zero


def largest(a_flux, d_type):
    """Return the largest flux that saturates the core, from the recorded flux per limb or phase."""
    return np.abs(a_flux if ref.rules(d_type)[0][0] != "projected" else a_flux - a_flux.mean(-1, keepdims=True)).max()
