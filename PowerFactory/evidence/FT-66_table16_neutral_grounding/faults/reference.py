"""Write the stage 2 draft matrix for the Table 16 grounding with predictions that do not use the creator code.

Every expected value comes from Table 16, Equation 6 and symmetrical components. The transformer nameplates and
type readbacks come from the FT-65 matrix script, which PowerFactory confirmed for PR #183.
"""

import argparse
import cmath
import importlib.util
import json
import math
from pathlib import Path


P_HERE = Path(__file__).resolve().parent
P_FT65_SCRIPT = P_HERE.parents[1] / "powermcp_stage2" / "stage2_reference.py"
# Table 16 of arXiv 2608.19777 in ohm, A and percent, typed by hand.
D_TABLE16 = {
    20.0: dict(solid=(0.1, 2.0), resistive=(5.77, 9.62), tuning=(-10.0, 10.0), share=(2.0, 3.0)),
    110.0: dict(solid=(0.1, 2.0), resistive=(6.35, 31.75), tuning=(-10.0, 10.0), share=(2.0, 3.0)),
}
T_STAR_POINT_OHM = (0.1, 2.0)
# Test lines that supply the earth fault current. The values per km are the published p50 values of Tables 2 and 3
# in ohm and nF. The length gives about 50 A at 50 Hz and is a choice of this test, not a value of the paper.
D_LINES = {
    20.0: dict(length_km=18.6, r1=0.2125, x1=0.1411, c1=247.06, r0=0.7775, x0=0.2661, c0=247.06),
    110.0: dict(length_km=149.5, r1=0.06, x1=0.29, c1=12.58, r0=0.31, x0=1.07, c0=5.59),
}
# Part B as name, FT-65 row, index of the rating and clock for the low and for the high end of the range.
T_STAR_POINTS = (
    ("110/20 YNd, 110 kV star point", ("110/20 3 limbs", 1, 5), ("110/20 5 limbs", 1, 11)),
    ("110/11 YNd, 110 kV star point", ("110/11 3 limbs", 1, 5), ("110/11 5 limbs", 0, 11)),
    ("380/110 YNyn, 110 kV star point", ("380/110 3 limbs, delta row", 1, 0),
     ("380/110 5 limbs, no delta row", 0, 0)),
    ("Block YNd, 345 kV star point", ("Block above 200 MVA", 1, 5), ("Block 40 to 200 MVA, 345 kV", 0, 5)),
)
C_LOAD_PU = complex(0.375, -0.1875)
C_SOURCE_PU = 0.1 * complex(0.1, 1) / math.hypot(0.1, 1)
D_TOLERANCES = dict(voltage_abs_pu=1e-5, power_abs_mva=2e-6, power_relative=0.005, current_abs_ka=1e-6,
                    current_relative=0.005, impedance_abs_ohm=0.001, impedance_relative=0.005,
                    readback_absolute=1e-6, readback_relative=1e-6)


def parallel(*t_impedances):
    """Return the parallel impedance. None stands for an open branch."""
    c_admittance = sum(1 / c_z for c_z in t_impedances if c_z is not None)
    return 1 / c_admittance


def tolerance(s_field, f_value):
    """Return the frozen limit of one compared field."""
    s_kind = "impedance" if s_field.endswith("_ohm") else "current"
    f_absolute = D_TOLERANCES["impedance_abs_ohm" if s_kind == "impedance" else "current_abs_ka"]
    return max(f_absolute, D_TOLERANCES[f"{s_kind}_relative"] * abs(f_value))


def separation(d_expected, d_control):
    """Return the largest distance of two predictions, measured in the sum of both limits."""
    return max(abs(f_value - d_control[s_field])
               / (tolerance(s_field, f_value) + tolerance(s_field, d_control[s_field]))
               for s_field, f_value in d_expected.items())


