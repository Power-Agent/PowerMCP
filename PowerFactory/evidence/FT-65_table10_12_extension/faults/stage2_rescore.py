"""Rescore the raw stage 2 journals with network equations that do not use the sealed reference code."""

import argparse
import cmath
import collections
import hashlib
import json
import math
from pathlib import Path


P_HERE = Path(__file__).resolve().parent
C_A = cmath.exp(2j * math.pi / 3)
F_FIELD_LIMIT = 1e-6
F_ELECTRICAL_LIMIT = 1e-4
F_ANGLE_LIMIT_DEG = 1e-2


def parallel(c_first, c_second):
    """Return the parallel connection of two impedances."""
    return c_first * c_second / (c_first + c_second)


def network(d_row):
    """
    Solve one transformer from its nameplate and zero-sequence fields.

    Inputs:
        - d_row (dict): Row of the sealed matrix. Its predictions are not read.

    Outputs:
        - tuple: Load-flow values, LV minus HV angle in degrees and a function for the fault currents in kA.

    Formula:
        T-circuit with half of the leakage on each side, load 0.375 + j0.1875 pu, source 10 Sn with R/X = 0.1
    """
    d_params, d_type, d_options = d_row["parameters"], d_row["type_readback"], d_row["options"]
    f_mva, s_group = d_params["rated_power_mva"], d_options["vector_group"]
    f_r1 = d_params["winding_losses_kw"] / 1000 / f_mva
    c_z1 = complex(f_r1, math.sqrt((d_params["short_circuit_voltage_pct"] / 100) ** 2 - f_r1 ** 2))
    f_iron = d_params["no_load_losses_kw"] / 1000 / f_mva
    c_y = complex(f_iron, -math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_iron ** 2))
    c_load = complex(.375, -.1875)
    c_middle = 1 + c_load * c_z1 / 2
    c_feed_current = c_load + c_middle * c_y
    c_v = 1 / (c_middle + c_feed_current * c_z1 / 2)
    c_feed = (c_feed_current * c_v).conjugate() * f_mva
    c_out = abs(c_v) ** 2 * c_load.conjugate() * f_mva
    d_flow = dict(voltage_pu=abs(c_v), p_feed_mw=c_feed.real, q_feed_mvar=c_feed.imag, p_receiving_mw=-c_out.real,
                  q_receiving_mvar=-c_out.imag, p_loss_mw=(c_feed - c_out).real)
    s_receive, s_feed = ("hv", "lv") if s_group == "YNd" else ("lv", "hv")
    f_drop = math.degrees(cmath.phase(c_v))
    f_angle = (f_drop if s_receive == "lv" else -f_drop) - 30 * d_options["clock_number"]
    c_source = complex(.1, 1) / abs(complex(.1, 1)) / 10
    c_total1 = parallel(c_z1 / 2 + parallel(c_source + c_z1 / 2, 1 / c_y), 1 / c_load)
    d_base = dict(hv=f_mva / math.sqrt(3) / d_params["high_voltage_kv"],
                  lv=f_mva / math.sqrt(3) / d_params["low_voltage_kv"])

    def fault(c_z0, s_kind):
        """Return the phase and transformer zero-sequence currents of one fault in kA."""
        f_share = 0
        c_total0 = c_z0
        if s_group == "YNyn":
            c_magnetising = 1j * d_type["zx0hl_n"] * abs(c_z0)
            c_upper = .9 * c_z0 + c_source
            c_total0 = .1 * c_z0 + parallel(c_magnetising, c_upper)
            f_share = c_magnetising / (c_magnetising + c_upper)
        if s_kind == "SLG":
            c_i0 = c_v / (2 * c_total1 + c_total0 + 3 * .02)
            d_currents = {"A": abs(3 * c_i0), "B": 0., "C": 0.}
        else:
            c_i1 = c_v / (c_total1 + parallel(c_total1, c_total0))
            c_fault_v = c_v - c_i1 * c_total1
            c_i2, c_i0 = -c_fault_v / c_total1, -c_fault_v / c_total0
            d_currents = {"A": 0., "B": abs(C_A ** 2 * c_i1 + C_A * c_i2 + c_i0),
                          "C": abs(C_A * c_i1 + C_A ** 2 * c_i2 + c_i0)}
        d_currents = {s: f * d_base[s_receive] for s, f in d_currents.items()}
        d_currents[f"transformer_{s_receive}_i0_ka"] = abs(c_i0) * d_base[s_receive]
        d_currents[f"transformer_{s_feed}_i0_ka"] = abs(c_i0 * f_share) * d_base[s_feed]
        return d_currents

    return d_flow, f_angle, fault


