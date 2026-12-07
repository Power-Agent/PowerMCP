"""Run with ordinary Python, NEVER as a PowerFactory External Script."""
import json
import math
import unittest
from pathlib import Path
from unittest.mock import patch
import lab_lossy_linear_response_check as probe
import test_lab_table10_linear_block_check as fixture


def nodal_solution(c,side,loading):
    """Independent nodal iteration, not the runner's Thevenin reduction."""
    z=complex(c['r1'],c['x1'])/2
    g=c['pfe']/(1000*c['sn'])
    y=complex(g,-math.sqrt((c['curmg']/100)**2-g*g))
    s=complex(.95,math.sqrt(1-.95**2))*loading
    vm=vr=1+0j
    for _ in range(2000):
        old=vm,vr
        vm=(1/z+vr/z)/(2/z+y)
        vr=vm-z*(s/vr).conjugate()
        if max(abs(vm-old[0]),abs(vr-old[1]))<1e-14:
            break
    else:
        raise AssertionError('Nodal reference convergence')
    iff=(1-vm)/z
    ir=(vm-vr)/z
    powers={side:iff.conjugate()*c['sn'], 'LV' if side=='HV' else 'HV':-vr*ir.conjugate()*c['sn']}
    currents={side:iff, 'LV' if side=='HV' else 'HV':ir}
    voltages={side:1., 'LV' if side=='HV' else 'HV':abs(vr)}
    out={}
    for port in ('HV','LV'):
        kv=c['hv'] if port=='HV' else c['lv']
        out.update({port+'_u_pu':voltages[port],port+'_i_ka':abs(currents[port])*c['sn']/(math.sqrt(3)*kv),
                    port+'_p_mw':powers[port].real,port+'_q_mvar':powers[port].imag})
    out.update(p_loss_mw=sum(v.real for v in powers.values()),q_loss_mvar=sum(v.imag for v in powers.values()))
    return out


class Node(fixture.Node):
    def __init__(self,*args):
        super().__init__(*args)
        if self.cls=='TypTr2':
            for key in probe.TYPE_FIELDS:
                self.values.setdefault(key,0.)
        if self.cls=='ElmLod':
            self.values.update(bus1=None,typ_id=None,outserv=1,plini=0.,qlini=0.,scale0=1.)

    def CreateObject(self,cls,label):
        self.w.creates+=1
        return Node(self.w,self,cls,label)

    def SetAttribute(self,key,value):
        if self in getattr(self.w,'originals',()):
            raise AssertionError('Attempted original model write')
        return super().SetAttribute(key,value)

    def Delete(self):
        if self in self.w.originals:
            raise AssertionError('Attempted original deletion')
        if getattr(self.w,'fail_grid_delete',False) and self.cls=='ElmNet':
            return 1
        return super().Delete()

    def GetAttribute(self,key):
        if key.startswith(('uk0_','ur0_')):
            suffix=key.split('_',1)[1]
            r,x=self.values['r0pu_'+suffix],self.values['x0pu_'+suffix]
            return 100*(math.hypot(r,x) if key.startswith('uk') else r)
        return super().GetAttribute(key)

    def GetAttributeUnit(self,key):
        if self.w.bad_channel and key=='m:P:bushv':
            return 'kW'
        if key.startswith('m:P:') or key=='plini': return 'MW'
        if key.startswith('m:Q:') or key=='qlini': return 'Mvar'
        if key=='strn': return 'MVA'
        if key=='pfe': return 'kW'
        if key=='curmg': return '%'
        if key in ('utrn_h','utrn_l'): return 'kV'
        if key=='frnom': return 'Hz'
        return super().GetAttributeUnit(key)

    def Execute(self):
        assert self.w.case is not self.w.original_case
        assert self.w.grids!=[self.w.original_grid]
        assert self.w.scenario is None
        if self.w.fail_execute: return 1
        grid=self.w.grids[0]
        tr=grid.GetContents('*.ElmTr2',1)[0]
        typ=tr.values['typ_id'].values
        c=dict(sn=typ['strn'],hv=typ['utrn_h'],lv=typ['utrn_l'],r1=typ['r1pu'],x1=typ['x1pu'],pfe=typ['pfe'],curmg=typ['curmg'])
        sources=[o for o in grid.GetContents('*.ElmXnet',1) if not o.values['outserv']]
        assert len(sources)==1
        side='HV' if sources[0].values['bus1'].parent is tr.values['bushv'].parent else 'LV'
        loads=[o for o in grid.GetContents('*.ElmLod',1) if not o.values['outserv']]
        assert len(loads)<=1
        loading=0. if not loads else math.hypot(loads[0].values['plini'],loads[0].values['qlini'])/c['sn']
        answer=nodal_solution(c,side,loading)
        for port,buskey in (('HV','bushv'),('LV','buslv')):
            tr.values[buskey].parent.values['m:u']=answer[port+'_u_pu']
            for ch,suffix in (('I','i_ka'),('P','p_mw'),('Q','q_mvar')):
                tr.values['m:'+ch+':'+buskey]=answer[port+'_'+suffix]
        if self.w.mismatch: tr.values['m:P:bushv']+=.01
        for load in loads:
            load.values['m:P:bus1']=load.values['plini']
            load.values['m:Q:bus1']=load.values['qlini']
        return 0


