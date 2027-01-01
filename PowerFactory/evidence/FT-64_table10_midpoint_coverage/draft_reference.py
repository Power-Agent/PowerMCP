"""Independent draft inputs and loaded sequence-network predictions."""
import argparse
from itertools import product
import json
import math
from pathlib import Path
import random

import combined_reference as network
import rf_block_reference as fault

HERE = Path(__file__).resolve().parent
LOAD = complex(network.LOAD_P_PU, -network.LOAD_Q_PU)
YN_ROWS = ((3, True, 2.4, 1.7), (3, False, 7.5, 6.5),
           (5, True, 3.5, 1.7), (5, False, 55., 55.))
BLOCK_RATINGS = (20, 25, 31.5, 50, 63, 80, 100, 160, 250, 300, 400, 500, 600, 1000)
NAMEPLATE = dict(short_circuit_voltage_pct="uktr", winding_losses_kw="pcutr",
                 no_load_losses_kw="pfe", no_load_current_pct="curmg")


def tolerance(current):
    return max(network.CURRENT_ABS_KA, network.CURRENT_REL * abs(current))


def currents(values, feed, kind, rf):
    return fault.solve(values, feed, kind, rf, "earth_path", LOAD)


def network_values(p, family, clock, attrs):
    item = dict(parameters=p, powerfactory_attributes=dict(nt2ag=clock),
                zero_sequence=dict(type_attributes=attrs))
    return network.values(item, "YNd11" if family == "Block" else family)


def control_separation(primary, alternative):
    fields = {}
    for key, value in primary.items():
        control = alternative[key]
        gap = abs(value - control)
        fields[key] = dict(percent=100 * gap / abs(value) if value else None,
                           primary_tolerances=gap / tolerance(value),
                           combined_tolerances=gap / (tolerance(value) + tolerance(control)))
    return fields


def fixture(catalogue, cls, sn, hz, group, rr, xr, limbs, mag=100., *,
            hv=None, limb_input=None, delta=None, midpoint=True):
    clock = {"Dyn": 5, "YNd": 11, "YNyn": 0}[group]
    block = cls == "Block"
    family = "Block" if block else f"{group}{clock}" if group != "YNyn" else group
    source = catalogue["restricted_block_creation"] if block else catalogue["classes"][cls]
    rating = next(row for row in source["ratings"] if row["rated_power_mva"] == sn)
    p = dict(rated_power_mva=float(sn), nominal_frequency_hz=float(hz))
    options = dict(voltage_class=cls, rated_power_mva=sn, nominal_frequency_hz=hz,
                   vector_group=group, clock_number=clock, seed=42)
    if block:
        lv = next(voltage for edge, voltage in ((40, 6.3), (200, 10.5), (800, 21.), (1200, 27.)) if sn <= edge)
        options.update(high_voltage_kv=hv, generator_rated_power_mva=sn,
                       zero_sequence_model="block_ynd11_equivalent" if midpoint else "unchanged")
        if midpoint:
            options.update(r0_r1_ratio=rr, x0_x1_ratio=xr)
    else:
        hv, lv = source["high_voltage_kv"], source["low_voltage_kv"]
        options["zero_sequence_model"] = "table10_midpoint"
        if limb_input is not None:
            options["limb_count"] = limb_input
        if delta is not None:
            options["delta_sampling_branch"] = delta
    p.update(high_voltage_kv=float(hv), low_voltage_kv=float(lv))
    rng = random.Random(42)
    for field in NAMEPLATE:
        interval = rating[field]
        if "value" in interval:
            p[field] = float(interval["value"])
        elif block:
            p[field] = (interval["min"] + interval["max"]) / 2
        else:
            p[field] = round(rng.uniform(interval["min"], interval["max"]), 6)
    r1 = p["winding_losses_kw"] / (1000 * sn)
    x1 = math.sqrt((p["short_circuit_voltage_pct"] / 100) ** 2 - r1 ** 2)
    winding_h, winding_l = {"Dyn": ("D", "YN"), "YNd": ("YN", "D"), "YNyn": ("YN", "YN")}[group]
    attr = dict(nt2ph=3, frnom=float(hz), itrmt=0, itrdr=.5, itrdl=.5, it0mt=0,
                tr2cn_h=winding_h, tr2cn_l=winding_l, nt2ag=float(clock),
                strn=float(sn), utrn_h=float(hv), utrn_l=float(lv), r1pu=r1, x1pu=x1,
                itrldf=0, iHyster=0, iIntDelta=0, itapch=0 if group == "YNyn" else 1, nntap0=0)
    attr.update({native: p[field] for field, native in NAMEPLATE.items()})
    g = p["no_load_losses_kw"] / (1000 * sn)
    b = math.sqrt((p["no_load_current_pct"] / 100) ** 2 - g ** 2)
    attr.update(gm1=g, xmlin=1/b)
    z0 = complex(rr * r1, xr * x1) if midpoint else complex(fault.BLOCK_R0, fault.BLOCK_X0)
    hv_share = .9 if group == "YNyn" or not midpoint else .5
    attr.update(r0pu=z0.real, x0pu=z0.imag, ur0tr=100*z0.real, uk0tr=100*abs(z0),
                itrdr0=hv_share, itrdl0=hv_share, itrdr0_lv=1-hv_share, itrdl0_lv=1-hv_share,
                zx0hl_n=mag, rtox0_n=0.)
    attr["iLimb"] = limbs if midpoint else 3
    element = dict(outserv=1, nntap=0, neutConfig=0)
    for side in {"Dyn": "l", "YNd": "h", "YNyn": "hl"}[group]:
        element.update({f"cgnd_{side}": 0, f"re0tr_{side}": 0., f"xe0tr_{side}": 0.})
    feed, receiving = ("LV", "HV") if group == "YNd" else ("HV", "LV")
    values = network_values(p, family, clock, attr)
    _, lf = network.prefault(values)
    ident = f"{cls}-{sn:g}-{hv:g}kV-{hz}Hz-{limbs}L"
    if block:
        ident += "-midpoint" if midpoint else "-unchanged"
    if delta is not None:
        ident += "-delta-row" if delta else "-no-delta-row"
    cases = {}
    if midpoint:
        if block:
            control_attr = dict(attr, r0pu=fault.BLOCK_R0, x0pu=fault.BLOCK_X0)
            control_name = "PowerFactory default R0/X0"
        else:
            control_attr = dict(attr, x0pu=2*attr["x0pu"])
            control_name = "Double X0 with R0 fixed and the same topology"
        alternate = network_values(p, family, clock, control_attr)
        for kind, rf in (("SLG", network.SLG_RF_PU), ("LLG", 0.)):
            primary = currents(values, feed, kind, rf)
            control = currents(alternate, feed, kind, rf)
            separation = control_separation(primary, control)
            if max(m["combined_tolerances"] for m in separation.values()) <= 1:
                raise ValueError(f"{ident} {kind}: primary and control overlap")
            cases[kind] = dict(fault_side=receiving, rf_ohm=rf*(hv if receiving == "HV" else lv)**2/sn,
                               retained_delta_load=primary, control=control, control_model=control_name,
                               control_separation=separation)
    return dict(id=ident, family=family, purpose="midpoint" if midpoint else "unchanged defaults",
                parameters=p, options=options, type_readback=attr, element_readback=element,
                feed=feed, receiving=receiving, load_flow=lf, load_flow_scope="loaded", cases=cases)


