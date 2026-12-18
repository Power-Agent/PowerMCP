"""Offline nodal-network and safety tests. NEVER select in ComPython."""
import json
import math
import unittest
from unittest.mock import patch
import lab_lossy_fault_response_check as probe
import test_lab_lossy_linear_response_check as fixture


def solve(matrix,rhs):
    a=[list(row)+[value] for row,value in zip(matrix,rhs)]
    for column in range(len(a)):
        pivot=max(range(column,len(a)),key=lambda i:abs(a[i][column]))
        a[column],a[pivot]=a[pivot],a[column]
        value=a[column][column]
        if abs(value)<1e-16: raise AssertionError('Singular nodal network')
        a[column]=[x/value for x in a[column]]
        for i in range(len(a)):
            if i!=column:
                factor=a[i][column]
                a[i]=[x-factor*y for x,y in zip(a[i],a[column])]
    return [row[-1] for row in a]


def three_node(zfault,zother,shunt_y,zsource):
    # Fault node, centre, source terminal. Unit current at the fault node.
    a,b,s=1/zfault,1/zother,1/zsource
    matrix=[[a,-a,0],[-a,a+b+shunt_y,-b],[0,-b,b+s]]
    v=solve(matrix,[1,0,0])
    return v[0],v[2]/zsource


def nodal_fault(c,side,lossless=False,ratio=1.,rh=0.,rl=0.):
    z=complex(c['r1'],c['x1'])/2
    zs=.1*complex(.1,1)/math.sqrt(1.01)
    g=0. if lossless else c['pfe']/(1000*c['sn'])
    excitation=0. if lossless else c['curmg']/100
    y=complex(g,-math.sqrt(excitation*excitation-g*g))
    # Derive prefault by KCL with fixed slack-terminal voltage, independent of
    # the runtime's closed-form Thevenin reduction.
    voltages=solve([[1/z,-1/z],[-1/z,2/z+y]],[0,1/z])
    vf=voltages[0]
    zp,_=three_node(z,z,y,zs)
    rn_h,rn_l=3*rh/(c['hv']**2/c['sn']),3*rl/(c['lv']**2/c['sn'])
    transfer=0j
    if c['low']=='YN':
        total=complex(c['r0'],c['x0'])
        if c['family']=='physical_delta':
            h,l=complex(.0015,.35*c['x1']),complex(.00255,.65*c['x1'])
            t=c['delta_impedance_scale']*complex(.0009,.18)
        else:
            h,l,t=.9*total,.1*total,complex(0,c['mag_ratio']*abs(total))
        h+=rn_h;l+=rn_l
        zf,zo=(h,l) if side=='HV' else (l,h)
        z0,transfer=three_node(zf,zo,1/t,ratio*zs)
    else:
        z0=complex(c['r0'],c['x0'])+rn_h
    i0=vf/(2*zp+z0)
    other='LV' if side=='HV' else 'HV'
    currents={side:abs(i0)*c['sn']/(math.sqrt(3)*(c['hv'] if side=='HV' else c['lv'])),
        other:abs(i0*transfer)*c['sn']/(math.sqrt(3)*(c['hv'] if other=='HV' else c['lv']))}
    return dict(three_phase_ka=abs(vf/zp)*c['sn']/(math.sqrt(3)*(c['hv'] if side=='HV' else c['lv'])),
        earth_fault_ka=3*currents[side],hv_I0_ka=currents['HV'],lv_I0_ka=currents['LV'])