def network(d_params, d_type, s_group, s_feed, d_line, f_hz):
    """
    Resolve the per-unit sequence data of one test network on the transformer rating.

    Inputs:
        - d_params (dict), d_type (dict): Nameplate and predicted type fields.
        - s_group (str), s_feed (str): Winding connection and the fed side, HV or LV.
        - d_line (dict or None): Open-ended test line at the fault bus.
        - f_hz (float): Nominal frequency.

    Outputs:
        - dict: Impedances and admittances in per unit and the base values.
    """
    f_mva = d_params["rated_power_mva"]
    d_kv = dict(HV=d_params["high_voltage_kv"], LV=d_params["low_voltage_kv"])
    s_fault = "LV" if s_feed == "HV" else "HV"
    f_base_ohm = d_kv[s_fault] ** 2 / f_mva
    f_iron = d_params["no_load_losses_kw"] / (1000 * f_mva)
    c_magnetising = complex(f_iron, -math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_iron ** 2))
    d_net = dict(mva=f_mva, base_ohm=f_base_ohm, feed=s_feed, fault=s_fault, group=s_group, fault_kv=d_kv[s_fault],
                 half=complex(d_type["r1pu"], d_type["x1pu"]) / 2, magnetising=c_magnetising,
                 z0=complex(d_type["r0pu"], d_type["x0pu"]), z0_magnetising=d_type["zx0hl_n"],
                 current_ka={s: f_mva / (math.sqrt(3) * f_kv) for s, f_kv in d_kv.items()}, line=(0j, 0j))
    if d_line:
        l_admittance = []
        for s in "10":
            c_series = complex(d_line["r" + s], d_line["x" + s]) * d_line["length_km"] / f_base_ohm
            c_shunt = 2j * math.pi * f_hz * d_line["c" + s] * 1e-9 * d_line["length_km"] * f_base_ohm
            # Nominal pi section that is open at the far end.
            l_admittance.append(c_shunt / 2 + 1 / (c_series + 2 / c_shunt))
        d_net["line"] = tuple(l_admittance)
    return d_net


def load_flow(d_net):
    """
    Solve the balanced load flow with 1 pu at the fed bus.

    Inputs:
        - d_net (dict): Result of network.

    Outputs:
        - tuple: Complex voltage at the fault bus in per unit and the compared values.
    """
    c_shunt = C_LOAD_PU + d_net["line"][0]
    c_end = 1 / (1 + d_net["half"] * c_shunt)
    c_middle = 1 / (1 + d_net["half"] * (d_net["magnetising"] + c_shunt * c_end))
    c_voltage = c_middle * c_end
    c_fed = d_net["mva"] * ((1 - c_middle) / d_net["half"]).conjugate()
    c_out = -d_net["mva"] * abs(c_voltage) ** 2 * c_shunt.conjugate()
    return c_voltage, dict(voltage_pu=abs(c_voltage), p_feed_mw=c_fed.real, q_feed_mvar=c_fed.imag,
                           p_receiving_mw=c_out.real, q_receiving_mvar=c_out.imag, p_loss_mw=(c_fed + c_out).real)


def earth_fault(d_net, c_neutral_ohm, b_star_point, c_fault_ohm=0j):
    """
    Predict one single-line-to-earth fault with symmetrical components.

    Inputs:
        - d_net (dict): Result of network.
        - c_neutral_ohm (complex): Impedance between neutral and earth in ohm.
        - b_star_point (bool): True if the neutral is the transformer star point, False for a separate element.
        - c_fault_ohm (complex): Fault impedance in ohm.

    Outputs:
        - dict: Fault current, zero-sequence currents in kA and zero-sequence impedance in ohm.

    Formula:
        Z0 = Z0_element + 3 * Zn, I0 = V / (2 * Z1 + Z0 + 3 * Zf), Ia = 3 * I0
    """
    c_voltage, _ = load_flow(d_net)
    c_upstream = d_net["half"] + parallel(C_SOURCE_PU + d_net["half"], 1 / d_net["magnetising"])
    c_z1 = 1 / (1 / c_upstream + C_LOAD_PU + d_net["line"][0])
    c_earth = 3 * c_neutral_ohm / d_net["base_ohm"]
    c_opposite = 0j
    if not b_star_point:
        c_z0 = 1 / (d_net["line"][1] + 1 / c_earth) if c_earth else 0j
    elif d_net["group"] == "YNd":
        c_z0 = d_net["z0"] + c_earth
    else:
        # YNyn from the LV side with 90 percent of the leakage at HV and a solid HV star point.
        c_hv, c_middle = 0.9 * d_net["z0"] + C_SOURCE_PU, 1j * d_net["z0_magnetising"] * abs(d_net["z0"])
        c_z0 = 0.1 * d_net["z0"] + c_earth + parallel(c_hv, c_middle)
        c_opposite = c_middle / (c_middle + c_hv)
    c_i0 = c_voltage / (2 * c_z1 + c_z0 + 3 * c_fault_ohm / d_net["base_ohm"])
    f_fault_ka, f_feed_ka = d_net["current_ka"][d_net["fault"]], d_net["current_ka"][d_net["feed"]]
    s_near, s_far = d_net["fault"].lower(), d_net["feed"].lower()
    d_result = dict(fault_current_ka=3 * abs(c_i0) * f_fault_ka, z0_r_ohm=c_z0.real * d_net["base_ohm"],
                    z0_x_ohm=c_z0.imag * d_net["base_ohm"])
    if b_star_point:
        d_result.update({f"transformer_{s_near}_i0_ka": abs(c_i0) * f_fault_ka,
                         f"transformer_{s_far}_i0_ka": abs(c_i0 * c_opposite) * f_feed_ka})
    else:
        c_share = 1 - c_z0 * d_net["line"][1]
        d_result.update(transformer_hv_i0_ka=0.0, transformer_lv_i0_ka=0.0,
                        grounding_i0_ka=abs(c_i0 * c_share) * f_fault_ka)
    return d_result


