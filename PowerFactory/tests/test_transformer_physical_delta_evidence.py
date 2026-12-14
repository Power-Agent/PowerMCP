"""FT-53 offline evidence reproduction; does not import or execute PowerFactory."""
import cmath
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence

E = Path(__file__).resolve().parents[1]/'evidence'


def load(name):
    return json.loads((E/name).read_text(encoding='utf-8'))


def pair(value):
    return complex(value['real'],value['imag'])


def ohmic_reference(c, side, ratio, rh, rl):
    """Independent physical-ohm reduction, not the Lab script's per-unit function."""
    voltage = 380. if side == 'HV' else 110.
    base = voltage**2/100.
    zs = voltage**2/1000.*complex(.1,1)/math.sqrt(1.01)
    z1 = zs+complex(.00405,math.sqrt(.15**2-.00405**2))*base
    branches = {'HV':pair(c['hv'])*base+3*rh*(voltage/380.)**2,
                'LV':pair(c['lv'])*base+3*rl*(voltage/110.)**2}
    other = 'LV' if side == 'HV' else 'HV'
    shunt = pair(c['tertiary'])*base
    path = branches[other]+ratio*zs
    middle = 1/(1/shunt+1/path)
    current = (voltage/math.sqrt(3))/(2*z1+branches[side]+middle)
    currents = {side:abs(current),other:abs(current*middle/path)*voltage/(380. if other == 'HV' else 110.)}
    return dict(three_phase_ka=voltage/math.sqrt(3)/abs(z1),earth_fault_ka=3*abs(current),
        hv_terminal_I0_ka=currents['HV'],lv_terminal_I0_ka=currents['LV'])


class PhysicalDeltaEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.mapping = load('FT-53_physical_delta_mapping_lab_pc.json')
        self.fault = load('FT-53_physical_delta_fault_lab_pc.json')

    def test_hashes_sanitization_and_support_limits(self):
        provenance = load('FT-53_provenance.json')
        self.assertIn('not an independent rerun',provenance['classification'])
        self.assertFalse(provenance['creator_support_changed'] or provenance['defaults_changed'])
        self.assertIn('Physical internal-delta creator support',provenance['unsupported'])
        self.assertEqual(len(provenance['archived_files']),9)
        for item in provenance['archived_files']:
            raw = evidence_path(item['path']).read_bytes().replace(b'\r\n',b'\n')
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'])
            assert_sanitized_evidence(self, raw)

    def test_runtime_reconstructions_are_not_original_script_submissions(self):
        records = [r for r in load('FT-53_provenance.json')['archived_files'] if 'runtime_sha256' in r]
        self.assertEqual(len(records),6)
        self.assertEqual(sum(r['reconstruction_hash_matches'] for r in records),5)
        for item in records:
            name = Path(item['path']).name
            expected = self.fault['launcher_sha256'] if name == 'lab_ynyn_physical_delta_fault_check.py' else self.fault['script_sha256'][name]
            self.assertEqual(item['runtime_sha256'],expected)
            self.assertNotIn('supplied_sha256',item)
            self.assertIn('not a separately supplied',item['source_kind'])
            self.assertEqual(item['reconstruction_hash_matches'],item['runtime_sha256']==item['reconstructed_sha256'])
            compile(evidence_path(item['path']).read_text(encoding='utf-8'),name,'exec')
        self.assertFalse(records[-1]['reconstruction_hash_matches'])

    def test_mapping_fault_input_hash_and_baseline_chain(self):
        record = next(i for i in load('FT-53_provenance.json')['archived_files'] if i['path']=='FT-53_physical_delta_mapping_lab_pc.json')
        self.assertEqual(self.fault['mapping_input_sha256'],record['supplied_sha256'])
        self.assertEqual(self.mapping['script_sha256'],self.fault['script_sha256'])
        self.assertEqual(self.mapping['control_definitions'],self.fault['control_definitions'])
        self.assertEqual(self.mapping['existing_equipment_after'],self.fault['existing_equipment_before'])
        for report in (self.mapping,self.fault):
            self.assertTrue(report['success'])
            self.assertFalse(report['creator_support_changed'])
            self.assertTrue(report['existing_recorded_fields_and_inventory_unchanged'])
            self.assertEqual(report['existing_equipment_before'],report['existing_equipment_after'])

    def test_eight_mapping_controls_measurements_and_recovered_branches(self):
        mapping = self.mapping['mapping']
        self.assertTrue(all(mapping[k] for k in ('success','existing_types_unchanged','type_inventory_unchanged','context_unchanged','cleanup_ok')))
        self.assertEqual(mapping['remaining_objects'],[])
        self.assertEqual(len(mapping['rows']),8)
        self.assertEqual({(c['limbs'],c['frequency_hz'],c['delta_impedance_scale']) for c in self.mapping['control_definitions']},
            {(l,h,s) for l in (3,5) for h in (50.,60.) for s in (1.,4.)})
        for c,row in zip(self.mapping['control_definitions'],mapping['rows']):
            self.assertTrue(c['internal_delta'] and row['passed'])
            h,l,t = (pair(c[k]) for k in ('hv','lv','tertiary'))
            x1 = math.sqrt(.15**2-.00405**2)
            self.assertAlmostEqual(abs(h-complex(.0015,.35*x1)),0.)
            self.assertAlmostEqual(abs(l-complex(.00255,.65*x1)),0.)
            self.assertAlmostEqual(abs(t-c['delta_impedance_scale']*complex(.0009,.18)),0.)
            measurements = dict(hls=h+l-l*l/(l+t),hlo=h+t,lho=l+t)
            retained = row['retained']
            self.assertEqual(retained['iIntDelta'],1)
            self.assertEqual((retained['pfe'],retained['curmg']),(0.,0.))
            for suffix,wanted in measurements.items():
                actual = complex(retained['r0pu_'+suffix],retained['x0pu_'+suffix])
                self.assertLessEqual(abs(actual-wanted),1e-5*max(1.,abs(wanted)))
            for k,wanted in zip(('hv','lv','tertiary'),(h,l,t)):
                self.assertLessEqual(abs(pair(row['recovered_branches'][k])-wanted),1e-5)
            # Recover from retained measurements as a separate check.
            a,b,c0 = (complex(retained['r0pu_'+s],retained['x0pu_'+s]) for s in ('hls','hlo','lho'))
            tertiary = cmath.sqrt(c0*(b-a))
            for actual,wanted in zip((b-tertiary,c0-tertiary,tertiary),(h,l,t)):
                self.assertLessEqual(abs(actual-wanted),1e-5)

    def test_256_current_comparisons_against_physical_ohm_reference(self):
        self.assertEqual(len(self.fault['runs']),8)
        comparisons = 0
        for control,run in zip(self.fault['control_definitions'],self.fault['runs']):
            self.assertEqual(control,run['control'])
            self.assertEqual(len(run['rows']),8)
            self.assertEqual(run['lossless_type_inputs']['iIntDelta'],1)
            self.assertEqual({(r['fault_side'],r['label']) for r in run['rows']},
                {(s,l) for s in ('HV','LV') for l in ('baseline','source_X0_x4','HV_neutral_R','LV_neutral_R')})
            for row in run['rows']:
                source,ground = row['source_inputs'],row['grounding_inputs']
                self.assertTrue(row['passed'])
                self.assertAlmostEqual(row['prefault_voltage_pu'],1.,places=5)
                self.assertEqual((source['snss'],source['snssmin'],source['z2tz1'],source['usetp']),(1000.,1000.,1.,1.))
                expected = ohmic_reference(control,row['fault_side'],source['x0tx1'],ground['re0tr_h'],ground['re0tr_l'])
                for key,value in expected.items():
                    self.assertTrue(math.isclose(row[key],value,rel_tol=.005,abs_tol=1e-5),key)
                    self.assertTrue(math.isclose(row['reference'][key],value,rel_tol=1e-12,abs_tol=1e-12),key)
                    comparisons += 1
        self.assertEqual(comparisons,256)

    def test_64_source_controls_and_neutral_delta_sensitivities(self):
        self.assertEqual(sum(len(r['source_controls']) for r in self.fault['runs']),64)
        for run in self.fault['runs']:
            for source in run['source_controls']:
                voltage = 380. if source['source_side']=='HV' else 110.
                expected = 1000/(math.sqrt(3)*voltage)*(1 if source['kind']=='3psc' else 3/(2+source['x0tx1']))
                self.assertTrue(source['passed'])
                self.assertTrue(math.isclose(source['measured_ka'],expected,rel_tol=.005,abs_tol=1e-5))
            for side in ('HV','LV'):
                rows = [r for r in run['rows'] if r['fault_side']==side]
                base = next(r for r in rows if r['label']=='baseline')
                for row in rows:
                    key = 'hv_terminal_I0_ka' if side=='HV' else 'lv_terminal_I0_ka'
                    self.assertTrue(math.isclose(3*row[key],row['earth_fault_ka'],rel_tol=.005,abs_tol=1e-5))
                    self.assertTrue(math.isclose(row['three_phase_ka'],base['three_phase_ka'],rel_tol=.005))
                    if row is not base:
                        self.assertLess(row['earth_fault_ka'],base['earth_fault_ka']*.999)
        for low,high in zip(self.fault['runs'][::2],self.fault['runs'][1::2]):
            for side in ('HV','LV'):
                a = next(r for r in low['rows'] if r['fault_side']==side and r['label']=='baseline')
                b = next(r for r in high['rows'] if r['fault_side']==side and r['label']=='baseline')
                self.assertGreater(abs(a['earth_fault_ka']/b['earth_fault_ka']-1),.01)

    def test_all_cleanup_restoration_and_inventory_records(self):
        self.assertEqual(sum(r['calculation_executions'] for r in self.fault['runs']),384)
        for run in self.fault['runs']:
            self.assertTrue(all(run[k] for k in ('success','restored','cleanup_ok','existing_types_unchanged','type_inventory_unchanged')))
            self.assertEqual(run['remaining_objects'],[])
            self.assertEqual(run['cleanup_errors'],[])
            self.assertFalse(run['creator_support_changed'])
            self.assertEqual(run['method_template']['iopt_mde'],3)
        after = self.fault['existing_equipment_after']
        for key,count in (('types',73),('*.ElmTr2',45),('*.ElmTerm',73),('*.ElmNet',11),('*.StaSwitch',203),('physical_inventory',660)):
            self.assertEqual(len(after[key]),count)
        self.assertEqual(len(after['calculation_relevant_physical_grids']),11)

    def test_complete_console_retains_warnings_and_failed_launcher(self):
        text = (E/'FT-53_physical_delta_combined_console_lab_pc.txt').read_text(encoding='utf-8')
        warnings = [l for l in text.splitlines() if l.startswith('warn')]
        self.assertEqual(len(warnings),9)
        self.assertTrue(all('operation scenario data is incomplete' in w for w in warnings))
        self.assertIn('RuntimeError: Set MAPPING_FILE; do not bypass the successful-mapping gate',text)
        self.assertIn('YNYN_PHYSICAL_DELTA_MAPPING_20261205T150709Z_502a7854.json',text)
        self.assertIn('YNYN_PHYSICAL_DELTA_FAULT_20261205T150949Z_d7211ac3.json',text)
        self.assertIn('successfully executed',text)


if __name__ == '__main__':
    unittest.main()