class Node(fixture.Node):
    def __init__(self,*args):
        super().__init__(*args)
        if self.cls=='ComLdf': self.values.update(errlf=1.,allowedBusErrMv=1.,allowedBusErrLv=.01,erreq=.1)
        if self.cls=='ComShc': self.values.update(iopt_mde=0,iopt_allbus=0,iopt_shc='3psc',Rf=0.,Xf=0.,shcobj=None,iopt_cur=0)

    def CreateObject(self,cls,label):
        self.w.creates+=1
        return Node(self.w,self,cls,label)

    def GetAttributeDescription(self,key):
        if key in ('errlf','allowedBusErrMv','allowedBusErrLv'):
            level={'errlf':'HV','allowedBusErrMv':'MV','allowedBusErrLv':'LV'}[key]
            if not self.w.metadata_ok and level=='MV': return 'Unverified field'
            return 'Max. acceptable load flow error: Bus Equations ('+level+')'
        if key=='erreq':return 'Model Equations'
        return super().GetAttributeDescription(key)

    def GetAttributeUnit(self,key):
        if key in ('errlf','allowedBusErrMv','allowedBusErrLv'):return 'kVA'
        if key=='erreq':return '%'
        if key in ('Rf','Xf'):return 'Ohm'
        return super().GetAttributeUnit(key)

    def Execute(self):
        assert self.w.case is not self.w.original_case and self.w.grids!=[self.w.original_grid]
        if self.w.fail_execute:return 1
        grid=self.w.grids[0]
        tr=grid.GetContents('*.ElmTr2',1)[0]
        sources=[o for o in grid.GetContents('*.ElmXnet',1) if not o.values['outserv']]
        assert len(sources)==1
        source=sources[0]
        source_bus=source.values['bus1'].parent
        if self.cls=='ComLdf':
            for key in ('errlf','allowedBusErrMv','allowedBusErrLv'):assert self.values[key]<=.001000001
            if tr.values['outserv']:
                source_bus.values['m:u']=source.values['usetp']
                return 0
            typ=tr.values['typ_id'].values
            c=dict(sn=typ['strn'],hv=typ['utrn_h'],lv=typ['utrn_l'],r1=typ['r1pu'],x1=typ['x1pu'],pfe=typ['pfe'],curmg=typ['curmg'])
            side='HV' if tr.values['bushv'].parent is source_bus else 'LV'
            values=fixture.nodal_solution(c,side,0.)
            for side,port in (('HV','bushv'),('LV','buslv')):
                tr.values[port].parent.values['m:u']=values[side+'_u_pu']
                for channel,suffix in (('P','p_mw'),('Q','q_mvar'),('I','i_ka')):
                    tr.values['m:'+channel+':'+port]=values[side+'_'+suffix]
            return 0
        fault_bus=self.values['shcobj']
        if tr.values['outserv']:
            voltage=1. if self.w.ignore_source_voltage else source.values['usetp']
            fault_bus.values['m:Ikss']=voltage*source.values['snss']/(math.sqrt(3)*source_bus.values['uknom'])
            return 0
        typ=tr.values['typ_id'].values
        c=dict(sn=typ['strn'],hv=typ['utrn_h'],lv=typ['utrn_l'],r1=typ['r1pu'],x1=typ['x1pu'],
            r0=typ['r0pu'],x0=typ['x0pu'],pfe=typ['pfe'],curmg=typ['curmg'],mag_ratio=typ['zx0hl_n'],
            high=typ['tr2cn_h'],low=typ['tr2cn_l'],family='physical_delta' if typ['iIntDelta'] else 'YNyn')
        if typ['iIntDelta']:
            total=abs(complex(typ['r0pu'],typ['x0pu']))
            # Recover delta impedance scale from native magnitude/R-X inputs,
            # not the runtime's control label.
            c['delta_impedance_scale']=typ['zx0hl_n']*total/abs(complex(.0009,.18))
        side='HV' if tr.values['bushv'].parent is fault_bus else 'LV'
        values=nodal_fault(c,side,False,source.values['x0tx1'],tr.values['re0tr_h'],tr.values['re0tr_l'])
        if typ['pfe'] and self.w.lossy_bias:
            values={k:v*1.02 for k,v in values.items()}
        fault_bus.values['m:Ikss']=values['three_phase_ka' if self.values['iopt_shc']=='3psc' else 'earth_fault_ka']
        tr.values['m:I0:bushv']=values['hv_I0_ka'];tr.values['m:I0:buslv']=values['lv_I0_ka']
        return 0


def world():
    with patch.object(fixture,'Node',Node):w=fixture.World()
    w.metadata_ok=True;w.lossy_bias=w.ignore_source_voltage=False
    return w


