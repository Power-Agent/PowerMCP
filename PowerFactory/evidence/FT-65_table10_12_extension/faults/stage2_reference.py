"""Write the stage 2 draft matrix with predictions that do not use the creator code.

The expected values come from the published ranges and from the network equations archived with
FT-60 and FT-64. No PowerFactory module is imported.
"""

import argparse
import cmath
from collections import Counter
import json
import math
from pathlib import Path
import random
import sys


T_NAMEPLATE = (("short_circuit_voltage_pct", "uktr"), ("winding_losses_kw", "pcutr"),
               ("no_load_losses_kw", "pfe"), ("no_load_current_pct", "curmg"))
F_ANGLE_TOLERANCE_DEG = 0.01
I_SEED_POOL = 200
T_FIXED_SHUNT = (100., 100.)

# Name, class, connection, clocks, lowest and highest rating with HV level, selectors, limbs,
# R0/R1 range, X0/X1 range and magnetising ratio range. Table 10 gives the ratio ranges.
T_ROWS = (
    ("Dyn5", "20/0.4", "Dyn", (5,), ((.16, 20.), (1.6, 20.)), {}, 3, (1.2, 1.8), (.95, 1.), T_FIXED_SHUNT),
    ("Yzn5", "20/0.4", "Yzn", (5,), ((.16, 20.), (.25, 20.)), {}, 3, (.45, .54), (.07, .11), (3., 10.)),
    ("110/20 3 limbs", "110/20", "YNd", (5, 11), ((20., 110.), (80., 110.)), dict(limb_count=3), 3,
     (1.5, 2.8), (.85, 1.), T_FIXED_SHUNT),
    ("110/20 5 limbs", "110/20", "YNd", (5, 11), ((20., 110.), (80., 110.)), dict(limb_count=5), 5,
     (1.05, 1.1), (.95, 1.05), T_FIXED_SHUNT),
    ("110/11 3 limbs", "110/11", "YNd", (5, 11), ((20., 110.), (20., 110.)), dict(limb_count=3), 3,
     (1.5, 2.8), (.85, 1.), T_FIXED_SHUNT),
    ("110/11 5 limbs", "110/11", "YNd", (5, 11), ((20., 110.), (20., 110.)), dict(limb_count=5), 5,
     (1.05, 1.1), (.95, 1.05), T_FIXED_SHUNT),
    ("345/25 up to 350 MVA", "345/25", "YNd", (5, 11), ((100., 345.), (300., 345.)), {}, 3,
     (1.8, 2.), (.85, .95), T_FIXED_SHUNT),
    ("345/25 above 350 MVA", "345/25", "YNd", (5, 11), ((400., 345.), (800., 345.)), {}, 5,
     (1., 1.1), (.95, 1.05), T_FIXED_SHUNT),
    ("380/110 3 limbs, delta row", "380/110", "YNyn", (0,), ((100., 380.), (500., 380.)),
     dict(limb_count=3, delta_sampling_branch=True), 3, (.95, 1.05), (1.8, 3.), (1., 2.4)),
    ("380/110 3 limbs, no delta row", "380/110", "YNyn", (0,), ((100., 380.), (500., 380.)),
     dict(limb_count=3, delta_sampling_branch=False), 3, (.95, 1.05), (5., 10.), (3., 10.)),
    ("380/110 5 limbs, delta row", "380/110", "YNyn", (0,), ((100., 380.), (500., 380.)),
     dict(limb_count=5, delta_sampling_branch=True), 5, (.95, 1.05), (2., 5.), (1., 2.4)),
    ("380/110 5 limbs, no delta row", "380/110", "YNyn", (0,), ((100., 380.), (500., 380.)),
     dict(limb_count=5, delta_sampling_branch=False), 5, (.95, 1.05), (10., 100.), (10., 100.)),
    ("Block below 40 MVA", "Block", "YNd", (5, 11), ((20., 110.), (31.5, 345.)), {}, 3,
     (1., 3.), (.85, 1.), T_FIXED_SHUNT),
    ("Block 40 to 200 MVA, 110 kV", "Block", "YNd", (5, 11), ((40., 110.), (200., 110.)), {}, 3,
     (1.5, 2.8), (.85, 1.), T_FIXED_SHUNT),
    ("Block 40 to 200 MVA, 345 kV", "Block", "YNd", (5, 11), ((40., 345.), (200., 345.)), {}, 3,
     (1.8, 2.), (.85, .95), T_FIXED_SHUNT),
    ("Block above 200 MVA", "Block", "YNd", (5, 11), ((250., 110.), (1200., 345.)), {}, 5,
     (1., 1.1), (.95, 1.05), T_FIXED_SHUNT),
)
# Saturation readback cases as row name, index of the rating and clock number.
T_SATURATION = (("Dyn5", 0, 5), ("Yzn5", 1, 5), ("110/20 3 limbs", 0, 5), ("110/20 5 limbs", 1, 5),
                ("110/20 5 limbs", 0, 11), ("380/110 3 limbs, no delta row", 0, 0),
                ("380/110 5 limbs, no delta row", 1, 0), ("Block above 200 MVA", 1, 5))


