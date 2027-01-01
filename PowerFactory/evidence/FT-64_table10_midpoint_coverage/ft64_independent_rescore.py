"""Rescore the FT-64 launches from the recorded raw values.

The network equations below were written separately from the sealed reference draft_reference.py and share
no code with it. Pass flags and expected values stored by the native runner are not used. The model is a
per-unit sequence network with the source at the feeding side and a load of 0.375 + j0.1875 pu.
"""
import cmath
import math

C_A = cmath.exp(2j * math.pi / 3)
C_LOAD = complex(0.375, -0.1875)
C_SOURCE = complex(0.1, 1) / abs(complex(0.1, 1)) / 10
F_RF_PU = 0.02
F_CURRENT_REL = 0.005
F_CURRENT_ABS_KA = 1e-7
C_BLOCK_DEFAULT_Z0 = 0.03j


def get_parallel(c_first, c_second):
    """
    Combine two parallel impedances.

    Inputs:
        - c_first (complex): First impedance in pu.
        - c_second (complex): Second impedance in pu.

    Outputs:
        - complex: Parallel impedance in pu.
    """
    return c_first * c_second / (c_first + c_second)


def solve_prefault(d_params):
    """
    Solve the loaded prefault state with a T equivalent and a feeding voltage of 1 pu.

    Inputs:
        - d_params (dict): Nameplate values of one sealed fixture.

    Outputs:
        - tuple: Load-flow values (dict), prefault voltage in pu (float) and positive-sequence
          Thevenin impedance at the receiving bus in pu (complex).
    """
    f_sn = d_params["rated_power_mva"]
    f_r = d_params["winding_losses_kw"] / 1000 / f_sn
    c_z = complex(f_r, math.sqrt((d_params["short_circuit_voltage_pct"] / 100) ** 2 - f_r ** 2))
    f_g = d_params["no_load_losses_kw"] / 1000 / f_sn
    c_y = complex(f_g, -math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_g ** 2))
    # Ladder from 1 pu at the load back to the feeding bus, scaled afterwards.
    c_mid = 1 + C_LOAD * c_z / 2
    c_feed_current = C_LOAD + c_mid * c_y
    c_scale = 1 / (c_mid + c_feed_current * c_z / 2)
    c_feed = (c_feed_current * c_scale).conjugate() * f_sn
    c_load = abs(c_scale) ** 2 * C_LOAD.conjugate() * f_sn
    d_flow = dict(voltage_pu=abs(c_scale), p_feed_mw=c_feed.real, q_feed_mvar=c_feed.imag,
                  p_receiving_mw=-c_load.real, q_receiving_mvar=-c_load.imag, p_loss_mw=(c_feed - c_load).real)
    c_z1 = get_parallel(c_z / 2 + get_parallel(C_SOURCE + c_z / 2, 1 / c_y), 1 / C_LOAD)
    return d_flow, abs(c_scale), c_z1


def solve_fault(d_fixture, s_kind, c_z0, f_hv_share=0.9):
    """
    Predict the fault currents at the receiving bus for one zero-sequence impedance.

    Inputs:
        - d_fixture (dict): Sealed fixture with nameplate and type fields.
        - s_kind (str): "SLG" with a fault resistance of 0.02 pu or bolted "LLG".
        - c_z0 (complex): Transformer zero-sequence impedance in pu.
        - f_hv_share (float): HV share of the YNyn0 leakage. The other groups have no path that depends on it.

    Outputs:
        - dict: Phase currents A, B and C and the transformer zero-sequence currents in kA.
    """
    d_params = d_fixture["parameters"]
    _, f_voltage, c_z1 = solve_prefault(d_params)
    s_receiving, s_feed = ("hv", "lv") if d_fixture["family"] in ("YNd11", "Block") else ("lv", "hv")
    d_kv = dict(hv=d_params["high_voltage_kv"], lv=d_params["low_voltage_kv"])
    d_base = {s: d_params["rated_power_mva"] / math.sqrt(3) / f for s, f in d_kv.items()}
    c_feed_share = 0
    c_total = c_z0
    if d_fixture["family"] == "YNyn":
        c_shunt = 1j * d_fixture["type_readback"]["zx0hl_n"] * abs(c_z0)
        c_upstream = f_hv_share * c_z0 + C_SOURCE
        c_total = (1 - f_hv_share) * c_z0 + get_parallel(c_shunt, c_upstream)
        c_feed_share = c_shunt / (c_shunt + c_upstream)
    if s_kind == "SLG":
        c_i0 = f_voltage / (2 * c_z1 + c_total + 3 * F_RF_PU)
        l_phase = [3 * c_i0, 0, 0]
    else:
        c_i1 = f_voltage / (c_z1 + get_parallel(c_z1, c_total))
        c_v = f_voltage - c_i1 * c_z1
        c_i2, c_i0 = -c_v / c_z1, -c_v / c_total
        l_phase = [0, C_A ** 2 * c_i1 + C_A * c_i2 + c_i0, C_A * c_i1 + C_A ** 2 * c_i2 + c_i0]
    d_out = {s: abs(c) * d_base[s_receiving] for s, c in zip("ABC", l_phase)}
    d_out[f"transformer_{s_receiving}_i0_ka"] = abs(c_i0) * d_base[s_receiving]
    d_out[f"transformer_{s_feed}_i0_ka"] = abs(c_i0 * c_feed_share) * d_base[s_feed]
    return d_out


