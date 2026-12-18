"""Independent Complete-method sequence reference, never fitted to measured currents."""
import math


def pair(z):
    return dict(real=z.real,imag=z.imag)


def network(c,side,lossless=False,source_ratio=1.,neutral_h_ohm=0.,neutral_l_ohm=0.):
    if side not in ('HV','LV') or source_ratio not in (1.,4.):
        raise ValueError('Undeclared fault side/source-zero-sequence ratio')
    if c['high']!='YN' or (c['low']=='D' and side!='HV') or c['low'] not in ('YN','D'):
        raise ValueError('Only declared YNyn or star-side YNd controls are allowed')
    if min(neutral_h_ohm,neutral_l_ohm)<0 or not all(math.isfinite(v) for v in (neutral_h_ohm,neutral_l_ohm)):
        raise ValueError('Invalid neutral resistance')
    sn=c['sn']
    zs=.1*complex(.1,1)/math.sqrt(1.01)  # Sk = 10*Sn; source c=1 and Z2=Z1.
    z1=complex(c['r1'],c['x1'])
    g=0. if lossless else c['pfe']/(1000*sn)
    excitation=0. if lossless else c['curmg']/100
    if excitation<g: raise ValueError('Nonphysical no-load loss/current sample')
    y=complex(g,-math.sqrt(excitation*excitation-g*g))
    leakage=z1/2
    # Independent pre-fault solution: stiff slack TERMINAL = 1 pu, open other end.
    prefault=1/(1+leakage*y)
    positive=leakage+(leakage+zs)/(1+(leakage+zs)*y)
    negative=positive
    rh=3*neutral_h_ohm/(c['hv']**2/sn)
    rl=3*neutral_l_ohm/(c['lv']**2/sn)
    transfer=0j
    branches={}
    if c['low']=='YN':
        if c['family']=='physical_delta':
            h=complex(.0015,.35*c['x1'])
            l=complex(.00255,.65*c['x1'])
            t=c['delta_impedance_scale']*complex(.0009,.18)
        else:
            zero=complex(c['r0'],c['x0'])
            h=.9*zero
            l=.1*zero
            t=complex(0,c['mag_ratio']*abs(zero))
        h+=rh; l+=rl
        fault,opposite=(h,l) if side=='HV' else (l,h)
        source0=source_ratio*zs
        other=opposite+source0
        zero=fault+t*other/(t+other)
        transfer=t/(t+other)
        branches=dict(hv=pair(h),lv=pair(l),shunt_or_delta=pair(t),source0=pair(source0))
    else:
        zero=complex(c['r0'],c['x0'])+rh
        branches=dict(star_delta=pair(zero),source0_blocked=True)
    return dict(z1=positive,z2=negative,z0=zero,prefault=prefault,zero_transfer=transfer,
                source_z=zs,positive_shunt=y,zero_branches=branches)


def reference(c,side,lossless=False,source_ratio=1.,neutral_h_ohm=0.,neutral_l_ohm=0.):
    n=network(c,side,lossless,source_ratio,neutral_h_ohm,neutral_l_ohm)
    kv=c['hv'] if side=='HV' else c['lv']
    other='LV' if side=='HV' else 'HV'
    ib=c['sn']/(math.sqrt(3)*kv)
    i0=n['prefault']/(n['z1']+n['z2']+n['z0'])
    currents={side:abs(i0)*ib,
              other:abs(i0*n['zero_transfer'])*c['sn']/(math.sqrt(3)*(c['hv'] if other=='HV' else c['lv']))}
    result=dict(three_phase_ka=abs(n['prefault']/n['z1'])*ib,earth_fault_ka=3*abs(i0)*ib,
                hv_I0_ka=currents['HV'],lv_I0_ka=currents['LV'])
    detail={k:pair(v) if isinstance(v,complex) else v for k,v in n.items()}
    detail['assumptions']='Complete-method full linear equivalent; prefault slack terminal=1 pu; no measured voltage/current used in reference; native zero-shunt R/X=0 for author controls; passive physical-delta branches fixed. Current magnitudes do not certify clock-angle behavior.'
    return result,detail
