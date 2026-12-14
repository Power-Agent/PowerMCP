"""Frozen FT-55 evidence: offline reproduction, not a licensed engine run."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_path

E = Path(__file__).resolve().parents[1] / 'evidence'


def load(name):
    return json.loads((E / name).read_text(encoding='utf-8'))


def reference(c, r):
    side = r['fault_side']
    v = c['hv'] if side == 'HV' else c['lv']
    base = v*v/c['sn']
    source = base/10*complex(.1, 1)/math.sqrt(1.01)
    positive = source + complex(c['r1'], c['x1'])*base
    zero = complex(c['r0']*r['rscale'], c['x0']*r['xscale'])*base
    other = 'LV' if side == 'HV' else 'HV'
    if c['high'] == c['low'] == 'YN':
        h = .9*zero + 3*r['neutral_h_ohm']*(v/c['hv'])**2
        l = .1*zero + 3*r['neutral_l_ohm']*(v/c['lv'])**2
        magnetising = complex(0, c['mag_ratio']*abs(zero))
        path = (l if side == 'HV' else h) + r['source_x0_ratio']*source
        parallel = 1/(1/magnetising + 1/path)
        current = v/math.sqrt(3)/(2*positive + (h if side == 'HV' else l) + parallel)
        transfer = current*parallel/path*v/(c['lv'] if other == 'LV' else c['hv'])
    else:
        neutral = r['neutral_h_ohm'] if side == 'HV' else r['neutral_l_ohm']
        current = v/math.sqrt(3)/(2*positive + zero + 3*neutral)
        transfer = 0j
    ports = {side: abs(current), other: abs(transfer)}
    return dict(three_phase_ka=v/math.sqrt(3)/abs(positive), earth_fault_ka=3*abs(current),
                hv_I0_ka=ports['HV'], lv_I0_ka=ports['LV'])


class Table10LinearBlockEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = load('FT-55_table10_linear_block_lab_pc.json')

    def test_provenance(self):
        p = load('FT-55_provenance.json')
        for item in p['archived_files']:
            self.assertEqual(hashlib.sha256(evidence_path(item['path']).read_bytes()).hexdigest(), item['archived_sha256'])
        self.assertEqual(len(self.d['script_sha256']), 6)
        self.assertEqual(len(p['runtime_hash_reconciliation']), 6)
        self.assertTrue(all(x['matches'] for x in p['runtime_hash_reconciliation']))
        self.assertIn('Yzn remains unsupported', p['disclosures'])

    def test_restoration_and_no_support_change(self):
        for key in ('success', 'restored', 'cleanup_ok', 'existing_recorded_fields_and_inventory_unchanged'):
            self.assertIs(self.d[key], True)
        self.assertIsNone(self.d.get('error'))
        self.assertEqual(self.d['remaining_objects'], [])
        self.assertEqual(self.d['existing_before'], self.d['existing_after'])
        self.assertIs(self.d['creator_support_changed'], False)
        self.assertIs(self.d['defaults_changed'], False)

    def test_declared_mapping_and_counts(self):
        plan = load('scripts/FT-55/linear_transformer_validation_plan.json')
        self.assertEqual([x['control'] for x in self.d['mapping_rows']], plan['mapping_profiles'])
        self.assertEqual([x['control'] for x in self.d['fault_cases']], plan['fault_profiles'])
        self.assertEqual(len(self.d['mapping_rows']), 306)
        self.assertTrue(all(x['passed'] for x in self.d['mapping_rows']))
        self.assertEqual(len(self.d['fault_cases']), 34)
        self.assertEqual(sum(len(x['rows']) for x in self.d['fault_cases']), 194)
        self.assertEqual(sum(len(x['source_controls']) for x in self.d['fault_cases']), 168)
        self.assertEqual(self.d['calculation_executions'], 1112)

    def test_independent_fault_reproduction(self):
        for case in self.d['fault_cases']:
            for row in case['rows']:
                for key, expected in reference(case['control'], row).items():
                    with self.subTest(case=case['control']['id'], row=row['label'], channel=key):
                        self.assertTrue(math.isclose(expected, row['reference'][key], rel_tol=1e-10, abs_tol=1e-10))
                        self.assertLessEqual(abs(row['actual'][key]-expected), max(1e-5, .005*abs(expected)))

    def test_source_controls(self):
        for case in self.d['fault_cases']:
            c = case['control']
            for row in case['source_controls']:
                voltage = c['hv'] if row['side'] == 'HV' else c['lv']
                expected = 10*c['sn']/(math.sqrt(3)*voltage)
                if row['kind'] == 'spgf':
                    expected *= 3/(2+row['x0_ratio'])
                self.assertTrue(math.isclose(expected, row['expected_ka'], rel_tol=1e-10))
                self.assertLessEqual(abs(expected-row['measured_ka']), max(1e-5, .005*expected))

    def test_yzn_not_promoted(self):
        cases = [x for x in self.d['fault_cases'] if not x['reference_validated']]
        self.assertEqual(len(cases), 2)
        for case in cases:
            self.assertEqual(case['control']['low'], 'ZN')
            self.assertEqual(case['reference_classification'], 'exploratory_Yzn_not_validated')
            self.assertTrue(all(not r['validated_reference'] for r in case['rows']))

    def test_console_warnings_and_completion(self):
        text = (E/'FT-55_complete_powerfactory_console_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(text.count('warn - The operation scenario data is incomplete'), 2)
        self.assertNotIn('Traceback', text)
        self.assertIn('133822Z_d7697c14.json', text)
        self.assertIn("Python Script 'MCP Table10 Linear Block Check' successfully executed", text)