def fault_case(d_net, c_neutral_ohm, c_reduced_ohm, b_star_point):
    """
    Build the fault prediction and two wrong models that PowerFactory has to reject.

    Inputs:
        - d_net (dict): Result of network.
        - c_neutral_ohm (complex), c_reduced_ohm (complex): Neutral impedance and the one without its resistor.
        - b_star_point (bool): See earth_fault.

    Outputs:
        - dict: Expected values, controls and their smallest separation.

    Raises:
        ValueError: If a wrong model would also pass.
    """
    d_expected = earth_fault(d_net, c_neutral_ohm, b_star_point)
    d_controls = {"neutral impedance counted once": earth_fault(d_net, c_neutral_ohm / 3, b_star_point),
                  "resistor missing": earth_fault(d_net, c_reduced_ohm, b_star_point)}
    f_separation = min(separation(d_expected, d_control) for d_control in d_controls.values())
    if f_separation <= 1:
        raise ValueError("A control would also pass")
    return dict(fault_side=d_net["fault"], expected=d_expected, controls=d_controls,
                control_separation=f_separation)


def rows(d_catalogue, o_ft65, o_archived):
    """
    Build the 48 cases.

    Inputs:
        - d_catalogue (dict): Transformer catalogue of the repository.
        - o_ft65 (module), o_archived (module): FT-65 matrix script and archived network equations.

    Outputs:
        - list: 32 cases of part A followed by 16 cases of part B.
    """
    d_names = {t_row[0]: t_row for t_row in o_ft65.T_ROWS}
    l_rows = []

    def transformer(s_row, i_rating, i_clock, f_hz, b_sampled):
        t_row = d_names[s_row]
        i_seed = o_ft65.corner_seeds(t_row)[i_rating] if b_sampled else None
        d_row = o_ft65.fixture(d_catalogue, o_archived, t_row, i_rating, i_clock, f_hz, i_seed)
        return {s_key: d_row[s_key] for s_key in ("row", "parameters", "options", "element_readback",
                                                 "type_readback")}, t_row[2]

    for f_kv, d_ranges in D_TABLE16.items():
        d_line = D_LINES[f_kv]
        for f_hz in (50.0, 60.0):
            f_ice_a = round(math.sqrt(3) * 2 * math.pi * f_hz * d_line["c0"] * 1e-9 * d_line["length_km"]
                            * f_kv * 1000, 6)
            l_corners = [(s_type, dict(grounding_resistance_ohm=f_ohm))
                         for s_type in ("solid", "resistive") for f_ohm in d_ranges[s_type]]
            l_corners += [("resonant", dict(capacitive_earth_current_a=f_ice_a, coil_tuning_a=f_tuning,
                                            resistive_share_pct=f_share))
                          for f_tuning in d_ranges["tuning"] for f_share in d_ranges["share"]]
            for s_type, d_values in l_corners:
                d_row, s_group = transformer("110/20 3 limbs", 1, 5, f_hz, False)
                d_net = network(d_row["parameters"], d_row["type_readback"], s_group, "HV" if f_kv == 20 else "LV",
                                d_line, f_hz)
                if s_type == "resonant":
                    f_coil_ohm = f_kv * 1000 / (math.sqrt(3) * (f_ice_a + d_values["coil_tuning_a"]))
                    f_resistor_ohm = f_coil_ohm / (d_values["resistive_share_pct"] / 100)
                    c_neutral, c_reduced = parallel(f_resistor_ohm, 1j * f_coil_ohm), 1j * f_coil_ohm
                    s_values = f"{d_values['coil_tuning_a']:+g} A, {d_values['resistive_share_pct']:g} %"
                else:
                    f_coil_ohm, f_resistor_ohm = None, d_values["grounding_resistance_ohm"]
                    c_neutral, c_reduced = complex(f_resistor_ohm), 0j
                    s_values = f"{f_resistor_ohm:g} ohm"
                l_rows.append(dict(
                    id=f"A | {f_kv:g} kV | {s_type} | {s_values} | {f_hz:g} Hz", part="A", **d_row,
                    grounding=dict(options=dict(voltage_kv=f_kv, grounding_type=s_type, **d_values),
                                   resistor_ohm=f_resistor_ohm, coil_ohm=f_coil_ohm),
                    line=d_line, capacitive_earth_current_a=f_ice_a, feed=d_net["feed"], receiving=d_net["fault"],
                    load_flow=load_flow(d_net)[1], case=fault_case(d_net, c_neutral, c_reduced, False)))
    for s_name, *l_ends in T_STAR_POINTS:
        for f_ohm, (s_row, i_rating, i_clock) in zip(T_STAR_POINT_OHM, l_ends):
            for f_hz, b_sampled in ((50.0, False), (60.0, True)):
                d_row, s_group = transformer(s_row, i_rating, i_clock, f_hz, b_sampled)
                s_feed = "HV" if s_group == "YNyn" else "LV"
                s_field = "re0tr_l" if s_group == "YNyn" else "re0tr_h"
                d_row["options"]["star_point_resistance_ohm"] = f_ohm
                d_row["element_readback"][s_field] = f_ohm
                d_net = network(d_row["parameters"], d_row["type_readback"], s_group, s_feed, None, f_hz)
                l_rows.append(dict(
                    id=f"B | {s_name} | {f_ohm:g} ohm | {f_hz:g} Hz", part="B", **d_row, grounding=None, line=None,
                    capacitive_earth_current_a=None, feed=s_feed, receiving=d_net["fault"],
                    load_flow=load_flow(d_net)[1], case=fault_case(d_net, complex(f_ohm), 0j, True)))
    return l_rows


