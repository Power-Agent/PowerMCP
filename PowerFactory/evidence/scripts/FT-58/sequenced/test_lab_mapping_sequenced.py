"""Offline safety/sequence tests. Never select this file in ComPython."""
import json
import math
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'seed'))
import test_lab_lossy_fault_response_check as fixture
import lab_mapping_sequenced as probe


class Table:
    def __init__(self):self.values=dict(itrmt=0,satcur=[],satflux=[]);self.errors=[];self.events=[];self.clamp=False;self.final_error=False
    def GetAttribute(self,key):return self.values[key]
    def SetAttribute(self,key,value):
        self.events.append(('set',key,self.values['itrmt']))
        self.values[key]=list(value) if isinstance(value,list) else value
        if self.clamp and key=='satflux':self.values[key]=[0.,1.,1.]
        return 0
    def WriteChangesToDb(self):
        self.events.append(('commit',self.values['itrmt']))
        if self.values['itrmt']==3:
            a,f=self.values['satcur'],self.values['satflux']
            if len(a)<3 or len(a)!=len(f):self.errors.append('Native minimum points error')
            elif any(y<=x for values in (a,f) for x,y in zip(values,values[1:])):self.errors.append('Native increasing-order error')
            if self.final_error:self.errors.append('Native conversion rejected despite return None')
        return None


class SequenceTest(unittest.TestCase):
    def guard(self,typ):
        def check(_):
            if typ.errors:raise RuntimeError('new native errors')
        return check

    def test_old_sequence_emits_errors_even_when_native_return_is_success(self):
        t=Table()
        for key,value in dict(itrmt=3,satcur=[0.,1.,2.],satflux=[0.,1.,2.]).items():
            self.assertEqual(t.SetAttribute(key,value),0);self.assertIsNone(t.WriteChangesToDb())
        self.assertEqual(len(t.errors),2)

    def test_corrected_sequence_commits_pair_before_mode(self):
        t=Table();audit=[]
        probe.table_write(t,[0.,1.,2.],[0.,1.1,1.3],audit,self.guard(t))
        self.assertEqual(t.errors,[])
        self.assertEqual([x for x in t.events if x[0]=='commit'],[('commit',0),('commit',3)])
        self.assertTrue(all(x[2]==0 for x in t.events if x[0]=='set'))

    def test_invalid_nonfinite_nonmonotone_mismatched_tables_no_writes(self):
        for a,f in (([0.,1.],[0.,1.]),([0.,1.,1.],[0.,1.,2.]),([0.,1.,2.],[0.,1.,math.inf]),([0.,1.,2.],[0.,1.,2.,3.])):
            t=Table()
            with self.assertRaises(RuntimeError):probe.table_write(t,a,f,[],self.guard(t))
            self.assertEqual(t.events,[])

    def test_clamped_pair_never_enables_mode(self):
        t=Table();t.clamp=True
        with self.assertRaisesRegex(RuntimeError,'readback mismatch'):probe.table_write(t,[0.,1.,2.],[0.,1.,2.],[],self.guard(t))
        self.assertEqual(t.values['itrmt'],0)

    def test_silent_native_error_cannot_pass(self):
        t=Table();t.final_error=True
        with self.assertRaisesRegex(RuntimeError,'native errors'):probe.table_write(t,[0.,1.,2.],[0.,1.,2.],[],self.guard(t))

    def test_native_error_adapter_uses_explicit_category_and_never_clears(self):
        calls=[];category=object()
        class Output:
            def Flush(self):calls.append('flush')
            def GetContent(self,arg):
                self.assert_category=arg;calls.append(arg);return ['existing error']
        output=Output();app=types.SimpleNamespace(GetOutputWindow=lambda:output)
        fake=types.SimpleNamespace(OutputWindow=types.SimpleNamespace(MessageType=types.SimpleNamespace(Error=category)))
        with patch.dict(sys.modules,{'powerfactory':fake}):
            reader=probe.native_reader(app)
            self.assertEqual(reader(),['existing error'])
        self.assertEqual(calls,['flush',category])

    def test_native_error_adapter_rejects_unknown_return_shape(self):
        category=object()
        output=types.SimpleNamespace(Flush=lambda:None,GetContent=lambda _:None)
        app=types.SimpleNamespace(GetOutputWindow=lambda:output)
        fake=types.SimpleNamespace(OutputWindow=types.SimpleNamespace(MessageType=types.SimpleNamespace(Error=category)))
        with patch.dict(sys.modules,{'powerfactory':fake}):
            with self.assertRaisesRegex(RuntimeError,'unknown shape'):probe.native_reader(app)()

    def run_world(self,reader=None):
        w=fixture.world();w.PrintPlain=lambda _:None
        with patch.object(probe.seed.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')):
            return probe.run(w,lambda _:None,error_reader=(lambda:[]) if reader is None else reader)

    def test_full_170_mapping_workflow_cleanup_no_calculations(self):
        r=self.run_world()
        self.assertTrue(r['success'],r.get('error'))
        self.assertTrue(r['native_conversion_error_free'] and r['cleanup_ok'])
        self.assertFalse(r['validation_passed'] or r['calculations_run'] or r['defaults_changed'] or r['creator_support_changed'])
        self.assertEqual(len(r['mapping_rows']),170);self.assertEqual(r['remaining_objects'],[])
        self.assertEqual(r['existing_before'],r['existing_after'])
        json.dumps(r,allow_nan=False)

    def test_error_monitor_unavailable_stops_before_creating_types(self):
        def fail():raise RuntimeError('native API unavailable')
        r=self.run_world(fail)
        self.assertFalse(r['success']);self.assertEqual(r['mapping_rows'],[])
        self.assertTrue(r['cleanup_ok'])

    def test_preexisting_error_history_not_cleared_or_mistaken_for_new(self):
        r=self.run_world(lambda:['old unrelated error'])
        self.assertTrue(r['success'],r.get('error'));self.assertEqual(r['initial_native_error_count'],1)
        self.assertEqual(r['new_native_errors'],[])

    def test_new_native_error_stops_and_cleans(self):
        calls=[]
        def reader():
            calls.append(1)
            return [] if len(calls)<8 else ['new conversion error']
        r=self.run_world(reader)
        self.assertFalse(r['success'] or r['native_conversion_error_free'])
        self.assertTrue(r['cleanup_ok']);self.assertEqual(r['remaining_objects'],[])
        self.assertLess(len(r['mapping_rows']),170)

    def test_cleared_error_history_blocks_acceptance(self):
        calls=[]
        def reader():
            calls.append(1);return ['old error'] if len(calls)<8 else []
        r=self.run_world(reader)
        self.assertFalse(r['success'] or r['native_conversion_error_free'])
        self.assertTrue(r['cleanup_ok'])


if __name__=='__main__':unittest.main()
