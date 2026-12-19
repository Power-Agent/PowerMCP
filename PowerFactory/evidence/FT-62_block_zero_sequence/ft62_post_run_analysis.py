"""Rescore completed Block cases using the terminal zero-sequence impedance."""

from collections import Counter

import combined_reference as ref
import rf_block_reference as block


def measured_currents(record, kind):
    """Select the frozen scoring fields from the native current readings."""
    d_bus = record["raw_fault_bus_ka"]
    d_transformer = record["raw_transformer_i0_ka"]
    if kind == "SLG":
        return dict(d_transformer, fault_current_ka=d_bus["m:Ikss"])
    return dict(d_transformer, phase_b_ka=d_bus["m:Ikss:B"], phase_c_ka=d_bus["m:Ikss:C"])


def current_tolerance(expected):
    """Return the unchanged tolerance in kA for a predicted current."""
    return max(ref.CURRENT_ABS_KA, ref.CURRENT_REL * abs(expected))


def analyse(frozen, result, *, ft62):
    """Compare frozen, direct-impedance and zero-R0 predictions to the same readings."""
    d_rows = {row["id"]: row for row in frozen["rows"] if row["family"] == "Block"}
    d_max_relative = dict.fromkeys(("frozen", "readback_shunt", "direct", "direct_nominal", "zero_r0"), 0.)
    d_case_counts = Counter()
    l_zero_r0_rejections = []
    l_nonzero_r0_predictions = []
    c_delta_load = complex(ref.LOAD_P_PU, -ref.LOAD_Q_PU)
    for row in result["rows"]:
        if row["family"] != "Block":
            continue
        d_input = d_rows.pop(row["fixture"])
        d_type = row["type_readback"] if ft62 else row["block_zero_sequence_readback"]["type"]
        c_z0 = complex(d_type["r0pu"], d_type["x0pu"])
        d_nominal = d_input["type_readback"] if ft62 else d_input["block_readback_gate"]["type"]
        c_nominal_z0 = complex(d_nominal["r0pu"], d_nominal["x0pu"])
        d_item = dict(parameters=d_input["parameters"], powerfactory_attributes={"nt2ag": 11})
        d_network = ref.values(d_item, "Block")
        d_network.update(hv_grounded=True, z0=c_z0)
        for kind in ("SLG", "LLG"):
            d_case = d_input["cases"][kind]
            d_readings = measured_currents(row[kind], kind)
            f_rf_pu = d_case["rf_ohm"] * d_network["sn"] / d_network["hv"] ** 2
            d_direct = block.solve(d_network, "LV", kind, f_rf_pu, "earth_path", c_delta_load)
            d_shunt = block.solve(
                block.block_values(d_item, c_z0, d_type["itrdl0"]), "LV", kind,
                f_rf_pu, "earth_path", c_delta_load
            )
            d_direct_nominal = block.solve(
                dict(d_network, z0=c_nominal_z0), "LV", kind, f_rf_pu, "earth_path", c_delta_load
            )
            d_zero_r0 = block.solve(
                dict(d_network, z0=1j*c_z0.imag), "LV", kind, f_rf_pu, "earth_path", c_delta_load
            )
            for s_label, d_prediction in (
                ("frozen", d_case["retained_delta_load"]), ("readback_shunt", d_shunt),
                ("direct", d_direct), ("direct_nominal", d_direct_nominal), ("zero_r0", d_zero_r0)
            ):
                if any(value == 0 and abs(d_readings[key]) > ref.CURRENT_ABS_KA
                       for key, value in d_prediction.items()):
                    raise ValueError("A predicted zero current exceeded its absolute tolerance")
                f_relative = max(abs(d_readings[key] - value) / abs(value)
                                 for key, value in d_prediction.items() if value)
                d_max_relative[s_label] = max(d_max_relative[s_label], f_relative)
            f_r0_error_over_tolerance = max(abs(d_readings[key] - value) / current_tolerance(value)
                                            for key, value in d_zero_r0.items())
            if c_z0.real:
                l_nonzero_r0_predictions.append(f_r0_error_over_tolerance)
            if f_r0_error_over_tolerance > 1:
                l_zero_r0_rejections.append(f"{row['fixture']} {kind}")
            d_case_counts[kind] += 1
    if d_rows or d_case_counts != {"SLG": 16, "LLG": 16}:
        raise ValueError("Expected 16 Block fixtures with both fault types")
    return dict(case_counts=dict(d_case_counts), max_relative_error=d_max_relative,
                zero_r0_rejected=l_zero_r0_rejections,
                zero_r0_max_error_over_tolerance=max(l_nonzero_r0_predictions, default=None),
                zero_r0_min_error_over_tolerance=min(l_nonzero_r0_predictions, default=None))
