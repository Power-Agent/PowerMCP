"""Independent sequence-network references for the combined unbalanced and fault batch.

Everything is per unit on the transformer rating, in the frame of the receiving
(load and fault) side. Positive-sequence quantities on the feed side are rotated
by the vector-group shift; negative sequence rotates the opposite way.

Declared model hypotheses (frozen before any native run):
- Unbalanced load flow: feed slack either ideal in negative and zero sequence
  ("ideal_slack") or represented by its short-circuit impedance
  ("source_impedance").
- Faults (Complete method): prefault delta load admittance either retained in
  the positive and negative Thevenin impedance ("retained_delta_load") or
  omitted ("omitted_incremental_load").
- LLG fault-bus m:Ikss semantics are unqualified; candidates are frozen.
"""
import cmath
import math

A = cmath.rect(1., 2*math.pi/3)
LOAD_P_PU, LOAD_Q_PU = .375, .1875          # balanced delta constant-Z prefault load
ONE_PHASE_P_PU, ONE_PHASE_Q_PU = .075, .025  # single-phase constant-Z load, total
SLG_RF_PU = .02
SOURCE_RATIO = 10.
VOLTAGE_ABS_PU = 1e-5
CURRENT_REL, CURRENT_ABS_KA = .005, 1e-7
POWER_REL, POWER_ABS_MVA = .005, 2e-6

# FT-53 declared passive-T controls, used to cross-check the creator's branches.
FT53_X1 = math.sqrt(.15**2-.00405**2)
FT53 = dict(hv=complex(.0015, .35*FT53_X1), lv=complex(.00255, .65*FT53_X1), tertiary=complex(.0009, .18))


def phase(z, p, n):
    return (z+p+n, z+A**2*p+A*n, z+A*p+A**2*n)