def rescore(l_rows, l_matrix):
    """
    Compare the raw readings with the matrix fields and the separate network equations.

    Inputs:
        - l_rows (list), l_matrix (list): Journal rows and the matching sealed rows.

    Outputs:
        - tuple: Counts, largest differences and list of problems.
    """
    d_count, d_worst, l_problems = collections.Counter(), collections.defaultdict(float), []

    def compare(t_place, s_group, f_read, f_want, f_limit, f_floor=0.):
        """Record the relative difference and a problem above the limit."""
        f_error = abs(f_read - f_want) / max(abs(f_want), f_floor or 1e-300) if f_want or f_floor else abs(f_read)
        d_worst[s_group] = max(d_worst[s_group], f_error)
        if not f_error <= f_limit:
            l_problems.append((*t_place, f_read, f_want))

    for d_row, d_want in zip(l_rows, l_matrix):
        s_id = d_row["fixture"]
        d_count["transformers"] += 1
        if s_id != d_want["id"]:
            l_problems.append((s_id, "order"))
        for s_part in ("type_readback", "element_readback"):
            if d_row[s_part].keys() != d_want[s_part].keys():
                l_problems.append((s_id, s_part, "field names"))
            for s_field, value in d_want[s_part].items():
                d_count["fields"] += 1
                if isinstance(value, str):
                    if d_row[s_part].get(s_field) != value:
                        l_problems.append((s_id, s_field, d_row[s_part].get(s_field), value))
                else:
                    compare((s_id, s_field), "fields", d_row[s_part].get(s_field, math.nan), value, F_FIELD_LIMIT)
        if (not (d_row["success"] and d_row["inventory_passed"] and d_row["context_restored"])
                or d_row["cleanup_errors"] or d_row["native_error_count_after"]):
            l_problems.append((s_id, "gate"))
        if "cases" not in d_want:
            if d_row["commands"]:
                l_problems.append((s_id, "unexpected calculation"))
            continue
        d_flow, f_angle, f_fault = network(d_want)
        d_count["load flows"] += 1
        for s_field, value in d_flow.items():
            compare((s_id, s_field), "load flow", d_row["load_flow"]["actual"][s_field], value, F_ELECTRICAL_LIMIT)
        d_count["angles"] += 1
        f_error = abs((d_row["angle"]["lv_minus_hv_deg"] - f_angle + 180) % 360 - 180)
        d_worst["angle in degrees"] = max(d_worst["angle in degrees"], f_error)
        if f_error > F_ANGLE_LIMIT_DEG:
            l_problems.append((s_id, "angle", f_error))
        c_z0 = complex(d_want["type_readback"]["r0pu"], d_want["type_readback"]["x0pu"])
        for s_kind in ("SLG", "LLG"):
            d_count[s_kind] += 1
            d_raw = {s: d_row[s_kind]["raw_fault_bus_ka"]["m:Ikss:" + s] for s in "ABC"}
            d_raw |= d_row[s_kind]["raw_transformer_i0_ka"]
            for s_field, value in f_fault(c_z0, s_kind).items():
                compare((s_id, s_kind, s_field), "faults", d_raw[s_field], value, F_ELECTRICAL_LIMIT, 1e-4)
            # A wrong R0 and X0 must leave the 0.5 % tolerance of the sealed runner.
            c_wrong = (complex(1.5 * d_want["type_readback"]["r1pu"], .975 * d_want["type_readback"]["x1pu"])
                       if d_want["options"]["vector_group"] == "Yzn" else complex(c_z0.real, 2 * c_z0.imag))
            if any(abs(d_raw[s] - f) > .005 * abs(f) + 1e-7 for s, f in f_fault(c_wrong, s_kind).items()):
                d_count["wrong impedances rejected"] += 1
            else:
                l_problems.append((s_id, s_kind, "wrong impedance not rejected"))
    return d_count, d_worst, l_problems


def main():
    """Rescore every recorded launch, compare the inventories and test five planted errors."""
    o_parser = argparse.ArgumentParser(description=__doc__)
    o_parser.parse_args()
    for i_launch in (1, 2):
        b_matrix = (P_HERE / "sealed" / f"launch_{i_launch}_sealed.json").read_bytes()
        p_results = P_HERE / "native" / f"launch_{i_launch}"
        l_journal = list(p_results.glob("*_journal.ndjson"))
        if len(l_journal) != 1:
            print("launch", i_launch, "journals", len(l_journal))
            continue
        d_marker = json.loads((p_results / "launch_once.json").read_bytes())
        l_matrix = json.loads(b_matrix)["rows"]
        l_text = [s for s in l_journal[0].read_text("utf-8").splitlines(keepends=False) if s.endswith("}")]
        l_rows = [json.loads(s) for s in l_text]
        d_count, d_worst, l_problems = rescore(l_rows, l_matrix)
        if d_marker["matrix_sha256"] != hashlib.sha256(b_matrix).hexdigest():
            l_problems.append(("matrix hash",))
        if len({d["inventory_after_sha256"] for d in l_rows}) != 1:
            l_problems.append(("inventory changed between transformers",))
        print(f"launch {i_launch}: {len(l_rows)} of {len(l_matrix)} transformers", dict(d_count))
        print("  largest differences", {s: float(f"{f:.2g}") for s, f in d_worst.items()})
        l_inventory = [list(p_results.glob(f"*_inventory_{s}.json")) for s in ("before", "after")]
        if all(l_inventory):
            d_before, d_after = (json.loads(l[0].read_bytes()) for l in l_inventory)
            l_changed = [s for s in d_before.keys() | d_after.keys() if d_before.get(s) != d_after.get(s)]
            print("  project objects before and after", len(d_before), len(d_after), "changed", len(l_changed),
                  [s.rsplit("\\", 1)[-1] for s in l_changed[:4]])
        print("  problems", len(l_problems), l_problems[:8])
        if i_launch == 1 and len(l_rows) > 4:
            l_planted = [json.loads(s) for s in l_text[:5]]
            l_planted[0]["SLG"]["raw_fault_bus_ka"]["m:Ikss:A"] *= 1.001
            l_planted[1]["load_flow"]["actual"]["p_loss_mw"] *= 1.001
            l_planted[2]["type_readback"]["x0pu"] *= 1.00001
            l_planted[3]["angle"]["lv_minus_hv_deg"] += 180
            l_planted[4]["context_restored"] = False
            print("  planted errors found in", len({t[0] for t in rescore(l_planted, l_matrix)[2]}), "of 5 rows")


if __name__ == "__main__":
    main()