class LossyFaultTest(unittest.TestCase):
    def execute(self,w):
        with patch.object(probe.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')):
            return probe.run(w,lambda _:None)

    def test_reference_against_independent_nodal_network(self):
        declared=probe.plan.make_plan('.')
        for c in declared['controls']:
            for side in ('HV','LV') if c['low']=='YN' else ('HV',):
                for lossless,ratio,rh,rl in ((True,1.,0.,0.),(False,1.,0.,0.),(False,4.,0.,0.),
                    (False,1.,.1*c['hv']**2/c['sn'] if side=='HV' else 0.,.1*c['lv']**2/c['sn'] if side=='LV' else 0.)):
                    a,_=probe.analytical.reference(c,side,lossless,ratio,rh,rl)
                    b=nodal_fault(c,side,lossless,ratio,rh,rl)
                    for key in a:self.assertTrue(math.isclose(a[key],b[key],rel_tol=1e-11,abs_tol=1e-11),key)

    def test_frozen_plan_and_differential_conditioning(self):
        p=probe.plan.make_plan('.')
        self.assertEqual(p,json.loads(probe.Path('lossy_fault_validation_plan.json').read_text()))
        self.assertEqual(len(p['controls']),26)
        for c in p['controls']:
            for side in ('HV','LV') if c['low']=='YN' else ('HV',):
                a,_=probe.analytical.reference(c,side,True);b,_=probe.analytical.reference(c,side,False)
                for key in ('three_phase_ka','earth_fault_ka'):self.assertGreater(abs(a[key]-b[key]),1e-6)

    def test_full_batch_preserves_originals_and_cleans(self):
        r=self.execute(world())
        self.assertTrue(r['success'],r.get('error'))
        self.assertTrue(r['diagnostic_completed'] and r['validation_passed'])
        self.assertEqual(r['calculation_executions'],1008)
        self.assertEqual(r['actual_counts'],r['plan']['planned_counts'])
        self.assertEqual(r['solver_accuracy_guard_checks'],1008)
        self.assertEqual(r['existing_before'],r['existing_after'])
        self.assertTrue(r['cleanup_ok'])
        self.assertEqual(r['remaining_objects'],[])
        self.assertFalse(r['creator_support_changed'] or r['defaults_changed'])
        json.dumps(r,allow_nan=False)

    def test_lossy_mismatches_remain_unvalidated_but_measurements_complete(self):
        w=world();w.lossy_bias=True
        r=self.execute(w)
        self.assertTrue(r['success'],r.get('error'))
        self.assertTrue(r['diagnostic_completed'])
        self.assertFalse(r['validation_passed'])
        self.assertTrue(any(not row['reference_passed'] for c in r['cases'] for row in c['rows']))
        self.assertTrue(r['cleanup_ok'])

    def test_initial_voltage_functional_gate_stops_unknown_method_behavior(self):
        w=world();w.ignore_source_voltage=True
        r=self.execute(w)
        self.assertFalse(r['success'] or r['diagnostic_completed'])
        self.assertIn('initial-voltage control failed',r['error'])
        self.assertTrue(r['cleanup_ok'])

    def test_missing_accuracy_metadata_stops_before_calculation(self):
        w=world();w.metadata_ok=False
        r=self.execute(w)
        self.assertFalse(r['success'])
        self.assertEqual(r['calculation_executions'],0)
        self.assertTrue(r['cleanup_ok'])

    def test_native_failure_stops_and_cleans(self):
        w=world();w.fail_execute=True
        r=self.execute(w)
        self.assertFalse(r['success'])
        self.assertEqual(r['calculation_executions'],1)
        self.assertTrue(r['cleanup_ok'])

    def test_grid_delete_failure_retains_referenced_type(self):
        w=world();w.fail_execute=True;w.fail_grid_delete=True
        r=self.execute(w)
        self.assertFalse(r['success'] or r['cleanup_ok'])
        self.assertTrue(any(p.endswith('.TypTr2') for p in r['remaining_objects']))

    def test_gate_requires_exact_final_json(self):
        c=probe.load_gate()
        self.assertEqual(c['actual_counts']['types'],78)
        original=probe.Path.read_bytes
        def altered(p):return original(p)+b' ' if p.name==probe.GATE_FILE else original(p)
        with patch.object(probe.Path,'read_bytes',altered):
            with self.assertRaisesRegex(RuntimeError,'hash mismatch'):probe.load_gate()


if __name__=='__main__':unittest.main()
