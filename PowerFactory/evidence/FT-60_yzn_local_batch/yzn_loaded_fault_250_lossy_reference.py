"""Frozen lossy 250 kVA 60 Hz Yzn5 reference for one loaded LV SLG fault."""
import math

PROFILE = "Yzn5_lossy_0.25_60_high"
MVA, HV_KV, LV_KV, HZ = .25, 20., .4, 60.
COPPER_KW, UK_PU = 3.475, .05
PFE_KW, EXCITATION_PCT = .65, 1.7
R0_RATIO, X0_RATIO, HV_MAG_RATIO = .495, .09, 6.5
SOURCE_MVA = 2.5
P_MW, Q_MVAR = .09375, .046875
FAULT_R_OHM = .0128
VOLTAGE_TOL = 1e-5
CURRENT_REL_TOL, CURRENT_ABS_KA = .005, 1e-7


def magnetizing_admittance():
    conductance = PFE_KW / (1000 * MVA)
    return complex(conductance, -math.sqrt((EXCITATION_PCT/100)**2 - conductance**2))


def reference():
    r1 = COPPER_KW / (1000 * MVA)
    x1 = math.sqrt(UK_PU**2 - r1**2)
    half = complex(r1, x1) / 2
    zsrc = (MVA / SOURCE_MVA) * complex(.1, 1) / math.hypot(.1, 1)
    # FT-60 lossy T-circuit: the midpoint shunt affects positive and negative
    # sequence, while the grounded zigzag LV zero-sequence port is decoupled.
    ym = magnetizing_admittance()
    z0 = complex(R0_RATIO * r1, X0_RATIO * x1)
    yload = complex(P_MW, -Q_MVAR) / MVA
    v_mid = 1 / (1 + half * (ym + yload/(1 + half*yload)))
    v_lv = v_mid / (1 + half*yload)
    s_hv = MVA * (ym*v_mid + yload*v_lv).conjugate()
    series = half + 1 / (1/(zsrc + half) + ym)
    zfault = FAULT_R_OHM * MVA / LV_KV**2
    i_base = MVA / (math.sqrt(3) * LV_KV)

    def fault(z):
        i0 = abs(v_lv / (2*z + z0 + 3*zfault)) * i_base
        return dict(fault_current_ka=3*i0, transformer_lv_i0_ka=i0, transformer_hv_i0_ka=0.)

    return dict(prefault=dict(lv_voltage_pu=abs(v_lv), load_mw=P_MW*abs(v_lv)**2,
                              load_mvar=Q_MVAR*abs(v_lv)**2,
                              transformer_hv_mw=s_hv.real, transformer_hv_mvar=s_hv.imag),
                retained_delta_load=fault(1 / (1/series + yload)),
                omitted_incremental_load=fault(series))


if __name__ == "__main__":
    r = reference()
    a, b = (r[k]["fault_current_ka"] for k in ("retained_delta_load", "omitted_incremental_load"))
    assert abs(a-b) > CURRENT_REL_TOL*(a+b)
    assert r["prefault"]["transformer_hv_mw"] > r["prefault"]["load_mw"]
    assert math.isclose(abs(magnetizing_admittance()), EXCITATION_PCT/100)
    print(r)

