"""Second, step-by-step calculation of the stage 3 runs with real phase conductors.

It shares no equation with reference.py. The transformer has a star and a delta winding per phase, the line has
three coupled conductors and the grounding elements sit at a real neutral node. The time steps follow the integration
rule that the PowerFactory manual describes, so the result also shows what the step size does to the traces.
"""

import cmath
import math

import numpy as np


# Damping factor for EMT, the typical value of the user manual. 1 is the trapezoidal rule, 0 is backward Euler.
F_DAMPING = 0.99


class Circuit:
    """Collect elements for the equation C * dx/dt + G * x = s, with node voltages and branch currents as x."""

    def __init__(self):
        self.d_index, self.l_g, self.l_c = {}, [], []

    def unknown(self, s_name):
        """Return the position of an unknown. Earth has none."""
        return None if s_name == "earth" else self.d_index.setdefault(s_name, len(self.d_index))

    def add(self, l_target, s_row, s_column, f_value):
        """Add one matrix entry unless it belongs to earth."""
        i_row, i_column = self.unknown(s_row), self.unknown(s_column)
        if i_row is not None and i_column is not None:
            l_target.append((i_row, i_column, f_value))

    def shunt(self, l_target, s_from, s_to, f_value):
        """Add a conductance or capacitance between two nodes."""
        for s_row, s_column, f_sign in ((s_from, s_from, 1), (s_to, s_to, 1), (s_from, s_to, -1), (s_to, s_from, -1)):
            self.add(l_target, s_row, s_column, f_sign * f_value)

    def branch(self, s_name, s_from, s_to, f_r=0., f_l=0.):
        """Add a branch with its own current. The current flows from s_from to s_to."""
        for s_node, f_sign in ((s_from, 1), (s_to, -1)):
            self.add(self.l_g, s_node, s_name, f_sign)
            self.add(self.l_g, s_name, s_node, f_sign)
        self.add(self.l_g, s_name, s_name, -f_r)
        self.add(self.l_c, s_name, s_name, -f_l)

    def ideal_transformer(self, s_name, t_primary, t_secondary, f_ratio):
        """Add an ideal transformer with primary voltage = f_ratio * secondary voltage."""
        for t_nodes, f_scale in ((t_primary, 1.), (t_secondary, -f_ratio)):
            for s_node, f_sign in zip(t_nodes, (1, -1)):
                self.add(self.l_g, s_node, s_name, f_sign * f_scale)
                self.add(self.l_g, s_name, s_node, f_sign * f_scale)

    def matrices(self):
        """Return the matrices G and C."""
        l_result = []
        for l_entries in (self.l_g, self.l_c):
            a = np.zeros((len(self.d_index),) * 2)
            for i_row, i_column, f_value in l_entries:
                a[i_row, i_column] += f_value
            l_result.append(a)
        return l_result


def build(d_run, s_change=None):
    """
    Build the test network of one run.

    Inputs:
        - d_run (dict): Row of the matrix.
        - s_change (str or None): Planted error of the offline test.

    Outputs:
        - Circuit: Network without the fault. The supply voltages are at the nodes e_a, e_b and e_c.
    """
    o_net, d_type, d_line = Circuit(), d_run["type_fields"], d_run["line"]
    f_w, f_mva = 2 * math.pi * d_type["frnom"], d_type["strn"]
    s_feed, s_fault = ("hv", "lv") if d_run["feed"] == "HV" else ("lv", "hv")
    d_kv = dict(hv=d_type["utrn_h"], lv=d_type["utrn_l"])
    f_x_source = d_kv[s_feed] ** 2 / (d_run["source_ratio"] * f_mva * math.hypot(1, d_run["source_r_x"]))
    # Base impedance of one winding, star on the HV side and delta on the LV side.
    f_star, f_delta = d_kv["hv"] ** 2 / f_mva, 3 * d_kv["lv"] ** 2 / f_mva
    f_half_r, f_half_l = d_type["r1pu"] / 2, d_type["x1pu"] / 2 / f_w
    for s, s_previous, s_next in (("a", "c", "b"), ("b", "a", "c"), ("c", "b", "a")):
        o_net.branch(f"source_{s}", f"e_{s}", f"{s_feed}_{s}", d_run["source_r_x"] * f_x_source, f_x_source / f_w)
        # The isolated star point is a node of its own. Clock number 5 connects the winding from phase c to a.
        o_net.branch(f"star_{s}", f"hv_{s}", f"core_{s}", f_half_r * f_star, f_half_l * f_star)
        o_net.shunt(o_net.l_g, f"core_{s}", "star_point", d_type["gm1"] / f_star)
        o_net.branch(f"core_current_{s}", f"core_{s}", "star_point", 0., d_type["xmlin"] * f_star / f_w)
        o_net.ideal_transformer(f"ratio_{s}", (f"core_{s}", "star_point"), (f"inner_{s}", f"lv_{s}"),
                                d_kv["hv"] / math.sqrt(3) / d_kv["lv"])
        o_net.branch(f"delta_{s}", f"lv_{s_previous}", f"inner_{s}", f_half_r * f_delta, f_half_l * f_delta)
        o_net.shunt(o_net.l_g, f"{s_fault}_{s}", f"{s_fault}_{s_next}",
                    d_run["load_p_pu"] * f_mva / d_kv[s_fault] ** 2 / 3)
        for s_end in (f"{s_fault}_{s}", f"far_{s}"):
            f_c1, f_c0 = (d_line["c" + s_k] * 1e-9 * d_line["length_km"] / 2 for s_k in "10")
            o_net.shunt(o_net.l_c, s_end, "earth", f_c0)
            o_net.shunt(o_net.l_c, s_end, s_end[:-1] + s_next, (f_c1 - f_c0) / 3)
        o_net.branch(f"line_{s}", f"{s_fault}_{s}", f"far_{s}")
        for s_other in "abc":
            f_r, f_l = (((d_line[s_q + "0"] - d_line[s_q + "1"]) / 3 + (s == s_other) * d_line[s_q + "1"])
                        * d_line["length_km"] for s_q in "rx")
            o_net.add(o_net.l_g, f"line_{s}", f"line_{s_other}", -f_r)
            o_net.add(o_net.l_c, f"line_{s}", f"line_{s_other}", -f_l / f_w)
        # An ideal zigzag winding carries zero-sequence current only, like the neutral earthing element. The outer
        # winding of each phase has the opposite direction.
        o_net.ideal_transformer(f"zigzag_{s}", (f"{s_fault}_{s}", f"zigzag_node_{s}"),
                                ("neutral", f"zigzag_node_{s_next}"), 1.)
        # Without this weak connection the potential of the inner winding nodes would be undefined.
        o_net.shunt(o_net.l_g, f"zigzag_node_{s}", "earth", 1e-9)
    f_r, f_x = d_run["resistor_ohm"], d_run["coil_ohm"]
    if s_change == "star_point_earthed":
        o_net.shunt(o_net.l_g, "star_point", "earth", 1e6)
    if s_change == "series_equivalent":
        c_z = 1 / (1 / f_r + 1 / (1j * f_x))
        o_net.branch("coil", "neutral", "earth", c_z.real, c_z.imag / f_w)
        f_r, f_x = 1e9, None
    o_net.branch("resistor", "neutral", "earth", 1e9 if s_change == "resistor_ignored" else f_r)
    if f_x is not None and s_change != "coil_ignored":
        o_net.branch("coil", "neutral", "earth", 0., f_x / f_w)
    return o_net