def matrices(catalogue):
    first, second, third = [], [], []
    for hz in (50, 60):
        for sn in (.16, .25, .63, 1, 1.6):
            first.append(fixture(catalogue, "20/0.4", sn, hz, "Dyn", 1.5, .975, 3))
        for cls, sn in [("110/20", n) for n in (20, 25, 31.5, 40, 50, 63, 80)] + [("110/11", 20)]:
            if cls == "110/11" or sn >= 31.5:
                first.append(fixture(catalogue, cls, sn, hz, "YNd", 2.15, .925, 3, limb_input=3))
            first.append(fixture(catalogue, cls, sn, hz, "YNd", 1.075, 1., 5, limb_input=5))
        for sn in (100, 160, 200, 250, 300, 400, 500, 600, 800):
            rr, xr, limbs = (1.9, .9, 3) if sn <= 350 else (1.05, 1., 5)
            first.append(fixture(catalogue, "345/25", sn, hz, "YNd", rr, xr, limbs))
        for sn, (limbs, delta, xr, mag) in product((100, 160, 200, 250, 300, 400, 500), YN_ROWS):
            second.append(fixture(catalogue, "380/110", sn, hz, "YNyn", 1., xr, limbs, mag,
                                  limb_input=limbs, delta=delta))
        for sn, hv in product(BLOCK_RATINGS, (110, 345)):
            if sn < 40:
                rr, xr, limbs = 2., .925, 3
            elif sn <= 200:
                rr, xr, limbs = (2.15, .925, 3) if hv == 110 else (1.9, .9, 3)
            else:
                rr, xr, limbs = 1.05, 1., 5
            for midpoint in (False, True):
                third.append(fixture(catalogue, "Block", sn, hz, "YNd", rr, xr, limbs,
                                     hv=hv, midpoint=midpoint))
    return first, second, third


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalogue", type=Path)
    args = parser.parse_args()
    for launch, rows in enumerate(matrices(json.loads(args.catalogue.read_bytes())), 1):
        ids = {row["id"] for row in rows}
        assert len(ids) == len(rows) == (56, 56, 112)[launch-1]
        assert sum(len(row["cases"]) for row in rows) == 112
        path = HERE / f"launch_{launch}_draft.json"
        plan = dict(status="draft", creator_commit=None, launch=launch, rows=rows,
                    tolerances=dict(voltage_abs_pu=network.VOLTAGE_ABS_PU,
                                    power_abs_mva=network.POWER_ABS_MVA, power_relative=network.POWER_REL,
                                    current_abs_ka=network.CURRENT_ABS_KA, current_relative=network.CURRENT_REL,
                                    readback_absolute=1e-6, readback_relative=1e-6),
                    source=dict(load_p_pu=network.LOAD_P_PU, load_q_pu=network.LOAD_Q_PU,
                                short_circuit_mva_per_transformer_mva=network.SOURCE_RATIO,
                                source_r_over_x=.1))
        path.write_text(json.dumps(plan, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(f"{path.name}: {len(rows)} fixtures, 112 fault cases")


if __name__ == "__main__":
    main()

