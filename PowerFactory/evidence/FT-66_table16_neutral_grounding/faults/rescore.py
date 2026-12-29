"""Recalculate the 48 earth faults of FT-66 from the raw PowerFactory values, without the runner or the creator."""

import cmath
from collections import Counter
import json
import math
from pathlib import Path


P_HERE = Path(__file__).resolve().parent


def fault_impedance(d_row, d_raw):
    """
    Return the zero-sequence impedance at the fault from the phase voltages and the fault current.

    Inputs:
        - d_row (dict): Sealed case.
        - d_raw (dict): Raw values of the faulted bus, voltages in pu, currents in kA and angles in degrees.

    Outputs:
        - complex: Z0 in ohm.

    Notes:
        - sign (text): PowerFactory counts the fault current out of the network, so the ratio of voltage and current is
          positive for a resistance.
    """
    f_kv = d_row["parameters"]["high_voltage_kv" if d_row["receiving"] == "HV" else "low_voltage_kv"]
    c_u0 = sum(cmath.rect(d_raw["m:u:" + s], math.radians(d_raw["m:phiu:" + s])) for s in "ABC") / 3
    c_i0 = cmath.rect(d_raw["m:Ikss:A"], math.radians(d_raw["m:phii:A"])) / 3
    c_z0 = c_u0 * f_kv / math.sqrt(3) / c_i0
    return -c_z0 if c_z0.real < 0 else c_z0


def limit(s_field, f_value, d_tolerances):
    """Return the sealed tolerance of one result in its own unit."""
    s_kind = "impedance" if s_field.endswith("_ohm") else "current"
    f_absolute = d_tolerances["impedance_abs_ohm" if s_kind == "impedance" else "current_abs_ka"]
    return max(f_absolute, d_tolerances[s_kind + "_relative"] * abs(f_value))


def rescore(l_native, l_sealed, d_tolerances):
    """
    Compare the raw values of every case with the sealed prediction.

    Inputs:
        - l_native (list): Recorded cases.
        - l_sealed (list): Sealed cases in the same order.
        - d_tolerances (dict): Sealed tolerances.

    Outputs:
        - tuple: Counter of the checks, largest relative differences and list of problems, which is empty for a pass.
    """
    d_count, d_worst, l_problems = Counter(), {}, []

    def check(s_id, s_name, f_actual, f_want, f_limit):
        """Record one comparison."""
        if not abs(f_actual - f_want) <= f_limit:
            l_problems.append(f"{s_id}: {s_name}")
        # Close to zero only the absolute limit has a meaning.
        if abs(f_want) > 10 * f_limit:
            d_worst[s_name] = max(d_worst.get(s_name, 0.), abs(f_actual - f_want) / abs(f_want))

    for d_row, d_result in zip(l_sealed, l_native, strict=True):
        s_id = d_row["id"]
        if d_result["id"] != s_id or d_result["commands"] != ["ComLdf:three-phase", "ComLdf:balanced", "ComShc:SLG"]:
            l_problems.append(f"{s_id}: setup")
        if d_result["cleanup_errors"] or not d_result["inventory_passed"]:
            l_problems.append(f"{s_id}: cleanup")
        d_raw = d_result["earth_fault"]["raw_fault_bus"]
        c_z0 = fault_impedance(d_row, d_raw)
        d_actual = dict(d_result["earth_fault"]["actual"], fault_current_ka=d_raw["m:Ikss:A"],
                        z0_r_ohm=c_z0.real, z0_x_ohm=c_z0.imag)
        if d_row["part"] == "A":
            # The neutral element reports the sum of the three phase currents.
            d_actual["grounding_i0_ka"] = (
                d_result["earth_fault"]["diagnostics"]["neutral_earthing_element"]["m:I0x3:bus1"] / 3)
        for s_field, f_want in d_row["case"]["expected"].items():
            check(s_id, s_field, d_actual[s_field], f_want, limit(s_field, f_want, d_tolerances))
        for s_model, d_wrong in d_row["case"]["controls"].items():
            if any(abs(d_actual[s] - f) > limit(s, f, d_tolerances) for s, f in d_wrong.items()):
                d_count["wrong models rejected"] += 1
            else:
                l_problems.append(f"{s_id}: {s_model} not rejected")
        for s_field, f_want in d_row["load_flow"].items():
            f_limit = (d_tolerances["voltage_abs_pu"] if s_field == "voltage_pu"
                       else max(d_tolerances["power_abs_mva"], d_tolerances["power_relative"] * abs(f_want)))
            check(s_id, "load flow", d_result["load_flow"]["actual"][s_field], f_want, f_limit)
        d_healthy = d_result["healthy_network"]["actual"]
        check(s_id, "healthy voltage", d_healthy["zero_sequence_voltage_pu"], 0., d_tolerances["voltage_abs_pu"])
        d_count["cases"] += 1
        d_count["cases " + d_row["part"]] += 1
    return d_count, d_worst, l_problems


def main():
    """Rescore the decompressed files next to this script and print the result."""
    d_plan, d_report = (json.loads((P_HERE / s).read_bytes()) for s in ("launch_1_sealed.json", "native_result.json"))
    d_count, d_worst, l_problems = rescore(d_report["rows"], d_plan["rows"], d_plan["tolerances"])
    print(dict(d_count), d_worst, l_problems, sep="\n")


if __name__ == "__main__":
    main()