def solve(matrix, rhs):
    """Gaussian elimination with partial pivoting for small complex systems."""
    n = len(rhs)
    m = [row[:]+[rhs[i]] for i, row in enumerate(matrix)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-15:
            raise ValueError("singular network")
        m[c], m[p] = m[p], m[c]
        for r in range(c+1, n):
            f = m[r][c]/m[c][c]
            for k in range(c, n+1):
                m[r][k] -= f*m[c][k]
    x = [0j]*n
    for r in range(n-1, -1, -1):
        x[r] = (m[r][n]-sum(m[r][k]*x[k] for k in range(r+1, n)))/m[r][r]
    return x


class Network:
    """Nodes F (feed bus), M (T midpoint), R (receiving bus); ground is implicit."""
    NODES = ("F", "M", "R")

    def __init__(self):
        self.branches = []   # (a, b, z) with b=None for a shunt to ground

    def add(self, a, b, z):
        if z is not None:
            self.branches.append((a, b, z))
        return self

    def voltages(self, fixed, injections):
        free = [n for n in self.NODES if n not in fixed]
        idx = {n: i for i, n in enumerate(free)}
        y = [[0j]*len(free) for _ in free]
        rhs = [injections.get(n, 0j) for n in free]
        for a, b, z in self.branches:
            yy = 1/z
            for p, q in ((a, b), (b, a)):
                if p is None or p not in idx:
                    continue
                y[idx[p]][idx[p]] += yy
                if q is None:
                    continue
                if q in idx:
                    y[idx[p]][idx[q]] -= yy
                else:
                    rhs[idx[p]] += yy*fixed[q]
        # Isolated free nodes (no branch) are held at zero.
        for i, row in enumerate(y):
            if all(abs(v) == 0 for v in row):
                row[i] = 1+0j
                rhs[i] = 0j
        sol = solve(y, rhs) if free else []
        v = dict(fixed)
        v.update({n: sol[idx[n]] for n in free})
        return v

    def branch_current(self, v, a, b):
        """Current flowing from a to b through the branch(es) between them."""
        total = 0j
        for p, q, z in self.branches:
            if (p, q) == (a, b):
                total += (v[p]-(v[q] if q else 0))/z
            elif (p, q) == (b, a):
                total -= (v[p]-(v[q] if q else 0))/z
        return total

    def thevenin(self, fixed):
        e = self.voltages(fixed, {})["R"]
        zero = {k: 0j for k in fixed}
        z = self.voltages(zero, {"R": 1+0j})["R"]
        return e, z


def values(item, family):
    p = item["parameters"]
    sn = p["rated_power_mva"]
    r1 = p["winding_losses_kw"]/(1000*sn)
    x1 = math.sqrt((p["short_circuit_voltage_pct"]/100)**2-r1*r1)
    g = p["no_load_losses_kw"]/(1000*sn)
    b = math.sqrt(max((p["no_load_current_pct"]/100)**2-g*g, 0.))
    ym = complex(g, -b) if (g or b) else None
    zero = item.get("zero_sequence", {})
    attrs = zero.get("type_attributes", {})
    out = dict(sn=sn, hv=p["high_voltage_kv"], lv=p["low_voltage_kv"], half=complex(r1, x1)/2, ym=ym,
               clock=item["powerfactory_attributes"]["nt2ag"], family=family,
               hv_grounded=family in ("YNd11", "YNd11-25", "YNyn", "Physical delta"),
               lv_grounded=family in ("Dyn5", "YNyn", "Physical delta", "Yzn5"))
    if family in ("YNyn", "Physical delta"):
        if family == "Physical delta":
            br = zero["branches_pu"]
            zh, zl, zm = (complex(br[k]["real"], br[k]["imag"]) for k in ("hv", "lv", "tertiary"))
            scale = zero["delta_impedance_scale"]
            assert abs(zh-FT53["hv"]) < 1e-12 and abs(zl-FT53["lv"]) < 1e-12
            assert abs(zm-scale*FT53["tertiary"]) < 1e-12
        else:
            z0 = complex(attrs["r0pu"], attrs["x0pu"])
            zh, zl, zm = .9*z0, .1*z0, 1j*attrs["zx0hl_n"]*abs(z0)
        out.update(zh=zh, zl=zl, zm=zm)
    elif family != "Block":
        out["z0"] = complex(attrs["r0pu"], attrs["x0pu"])
    return out


def source_z():
    return (1/SOURCE_RATIO)*complex(.1, 1)/math.hypot(.1, 1)


def shift(v, feed):
    """Rotation from feed-side to receiving-side positive sequence."""
    deg = -30*v["clock"] if feed == "HV" else 30*v["clock"]
    return cmath.rect(1., math.radians(deg))


def positive_net(v, zs=None, yload=None):
    n = Network().add("F", "M", v["half"]).add("M", "R", v["half"])
    if v["ym"] is not None:
        n.add("M", None, 1/v["ym"])
    if zs is not None:
        n.add("F", None, zs)
    if yload is not None and yload != 0:
        n.add("R", None, 1/yload)
    return n


def zero_net(v, receiving, zs0):
    """Zero-sequence network seen from the receiving side, or None if blocked."""
    grounded = v["hv_grounded"] if receiving == "HV" else v["lv_grounded"]
    if not grounded:
        return None
    n = Network()
    if v["family"] in ("YNyn", "Physical delta"):
        zr, zf = (v["zh"], v["zl"]) if receiving == "HV" else (v["zl"], v["zh"])
        n.add("R", "M", zr).add("M", None, v["zm"]).add("M", "F", zf)
        if zs0 is not None:
            n.add("F", None, zs0)
    else:
        n.add("R", None, v["z0"])
    return n


def unbalanced(v, feed, hypothesis, load_z=None):
    receiving = "LV" if feed == "HV" else "HV"
    r = shift(v, feed)
    zs = source_z() if hypothesis == "source_impedance" else None
    pos = positive_net(v)
    neg = positive_net(v, zs=zs)
    zer = zero_net(v, receiving, zs)
    fixed_pos = {"F": r}
    fixed_neg = {} if zs is not None else {"F": 0j}
    fixed_zero = {} if (zs is not None or zer is None) else {"F": 0j}
    e1, z1 = pos.thevenin(fixed_pos)
    _, z2 = neg.thevenin({"F": 0j} if zs is None else {})
    if zer is None:
        raise ValueError("single-phase load needs a grounded receiving side")
    _, z0 = zer.thevenin(fixed_zero)
    s = 3*complex(ONE_PHASE_P_PU, ONE_PHASE_Q_PU)
    zl = 1/s.conjugate() if load_z is None else load_z   # load_z only for archived PQ cross-checks
    i = e1/(z1+z2+z0+3*zl)
    v1 = pos.voltages(fixed_pos, {"R": -i})
    v2 = neg.voltages(fixed_neg, {"R": -i})
    v0 = zer.voltages(fixed_zero, {"R": -i})
    # Currents flowing from each bus into the transformer, receiving frame.
    f1, f2 = pos.branch_current(v1, "F", "M"), neg.branch_current(v2, "F", "M")
    f0 = zer.branch_current(v0, "F", "M")
    kv = {"HV": v["hv"], "LV": v["lv"]}
    ib = {k: v["sn"]/(math.sqrt(3)*x) for k, x in kv.items()}
    # Zero sequence has no phase shift (YNyn clock 0); delta/ungrounded feed sides carry none.
    feed_v = phase(v0["F"], v1["F"]*r.conjugate(), v2["F"]*r)
    rec_v = phase(v0["R"], v1["R"], v2["R"])
    feed_i = tuple(q*ib[feed] for q in phase(f0, f1*r.conjugate(), f2*r))
    rec_i = (-3*i*ib[receiving], 0j, 0j)
    assert abs(rec_v[0]-3*i*zl) < 1e-12, "load equation"
    assert abs(abs(v1["F"])-1) < 1e-12, "positive-sequence slack"
    voltages = {feed: feed_v, receiving: rec_v}
    currents = {feed: feed_i, receiving: rec_i}
    return dict(hv_voltage_pu=voltages["HV"], lv_voltage_pu=voltages["LV"],
                hv_current_into_transformer_ka=currents["HV"],
                lv_current_into_transformer_ka=currents["LV"])


def prefault(v):
    """Balanced LF with ideal feed slack and the delta load on the receiving bus."""
    yload = complex(LOAD_P_PU, -LOAD_Q_PU)
    n = positive_net(v, yload=yload)
    volt = n.voltages({"F": 1+0j}, {})
    s_feed = v["sn"]*(n.branch_current(volt, "F", "M")).conjugate()
    s_load = v["sn"]*abs(volt["R"])**2*yload.conjugate()
    return volt["R"], dict(voltage_pu=abs(volt["R"]), p_feed_mw=s_feed.real, q_feed_mvar=s_feed.imag,
                           p_receiving_mw=-s_load.real, q_receiving_mvar=-s_load.imag,
                           p_loss_mw=(s_feed-s_load).real)


def fault(v, feed, kind):
    receiving = "LV" if feed == "HV" else "HV"
    vpre, lf = prefault(v)
    zs = source_z()
    kv = {"HV": v["hv"], "LV": v["lv"]}
    ib = {k: v["sn"]/(math.sqrt(3)*x) for k, x in kv.items()}
    zer = zero_net(v, receiving, zs)
    if kind in ("SLG", "LLG") and zer is None:
        raise ValueError("ground fault on an ungrounded side")
    if zer is not None:
        _, z0 = zer.thevenin({})
        share = 0j
        if v["family"] in ("YNyn", "Physical delta"):
            vv = zer.voltages({}, {"R": -1+0j})
            share = zer.branch_current(vv, "F", "M")   # opposite-side I0 per unit I0
    models = {}
    for name, yl in (("retained_delta_load", complex(LOAD_P_PU, -LOAD_Q_PU)), ("omitted_incremental_load", 0j)):
        _, z1 = positive_net(v, zs=zs, yload=yl).thevenin({})
        z2 = z1
        if kind == "SLG":
            i1 = i2 = i0 = vpre/(z1+z2+z0+3*SLG_RF_PU)
        elif kind == "LL":
            i1 = vpre/(z1+z2)
            i2, i0 = -i1, 0j
        else:  # LLG, bolted
            i1 = vpre/(z1+z2*z0/(z2+z0))
            i2 = -i1*z0/(z2+z0)
            i0 = -i1*z2/(z2+z0)
        ia, ibb, ic = phase(i0, i1, i2)
        rec_i0 = abs(i0)*ib[receiving]
        opp_i0 = abs(i0*share)*ib[feed] if zer is not None else 0.
        m = {f"transformer_{receiving.lower()}_i0_ka": rec_i0,
             f"transformer_{feed.lower()}_i0_ka": opp_i0}
        if kind == "SLG":
            m["fault_current_ka"] = abs(ia)*ib[receiving]
        elif kind == "LL":
            m["fault_current_ka"] = abs(ibb)*ib[receiving]
        else:
            m["phase_b_ka"], m["phase_c_ka"] = abs(ibb)*ib[receiving], abs(ic)*ib[receiving]
            m["earth_current_ka"] = 3*abs(i0)*ib[receiving]
        models[name] = m
    out = dict(kind=kind, feed=feed, fault_side=receiving, load_flow=lf, **models)
    if kind == "SLG":
        out["rf_ohm"] = SLG_RF_PU*kv[receiving]**2/v["sn"]
    if kind == "LLG":
        out["ikss_candidates"] = ["phase_b_ka", "phase_c_ka", "earth_current_ka"]
    return out


if __name__ == "__main__":
    # Self-checks: Kirchhoff and symmetry on a simple lossless Dyn5 example.
    item = dict(parameters=dict(rated_power_mva=.4, high_voltage_kv=20., low_voltage_kv=.4,
                                short_circuit_voltage_pct=4., winding_losses_kw=0., no_load_losses_kw=0.,
                                no_load_current_pct=0.),
                powerfactory_attributes=dict(nt2ag=5),
                zero_sequence=dict(type_attributes=dict(r0pu=0., x0pu=.04)))
    v = values(item, "Dyn5")
    for h in ("ideal_slack", "source_impedance"):
        u = unbalanced(v, "HV", h)
        assert abs(sum(u["hv_current_into_transformer_ka"])) < 1e-12   # delta side: no zero sequence
    print("self-check ok")
