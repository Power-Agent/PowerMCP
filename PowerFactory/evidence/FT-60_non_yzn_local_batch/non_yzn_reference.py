"""Independent linear T-network reference for the non-Yzn creator batch."""
import math

LOAD_P_PU, LOAD_Q_PU = .375, .1875
FAULT_R_PU = .02
CURRENT_REL, CURRENT_ABS_KA = .005, 1e-7
VOLTAGE_ABS_PU = 1e-5
POWER_REL, POWER_ABS_MVA = .005, 2e-6


def predictions(item, family):
    p = item["parameters"]
    sn = p["rated_power_mva"]
    hv, lv = p["high_voltage_kv"], p["low_voltage_kv"]
    z_r = p["winding_losses_kw"]/(1000*sn)
    z_x = math.sqrt((p["short_circuit_voltage_pct"]/100)**2-z_r*z_r)
    half = complex(z_r,z_x)/2
    g = p["no_load_losses_kw"]/(1000*sn)
    b = math.sqrt((p["no_load_current_pct"]/100)**2-g*g)
    ym = complex(g,-b)
    yload = complex(LOAD_P_PU,-LOAD_Q_PU)
    v_mid = 1/(1+half*(ym+yload/(1+half*yload)))
    v_load = v_mid/(1+half*yload)
    source_s = sn*(ym*v_mid+yload*v_load).conjugate()
    load_s = sn*abs(v_load)**2*yload.conjugate()
    feed = "LV" if family in ("YNd11","YNd11-25") else "HV"
    receiving = "LV" if feed=="HV" else "HV"
    result = dict(feed=feed, receiving=receiving,
        type_expected=dict(strn=sn,frnom=p["nominal_frequency_hz"],utrn_h=hv,utrn_l=lv,
                           r1pu=z_r,x1pu=z_x,pfe=p["no_load_losses_kw"],curmg=p["no_load_current_pct"]),
        load_flow=dict(voltage_pu=abs(v_load),p_feed_mw=source_s.real,q_feed_mvar=source_s.imag,
                       p_receiving_mw=-load_s.real,q_receiving_mvar=-load_s.imag,
                       p_loss_mw=(source_s-load_s).real))
    if ym:
        result["type_expected"].update(gm1=g,xmlin=1/b)
    if family=="Block":
        return result

    zero=item["zero_sequence"]
    attrs=zero["type_attributes"]
    zs=.1*complex(.1,1)/math.hypot(.1,1)
    if family=="Physical delta":
        scale=zero["delta_impedance_scale"]
        zh=complex(.0015,.35*z_x)
        zl=complex(.00255,.65*z_x)
        zm=scale*complex(.0009,.18)
    else:
        z0=complex(attrs["r0pu"],attrs["x0pu"])
        result["type_expected"].update(r0pu=z0.real,x0pu=z0.imag)
        if family=="YNyn":
            zh,zl=.9*z0,.1*z0
            zm=1j*attrs["zx0hl_n"]*abs(z0)

    if family in ("YNyn","Physical delta"):
        z_other=zh+zs
        zzero=zl+zm*z_other/(zm+z_other)
        opposite=zm/(zm+z_other)
    else:
        zzero=z0
        opposite=0j
    zs12=half+1/(1/(zs+half)+ym)
    kva={"HV":hv,"LV":lv}
    ib={k:sn/(math.sqrt(3)*v) for k,v in kva.items()}

    def fault(zload):
        z12=1/(1/zs12+zload)
        i0=v_load/(2*z12+zzero+3*FAULT_R_PU)
        currents={receiving:abs(i0)*ib[receiving],feed:abs(i0*opposite)*ib[feed]}
        return dict(fault_current_ka=3*abs(i0)*ib[receiving],
                    transformer_hv_i0_ka=currents["HV"],transformer_lv_i0_ka=currents["LV"])

    result.update(fault_side=receiving,rf_ohm=FAULT_R_PU*kva[receiving]**2/sn,
                  retained_delta_load=fault(yload),omitted_incremental_load=fault(0j))
    if family=="Physical delta":
        result["internal_branch_channel_scope"]="Only winding-terminal I0 is validated; internal delta current has no qualified native channel."
    return result

