import ast
import fnmatch
import json
import math
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock,patch
import lab_linear_transformer_plan as plan
import lab_table10_linear_block_check as probe


def physical_ohms(c,side,source_ratio=1.,rscale=1.,xscale=1.,rh=0.,rl=0.,fractions=(.9,.9)):
    voltage=c['hv'] if side=='HV' else c['lv']
    zb=voltage**2/c['sn']
    zs=voltage**2/(10*c['sn'])*complex(.1,1)/math.sqrt(1.01)
    z1=zs+complex(c['r1'],c['x1'])*zb
    zero=complex(c['r0']*rscale,c['x0']*xscale)*zb
    other='LV' if side=='HV' else 'HV'
    if c['high']==c['low']=='YN':
        h=complex(zero.real*fractions[0],zero.imag*fractions[1])+3*rh*(voltage/c['hv'])**2
        l=zero-complex(zero.real*fractions[0],zero.imag*fractions[1])+3*rl*(voltage/c['lv'])**2
        t=complex(0,c['mag_ratio']*abs(zero))
        path=(l if side=='HV' else h)+source_ratio*zs
        middle=1/(1/t+1/path)
        fault=voltage/math.sqrt(3)/(2*z1+(h if side=='HV' else l)+middle)
        transferred=fault*middle/path*voltage/(c['lv'] if other=='LV' else c['hv'])
    else:
        fault=voltage/math.sqrt(3)/(2*z1+zero+3*(rh if side=='HV' else rl))
        transferred=0j
    currents={side:abs(fault),other:abs(transferred)}
    return dict(three_phase_ka=voltage/math.sqrt(3)/abs(z1),earth_fault_ka=3*abs(fault),hv_I0_ka=currents['HV'],lv_I0_ka=currents['LV'])


class Node:
    def __init__(self,w,parent,cls,label):
        self.w,self.parent,self.cls,self.label=w,parent,cls,label
        self.values={}
        self.deleted=False
        w.objects.append(self)
        if cls=='TypTr2':
            self.values=dict.fromkeys(probe.TYPE_FIELDS,0.)
            self.values.update(iIntDelta=0,itrdr0=.9,itrdl0=.9,zx0hl_n=100.,rtox0_n=0.,nntap0=0)
        if cls=='ElmXnet': self.values.update(c=1.,outserv=1)
        if cls=='ElmTr2': self.values['outserv']=1
    def __setattr__(self,key,value):
        if key in ('w','parent','cls','label','values','deleted') or 'values' not in self.__dict__:
            object.__setattr__(self,key,value)
        else: self.SetAttribute(key,value)
    def GetFullName(self):
        return r'\<user>.IntUser\test.IntPrj' if self.cls=='IntPrj' else self.parent.GetFullName()+'\\'+self.label+'.'+self.cls
    def GetClassName(self): return self.cls
    def GetParent(self): return self.parent
    def GetContents(self,pattern,recursive=0):
        return [o for o in self.w.objects if not o.deleted and o is not self and fnmatch.fnmatch(o.label+'.'+o.cls,pattern)
            and (o.GetFullName().startswith(self.GetFullName()+'\\') if recursive else o.parent is self)]
    def CreateObject(self,cls,label):
        self.w.creates+=1
        return Node(self.w,self,cls,label)
    def GetAttribute(self,key):
        if key=='loc_name': return self.label
        if key=='ur0tr': return 100*self.values['r0pu']
        if key=='uk0tr': return 100*math.hypot(self.values['r0pu'],self.values['x0pu'])
        if key in ('itrdr0_lv','itrdl0_lv'): return 1-self.values[key[:-3]]
        return self.values[key]
    def SetAttribute(self,key,value):
        if self is self.w.source_type:
            raise AssertionError('Attempted original type write')
        self.values[key]=value
        if self.cls=='TypTr2' and key in ('r1pu','x1pu'):
            self.values['pcutr']=self.values['r1pu']*self.values['strn']*1000
            self.values['uktr']=100*math.hypot(self.values['r1pu'],self.values['x1pu'])
        if key in ('bushv','buslv','bus1') and value is not None:
            value.values['obj_id']=self
        return 0
    def WriteChangesToDb(self): return None
    def GetAttributeDescription(self,key):
        if key=='c': return 'c-factor'
        raise AttributeError(key)
    def GetAttributeUnit(self,key):
        if key in ('r1pu','x1pu','r0pu','x0pu','m:u'): return 'p.u.'
        if key.startswith(('re0tr','xe0tr')): return 'Ohm'
        if key=='uknom': return 'kV'
        if key=='snss': return 'MVA'
        if key.startswith('m:I'): return 'kA'
        return ' '
    def Activate(self):
        if self.cls=='IntCase':
            self.w.case=self
            self.w.grids=[self.w.original_grid] if self is self.w.original_case else []
            self.w.scenario=self.w.original_scenario if self is self.w.original_case else None
        elif self.cls=='ElmNet': self.w.grids.append(self)
        return 0
    def Deactivate(self):
        self.w.grids.remove(self)
        return 0
    def Delete(self):
        if self is self.w.source_type: raise AssertionError('Original deletion')
        if self.w.fail_delete and self.cls=='TypTr2': return 1
        for obj in [self]+self.GetContents('*',1): object.__setattr__(obj,'deleted',True)
        return 0
    def Execute(self):
        assert self.w.case is not self.w.original_case
        if self.w.fail_execute: return 1
        if self.cls=='ComLdf':
            for bus in self.w.grids[0].GetContents('*.ElmTerm',1): bus.values['m:u']=1.
            return 0
        grid=self.w.grids[0]
        supplies=[s for s in grid.GetContents('*.ElmXnet',1) if s.values['outserv']==0]
        assert len(supplies)==1
        supply=supplies[0]
        bus=self.values['shcobj']
        kv=bus.values['uknom']
        transformers=[t for t in grid.GetContents('*.ElmTr2',1) if t.values['outserv']==0]
        assert len(transformers)<=1
        ratio=supply.values['x0tx1']
        if not transformers:
            bus.values['m:Ikss']=supply.values['snss']/(math.sqrt(3)*kv)*(1 if self.values['iopt_shc']=='3psc' else 3/(2+ratio))
            return 0
        tr=transformers[0]
        typ=tr.values['typ_id']
        a=typ.values
        c=dict(sn=a['strn'],hv=a['utrn_h'],lv=a['utrn_l'],high=a['tr2cn_h'],low=a['tr2cn_l'],
            r1=a['r1pu'],x1=a['x1pu'],r0=a['r0pu'],x0=a['x0pu'],mag_ratio=a['zx0hl_n'])
        side='HV' if tr.values['bushv'].parent is bus else 'LV'
        predicted=physical_ohms(c,side,ratio,rh=tr.values['re0tr_h'],rl=tr.values['re0tr_l'])
        # Deliberately mismatch the unvalidated Yzn hypothesis while preserving invariants.
        if c['low']=='ZN':
            predicted['earth_fault_ka']*=1.02
            predicted['lv_I0_ka']*=1.02
        bus.values['m:Ikss']=predicted['three_phase_ka' if self.values['iopt_shc']=='3psc' else 'earth_fault_ka']
        tr.values['m:I0:bushv']=predicted['hv_I0_ka']
        tr.values['m:I0:buslv']=predicted['lv_I0_ka']
        return 0


