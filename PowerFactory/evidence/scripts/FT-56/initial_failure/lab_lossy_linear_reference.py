"""Independent per-unit T-circuit; no PowerFactory imports or measured-result fitting."""
import math


def reference(c, side, loading):
    values = (c['sn'], c['hv'], c['lv'], c['r1'], c['x1'], c['pfe'], c['curmg'], loading)
    if not all(math.isfinite(v) for v in values) or min(values[:3]) <= 0 or min(values[3:]) < 0:
        raise ValueError('Invalid reference input')
    if side not in ('HV', 'LV') or loading > .75:
        raise ValueError('Undeclared supply side/loading')
    g = c['pfe']/(1000*c['sn'])
    excitation = c['curmg']/100
    if excitation < g:
        raise ValueError('No-load current cannot supply declared iron losses')
    b = math.sqrt(excitation**2-g**2)
    y = complex(g, -b)
    # Both leakage split fractions are explicitly fixed at 0.5 in the Lab type.
    feed = receive = complex(c['r1'], c['x1'])/2
    vth = 1/(1+feed*y)
    zth = receive+feed/(1+feed*y)
    demand = complex(loading*.95, loading*math.sqrt(1-.95**2))
    v = vth
    for iteration in range(500):
        if abs(v) < .5:
            raise ValueError('Reference approached low-voltage branch')
        new = vth-zth*(demand/v).conjugate()
        if abs(new-v) < 1e-13:
            v = new
            break
        v = new
    else:
        raise ValueError('Reference did not converge')
    ir = (demand/v).conjugate()
    vm = v+receive*ir
    im = y*vm
    iff = ir+im
    if abs(vm+feed*iff-1) > 1e-10:
        raise ValueError('Reference KVL residual')
    sf = iff.conjugate()*c['sn']
    sr = -demand*c['sn']
    copper = (abs(iff)**2*feed.real+abs(ir)**2*receive.real)*c['sn']
    core = abs(vm)**2*g*c['sn']
    reactive = (abs(iff)**2*feed.imag+abs(ir)**2*receive.imag+abs(vm)**2*b)*c['sn']
    if abs(sf.real+sr.real-copper-core) > 1e-9 or abs(sf.imag+sr.imag-reactive) > 1e-9:
        raise ValueError('Reference energy balance residual')
    opposite = 'LV' if side == 'HV' else 'HV'
    result = dict(p_loss_mw=copper+core, q_loss_mvar=reactive)
    for port, voltage, current, power in ((side, 1., iff, sf), (opposite, abs(v), ir, sr)):
        kv = c['hv'] if port == 'HV' else c['lv']
        result.update({port+'_u_pu':voltage, port+'_i_ka':abs(current)*c['sn']/(math.sqrt(3)*kv),
                       port+'_p_mw':power.real, port+'_q_mvar':power.imag})
    details = dict(iterations=iteration+1, g_pu=g, b_pu=b, centre_voltage_pu=abs(vm),
                   iron_loss_mw=core, copper_loss_mw=copper, load_p_mw=demand.real*c['sn'],
                   load_q_mvar=demand.imag*c['sn'], source_voltage_pu=1.,
                   assumptions='Balanced fundamental-frequency T model; constant-PQ load, stiff slack, fixed tap, half leakage splits; vector-group phasor rotation not certified.')
    return result, details
