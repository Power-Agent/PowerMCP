"""Reproduce supplied author-assignment evidence without importing PowerFactory."""
import ast
import hashlib
import json
import math
import re
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1]/'evidence'


def load(name):
    return json.loads((EVIDENCE/name).read_text(encoding='utf-8'))


def controls():
    return {(l, b, f, p) for l in (3, 5) for b in (False, True) for f in (50., 60.) for p in ('low', 'mid', 'high')}


class YnynAuthorEvidenceTest(unittest.TestCase):
    def test_hashes_sanitization_and_support_disclosures(self):
        for number in ('FT-50', 'FT-51'):
            provenance = load(number+'_provenance.json')
            self.assertIn('not an independent rerun', provenance['classification'])
            self.assertFalse(provenance['creator_support_changed'] or provenance['defaults_changed'])
            self.assertIn('Production YNyn creator support', provenance['unsupported'])
            self.assertIn('Physical iIntDelta=1 / internal-delta creator support', provenance['unsupported'])
            for item in provenance['archived_files']:
                raw = evidence_path(item['path']).read_bytes().replace(b'\r\n', b'\n')
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item['archived_sha256'])
                assert_sanitized_evidence(self, raw)
                if 'supplied_sha256' in item:
                    self.assertRegex(item['supplied_sha256'], r'^[0-9a-f]{64}$')

    def test_reconciled_runtime_hashes_are_not_claimed_as_supplied_scripts(self):
        provenance = load('FT-51_provenance.json')
        fault = load('FT-51_ynyn_author_fault_reference_lab_pc.json')
        mapping = load('FT-50_ynyn_author_mapping_lab_pc.json')
        scripts = [r for r in provenance['archived_files'] if 'runtime_sha256' in r]
        self.assertEqual(len(scripts), 6)
        for item in scripts:
            name = Path(item['path']).name
            self.assertEqual(item['runtime_sha256'], fault['script_sha256'][name])
            self.assertTrue(item['reconstruction_hash_matches'])
            self.assertIn('not a separately supplied Lab script', item['reconciliation'])
            self.assertNotIn('supplied_sha256', item)
            if name in mapping['script_sha256']:
                self.assertEqual(mapping['script_sha256'][name], item['runtime_sha256'])
            if name.endswith('.py'):
                compile(evidence_path(item['path']).read_text(encoding='utf-8'), name, 'exec')

    def test_pinned_author_source_is_reference_data_not_executed(self):
        data = (EVIDENCE/'scripts/FT-51/evemtbench_author_generate_trafo_lib.py.txt').read_bytes().replace(b'\r\n', b'\n')
        self.assertEqual(hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest(), 'b3893c4d3161a1725464f0b6eddd63be3c468647')
        fn = next(n for n in ast.parse(data.decode('utf-8')).body if isinstance(n, ast.FunctionDef) and n.name == 'generate_380_110kV_trafo_lib')
        targets = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
        self.assertTrue({'x0pu', 'r0pu', 'zx0hl_n', 'rtox0_n'} <= targets)
        self.assertNotIn('iIntDelta', targets)

    def test_mapping_24_cases_direct_ratios_and_separate_shunt(self):
        d = load('FT-50_ynyn_author_mapping_lab_pc.json')
        self.assertTrue(all(d[k] for k in ('success', 'baseline_captured', 'existing_types_unchanged', 'type_inventory_unchanged', 'context_unchanged', 'cleanup_ok')))
        self.assertFalse(d['calculations_run'] or d['creator_support_changed'])
        self.assertEqual(d['existing_types_before'], d['existing_types_after'])
        self.assertEqual(d['remaining_objects'], [])
        self.assertEqual(len(d['rows']), 24)
        self.assertEqual({(r['control']['limbs'], r['control']['delta_sampling_branch'], r['control']['frequency_hz'], r['control']['position']) for r in d['rows']}, controls())
        for row in d['rows']:
            c, t = row['control'], row['retained']
            self.assertTrue(row['passed'])
            self.assertEqual(t['iIntDelta'], 0)
            self.assertFalse(row['internal_delta_enabled'] or row['alternative_measurement_fields_verified'])
            self.assertTrue(math.isclose(t['x0pu']/t['x1pu'], c['x0_x1'], rel_tol=1e-6))
            self.assertTrue(math.isclose(t['r0pu']/t['r1pu'], c['r0_r1'], rel_tol=1e-6))
            self.assertTrue(math.isclose(t['zx0hl_n'], c['zx0hl_n'], rel_tol=1e-6))
            self.assertEqual(t['rtox0_n'], 0.)
            self.assertNotIn('iIntDelta', {x['field'] for x in row['transitions']})

    def test_fault_matrix_and_baselines_restoration_cleanup(self):
        d = load('FT-51_ynyn_author_fault_reference_lab_pc.json')
        self.assertTrue(d['success'])
        self.assertFalse(d['creator_support_changed'])
        self.assertEqual(len(d['runs']), 24)
        self.assertEqual({(r['control']['limbs'], r['control']['delta_sampling_branch'], r['control']['frequency_hz'], r['control']['position']) for r in d['runs']}, controls())
        self.assertEqual(sum(r['calculation_executions'] for r in d['runs']), 1152)
        for run in d['runs']:
            self.assertTrue(all(run[k] for k in ('success', 'restored', 'cleanup_ok', 'existing_types_unchanged', 'type_inventory_unchanged')))
            self.assertEqual(run['original_context'], run['restored_context'])
            self.assertEqual(run['existing_types_before'], run['existing_types_after'])
            self.assertEqual(run['remaining_objects'], [])
            self.assertEqual(run['cleanup_errors'], [])
            self.assertEqual(run['method_template']['iopt_mde'], 3)
            self.assertEqual(run['calculation_executions'], 48)
            self.assertEqual(len(run['rows']), 8)
            self.assertEqual({(r['fault_side'], r['label']) for r in run['rows']}, {(s, label) for s in ('HV', 'LV') for label in ('baseline', 'source_X0_x4', 'HV_neutral_R', 'LV_neutral_R')})
            t = run['zero_no_load_type_inputs']
            self.assertEqual((t['strn'], t['utrn_h'], t['utrn_l'], t['iIntDelta'], t['pfe'], t['curmg']), (100., 380., 110., 0, 0., 0.))
            c = run['control']
            self.assertEqual((t['iLimb'], t['frnom'], t['itrmt'], t['itrldf'], t['rtox0_n']), (c['limbs'], c['frequency_hz'], 0, 0, 0.))
            self.assertTrue(math.isclose(t['itrdr0'], .9, rel_tol=1e-6) and math.isclose(t['itrdl0'], .9, rel_tol=1e-6))
            self.assertTrue(math.isclose(t['x0pu']/t['x1pu'], c['x0_x1'], rel_tol=1e-6))
            self.assertTrue(math.isclose(t['r0pu']/t['r1pu'], c['r0_r1'], rel_tol=1e-6))
            self.assertTrue(math.isclose(t['zx0hl_n'], c['zx0hl_n'], rel_tol=1e-6))
            self.assertNotIn('iIntDelta', {x['field'] for x in run['type_write_transitions']})

    def test_all_768_fault_currents_reproduced_in_physical_ohms(self):
        d = load('FT-51_ynyn_author_fault_reference_lab_pc.json')
        comparisons = 0
        for run in d['runs']:
            c = run['control']
            for row in run['rows']:
                side, s, g = row['fault_side'], row['source_inputs'], row['grounding_inputs']
                self.assertTrue(row['passed'])
                self.assertEqual((s['snss'], s['snssmin'], s['z2tz1'], s['usetp']), (1000., 1000., 1., 1.))
                self.assertTrue(math.isclose(s['rntxn'], .1, rel_tol=1e-6) and math.isclose(s['r0tx0'], .1, rel_tol=1e-6))
                self.assertTrue(math.isclose(row['prefault_voltage_pu'], 1., abs_tol=1e-5))
                u = 380. if side == 'HV' else 110.
                other = 'LV' if side == 'HV' else 'HV'
                zb = u*u/100.
                zs = u*u/1000.*complex(.1, 1)/math.sqrt(1.01)
                z1 = zs+complex(.00405, math.sqrt(.15**2-.00405**2))*zb
                leakage = complex(.00405*c['r0_r1'], math.sqrt(.15**2-.00405**2)*c['x0_x1'])*zb
                branches = {'HV': .9*leakage+3*g['re0tr_h']*(u/380.)**2, 'LV': .1*leakage+3*g['re0tr_l']*(u/110.)**2}
                shunt = complex(0, c['zx0hl_n']*abs(leakage))
                path = branches[other]+s['x0tx1']*zs
                midpoint = 1/(1/shunt+1/path)
                i0 = u/math.sqrt(3)/(2*z1+branches[side]+midpoint)
                currents = {side: abs(i0), other: abs(i0*midpoint/path)*u/(380. if other == 'HV' else 110.)}
                predicted = dict(three_phase_ka=u/math.sqrt(3)/abs(z1), earth_fault_ka=3*abs(i0), hv_terminal_I0_ka=currents['HV'], lv_terminal_I0_ka=currents['LV'])
                for key, value in predicted.items():
                    self.assertTrue(math.isclose(row[key], value, rel_tol=.005, abs_tol=1e-5), key)
                    self.assertTrue(math.isclose(row['reference'][key], value, rel_tol=1e-12), key)
                    comparisons += 1
        self.assertEqual(comparisons, 768)

    def test_source_controls_and_small_sensitivities(self):
        d = load('FT-51_ynyn_author_fault_reference_lab_pc.json')
        count = 0
        for run in d['runs']:
            self.assertEqual(len(run['source_controls']), 8)
            for row in run['source_controls']:
                u = 380. if row['source_side'] == 'HV' else 110.
                expected = 1000/(math.sqrt(3)*u)*(1. if row['kind'] == '3psc' else 3/(2+row['x0tx1']))
                self.assertTrue(row['passed'])
                self.assertTrue(math.isclose(row['measured_ka'], expected, rel_tol=.005, abs_tol=1e-5))
                count += 1
            for side in ('HV', 'LV'):
                rows = [r for r in run['rows'] if r['fault_side'] == side]
                base = next(r for r in rows if r['label'] == 'baseline')
                for row in rows:
                    self.assertTrue(math.isclose(row['three_phase_ka'], base['three_phase_ka'], rel_tol=.005, abs_tol=1e-5))
                    if row is base:
                        continue
                    measured = 1-row['earth_fault_ka']/base['earth_fault_ka']
                    predicted = 1-row['reference']['earth_fault_ka']/base['reference']['earth_fault_ka']
                    self.assertGreater(measured, 0.)
                    self.assertGreater(predicted, 0.)
                    self.assertLessEqual(abs(measured-predicted), max(2e-6, abs(predicted)*.01))
        self.assertEqual(count, 192)

    def test_combined_console_warnings_and_reused_label_preserved(self):
        text = (EVIDENCE/'FT-51_ynyn_author_combined_console_lab_pc.txt').read_text(encoding='utf-8')
        p = load('FT-51_provenance.json')
        self.assertEqual(text.count(p['warnings']['text']), 25)
        self.assertEqual(p['warnings']['operation_scenario_data_incomplete_count'], 25)
        self.assertIn('complete combined console', p['warnings']['attribution'])
        self.assertIn(p['reused_console_label'], text)
        self.assertIn('YNYN_AUTHOR_MAPPING_20261205T124326Z_8e77f039.json', text)
        self.assertIn('YNYN_AUTHOR_FAULT_REFERENCE_20261205T125800Z_a4d2c4e3.json', text)
        self.assertIn('"success": true, "error": null', text)
        self.assertEqual(text.count('Short-circuit calculation successfully executed.'), 576)
        self.assertNotRegex(text, r'(?im)^\s*(?:err\s*-|error\s*-|Traceback)')
