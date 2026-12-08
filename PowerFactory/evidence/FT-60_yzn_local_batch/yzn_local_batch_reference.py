"""Independent phase-domain and Complete-method references for the local Yzn5 matrix."""
import cmath
import math

HV_KV, LV_KV = 20., .4
CLOCK = cmath.rect(1., math.radians(-150.))
A = cmath.rect(1., 2*math.pi/3)
VOLTAGE_TOL_PU = 1e-5
CURRENT_REL_TOL, CURRENT_ABS_TOL_KA = .005, 1e-7


def phase(zero, positive, negative):
    return (zero+positive+negative, zero+A**2*positive+A*negative,
            zero+A*positive+A**2*negative)


def type_values(c):
    r1 = c["pcu"]/(1000*c["sn"])
    x1 = math.sqrt((c["uk"]/100)**2-r1*r1)
    g = c["pfe"]/(1000*c["sn"])
    b = math.sqrt((c["curmg"]/100)**2-g*g)
    return complex(r1, x1), complex(r1*c["r0_r1"], x1*c["x0_x1"]), complex(g, -b)


def unbalanced(c):
    """HV slack, solid LV neutral, 0.075+j0.025 pu total phase-A PQ."""
    z, z0, ym = type_values(c)
    half = z/2
    transfer = 1/(1+half*ym)
    zseq = half * (1+transfer)
    e_pos = CLOCK
    v_open = e_pos * transfer
    s = 3*complex(.075,.025)
    d = (z0+2*zseq)*s.conjugate()/(3*abs(v_open)**2)
    y = -d.imag
    w = complex((1+math.sqrt(1-4*(y*y+d.real)))/2, y)
    i = (s/(v_open*w)).conjugate()
    i0 = i1 = i2 = i/3
    v_mid_1 = (e_pos-half*i1)*transfer
    v_mid_2 = -half*i2*transfer
    v_lv = phase(-z0*i0, v_mid_1-half*i1, v_mid_2-half*i2)
    ih1 = (ym*v_mid_1+i1)*CLOCK.conjugate()
    ih2 = (ym*v_mid_2+i2)*CLOCK
    ih = tuple(q*c["sn"]/(math.sqrt(3)*HV_KV) for q in phase(0j,ih1,ih2))
    il = -i*c["sn"]/(math.sqrt(3)*LV_KV)
    assert abs(v_lv[0]*i.conjugate()-s)<1e-12
    return dict(hv_voltage_pu=phase(0j,1+0j,0j), lv_voltage_pu=v_lv,
                hv_current_into_transformer_ka=ih,
                lv_current_into_transformer_ka=(il,0j,0j),
                lv_neutral_current_ka=abs(il), hv_zero_current_ka=0.)


def fault(c):
    """HV slack at 1 pu, delta Z load 0.375+j0.1875 pu, LV Rf=0.02 pu."""
    z, z0, ym = type_values(c)
    half=z/2
    zs=.1*complex(.1,1)/math.hypot(.1,1)
    yload=complex(.375,-.1875)
    v_mid=1/(1+half*(ym+yload/(1+half*yload)))
    v_lv=v_mid/(1+half*yload)
    s_hv=c["sn"]*(ym*v_mid+yload*v_lv).conjugate()
    zs12=half+1/(1/(zs+half)+ym)
    ib=c["sn"]/(math.sqrt(3)*LV_KV)
    def predict(y):
        z12=1/(1/zs12+y)
        i0=abs(v_lv/(2*z12+z0+3*.02))*ib
        return dict(fault_current_ka=3*i0, transformer_lv_i0_ka=i0, transformer_hv_i0_ka=0.)
    return dict(prefault=dict(lv_voltage_pu=abs(v_lv), load_mw=.375*c["sn"]*abs(v_lv)**2,
                              load_mvar=.1875*c["sn"]*abs(v_lv)**2, transformer_hv_mw=s_hv.real,
                              transformer_hv_mvar=s_hv.imag),
                retained_delta_load=predict(yload), omitted_incremental_load=predict(0j))


def encode_phasor(value):
    if isinstance(value, complex):
        return [value.real,value.imag]
    raise TypeError(type(value).__name__)