class World:
    def __init__(self):
        self.objects,self.creates,self.fail_delete,self.fail_execute=[],0,False,False
        self.source_type=None
        self.project=Node(self,None,'IntPrj','test')
        self.net=Node(self,self.project,'IntPrjfolder','Network Data')
        self.study=Node(self,self.project,'IntPrjfolder','Study Cases')
        self.original_case=Node(self,self.study,'IntCase','Case 1')
        self.original_grid=Node(self,self.net,'ElmNet','Original')
        self.original_grid.values['frnom']=50.
        self.original_scenario=Node(self,self.project,'IntScenario','N')
        self.case,self.grids,self.scenario=self.original_case,[self.original_grid],self.original_scenario
        folder=self.project
        for label in ('Library','Equipment Type Library','Transformer Types'):
            folder=Node(self,folder,'IntPrjfolder',label)
        self.source_type=Node(self,folder,'TypTr2','EvEMTBench Test Type 110-20')
        template=Node(self,self.case,'ComShc',probe.engine.METHOD_TEMPLATE)
        template.values['iopt_mde']=3
    def GetActiveProject(self): return self.project
    def GetActiveStudyCase(self): return self.case
    def GetActiveScenario(self): return self.scenario
    def GetProjectFolder(self,kind): return {'netdat':self.net,'study':self.study}[kind]
    def GetCalcRelevantObjects(self,pattern): return list(self.grids)


