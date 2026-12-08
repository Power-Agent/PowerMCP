"""Independent one-phase PQ reference for the 160 kVA Yzn5 lossless-excitation row."""
import cmath
import math

PROFILE = "Yzn5_0.16_50_low"
MVA, HV_KV, LV_KV, HZ = .16, 20., .4, 50.
P_MW, Q_MVAR = .012, .004
A = cmath.rect(1., 2 * math.pi / 3)
SHIFT = cmath.rect(1., math.radians(-150.))
VOLTAGE_TOL_PU = 1e-5
CURRENT_REL_TOL, CURRENT_ABS_TOL_KA = .005, 1e-7


def phase(sequence):
    zero, pos, neg = sequence
    return (zero + pos + neg, zero + A**2 * pos + A * neg, zero + A * pos + A**2 * neg)


def pu_current_base(kv):
    return MVA / (math.sqrt(3) * kv)


def reference():
    r1 = 2.725 / (1000 * MVA)
    x1 = math.sqrt(.04**2 - r1**2)
    z1 = complex(r1, x1)
    # Ungrounded HV blocks zero-sequence transfer. Only the LV leakage share
    # and the solid LV neutral enter the zero-sequence driving impedance.
    z0 = .1 * complex(.45 * r1, .07 * x1)
    s = 3 * complex(P_MW, Q_MVAR) / MVA
    d = (z0 + 2 * z1) * s.conjugate() / 3
    y = -d.imag
    w = complex((1 + math.sqrt(1 - 4 * (y*y + d.real))) / 2, y)
    ia = (s / (SHIFT * w)).conjugate()
    i0 = i1 = i2 = ia / 3
    # Positive and negative sequences rotate in opposite directions.
    v_lv = phase((-z0 * i0, SHIFT - z1 * i1, -z1 * i2))
    i_hv = phase((0j, i1 * SHIFT.conjugate(), i2 * SHIFT))
    return {
        "hv_voltage_pu": phase((0j, 1 + 0j, 0j)),
        "lv_voltage_pu": v_lv,
        "hv_current_into_transformer_ka": tuple(i * pu_current_base(HV_KV) for i in i_hv),
        "lv_current_into_transformer_ka": (-ia * pu_current_base(LV_KV), 0j, 0j),
        "lv_neutral_current_ka": abs(ia) * pu_current_base(LV_KV),
        "hv_zero_current_ka": 0.0,
    }


if __name__ == "__main__":
    r = reference()
    va = r["lv_voltage_pu"][0]
    ia = -r["lv_current_into_transformer_ka"][0] / pu_current_base(LV_KV)
    assert abs(MVA * va * ia.conjugate() / 3 - complex(P_MW, Q_MVAR)) < 1e-12
    assert abs(sum(r["hv_current_into_transformer_ka"])) < 1e-12
    assert abs(sum(r["lv_current_into_transformer_ka"])) == r["lv_neutral_current_ka"]
    print(r)