def get_measured(d_record):
    """
    Collect the raw currents of one recorded fault.

    Inputs:
        - d_record (dict): Recorded SLG or LLG result.

    Outputs:
        - dict: Phase and transformer zero-sequence currents in kA.
    """
    return {s: d_record["raw_fault_bus_ka"][f"m:Ikss:{s}"] for s in "ABC"} | d_record["raw_transformer_i0_ka"]


def check_agreement(d_measured, d_expected):
    """
    Compare measured and predicted currents with the sealed tolerance of 0.5 % or 1e-7 kA.

    Inputs:
        - d_measured (dict): Raw currents in kA.
        - d_expected (dict): Predicted currents in kA.

    Outputs:
        - tuple: True if every current agrees (bool) and the largest relative difference of all
          nonzero predictions (float).

    Raises:
        ValueError: If the two records do not hold the same currents.
    """
    if d_measured.keys() != d_expected.keys():
        raise ValueError("Measured and predicted current fields differ")
    b_agrees, f_worst = True, 0.0
    for s_key, f_expected in d_expected.items():
        f_error = abs(d_measured[s_key] - f_expected)
        b_agrees &= f_error <= max(F_CURRENT_ABS_KA, F_CURRENT_REL * abs(f_expected))
        if f_expected:
            f_worst = max(f_worst, f_error / abs(f_expected))
    return b_agrees, f_worst


def rescore(d_matrix, d_result):
    """
    Rescore one launch and test how far its currents identify the zero-sequence data.

    Inputs:
        - d_matrix (dict): Sealed launch matrix.
        - d_result (dict): Recorded native result of the same launch.

    Outputs:
        - dict: Counts, largest relative differences, rejected controls and, for two single changes of the
          model, the number of faults that reject the change.

    Raises:
        ValueError: If fixtures or fault cases do not match the sealed matrix.
    """
    l_rows = d_result["rows"]
    if [d["fixture"] for d in l_rows] != [d["id"] for d in d_matrix["rows"]]:
        raise ValueError("Recorded fixtures differ from the sealed matrix")
    d_out = dict(fixtures=len(l_rows), load_flows=0, slg_faults=0, llg_faults=0, faults_accepted=0,
                 controls_rejected=0, r0_zero_rejected=0, equal_ynyn_split_rejected=0,
                 max_relative_load_flow=0.0, max_relative_fault=0.0)
    for d_fixture, d_row in zip(d_matrix["rows"], l_rows):
        d_flow = solve_prefault(d_fixture["parameters"])[0]
        d_checks = d_row["load_flow"]["checks"]
        if d_checks.keys() != d_flow.keys():
            raise ValueError("Recorded load-flow fields differ")
        d_out["load_flows"] += 1
        d_out["max_relative_load_flow"] = max(d_out["max_relative_load_flow"], *(
            abs(d_checks[s]["actual"] / f - 1) for s, f in d_flow.items()))
        if {s for s in ("SLG", "LLG") if s in d_row} != set(d_fixture["cases"]):
            raise ValueError("Recorded fault cases differ from the sealed matrix")
        d_type = d_fixture["type_readback"]
        c_z0 = complex(d_type["r0pu"], d_type["x0pu"])
        # The control doubles X0. Block uses the native default of 3 % instead.
        c_control = C_BLOCK_DEFAULT_Z0 if d_fixture["family"] == "Block" else complex(c_z0.real, 2 * c_z0.imag)
        for s_kind in d_fixture["cases"]:
            d_measured = get_measured(d_row[s_kind])
            b_agrees, f_worst = check_agreement(d_measured, solve_fault(d_fixture, s_kind, c_z0))
            d_out[f"{s_kind.lower()}_faults"] += 1
            d_out["faults_accepted"] += b_agrees
            d_out["max_relative_fault"] = max(d_out["max_relative_fault"], f_worst)
            for s_name, t_model in (("controls_rejected", (c_control,)),
                                    ("r0_zero_rejected", (1j * c_z0.imag,)),
                                    ("equal_ynyn_split_rejected", (c_z0, 0.5))):
                d_out[s_name] += not check_agreement(d_measured, solve_fault(d_fixture, s_kind, *t_model))[0]
    return d_out