class World(fixture.World):
    def __init__(self):
        with patch.object(fixture,'Node',Node):
            super().__init__()
        self.bad_channel=self.mismatch=False
        self.originals=tuple(self.objects)


class LossyLinearTest(unittest.TestCase):
    def run_world(self,w,**kwargs):
        captures=[]
        with patch.object(probe,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')):
            report=probe.run(w,lambda d:captures.append((d['phase'],d['calculation_executions'])))
        return report,captures

    def test_plan_frozen_and_coverage(self):
        p=probe.plan.profiles('.')
        self.assertEqual(p,json.loads(Path('lossy_linear_validation_plan.json').read_text()))
        self.assertEqual(len(p['controls']),78)
        self.assertEqual({c['family'] for c in p['controls']},{'YNyn','Block','physical_delta'})
        self.assertEqual(sum(c['family']=='physical_delta' for c in p['controls']),24)
        self.assertFalse(p['support_changed'] or p['defaults_changed'])

    def test_all_references_against_independent_nodal_solver(self):
        for c in probe.plan.profiles('.')['controls']:
            for side in ('HV','LV'):
                for loading in (0.,.25,.75):
                    predicted,details=probe.analytical.reference(c,side,loading)
                    nodal=nodal_solution(c,side,loading)
                    for key in predicted:
                        self.assertTrue(math.isclose(predicted[key],nodal[key],rel_tol=1e-8,abs_tol=1e-8),(c['id'],key))
                    self.assertGreater(details['iron_loss_mw'],0)
                    self.assertAlmostEqual(predicted['p_loss_mw'],details['iron_loss_mw']+details['copper_loss_mw'])

    def test_reference_rejects_bad_inputs(self):
        c=probe.plan.profiles('.')['controls'][0]
        for change in (dict(sn=0),dict(pfe=float('nan')),dict(curmg=0)):
            with self.assertRaises(ValueError): probe.analytical.reference(dict(c,**change),'HV',.25)
        with self.assertRaises(ValueError): probe.analytical.reference(c,'HV',1.)

    def test_full_workflow_preserves_originals_and_cleans(self):
        result,_=self.run_world(World())
        self.assertTrue(result['success'],result.get('error'))
        self.assertEqual(result['calculation_executions'],624)
        self.assertEqual(len(result['cases']),78)
        self.assertTrue(all(c['passed'] and len(c['rows'])==8 for c in result['cases']))
        self.assertEqual(result['existing_before'],result['existing_after'])
        self.assertTrue(result['cleanup_ok'])
        self.assertEqual(result['remaining_objects'],[])
        self.assertFalse(result['creator_support_changed'] or result['defaults_changed'])
        json.dumps(result,allow_nan=False)

    def test_calculation_failure_stops_and_cleans(self):
        w=World(); w.fail_execute=True
        r,_=self.run_world(w)
        self.assertFalse(r['success'])
        self.assertEqual(r['calculation_executions'],1)
        self.assertTrue(r['cleanup_ok'])
        self.assertEqual(r['existing_before'],r['existing_after'])

    def test_required_channel_wrong_unit_stops_and_captures(self):
        w=World(); w.bad_channel=True
        r,_=self.run_world(w)
        self.assertFalse(r['success'])
        self.assertIn('Required result channel',r['error'])
        self.assertEqual(r['calculation_executions'],1)
        self.assertTrue(r['cases'][0]['rows'][0]['channels'][-1].get('error'))
        self.assertTrue(r['cleanup_ok'])

    def test_reference_mismatch_not_fitted_away(self):
        w=World(); w.mismatch=True
        r,_=self.run_world(w)
        self.assertFalse(r['success'])
        self.assertIn('mismatch',r['error'])
        self.assertEqual(r['calculation_executions'],1)
        self.assertTrue(r['cleanup_ok'])

    def test_delete_failure_retains_owned_type_and_reports(self):
        w=World(); w.fail_execute=True; w.fail_delete=True
        r,_=self.run_world(w)
        self.assertFalse(r['success'] or r['cleanup_ok'])
        self.assertTrue(r['remaining_objects'])

    def test_wrong_project_stops_before_creating(self):
        w=World(); old=w.creates
        with patch.object(probe,'load_config',return_value=dict(project=r'\<user>.IntUser\test.IntPrj',study_case='Case 1')):
            result=probe.run(w,lambda _:None)
        self.assertFalse(result['success'])
        self.assertEqual(w.creates,old)
        self.assertEqual(result['calculation_executions'],0)

    def test_cached_helper_stops_before_creating(self):
        w=World(); old=w.creates
        with patch.object(probe.plan,'__file__','C:/other/lab_lossy_linear_plan.py'):
            r,_=self.run_world(w)
        self.assertIn('Cached helper',r['error'])
        self.assertEqual(w.creates,old)

    def test_grid_delete_failure_retains_referenced_type(self):
        w=World(); w.fail_execute=True; w.fail_grid_delete=True
        r,_=self.run_world(w)
        self.assertFalse(r['success'] or r['cleanup_ok'])
        self.assertTrue(any(p.endswith('.ElmNet') for p in r['remaining_objects']))
        self.assertTrue(any(p.endswith('.TypTr2') for p in r['remaining_objects']))
        self.assertTrue(any('referenced' in e for e in r['cleanup_errors']))

    def test_restoration_failure_retains_owned_objects(self):
        w=World(); w.fail_execute=True
        original=Node.Activate
        def activate(node):
            if node is w.original_case: return 1
            return original(node)
        with patch.object(Node,'Activate',activate):
            r,_=self.run_world(w)
        self.assertFalse(r['restored'] or r['cleanup_ok'] or r['success'])
        self.assertTrue(r['remaining_objects'])

    def test_checkpoint_exception_is_reported_and_cleans(self):
        w=World(); calls=[]
        def save(data):
            calls.append(data['phase'])
            if len(calls)==2: raise OSError('Injected checkpoint failure')
        with patch.object(probe,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')):
            r=probe.run(w,save)
        self.assertIn('checkpoint failure',r['error'])
        self.assertFalse(r['success'])
        self.assertTrue(r['cleanup_ok'])
        self.assertEqual(r['calculation_executions'],0)
        self.assertEqual(r['existing_before'],r['existing_after'])


if __name__=='__main__':
    unittest.main()