def simulate(d_run, f_step_s, f_stop_s, f_fault_s, f_damping=F_DAMPING, f_fault_ohm=0., s_change=None):
    """
    Calculate one run with fixed time steps from the steady state.

    Inputs:
        - d_run (dict): Row of the matrix.
        - f_step_s (float), f_stop_s (float), f_fault_s (float): Step, end and fault time in s.
        - f_damping (float): Damping factor of the integration.
        - f_fault_ohm (float): Fault resistance.
        - s_change (str or None): Planted error of the offline test.

    Outputs:
        - ndarray: Time in s and the channels of reference.T_CHANNELS.

    Formula:
        C * (x1 - x0) / h + w * G * x1 + (1 - w) * G * x0 = w * s1 + (1 - w) * s0, with w = 1 / (1 + damping)
    """
    o_net = build(d_run, s_change)
    s_feed, s_fault = ("hv", "lv") if d_run["feed"] == "HV" else ("lv", "hv")
    d_type = d_run["type_fields"]
    f_w = 2 * math.pi * d_type["frnom"]
    f_kv = d_type["utrn_h" if s_feed == "hv" else "utrn_l"]
    # The fault is a branch, so that its current is calculated. A high resistance keeps it open before.
    o_net.branch("fault", f"{s_fault}_{'b' if s_change == 'fault_in_phase_b' else 'a'}", "earth", f_fault_ohm)
    i_fault = o_net.unknown("fault")
    for s in "abc":
        o_net.branch(f"supply_{s}", f"e_{s}", "earth")
    a_g, a_c = o_net.matrices()
    i_size = len(a_g)
    a_source = np.zeros(i_size, complex)
    for s, f_degrees in zip("abc", (0, -120, 120)):
        a_source[o_net.unknown(f"supply_{s}")] = math.sqrt(2 / 3) * f_kv * cmath.exp(1j * math.radians(f_degrees))
    a_open = a_g.copy()
    a_open[i_fault, :] = 0
    a_open[i_fault, i_fault] = 1
    a_state = np.linalg.solve(a_open + 1j * f_w * a_c, a_source)
    c_scale = a_source[o_net.unknown("supply_a")] / a_state[o_net.unknown(f"{s_feed}_a")]
    a_source, a_state = a_source * c_scale, a_state * c_scale
    f_new = 1 / (1 + f_damping)
    a_dynamic = np.abs(a_c).sum(1) > 0
    l_step = []
    for a in (a_open, a_g):
        # Equations without a derivative hold at the new time.
        a_weight = np.where(a_dynamic, f_new, 1.)[:, None]
        a_left = np.linalg.inv(a_c / f_step_s + a_weight * a)
        l_step.append((a_left, a_left @ (a_c / f_step_s - (1 - a_weight) * a)))
    a_x = a_state.real
    i_steps, i_switch = round(f_stop_s / f_step_s), round(f_fault_s / f_step_s)
    a_trace = np.zeros((i_steps + 1, i_size))
    a_trace[0] = a_x
    for i in range(1, i_steps + 1):
        a_left, a_right = l_step[int(i > i_switch)]
        # The supply equations have no derivative, so only the new source voltage enters.
        a_x = a_right @ a_x + a_left @ (a_source * cmath.exp(1j * f_w * i * f_step_s)).real
        a_trace[i] = a_x
    d = {s: a_trace[:, i] for s, i in o_net.d_index.items()}
    a_coil = d.get("coil", np.zeros(i_steps + 1))
    return np.column_stack([np.arange(i_steps + 1) * f_step_s, d["resistor"] + a_coil, d["resistor"], a_coil,
                            d["neutral"], *(d[f"{s_fault}_{s}"] for s in "abc"), d["fault"]])
