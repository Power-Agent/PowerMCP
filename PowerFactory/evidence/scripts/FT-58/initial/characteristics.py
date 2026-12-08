"""Source-faithful characteristic data, not a claim of native RMS equivalence."""
import math


def current(flux,xmlin,xmair,psi0,exponent=15):
    values=(flux,xmlin,xmair,psi0,exponent)
    if not all(math.isfinite(v) for v in values) or not 0<xmair<xmlin or psi0<=0 or exponent<1:
        raise ValueError('Invalid native polynomial input')
    knee=(exponent+1)/exponent*psi0
    # Algebraic form of the documented native polynomial, independent of the
    # author's exp/log implementation. Odd symmetry, continuous knee and slope.
    coefficient=(xmlin/xmair-1)/(exponent+1)
    magnitude=abs(flux)
    value=(magnitude/xmlin)*(1+coefficient*(magnitude/knee)**exponent) if magnitude<=knee else (
        knee/xmlin*(1+coefficient)+(magnitude-knee)/xmair)
    return math.copysign(value,flux)


def author_table(xmlin,xmair,psi0):
    # The author evaluates the instantaneous characteristic at scalar voltage
    # labels. Preserve this recipe; do not silently relabel it an RMS integral.
    flux=[0.,1.11]+[1.2+i*.025 for i in range(13)]
    amps=[0.,1.11/xmlin]+[current(v,xmlin,xmair,psi0) for v in flux[2:]]
    return amps,flux


def sinusoidal_rms(peak_flux,xmlin,xmair,psi0,points=8192):
    if points<128 or points%2 or peak_flux<0: raise ValueError('Invalid quadrature')
    # Midpoint quadrature is independent of the source scalar table recipe.
    samples=[current(peak_flux*math.sin(2*math.pi*(i+.5)/points),xmlin,xmair,psi0) for i in range(points)]
    return math.sqrt(math.fsum(v*v for v in samples)/points)


def excitation_reactance(c):
    g=c['pfe']/(1000*c['sn']);i=c['curmg']/100
    if not 0<=g<i: raise ValueError('No finite excitation reactance')
    return 1/math.sqrt(i*i-g*g)
