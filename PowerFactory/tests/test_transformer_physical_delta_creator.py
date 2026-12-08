"""Diagnostic physical-delta creator candidate: fake engine, not Lab integration."""
import cmath
import json
import math
import unittest
from pathlib import Path
from unittest.mock import patch

import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
import test_transformer_ynyn_creator as author_fixtures


class PhysicalDeltaCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)

    def setUp(self):
        author_fixtures.YnynCreatorTest.setUp(self)
        fields = {k+s:0. for s in ('hls','hlo','lho') for k in ('r0pu_','x0pu_')}
        p = patch.dict(fixtures.DEFAULTS, {'TypTr2':dict(fixtures.DEFAULTS['TypTr2'],**fields)})
        p.start()
        self.addCleanup(p.stop)
        base_set, base_get = fixtures.FakeObject.__setattr__, fixtures.FakeObject.GetAttribute
        def assigned(obj,key,value):
            a = obj.__dict__.get('attributes')
            was_off = a is not None and obj.class_name=='TypTr2' and a.get('iIntDelta')==0
            base_set(obj,key,value)
            if was_off and key=='iIntDelta' and a['iIntDelta']==1:
                z = complex(a['r0pu'],a['x0pu'])
                h = complex(z.real*a['itrdr0'],z.imag*a['itrdl0'])
                l = z-h
                t = abs(z)*a['zx0hl_n']*complex(a['rtox0_n'],1)/abs(complex(a['rtox0_n'],1))
                for s,v in zip(('hls','hlo','lho'),(h+l-l*l/(l+t),h+t,l+t)):
                    a['r0pu_'+s],a['x0pu_'+s] = v.real,v.imag
        def derived(obj,key):
            a = obj.__dict__.get('attributes',{})
            if obj.class_name=='TypTr2' and a.get('iIntDelta')==1 and key in ('r0pu','x0pu','ur0tr','uk0tr'):
                v1,v2,v3 = (complex(a['r0pu_'+s],a['x0pu_'+s]) for s in ('hls','hlo','lho'))
                z = v2+v3-2*cmath.sqrt(v3*(v2-v1))
                return {'r0pu':z.real,'x0pu':z.imag,'ur0tr':100*z.real,'uk0tr':100*abs(z)}[key]
            return base_get(obj,key)
        for p in (patch.object(fixtures.FakeObject,'__setattr__',assigned),
                  patch.object(fixtures.FakeObject,'GetAttribute',derived),
                  patch.object(fixtures.FakeObject,'GetAttributeUnit',return_value='p.u.',create=True)):
            p.start()
            self.addCleanup(p.stop)

    def options(self, control='C3D1', hz=50., **changes):
        return dict(dict(voltage_class='380/110',rated_power_mva=100.,nominal_frequency_hz=hz,
            vector_group='YNyn',clock_number=0,seed=42,out_of_service=True,
            zero_sequence_model='ynyn_physical_delta_equivalent',physical_delta_control=control),**changes)

    def test_all_eight_plans_match_ft53_mapping_and_create_readback(self):
        data = json.loads((Path(__file__).resolve().parents[1]/'evidence/FT-53_physical_delta_mapping_lab_pc.json').read_text(encoding='utf-8'))
        for control,limb,scale in (('C3D1',3,1),('C3D4',3,4),('C5D1',5,1),('C5D4',5,4)):
            for hz in (50.,60.):
                folder,grid,hv,lv,app = self.network(380.,110.)
                grid.SetAttribute('frnom',hz)
                preview = self.call(app,**self.options(control,hz))
                self.assertTrue(preview['success'],preview)
                self.assertFalse(preview['applied'])
                zero = preview['item']['zero_sequence']
                self.assertTrue(zero['physical_internal_delta'])
                self.assertIn('FT-54',zero['validation'])
                row = next(r for r in data['mapping']['rows'] if (r['control']['limbs'],r['control']['frequency_hz'],r['control']['delta_impedance_scale'])==(limb,hz,scale))
                for field,value in dict(zero['type_attributes'],**zero['derived_type_attributes']).items():
                    if field in row['retained'] and isinstance(value,(int,float)):
                        self.assertTrue(math.isclose(value,row['retained'][field],rel_tol=1e-5,abs_tol=1e-7),field)
                result = self.call(app,confirmation=preview['confirmation_required'],**self.options(control,hz))
                self.assertTrue(result['success'],result)
                typ = self.transformer_types(folder)[0]
                for field,value in dict(zero['type_attributes'],**zero['derived_type_attributes']).items():
                    self.assertAlmostEqual(typ.GetAttribute(field),value)
                self.assertEqual(grid['ElmTr2'][0].GetAttribute('outserv'),1)
                self.assertEqual(result['retained_element_attributes']['cgnd_l'],0)

    def test_defaults_and_author_mode_unchanged(self):
        agent = agent_module.DIgSILENTAgent
        args = ('380/110',100.,50.,'YNyn',0,'Type',42)
        a = agent._evemtbench_transformer_plan(*args)
        self.assertEqual(a,agent._evemtbench_transformer_plan(*args,physical_delta_control=None))
        self.assertNotIn('zero_sequence',a)
        author = agent._evemtbench_transformer_plan(*args,zero_sequence_model='ynyn_author_equivalent',r0_r1_ratio=1.,x0_x1_ratio=7.5)
        self.assertFalse(author['zero_sequence']['physical_internal_delta'])
        listing = agent.list_evemtbench_components('transformer')
        self.assertIsNone(listing['creation_parameters']['physical_delta_control']['default'])
        self.assertEqual(listing['creation_parameters']['zero_sequence_model']['default'],'unchanged')
        self.assertEqual(len(listing['restricted_ynyn_physical_delta_creation']['controls']),4)

    def test_invalid_requests_rejected_before_connection(self):
        args = self.options()
        args.update(transformer_name='T',type_name='Type',high_voltage_bus_name='HV',low_voltage_bus_name='LV')
        invalid = [dict(seed=43),dict(out_of_service=False),dict(rated_power_mva=160.),dict(vector_group='YNd'),
            dict(clock_number=11),dict(nominal_frequency_hz=55),dict(physical_delta_control=None),dict(physical_delta_control=True),
            dict(physical_delta_control=[]),dict(physical_delta_control='C3D2'),dict(r0_r1_ratio=1.),dict(x0_x1_ratio=1.),
            dict(saturation_model='native_polynomial'),dict(zero_sequence_model='unchanged'),dict(zero_sequence_model='ynyn_author_equivalent')]
        with patch.object(agent_module.DIgSILENTAgent,'_get_application') as connect:
            for change in invalid:
                result = agent_module.DIgSILENTAgent.create_evemtbench_transformer(**dict(args,**change))
                self.assertFalse(result['success'],(change,result))
            connect.assert_not_called()

    def test_confirmation_does_not_authorize_another_control(self):
        folder,grid,hv,lv,app = self.network(380.,110.)
        grid.SetAttribute('frnom',50.)
        preview = self.call(app,**self.options())
        result = self.call(app,confirmation=preview['confirmation_required'],**self.options('C3D4'))
        self.assertFalse(result['success'])
        self.assertEqual(self.transformer_types(folder),[])

    def test_wrong_units_and_native_defaults_roll_back(self):
        for bad_units in (True,False):
            folder,grid,hv,lv,app = self.network(380.,110.)
            grid.SetAttribute('frnom',50.)
            preview = self.call(app,**self.options())
            manager = (patch.object(fixtures.FakeObject,'GetAttributeUnit',return_value='Ohm') if bad_units
                else patch.dict(fixtures.DEFAULTS,{'TypTr2':dict(fixtures.DEFAULTS['TypTr2'],iIntDelta=1)}))
            with manager:
                result = self.call(app,confirmation=preview['confirmation_required'],**self.options())
            self.assertFalse(result['success'])
            self.assertTrue(result['rolled_back'],result)
            self.assertEqual(self.transformer_types(folder),[])

    def test_failed_measurement_or_grounding_rolls_back_owned_objects(self):
        for field in ('r0pu_hlo','cgnd_l'):
            folder,grid,hv,lv,app = self.network(380.,110.)
            grid.SetAttribute('frnom',50.)
            (grid if field=='cgnd_l' else folder).reject_attribute=field
            preview = self.call(app,**self.options())
            original = fixtures.FakeObject.GetAttribute
            def corrupted(obj,key):
                value = original(obj,key)
                return value+.01 if field=='r0pu_hlo' and key==field and obj.class_name=='TypTr2' else value
            with patch.object(fixtures.FakeObject,'GetAttribute',corrupted):
                result = self.call(app,confirmation=preview['confirmation_required'],**self.options())
            self.assertFalse(result['success'])
            self.assertTrue(result['rolled_back'],result)
            self.assertEqual(self.transformer_types(folder),[])
            self.assertEqual(grid['ElmTr2'],[])
            self.assertEqual(hv['StaCubic'],[])
            self.assertEqual(lv['StaCubic'],[])

    def test_surviving_element_preserves_its_type(self):
        folder,grid,hv,lv,app = self.network(380.,110.)
        grid.SetAttribute('frnom',50.)
        grid.reject_attribute='cgnd_l'
        preview = self.call(app,**self.options())
        create = fixtures.FakeObject.CreateObject
        def cannot_delete(parent,cls,label):
            obj = create(parent,cls,label)
            if cls=='ElmTr2':
                obj.delete_fails=True
            return obj
        with patch.object(fixtures.FakeObject,'CreateObject',cannot_delete):
            result = self.call(app,confirmation=preview['confirmation_required'],**self.options())
        self.assertFalse(result['success'])
        self.assertFalse(result['rolled_back'])
        self.assertIn('remaining_transformer',result)
        self.assertEqual(len(self.transformer_types(folder)),1)