def table10_values(t_row, i_seed):
    """
    Return R0/R1, X0/X1 and the magnetising ratio of one row.

    Inputs:
        - t_row (tuple): One entry of T_ROWS.
        - i_seed (int or None): Seed of a drawn point. None gives the midpoint.

    Outputs:
        - list: Three ratios in the order R0/R1, X0/X1 and magnetising ratio.
    """
    if i_seed is None:
        return [round((f_low + f_high) / 2, 12) for f_low, f_high in t_row[7:10]]
    o_rng = random.Random(f"evemtbench-table10-{i_seed}")
    return [round(f_low + (f_high - f_low) * o_rng.random(), 6) for f_low, f_high in t_row[7:10]]


def corner_seeds(t_row):
    """
    Choose the seeds whose drawn ratios lie closest to the low and to the high corner of a row.

    Inputs:
        - t_row (tuple): One entry of T_ROWS.

    Outputs:
        - tuple: Seed of the low corner and seed of the high corner.

    Notes:
        - rule (text): Every seed from 0 to 199 is ranked by its worst coordinate, scaled to 0 to 1.
    """
    d_position = {}
    for i_seed in range(I_SEED_POOL):
        d_position[i_seed] = [(f_value - f_low) / (f_high - f_low) for f_value, (f_low, f_high)
                              in zip(table10_values(t_row, i_seed), t_row[7:10]) if f_high > f_low]
    return (min(d_position, key=lambda i_seed: max(d_position[i_seed])),
            max(d_position, key=lambda i_seed: min(d_position[i_seed])))


def nameplate(d_catalogue, s_class, f_mva, f_hv_kv, i_seed):
    """
    Resolve the Table 11 nameplate of one fixture.

    Inputs:
        - d_catalogue (dict): Transformer catalogue of the repository.
        - s_class (str), f_mva (float), f_hv_kv (float): Class, rating and HV level.
        - i_seed (int or None): Seed of a table10_sampled request. None means table10_midpoint.

    Outputs:
        - dict: Rating, frequency placeholder, voltages, impedance, losses and no-load current.
    """
    b_block = s_class == "Block"
    d_source = d_catalogue["restricted_block_creation"] if b_block else d_catalogue["classes"][s_class]
    l_ratings = d_source["sampled_ratings" if b_block and i_seed is not None else "ratings"]
    d_rating = next(d for d in l_ratings if d["rated_power_mva"] == f_mva)
    f_lv_kv = (next(f_kv for f_edge, f_kv in ((40, 6.3), (200, 10.5), (800, 21.), (1200, 27.)) if f_mva <= f_edge)
               if b_block else d_source["low_voltage_kv"])
    d_params = dict(rated_power_mva=f_mva, nominal_frequency_hz=None, high_voltage_kv=f_hv_kv,
                    low_voltage_kv=float(f_lv_kv))
    o_rng = random.Random(42 if i_seed is None else i_seed)
    for s_field, _ in T_NAMEPLATE:
        d_range = d_rating[s_field]
        d_params[s_field] = (float(d_range["value"]) if "value" in d_range else
                             round(d_range["min"] + (d_range["max"] - d_range["min"]) * o_rng.random(), 6))
    return d_params


