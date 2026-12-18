"""Block zero-sequence and fault-impedance-convention references, built on combined_reference.

Block: the creator writes no zero-sequence data, so a fresh PowerFactory type keeps
R0 = 0 and X0 = 0.03 pu (FT-47 readback, all 16 Block creations) and the element keeps
a connected HV star with zero neutral impedance (FT-46 defaults). These are PowerFactory
defaults, not catalogue values. The YN-side zero-sequence impedance is taken as the full
type R0 + jX0; the freeze reports its sensitivity to the unrecorded split and
magnetising-ratio defaults.

Rf conventions (frozen candidates, one fault impedance Zf = Rf per the ComShc dialog):
- LL  "between_phases": I1 = V / (Z1 + Z2 + Zf)
- LL  "each_phase":     I1 = V / (Z1 + Z2 + 2 Zf)
- LLG "earth_path":     Zf only between the faulted-phase junction and earth
- LLG "each_phase":     Zf in each faulted phase, junction bolted to earth
- LLG "each_phase_and_earth": Zf in each faulted phase and Zf to earth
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


def block_values(item, split=None, mag_ratio=None):
    v = ref.values(item, "Block")
    z0 = complex(BLOCK_R0, BLOCK_X0)
    if split is None:
        v["z0"] = z0
    else:
        zh = split*z0
        zl = z0-zh
        zm = 1j*mag_ratio*abs(z0)
        v["z0"] = zh+zl*zm/(zl+zm)   # LV delta shorts the LV branch to the zero-sequence return
    v["hv_grounded"] = True
    return v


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