def load_sources(p_repository):
    """Return the transformer catalogue, the FT-65 matrix script and the archived network equations."""
    import sys

    p_powerfactory = p_repository / "PowerFactory"
    for s_folder in ("FT-60_combined_local_batch", "FT-60_block_rf_local_batch", "FT-64_table10_midpoint_coverage"):
        sys.path.insert(0, str(p_powerfactory / "evidence" / s_folder))
    import draft_reference as o_archived

    o_spec = importlib.util.spec_from_file_location("ft65_reference", P_FT65_SCRIPT)
    o_ft65 = importlib.util.module_from_spec(o_spec)
    o_spec.loader.exec_module(o_ft65)
    d_catalogue = json.loads((p_powerfactory / "data" / "evemtbench_transformers.json").read_bytes())
    return d_catalogue, o_ft65, o_archived


def main():
    """Write stage2_matrix_draft.json next to this file and print the counts."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("repository", type=Path, help="Folder that contains PowerFactory")
    l_rows = rows(*load_sources(o_parser.parse_args().repository))
    if len({d_row["id"] for d_row in l_rows}) != 48:
        raise RuntimeError("Expected 48 different cases")
    d_matrix = dict(status="draft", launch=1, scope="Readback, load flow and single-line-to-earth fault", rows=l_rows,
                    tolerances=D_TOLERANCES,
                    source=dict(load_p_pu=C_LOAD_PU.real, load_q_pu=-C_LOAD_PU.imag, source_r_over_x=0.1,
                                short_circuit_mva_per_transformer_mva=10.0))
    p_output = P_HERE / "stage2_matrix_draft.json"
    p_output.write_bytes((json.dumps(d_matrix, indent=1, allow_nan=False) + "\n").encode())
    for d_row in l_rows:
        d = d_row["case"]["expected"]
        print(f"{d_row['id']:62s} I {1000 * d['fault_current_ka']:10.3f} A  Z0 {d['z0_r_ohm']:9.4f} "
              f"{d['z0_x_ohm']:+10.4f}j  NEC 3I0 {3000 * d.get('grounding_i0_ka', 0):9.3f} A  "
              f"u {d_row['load_flow']['voltage_pu']:.4f}  separation {d_row['case']['control_separation']:.1f}")


if __name__ == "__main__":
    main()
