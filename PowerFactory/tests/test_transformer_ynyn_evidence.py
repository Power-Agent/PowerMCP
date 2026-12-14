"""Offline reproduction of supplied YNyn engineering probes, not creator support."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1]/'evidence'


def load(name):
    return json.loads((EVIDENCE/name).read_text(encoding='utf-8'))


def z(value):
    return complex(value['real'], value['imag'])


class YnynEvidenceTest(unittest.TestCase):
    def test_provenance_hashes_and_sanitization(self):
        for number in ('FT-48', 'FT-49'):
            p = load(number+'_provenance.json')
            self.assertFalse(p['creator_support_changed'])
            self.assertFalse(p['defaults_changed'])
            self.assertIn('not an independent rerun', p['classification'])
            self.assertIn('YNyn creator support', p['unsupported'])
            for item in p['archived_files']:
                raw = evidence_path(item['path']).read_bytes().replace(b'\r\n', b'\n')
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item['archived_sha256'])
                assert_sanitized_evidence(self, raw)
                self.assertRegex(item['supplied_sha256'], r'^[0-9a-f]{64}$')

    def test_fault_script_runtime_reconciliation_and_syntax(self):
        p = load('FT-49_provenance.json')
        data = load('FT-49_ynyn_fault_reference_lab_pc.json')
        scripts = [x for x in p['archived_files'] if 'runtime_sha256' in x]
        self.assertEqual(len(scripts), 4)
        self.assertEqual({x['entry'] for x in scripts}, set(data['script_sha256']))
        for item in scripts:
            self.assertTrue(item['runtime_hash_matches'])
            self.assertEqual(item['supplied_sha256'], data['script_sha256'][item['entry']])
            self.assertEqual(item['runtime_sha256'], item['supplied_sha256'])
            compile(evidence_path(item['path']).read_text(encoding='utf-8'), item['path'], 'exec')
        self.assertIn('not supplied', load('FT-48_provenance.json')['disclosure'])

    def test_initial_failure_preserved_not_reclassified(self):
        d = load('FT-48_ynyn_mapping_initial_failure_lab_pc.json')
        self.assertFalse(d['success'])
        self.assertIn('zx0hl_h', d['error'])
        self.assertTrue(d['cleanup_ok'] and d['existing_types_unchanged'])
        self.assertEqual(d['remaining_objects'], [])
        self.assertFalse(d['calculations_run'])

    def test_mapping_mode_specific_checks_and_context(self):
        for name in ('FT-48_ynyn_mapping_lab_pc.json', 'FT-48_ynyn_mapping_repeat_lab_pc.json'):
            d = load(name)
            self.assertTrue(all(d[k] for k in ('success', 'baseline_captured', 'existing_types_unchanged',
                'type_inventory_unchanged', 'context_unchanged', 'cleanup_ok')))
            self.assertEqual(d['existing_types_before'], d['existing_types_after'])
            self.assertFalse(d['calculations_run'] or d['creator_support_changed'])
            self.assertEqual(d['remaining_objects'], [])
            self.assertEqual(len(d['rows']), 8)
            self.assertEqual({(r['control']['limbs'], r['control']['internal_delta'], r['control']['frequency_hz']) for r in d['rows']},
                {(l, b, f) for l in (3, 5) for b in (False, True) for f in (50., 60.)})
            for row in d['rows']:
                self.assertTrue(row['passed'])
                for key, expected in row['expected_native'].items():
                    self.assertTrue(math.isclose(row['retained'][key], expected, rel_tol=1e-5, abs_tol=1e-7), key)
                h, l, t = (z(row['control'][key]) for key in ('hv', 'lv', 'tertiary'))
                if row['control']['internal_delta']:
                    for suffix, value in zip(('hls', 'hlo', 'lho'), (h+l-l*l/(l+t), h+t, l+t)):
                        actual = complex(row['retained']['r0pu_'+suffix], row['retained']['x0pu_'+suffix])
                        self.assertTrue(abs(actual-value) <= 1e-5*abs(value)+1e-7)
                else:
                    self.assertIsNone(row['recovered_branches'])
                    self.assertIn('Not performed', row['measurement_verification'])
                    self.assertIn('zx0hl_h', row['retained_unverified_alternative_fields'])

    def test_fault_currents_reproduced_in_physical_ohms(self):
        d = load('FT-49_ynyn_fault_reference_lab_pc.json')
        self.assertTrue(d['success'])
        self.assertFalse(d['creator_support_changed'])
        self.assertEqual(len(d['runs']), 8)
        self.assertEqual(sum(len(r['rows']) for r in d['runs']), 64)
        for run in d['runs']:
            self.assertTrue(all(run[k] for k in ('success', 'restored', 'cleanup_ok', 'existing_types_unchanged', 'type_inventory_unchanged')))
            self.assertEqual(run['remaining_objects'], [])
            self.assertEqual(run['cleanup_errors'], [])
            self.assertEqual(run['method_template']['iopt_mde'], 3)
            self.assertEqual(run['calculation_executions'], 48)
            self.assertEqual(len(run['rows']), 8)
            self.assertEqual({(r['fault_side'], r['label']) for r in run['rows']},
                {(s, label) for s in ('HV', 'LV') for label in ('baseline', 'source_X0_x4', 'HV_neutral_R', 'LV_neutral_R')})
            for row in run['rows']:
                c, s, g = run['control'], row['source_inputs'], row['grounding_inputs']
                self.assertTrue(row['passed'])
                self.assertAlmostEqual(row['prefault_voltage_pu'], 1., places=5)
                self.assertEqual((s['snss'], s['snssmin'], s['z2tz1'], s['usetp']), (1000., 1000., 1., 1.))
                side = row['fault_side']
                voltage = 380. if side == 'HV' else 110.
                other = 'LV' if side == 'HV' else 'HV'
                zb = voltage**2/100.
                zs = voltage**2/1000.*complex(.1, 1)/math.sqrt(1.01)
                z1 = zs+complex(.00405, math.sqrt(.15**2-.00405**2))*zb
                branches = {'HV': z(c['hv'])*zb+3*g['re0tr_h']*(voltage/380.)**2,
                            'LV': z(c['lv'])*zb+3*g['re0tr_l']*(voltage/110.)**2}
                t = z(c['tertiary'])*zb
                path = branches[other]+s['x0tx1']*zs
                vmid = 1/(1/t+1/path)
                i0 = voltage/math.sqrt(3)/(2*z1+branches[side]+vmid)
                currents = {side: abs(i0), other: abs(i0*vmid/path)*voltage/(380. if other == 'HV' else 110.)}
                predicted = dict(three_phase_ka=voltage/math.sqrt(3)/abs(z1), earth_fault_ka=3*abs(i0),
                    hv_terminal_I0_ka=currents['HV'], lv_terminal_I0_ka=currents['LV'])
                for key, value in predicted.items():
                    self.assertTrue(math.isclose(row[key], value, rel_tol=.005, abs_tol=1e-5), key)
                    self.assertTrue(math.isclose(row['reference'][key], value, rel_tol=1e-12), key)

    def test_source_controls_and_neutral_sensitivities(self):
        d = load('FT-49_ynyn_fault_reference_lab_pc.json')
        self.assertEqual(sum(len(r['source_controls']) for r in d['runs']), 64)
        for run in d['runs']:
            self.assertEqual(len(run['source_controls']), 8)
            for source in run['source_controls']:
                voltage = 380. if source['source_side'] == 'HV' else 110.
                expected = 1000/(math.sqrt(3)*voltage)
                if source['kind'] == 'spgf':
                    expected *= 3/(2+source['x0tx1'])
                self.assertTrue(source['passed'])
                self.assertTrue(math.isclose(source['measured_ka'], expected, rel_tol=.005, abs_tol=1e-5))
                self.assertTrue(math.isclose(source['expected_ka'], expected, rel_tol=1e-12))
            for side in ('HV', 'LV'):
                rows = [r for r in run['rows'] if r['fault_side'] == side]
                base = next(r for r in rows if r['label'] == 'baseline')
                for row in rows:
                    terminal = 'hv_terminal_I0_ka' if side == 'HV' else 'lv_terminal_I0_ka'
                    self.assertTrue(math.isclose(3*row[terminal], row['earth_fault_ka'], rel_tol=.005, abs_tol=1e-5))
                    self.assertTrue(math.isclose(row['three_phase_ka'], base['three_phase_ka'], rel_tol=.005))
                    if row is not base:
                        self.assertLess(row['earth_fault_ka'], base['earth_fault_ka']*.999)