def readbacks(t_row, d_params, i_clock, l_ratios):
    """
    Predict the native type and element fields of one fixture.

    Inputs:
        - t_row (tuple): One entry of T_ROWS.
        - d_params (dict): Resolved nameplate.
        - i_clock (int): Clock number.
        - l_ratios (list): R0/R1, X0/X1 and magnetising ratio.

    Outputs:
        - tuple: Type fields and element fields.

    Formula:
        r1 = Pcu / (1000 * Sn), x1 = sqrt((uk / 100)^2 - r1^2), r0 = r1 * R0/R1, x0 = x1 * X0/X1
    """
    s_group, f_mva = t_row[2], d_params["rated_power_mva"]
    f_r1 = d_params["winding_losses_kw"] / (1000 * f_mva)
    f_x1 = math.sqrt((d_params["short_circuit_voltage_pct"] / 100) ** 2 - f_r1 ** 2)
    f_iron = d_params["no_load_losses_kw"] / (1000 * f_mva)
    f_reactive = math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_iron ** 2)
    c_z0 = complex(l_ratios[0] * f_r1, l_ratios[1] * f_x1)
    f_share = .9 if s_group in ("YNyn", "Yzn") else .5
    s_hv, s_lv = dict(Dyn=("D", "YN"), Yzn=("Y", "ZN"), YNd=("YN", "D"), YNyn=("YN", "YN"))[s_group]
    d_type = dict(
        nt2ph=3, frnom=d_params["nominal_frequency_hz"], itrmt=0, itrdr=.5, itrdl=.5, it0mt=0, tr2cn_h=s_hv,
        tr2cn_l=s_lv, nt2ag=float(i_clock), strn=f_mva, utrn_h=d_params["high_voltage_kv"],
        utrn_l=d_params["low_voltage_kv"], r1pu=f_r1, x1pu=f_x1, itrldf=0, iHyster=0, iIntDelta=0,
        itapch=0 if s_group in ("YNyn", "Yzn") else 1, nntap0=0, gm1=f_iron, xmlin=1 / f_reactive,
        r0pu=c_z0.real, x0pu=c_z0.imag, ur0tr=100 * c_z0.real, uk0tr=100 * abs(c_z0), itrdr0=f_share,
        itrdl0=f_share, itrdr0_lv=1 - f_share, itrdl0_lv=1 - f_share, zx0hl_n=l_ratios[2], rtox0_n=0., iLimb=t_row[6],
    )
    d_type.update({s_native: d_params[s_field] for s_field, s_native in T_NAMEPLATE})
    d_element = dict(outserv=1, nntap=0, neutConfig=0)
    for s_side in dict(Dyn="l", Yzn="hl", YNd="h", YNyn="hl")[s_group]:
        i_open = int(s_group == "Yzn" and s_side == "h")
        d_element.update({f"cgnd_{s_side}": i_open, f"re0tr_{s_side}": 0., f"xe0tr_{s_side}": 0.})
    return d_type, d_element


def wrap_deg(f_angle):
    """Return an angle in degrees between -180 and 180."""
    return (f_angle + 180) % 360 - 180


