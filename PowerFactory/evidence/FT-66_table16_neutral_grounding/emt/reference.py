"""Exact time-domain reference for the stage 3 EMT runs of the Table 16 grounding.

The network is linear, so every run is the sum of a sinusoidal steady state and decaying free modes. Both follow
from the state equations without a time step. The solution does not use PowerFactory or the creator code.
"""

import math

import numpy as np


# Fault resistance of the reference in ohm. PowerFactory uses 0, which the state equations cannot represent.
F_FAULT_OHM = 1e-4
T_STATES = ("is_a", "is_b", "im_a", "im_b", "it_a", "it_b", "ub_a", "ub_b", "ub_0", "il_a", "il_b", "il_0",
            "uf_a", "uf_b", "uf_0", "coil")
# Recorded quantities in kA and kV as instantaneous values.
T_CHANNELS = ("grounding_ka", "resistor_ka", "coil_ka", "neutral_kv", "voltage_a_kv", "voltage_b_kv",
              "voltage_c_kv", "fault_ka")


class Network:
    """
    State equations of one test network in alpha, beta and zero components at the fault bus voltage.

    Inputs:
        - d_run (dict): Row of the matrix with transformer, line, load, source, resistor_ohm and coil_ohm.
        - s_model (str): "parallel" is the model under test. "series" replaces resistor and coil by the one
          impedance R + jX that is equal at nominal frequency. "single" counts the neutral impedance once instead of
          three times. "no_resistor" and "no_coil" leave one element out.

    Raises:
        ValueError: If the model does not exist for this grounding.

    Notes:
        - transformer (text): Referred to the fault bus. The vector group only shifts the source angle.
    """

    def __init__(self, d_run, s_model="parallel"):
        self.d_run, d_type, d_line = d_run, d_run["type_fields"], d_run["line"]
        self.f_w = 2 * math.pi * d_type["frnom"]
        self.f_kv = d_run["voltage_kv"]
        f_base = self.f_kv ** 2 / d_type["strn"]
        f_x_source = 1 / (d_run["source_ratio"] * math.hypot(1, d_run["source_r_x"]))
        self.c_source = complex(d_run["source_r_x"], 1) * f_x_source * f_base
        self.f_half_r, f_half_l = d_type["r1pu"] / 2 * f_base, d_type["x1pu"] / 2 * f_base / self.f_w
        self.f_source_l = self.c_source.imag / self.f_w + f_half_l
        self.f_transformer_l = f_half_l
        self.f_iron, self.f_magnetising_l = f_base / d_type["gm1"], d_type["xmlin"] * f_base / self.f_w
        self.f_load = d_run["load_p_pu"] / f_base
        f_km = d_line["length_km"]
        self.d_line = {s: (d_line["r" + s] * f_km, d_line["x" + s] * f_km / self.f_w,
                           d_line["c" + s] * 1e-9 * f_km / 2) for s in "10"}
        f_r, f_x = d_run["resistor_ohm"], d_run["coil_ohm"]
        self.f_series_r = 0.
        if s_model == "single":
            f_r, f_x = f_r / 3, None if f_x is None else f_x / 3
        elif s_model == "no_resistor":
            if f_x is None:
                raise ValueError("Without the resistor there is no grounding")
            f_r = None
        elif s_model in ("no_coil", "series") and f_x is None:
            raise ValueError("This grounding has no coil")
        elif s_model == "no_coil":
            f_x = None
        elif s_model == "series":
            c_z = 1 / (1 / f_r + 1 / (1j * f_x))
            f_r, f_x, self.f_series_r = None, c_z.imag, c_z.real
        elif s_model != "parallel":
            raise ValueError(f"Unknown model {s_model}")
        self.f_g = 0. if f_r is None else 1 / f_r
        self.f_coil_l = None if f_x is None else f_x / self.f_w
        self.a_healthy, self.a_fault = self.matrix(0.), self.matrix(1 / F_FAULT_OHM)
        self.a_input = np.zeros(len(T_STATES), complex)
        self.a_input[0], self.a_input[1] = 1 / self.f_source_l, -1j / self.f_source_l
        a_unit = np.linalg.solve(1j * self.f_w * np.eye(len(T_STATES)) - self.a_healthy, self.a_input)
        # The load flow holds the supply bus at 1 pu, so the source voltage follows from the healthy network.
        f_shift = math.radians(d_run["bus_angle_deg"])
        c_supply = math.sqrt(2 / 3) * self.f_kv * complex(math.cos(f_shift), math.sin(f_shift))
        self.a_input *= c_supply / (1 - self.c_source * a_unit[0])
        self.a_steady = [self.steady(a) for a in (self.a_healthy, self.a_fault)]

    def matrix(self, f_fault_g):
        """Return the state matrix for a fault conductance in siemens at phase A."""
        a = np.zeros((len(T_STATES), len(T_STATES)))
        d = {s: i for i, s in enumerate(T_STATES)}
        for s in "ab":
            i_s, i_m, i_t, i_b, i_l, i_f = (d[f"{x}_{s}"] for x in ("is", "im", "it", "ub", "il", "uf"))
            # The voltage of the magnetising branch is iron resistance times (is - im - it).
            for i_row, f_scale in ((i_s, -1 / self.f_source_l), (i_m, 1 / self.f_magnetising_l),
                                   (i_t, 1 / self.f_transformer_l)):
                a[i_row, [i_s, i_m, i_t]] += f_scale * self.f_iron * np.array([1, -1, -1])
            a[i_s, i_s] -= (self.c_source.real + self.f_half_r) / self.f_source_l
            a[i_t, i_t] -= self.f_half_r / self.f_transformer_l
            a[i_t, i_b] -= 1 / self.f_transformer_l
            a[i_b, [i_t, i_b]] += np.array([1, -self.f_load]) / self.d_line["1"][2]
        for s in "ab0":
            f_r, f_l, f_c = self.d_line["0" if s == "0" else "1"]
            i_b, i_l, i_f = (d[f"{x}_{s}"] for x in ("ub", "il", "uf"))
            a[i_b, i_l] -= 1 / f_c
            a[i_l, [i_b, i_l, i_f]] += np.array([1, -f_r, -1]) / f_l
            a[i_f, i_l] += 1 / f_c
        f_c0, i_0, i_coil = self.d_line["0"][2], d["ub_0"], d["coil"]
        a[i_0, i_0] -= self.f_g / 3 / f_c0
        if self.f_coil_l:
            a[i_0, i_coil] -= 1 / 3 / f_c0
            a[i_coil, [i_0, i_coil]] += np.array([1, -self.f_series_r]) / self.f_coil_l
        else:
            # Without a coil this state has no meaning and decays.
            a[i_coil, i_coil] = -1e3
        i_a = d["ub_a"]
        a[i_a, [i_a, i_0]] -= 2 / 3 * f_fault_g / self.d_line["1"][2]
        a[i_0, [i_a, i_0]] -= 1 / 3 * f_fault_g / f_c0
        return a

    def steady(self, a_matrix):
        """Return the peak phasors of all states for one switching state."""
        return np.linalg.solve(1j * self.f_w * np.eye(len(T_STATES)) - a_matrix, self.a_input)

    def outputs(self, a_states, b_fault):
        """Return the recorded channels from the states. The states are in the last axis."""
        d = {s: a_states[..., i] for i, s in enumerate(T_STATES)}
        l_phase = [d["ub_a"] + d["ub_0"], -d["ub_a"] / 2 + math.sqrt(3) / 2 * d["ub_b"] + d["ub_0"],
                   -d["ub_a"] / 2 - math.sqrt(3) / 2 * d["ub_b"] + d["ub_0"]]
        a_resistor, a_coil = self.f_g * d["ub_0"], d["coil"] * bool(self.f_coil_l)
        return np.stack([a_resistor + a_coil, a_resistor, a_coil, d["ub_0"], *l_phase,
                         l_phase[0] / F_FAULT_OHM * b_fault], -1)

    def phasors(self, b_fault=True):
        """Return the peak phasors of the recorded channels in the steady state."""
        return self.outputs(self.a_steady[int(b_fault)], b_fault)

    def voltage_maximum(self, i_cycle, f_step_s):
        """Return the time step at which phase A reaches its maximum after i_cycle full cycles."""
        f_angle = np.angle(self.phasors(False)[4])
        f_time = ((-f_angle) % (2 * math.pi) + 2 * math.pi * i_cycle) / self.f_w
        return round(f_time / f_step_s) * f_step_s

    def modes(self, f_fault_s):
        """
        Split the free response after the fault into its modes.

        Outputs:
            - list: Per mode the time constant in s, the frequency in Hz and the peak of every recorded channel.
        """
        a_values, a_vectors = np.linalg.eig(self.a_fault)
        a_weights = np.linalg.solve(a_vectors, self.start(f_fault_s).astype(complex))
        l_modes = []
        for i, c_value in enumerate(a_values):
            if c_value.imag >= -1e-6:
                a_peak = np.abs(self.outputs(a_vectors[:, i] * a_weights[i], True)) * (2 if c_value.imag > 1e-6 else 1)
                l_modes.append((-1 / c_value.real, c_value.imag / (2 * math.pi), a_peak))
        return sorted(l_modes, key=lambda t: -t[0])

    def start(self, f_fault_s):
        """Return the free part of the states at the fault instant."""
        return ((self.a_steady[0] - self.a_steady[1]) * np.exp(1j * self.f_w * f_fault_s)).real

    def simulate(self, a_time, f_fault_s):
        """
        Evaluate the recorded channels.

        Inputs:
            - a_time (ndarray): Times in s, in any order.
            - f_fault_s (float): Time of the earth fault in phase A.

        Outputs:
            - ndarray: One row per time with the columns of T_CHANNELS.
        """
        a_time = np.asarray(a_time, float)
        a_turn = np.exp(1j * self.f_w * a_time)[:, None]
        a_before = self.outputs((self.a_steady[0] * a_turn).real, False)
        a_values, a_vectors = np.linalg.eig(self.a_fault)
        a_weights = np.linalg.solve(a_vectors, self.start(f_fault_s).astype(complex))
        a_since = np.maximum(a_time - f_fault_s, 0)
        a_free = (np.exp(np.outer(a_since, a_values)) * a_weights) @ a_vectors.T
        a_after = self.outputs((self.a_steady[1] * a_turn).real + a_free.real, True)
        return np.where((a_time > f_fault_s)[:, None], a_after, a_before)
