"""Independent FT-62 Block fault reference using Tables 10 and 11.

The fixed nameplates and explicit midpoint ratios are inputs to the reference.
The model reuses the loaded positive-, negative- and zero-sequence fault
equations from the previous Block batch. It does not import the creator.
"""
import cmath
import math

import combined_reference as ref

BLOCK_R0, BLOCK_X0 = 0.0, 0.029999999329447746   # FT-47 readback (float32 storage of 0.03)
BLOCK_ELEMENT_DEFAULTS = dict(cgnd_h=0, neutConfig=0, re0tr_h=0.0, xe0tr_h=0.0)
BLOCK_SPLIT_DEFAULTS = dict(itrdr0=0.9, itrdl0=0.9)   # creator-verified fresh defaults (evemtbench required_native_defaults)
BLOCK_MIN_MAG_RATIO = 1.0                              # sensitivity shown at or above this zx0hl_n
RF_PU = .1   # diagnostic fault impedance, chosen so the conventions separate by more than the tolerance
LL_CONVENTIONS = ("between_phases", "each_phase")
LLG_CONVENTIONS = ("earth_path", "each_phase", "each_phase_and_earth")


# LV kV, uk percent, copper kW, iron kW, excitation current percent.
NAMEPLATES = {
    40: (6.3, 12.5, 157.5, 25., .375),
    200: (10.5, 15., 630., 100., .315),
    800: (21., 18., 1760., 400., .22),
    1200: (27., 18., 2160., 600., .18),
}
HV_RATIO = {110: (2.15, .925), 345: (1.90, .90)}
MAG_RATIO = 100.
NEW_HV_SHARE = .5
OLD_HV_SHARE = .9


def block_values(item, z0_type, hv_share):
    """
    Return the network values with the grounded HV zero-sequence branch.
    The internal LV delta closes the LV leakage branch in parallel with
    the purely inductive magnetising impedance at the leakage junction.
    """
    d_values = ref.values(item, "Block")
    c_hv_leakage = hv_share * z0_type
    c_lv_leakage = (1 - hv_share) * z0_type
    c_magnetising = 1j * MAG_RATIO * abs(z0_type)
    d_values["z0"] = c_hv_leakage + c_lv_leakage * c_magnetising / (c_lv_leakage + c_magnetising)
    d_values["hv_grounded"] = True
    return d_values


def block_fixture(rating, hv, hz):
    """
    Compute one lossy Block fixture and both reference fault responses.
    The old-default reference changes only the zero-sequence network.
    """
    lv, uk, copper, iron, excitation = NAMEPLATES[rating]
    limbs = 3 if rating <= 200 else 5
    rr, xr = HV_RATIO[hv] if limbs == 3 else (1.05, 1.)
    parameters = dict(rated_power_mva=float(rating), nominal_frequency_hz=float(hz),
                      high_voltage_kv=float(hv), low_voltage_kv=lv, short_circuit_voltage_pct=uk,
                      winding_losses_kw=copper, no_load_losses_kw=iron, no_load_current_pct=excitation)
    r1 = copper / (1000 * rating)
    x1 = math.sqrt((uk / 100) ** 2 - r1 ** 2)
    z0 = complex(rr * r1, xr * x1)
    structural = dict(nt2ph=3, itrmt=0, itrdr=.5, itrdl=.5, it0mt=0, tr2cn_h="YN", tr2cn_l="D",
                      nt2ag=11, itrldf=0, iHyster=0, iIntDelta=0)
    d_item = dict(parameters=parameters, powerfactory_attributes=structural)
    d_new = block_values(d_item, z0, NEW_HV_SHARE)
    d_old = block_values(d_item, complex(BLOCK_R0, BLOCK_X0), OLD_HV_SHARE)
    d_type = dict(structural, strn=float(rating), frnom=float(hz), utrn_h=float(hv), utrn_l=lv,
                  uktr=uk, pcutr=copper, pfe=iron, curmg=excitation, r1pu=r1, x1pu=x1,
                  iLimb=limbs, r0pu=z0.real, x0pu=z0.imag, ur0tr=100*z0.real, uk0tr=100*abs(z0),
                  itrdr0=NEW_HV_SHARE, itrdl0=NEW_HV_SHARE, itrdr0_lv=1-NEW_HV_SHARE,
                  itrdl0_lv=1-NEW_HV_SHARE, zx0hl_n=MAG_RATIO, rtox0_n=0.)
    d_options = dict(voltage_class="Block", rated_power_mva=float(rating), vector_group="YNd",
                     clock_number=11, seed=42, nominal_frequency_hz=float(hz), high_voltage_kv=float(hv),
                     generator_rated_power_mva=float(rating), zero_sequence_model="block_ynd11_equivalent",
                     r0_r1_ratio=rr, x0_x1_ratio=xr, saturation_model="unchanged")
    d_cases = {}
    d_load = complex(ref.LOAD_P_PU, -ref.LOAD_Q_PU)
    for kind, rf in (("SLG", ref.SLG_RF_PU), ("LLG", 0.)):
        d_cases[kind] = dict(
            fault_side="HV", rf_pu=rf, rf_ohm=rf * hv ** 2 / rating,
            retained_delta_load=solve(d_new, "LV", kind, rf, "earth_path", d_load),
            old_defaults=solve(d_old, "LV", kind, rf, "earth_path", d_load),
        )
    return dict(id=f"FT62-{rating}-{hv}-{hz}", family="Block", purpose="table10_midpoint", feed="LV",
                receiving="HV", options=d_options, parameters=parameters,
                type_readback=d_type, element_readback=dict(BLOCK_ELEMENT_DEFAULTS, outserv=1),
                load_flow=ref.prefault(d_new)[1], load_flow_scope="prerequisite; retained HV delta load",
                hv_driving_point_z0_pu=[d_new["z0"].real, d_new["z0"].imag],
                old_hv_driving_point_z0_pu=[d_old["z0"].real, d_old["z0"].imag],
                cases=d_cases)