def response(t_row, d_params, i_clock, d_type, o_reference):
    """
    Predict the loaded load flow, the voltage angle and both ground faults of one fixture.

    Inputs:
        - t_row (tuple), d_params (dict), i_clock (int), d_type (dict): Resolved fixture.
        - o_reference (module): draft_reference of FT-64 with its two network modules.

    Outputs:
        - dict: Feed side, load flow, angle check and fault cases with rejected controls.

    Raises:
        ValueError: If a wrong model would also pass the tolerance.
    """
    o_network, o_fault = o_reference.network, o_reference.fault
    s_family = dict(Dyn="Dyn5", Yzn="Yzn5", YNd="YNd11", YNyn="YNyn")[t_row[2]]
    s_feed, s_receiving = ("LV", "HV") if t_row[2] == "YNd" else ("HV", "LV")
    f_kv = d_params["high_voltage_kv" if s_receiving == "HV" else "low_voltage_kv"]

    def solve(d_fields, s_kind, f_rf_pu):
        """Return the fault currents in kA for the given zero-sequence fields."""
        d_values = o_reference.network_values(d_params, s_family, i_clock, d_fields)
        return o_reference.currents(d_values, s_feed, s_kind, f_rf_pu)

    d_values = o_reference.network_values(d_params, s_family, i_clock, d_type)
    c_voltage, d_load_flow = o_network.prefault(d_values)
    f_receiving_deg = math.degrees(cmath.phase(c_voltage * o_network.shift(d_values, s_feed)))
    f_lv_minus_hv = wrap_deg(f_receiving_deg if s_receiving == "LV" else -f_receiving_deg)
    d_cases = {}
    for s_kind, f_rf_pu in (("SLG", o_network.SLG_RF_PU), ("LLG", 0.)):
        d_primary = solve(d_type, s_kind, f_rf_pu)
        # The Yzn5 leakage X0 is small, so its control uses the Dyn5 midpoint ratios instead.
        d_wrong = (dict(d_type, r0pu=1.5 * d_type["r1pu"], x0pu=.975 * d_type["x1pu"]) if t_row[2] == "Yzn"
                   else dict(d_type, x0pu=2 * d_type["x0pu"]))
        d_control = solve(d_wrong, s_kind, f_rf_pu)
        d_separation = o_reference.control_separation(d_primary, d_control)
        f_separation = max(d["combined_tolerances"] for d in d_separation.values())
        if f_separation <= 1:
            raise ValueError(f"{t_row[0]} {s_kind}: the control would also pass")
        d_cases[s_kind] = dict(fault_side=s_receiving, rf_ohm=f_rf_pu * f_kv ** 2 / d_params["rated_power_mva"],
                               expected=d_primary, control=d_control,
                               control_model="Dyn5 midpoint R0 and X0" if t_row[2] == "Yzn" else "Double X0",
                               control_separation_tolerances=f_separation)
    return dict(feed=s_feed, receiving=s_receiving, load_flow=d_load_flow,
                angle=dict(lv_minus_hv_deg=f_lv_minus_hv, control_lv_minus_hv_deg=wrap_deg(f_lv_minus_hv + 180),
                           control_model="Clock number plus 6"), cases=d_cases)


def fixture(d_catalogue, o_reference, t_row, i_rating, i_clock, f_hz, i_seed, b_saturation=False):
    """
    Build one matrix row.

    Inputs:
        - d_catalogue (dict), o_reference (module): Published data and network equations.
        - t_row (tuple), i_rating (int), i_clock (int), f_hz (float): Configuration.
        - i_seed (int or None): Seed of a table10_sampled request. None means table10_midpoint.
        - b_saturation (bool): True for a saturation readback without calculation.

    Outputs:
        - dict: Creator options, expected readbacks and, without saturation, expected responses.
    """
    s_name, s_class, s_group = t_row[:3]
    f_mva, f_hv_kv = t_row[4][i_rating]
    d_params = nameplate(d_catalogue, s_class, f_mva, f_hv_kv, i_seed)
    d_params["nominal_frequency_hz"] = f_hz
    l_ratios = table10_values(t_row, i_seed)
    d_type, d_element = readbacks(t_row, d_params, i_clock, l_ratios)
    s_mode = "table10_midpoint" if i_seed is None else "table10_sampled"
    d_options = dict(voltage_class=s_class, rated_power_mva=f_mva, nominal_frequency_hz=f_hz, vector_group=s_group,
                     clock_number=i_clock, seed=42 if i_seed is None else i_seed, zero_sequence_model=s_mode,
                     **t_row[5])
    if s_class == "Block":
        d_options.update(high_voltage_kv=f_hv_kv, generator_rated_power_mva=f_mva)
    d_row = dict(row=s_name, parameters=d_params, options=d_options, element_readback=d_element)
    if b_saturation:
        o_rng = random.Random(f"evemtbench-table12-{i_seed}")
        f_psi0 = round(1.2 + (1.25 - 1.2) * o_rng.random(), 6)
        f_factor = round(1 + o_rng.random(), 6)
        d_type.update(itrmt=2, psi0=f_psi0, ksat=15., xmair=f_factor * d_params["short_circuit_voltage_pct"] / 100)
        d_options["saturation_model"] = "table12_polynomial"
    else:
        d_row.update(response(t_row, d_params, i_clock, d_type, o_reference))
    s_id = (f"{s_name} | {s_group}{i_clock} | {f_mva:g} MVA | {f_hv_kv:g} kV | {f_hz:g} Hz | "
            f"seed {d_options['seed']}")
    return dict(id=f"{s_id} | {'saturation' if b_saturation else s_mode}", **d_row, type_readback=d_type)