class LinearBatchTest(unittest.TestCase):
    def test_pinned_source_literal_parser_does_not_execute_calls(self):
        tables,source=plan.source_tables('.')
        self.assertEqual(source['blob'],plan.SOURCE_BLOB)
        self.assertEqual(len(tables['generate_block_trafos']),18)
        with self.assertRaises(ValueError): plan.numeric(ast.parse("__import__('os').system('never')",mode='eval').body)

    def test_complete_plan_and_boundary_classification(self):
        mapping,faults,_=plan.profiles('.')
        self.assertEqual((len(mapping),len(faults)),(306,34))
        self.assertEqual(len({c['id'] for c in mapping}),306)
        self.assertEqual(plan.block_rule(40,110)[1],6.3)
        self.assertEqual(plan.block_rule(40.000001,110)[1],10.5)
        self.assertEqual(plan.block_rule(200,345)[1],10.5)
        self.assertEqual(plan.block_rule(200.000001,345)[1],21.)
        self.assertEqual(plan.block_rule(800,345)[1],21.)
        self.assertEqual(plan.block_rule(800.000001,345)[1],27.)
        self.assertEqual(plan.ynd345_rule(50)[1],(1.,3.))
        self.assertEqual(plan.ynd345_rule(50.000001)[1],(1.8,2.))
        self.assertEqual(plan.ynd345_rule(350)[0],3)
        self.assertEqual(plan.ynd345_rule(350.000001)[0],5)
        for sn,hv in ((40,345),(800,110)):
            with self.assertRaises(ValueError): plan.block_rule(sn,hv)

    def test_references_against_independent_physical_ohms(self):
        _,cases,_=plan.profiles('.')
        for c in cases:
            for side in ('HV','LV'):
                for args in ((1.,1.,1.,0.,0.),(4.,1.,1.,0.,0.),(1.,1.,1.,.1*c['hv']**2/c['sn'],0.)):
                    a=probe.reference(c,side,*args)
                    b=physical_ohms(c,side,*args)
                    for key in a: self.assertTrue(math.isclose(a[key],b[key],rel_tol=1e-12,abs_tol=1e-12))

    def run_world(self,w):
        with patch.object(probe,'PROJECT',w.project.GetFullName()): return probe.run(w,lambda _:None)

    def test_full_batch_isolated_and_original_state_preserved(self):
        result=self.run_world(World())
        self.assertTrue(result['success'],result.get('error'))
        self.assertTrue(result['restored'] and result['cleanup_ok'])
        self.assertEqual(result['remaining_objects'],[])
        self.assertEqual(result['existing_before'],result['existing_after'])
        self.assertEqual((len(result['mapping_rows']),len(result['fault_cases']),result['calculation_executions']),(306,34,1112))
        exploratory=[c for c in result['fault_cases'] if c['reference_classification'].startswith('exploratory')]
        self.assertEqual(len(exploratory),2)
        self.assertTrue(all(not c['reference_validated'] for c in exploratory))
        self.assertTrue(all(not r['reference_matches'] for c in exploratory for r in c['rows']))
        self.assertFalse(result['creator_support_changed'] or result['defaults_changed'])
        json.dumps(result,allow_nan=False)

    def test_calculation_failure_stops_and_cleans(self):
        w=World()
        w.fail_execute=True
        result=self.run_world(w)
        self.assertFalse(result['success'])
        self.assertTrue(result['cleanup_ok'])
        self.assertEqual(result['existing_before'],result['existing_after'])
        self.assertEqual(result['calculation_executions'],1)

    def test_failed_mapping_cleanup_is_visible_no_calculation(self):
        w=World()
        w.fail_delete=True
        result=self.run_world(w)
        self.assertFalse(result['success'] or result['cleanup_ok'])
        self.assertEqual(result['calculation_executions'],0)
        self.assertTrue(result['remaining_objects'])

    def test_wrong_context_stops_before_creating(self):
        app=Mock()
        app.GetActiveProject.return_value=None
        app.GetActiveStudyCase.return_value=None
        result=probe.run(app,lambda _:None)
        self.assertFalse(result['success'])
        app.GetProjectFolder.assert_not_called()

    def test_restoration_failure_keeps_owned_objects_for_review(self):
        w=World()
        original=Node.Activate
        def bad_restore(obj):
            code=original(obj)
            if obj is w.original_case: w.grids=[]
            return code
        with patch.object(Node,'Activate',bad_restore): result=self.run_world(w)
        self.assertFalse(result['success'] or result['restored'] or result['cleanup_ok'])
        self.assertTrue(result['remaining_objects'])

    def test_surviving_grid_preserves_referenced_types(self):
        w=World()
        original=Node.Delete
        def cannot_delete(obj):
            if obj.cls=='ElmNet' and obj is not w.original_grid: return 1
            return original(obj)
        with patch.object(Node,'Delete',cannot_delete): result=self.run_world(w)
        self.assertFalse(result['success'] or result['cleanup_ok'])
        self.assertEqual(len([p for p in result['remaining_objects'] if p.endswith('.TypTr2')]),34)
        self.assertIn('Retain type referenced',' '.join(result['cleanup_errors']))

    def test_unexpected_ynyn_distribution_stops_before_faults(self):
        w=World()
        original=Node.CreateObject
        def unexpected(obj,cls,label):
            node=original(obj,cls,label)
            if cls=='TypTr2': node.values['itrdr0']=.5
            return node
        with patch.object(Node,'CreateObject',unexpected): result=self.run_world(w)
        self.assertFalse(result['success'])
        self.assertEqual(result['calculation_executions'],0)
        self.assertIn('predeclared fresh 0.9',result['error'])
        self.assertTrue(result['cleanup_ok'])

    def test_nonfinite_serialization_preserves_last_valid_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'result.json'
            path.write_text('{"success":false}',encoding='utf-8')
            with self.assertRaises(ValueError):
                probe.write_checkpoint(path,{'invalid':float('nan')})
            self.assertEqual(json.loads(path.read_text()),{'success':False})
            probe.write_checkpoint(path,{'success':True})
            self.assertEqual(json.loads(path.read_text()),{'success':True})


if __name__=='__main__': unittest.main()