def _thevenins(v, feed, yl):
    receiving = "LV" if feed == "HV" else "HV"
    zs = ref.source_z()
    _, z1 = ref.positive_net(v, zs=zs, yload=yl).thevenin({})
    zer = ref.zero_net(v, receiving, zs)
    z0, share = None, 0j
    if zer is not None:
        _, z0 = zer.thevenin({})
        if v["family"] in ("YNyn", "Physical delta"):
            share = zer.branch_current(zer.voltages({}, {"R": -1+0j}), "F", "M")
    return receiving, z1, z0, share


def _metrics(v, feed, receiving, i0, i1, i2, share, kind):
    kv = {"HV": v["hv"], "LV": v["lv"]}
    ib = {k: v["sn"]/(math.sqrt(3)*x) for k, x in kv.items()}
    ia, ibb, ic = ref.phase(i0, i1, i2)
    m = {f"transformer_{receiving.lower()}_i0_ka": abs(i0)*ib[receiving],
         f"transformer_{feed.lower()}_i0_ka": abs(i0*share)*ib[feed]}
    if kind == "SLG":
        m["fault_current_ka"] = abs(ia)*ib[receiving]
    else:
        m["phase_b_ka"], m["phase_c_ka"] = abs(ibb)*ib[receiving], abs(ic)*ib[receiving]
    return m


def solve(v, feed, kind, zf, convention, yl):
    vpre, _ = ref.prefault(v)
    receiving, z1, z0, share = _thevenins(v, feed, yl)
    z2 = z1
    if kind == "SLG":
        i1 = i2 = i0 = vpre/(z1+z2+z0+3*zf)
    elif kind == "LL":
        i1 = vpre/(z1+z2+(zf if convention == "between_phases" else 2*zf))
        i2, i0 = -i1, 0j
    else:
        zp = 0 if convention == "earth_path" else zf
        zg = {"earth_path": zf, "each_phase": 0, "each_phase_and_earth": zf}[convention]
        a, b, c = z1+zp, z2+zp, z0+zp+3*zg
        i1 = vpre/(a+b*c/(b+c))
        i2 = -i1*c/(b+c)
        i0 = -i1*b/(b+c)
    return _metrics(v, feed, receiving, i0, i1, i2, share, kind)


def fault(v, feed, kind, rf_pu):
    """Both prefault load treatments, single (qualified or bolted) convention."""
    receiving = "LV" if feed == "HV" else "HV"
    _, lf = ref.prefault(v)
    out = dict(kind=kind, feed=feed, fault_side=receiving, load_flow=lf,
               rf_ohm=rf_pu*{"HV": v["hv"], "LV": v["lv"]}[receiving]**2/v["sn"])
    conv = "between_phases" if kind == "LL" else "earth_path"
    for name, yl in (("retained_delta_load", complex(ref.LOAD_P_PU, -ref.LOAD_Q_PU)), ("omitted_incremental_load", 0j)):
        out[name] = solve(v, feed, kind, rf_pu, conv, yl)
    return out


def rf_candidates(v, feed, kind):
    """Retained delta load (established), one prediction per frozen convention."""
    receiving = "LV" if feed == "HV" else "HV"
    yl = complex(ref.LOAD_P_PU, -ref.LOAD_Q_PU)
    convs = LL_CONVENTIONS if kind == "LL" else LLG_CONVENTIONS
    return dict(kind=kind, feed=feed, fault_side=receiving,
                rf_ohm=RF_PU*{"HV": v["hv"], "LV": v["lv"]}[receiving]**2/v["sn"],
                conventions={c: solve(v, feed, kind, RF_PU, c, yl) for c in convs})


if __name__ == "__main__":
    # Bolted special cases must reproduce combined_reference exactly.
    item = dict(parameters=dict(rated_power_mva=.4, high_voltage_kv=20., low_voltage_kv=.4,
                                short_circuit_voltage_pct=4., winding_losses_kw=3., no_load_losses_kw=.5,
                                no_load_current_pct=1.),
                powerfactory_attributes=dict(nt2ag=5),
                zero_sequence=dict(type_attributes=dict(r0pu=.01, x0pu=.04)))
    v = ref.values(item, "Dyn5")
    for kind in ("LL", "LLG", "SLG"):
        old = ref.fault(v, "HV", kind)
        conv = "between_phases" if kind == "LL" else "earth_path"
        rf = ref.SLG_RF_PU if kind == "SLG" else 0.
        new = solve(v, "HV", kind, rf, conv, complex(ref.LOAD_P_PU, -ref.LOAD_Q_PU))
        exp = old["retained_delta_load"]
        if kind == "LL":
            exp = dict(exp, phase_b_ka=exp["fault_current_ka"], phase_c_ka=exp["fault_current_ka"])
        for k, x in new.items():
            assert abs(x-exp[k]) < 1e-12, (kind, k, x, exp[k])
    print("self-check ok: bolted cases reproduce combined_reference")