def matrices(d_catalogue, o_reference):
    """
    Build both draft launches.

    Inputs:
        - d_catalogue (dict), o_reference (module): Published data and network equations.

    Outputs:
        - tuple: Rows of launch 1 with calculations and rows of launch 2 with readbacks only.
    """
    l_first, l_second = [], []
    for t_row in T_ROWS:
        # Midpoints: only YNd5 and Yzn5 are new. FT-64 covers the other connections.
        if t_row[2] == "YNd":
            l_first += [fixture(d_catalogue, o_reference, t_row, i, 5, f_hz, None) for i, f_hz in ((0, 50.), (1, 60.))]
        elif t_row[2] == "Yzn":
            l_first += [fixture(d_catalogue, o_reference, t_row, i, 5, f_hz, None)
                        for i in (0, 1) for f_hz in (50., 60.)]
        # Sampled: the low corner uses the lowest rating and the high corner the highest one.
        for i, i_seed in enumerate(corner_seeds(t_row)):
            l_first.append(fixture(d_catalogue, o_reference, t_row, i, t_row[3][i % len(t_row[3])],
                                   (50., 60.)[i], i_seed))
    d_rows = {t_row[0]: t_row for t_row in T_ROWS}
    for i, (s_name, i_rating, i_clock) in enumerate(T_SATURATION):
        l_second.append(fixture(d_catalogue, o_reference, d_rows[s_name], i_rating, i_clock,
                                (50., 60.)[i % 2], i + 1, b_saturation=True))
    return l_first, l_second


def main():
    """Write stage2_matrix_draft.json next to this file and print the counts."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.add_argument("repository", type=Path, help="Folder that contains PowerFactory")
    p_powerfactory = o_parser.parse_args().repository / "PowerFactory"
    for s_folder in ("FT-60_combined_local_batch", "FT-60_block_rf_local_batch", "FT-64_table10_midpoint_coverage"):
        sys.path.insert(0, str(p_powerfactory / "evidence" / s_folder))
    import draft_reference as o_reference

    d_catalogue = json.loads((p_powerfactory / "data" / "evemtbench_transformers.json").read_bytes())
    l_first, l_second = matrices(d_catalogue, o_reference)
    o_network = o_reference.network
    d_matrix = dict(
        status="draft", creator_commit=None,
        launches=[dict(launch=1, scope="Readback, load flow, voltage angle, SLG and LLG", rows=l_first),
                  dict(launch=2, scope="Saturation readback without calculation", rows=l_second)],
        tolerances=dict(voltage_abs_pu=o_network.VOLTAGE_ABS_PU, power_abs_mva=o_network.POWER_ABS_MVA,
                        power_relative=o_network.POWER_REL, current_abs_ka=o_network.CURRENT_ABS_KA,
                        current_relative=o_network.CURRENT_REL, readback_absolute=1e-6, readback_relative=1e-6,
                        angle_abs_deg=F_ANGLE_TOLERANCE_DEG),
        source=dict(load_p_pu=o_network.LOAD_P_PU, load_q_pu=o_network.LOAD_Q_PU, source_r_over_x=.1,
                    short_circuit_mva_per_transformer_mva=o_network.SOURCE_RATIO),
    )
    l_ids = [d_row["id"] for d_row in l_first + l_second]
    if len(set(l_ids)) != len(l_ids):
        raise RuntimeError("Fixture names are not unique")
    p_output = Path(__file__).resolve().parent / "stage2_matrix_draft.json"
    p_output.write_text(json.dumps(d_matrix, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    print(p_output.name, len(l_first), "with calculations,", len(l_second), "readback only")
    print(Counter(d["options"]["zero_sequence_model"] for d in l_first),
          Counter(d["options"]["vector_group"] + str(d["options"]["clock_number"]) for d in l_first),
          Counter(d["parameters"]["nominal_frequency_hz"] for d in l_first))
    print("smallest control separation in tolerances",
          round(min(d_case["control_separation_tolerances"] for d in l_first for d_case in d["cases"].values()), 2))


if __name__ == "__main__":
    main()
