"""LOW/HIGH raw arithmetic/provenance checks; no configured Lab script execution."""
import ast
import hashlib
import json
import math
import re
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence
from test_transformer_lossy_fault_evidence import fault_reference,no_load_reference

E=Path(__file__).resolve().parents[1]/'evidence'


def load(name):return json.loads(evidence_path(name).read_text(encoding='utf-8'))


class LossyEndpointEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.low=load('FT-59_low_loss_fault_lab_pc.json');cls.high=load('FT-59_high_loss_fault_lab_pc.json')
        cls.p=load('FT-59_provenance.json')

    def test_hashes_runtime_reconciliation_and_privacy(self):
        self.assertEqual(len(self.p['archived_files']),55)
        for item in self.p['archived_files']:
            raw=evidence_path(item['path']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'],item['path'])
            assert_sanitized_evidence(self,raw)
            if item['path'].endswith('.py'):ast.parse(raw.decode('utf-8'))
        assert_sanitized_evidence(self,(E/'FT-59_provenance.json').read_bytes())
        self.assertEqual([a['entry_count'] for a in self.p['attempts']],[25,26])
        self.assertEqual(sum(len(a['runtime_hash_reconciliation']) for a in self.p['attempts']),47)
        for a in self.p['attempts']:
            d=load(a['result_path']);prefix='scripts/FT-59/'+a['attempt']+'/'
            self.assertTrue(a['all_entries_archived']);self.assertEqual(a['supplied_zip_sha256'],d['configured_scripts_zip_sha256'])
            self.assertEqual(sum(r['path'].startswith(prefix) for r in self.p['archived_files']),a['entry_count'])
            runtime=load(prefix+'runtime_manifest.json');bundle=load(prefix+'fault_bundle_manifest.json')
            self.assertEqual(runtime,d['script_sha256']);self.assertEqual({k:bundle[k] for k in runtime},runtime)
            self.assertEqual(len(bundle)-len(runtime),4 if a['attempt']=='low' else 5)
            for entry in a['runtime_hash_reconciliation']:
                self.assertTrue(entry['matches']);self.assertEqual(entry['recorded_sha256'],d['script_sha256'][entry['name']])
                self.assertEqual(entry['recorded_sha256'],entry['supplied_entry_sha256'])
                self.assertEqual(entry['recorded_sha256'],entry['prepared_entry_sha256'])

    def test_both_runs_completion_counts_and_scoped_preservation(self):
        for role,d in (('low',self.low),('high',self.high)):
            for key in ('success','diagnostic_completed','validation_passed','restored','cleanup_ok',
                        'existing_recorded_fields_and_inventory_unchanged','solver_accuracy_preflight_passed'):
                self.assertIs(d[key],True)
            self.assertIsNone(d.get('error'));self.assertEqual(d['phase'],'completed');self.assertEqual(d['loss_endpoint'],role)
            self.assertEqual(d['remaining_objects'],[]);self.assertEqual(d['cleanup_errors'],[])
            self.assertEqual(d['existing_before'],d['existing_after'])
            self.assertEqual(d['calculation_executions'],1008);self.assertEqual(d['command_counts'],dict(ComLdf=504,ComShc=504))
            self.assertEqual(d['actual_counts'],dict(types=26,source_control_rows=168,fault_pairs=168,
                load_flow_executions=504,short_circuit_executions=504,total_executions=1008,loss_differential_checks=84))
            self.assertEqual(d['actual_counts'],d['plan']['planned_counts'])
            self.assertEqual([c['control'] for c in d['cases']],d['plan']['controls'])
            self.assertTrue(all(c['measurements_completed'] and c['reference_passed'] for c in d['cases']))
        self.assertEqual(self.low['existing_after'],self.high['existing_before'])

    def test_matched_loss_endpoints_not_leakage_or_cross_sampling(self):
        midpoint=load('FT-57_lossy_fault_response_lab_pc.json')
        for d in (self.low,self.high):
            self.assertEqual(len(d['cases']),26)
            self.assertEqual({c['control']['family'] for c in d['cases']},{'YNyn','Block','physical_delta'})
            self.assertEqual({c['control']['frequency_hz'] for c in d['cases']},{50.,60.})
            for key in ('planned_counts','fault_acceptance','differential_acceptance','no_load_acceptance'):
                self.assertEqual(d['plan'][key],midpoint['plan'][key])
        for lo,hi,mid in zip(self.low['plan']['controls'],self.high['plan']['controls'],midpoint['plan']['controls']):
            self.assertEqual(lo['loss_sample'],'low');self.assertEqual(hi['loss_sample'],'high')
            for key in set(mid)-{'id','loss_sample','pfe','curmg'}:
                self.assertEqual(lo[key],mid[key]);self.assertEqual(hi[key],mid[key])
            for c,position in ((lo,'min'),(hi,'max')):
                self.assertEqual(c['pfe'],c['source_nameplate']['P_l'][position])
                self.assertEqual(c['curmg'],100*c['source_nameplate']['I_l'][position])

    def test_all_faults_against_independent_nodal_reference(self):
        count=0
        for d in (self.low,self.high):
            self.assertEqual((d['plan']['fault_acceptance']['relative'],d['plan']['fault_acceptance']['absolute_ka']),(.005,1e-5))
            for case in d['cases']:
                for r in case['rows']:
                    expected=fault_reference(case['control'],r);self.assertTrue(r['reference_passed'])
                    for key,v in expected.items():
                        self.assertTrue(math.isclose(r['reference'][key],v,rel_tol=1e-11,abs_tol=1e-11),key)
                        self.assertTrue(math.isclose(r['actual'][key],v,rel_tol=.005,abs_tol=1e-5),key)
                        self.assertTrue(r['checks'][key]['passed']);count+=1
                    port='hv_I0_ka' if r['fault_side']=='HV' else 'lv_I0_ka'
                    self.assertTrue(math.isclose(3*r['actual'][port],r['actual']['earth_fault_ka'],rel_tol=.005,abs_tol=1e-5))
                    for ch in r['channels']:
                        self.assertEqual(ch['unit'],ch['expected_unit']);self.assertTrue(math.isfinite(ch['value']))
        self.assertEqual(count,1344)

    def test_no_load_gates_and_unchanged_acceptance(self):
        tol=dict(voltage=dict(relative=1e-5,absolute=1e-5),current=dict(relative=.005,absolute=1e-7),power=dict(relative=.005,absolute=2e-6))
        count=0
        for d in (self.low,self.high):
            self.assertEqual(d['tolerances'],tol);self.assertEqual(d['plan']['no_load_acceptance'],tol)
            for case in d['cases']:
                for r in case['rows']:
                    c=dict(case['control'],pfe=0.,curmg=0.) if r['lossless_control'] else case['control']
                    expected=no_load_reference(c,'LV' if r['fault_side']=='HV' else 'HV',0.)
                    for name in ('no_load_before_3psc','no_load_before_spgf'):
                        observed=r[name]
                        for key,v in expected.items():
                            self.assertTrue(math.isclose(observed['reference'][key],v,rel_tol=1e-8,abs_tol=1e-8),key)
                            group='voltage' if key.endswith('_u_pu') else 'current' if key.endswith('_i_ka') else 'power'
                            self.assertTrue(math.isclose(observed['actual'][key],v,rel_tol=tol[group]['relative'],abs_tol=tol[group]['absolute']),key)
                            self.assertTrue(observed['checks'][key]['passed'])
                        count+=1
        self.assertEqual(count,672)

    def test_source_controls_and_differential_loss_checks(self):
        source_count=diff_count=0
        for d in (self.low,self.high):
            t=d['plan']['differential_acceptance']
            self.assertEqual((t['relative'],t['absolute_ka'],t['conditioning_multiple']),(.02,1e-7,10.))
            for case in d['cases']:
                c=case['control']
                for r in case['source_controls']:
                    kv=c['hv'] if r['supply_side']=='HV' else c['lv']
                    expected=r['source_voltage_pu']*10*c['sn']/(math.sqrt(3)*kv)
                    self.assertTrue(r['passed']);self.assertIn(r['source_voltage_pu'],(1.,.97));self.assertIn(r['kind'],('3psc','spgf'))
                    self.assertTrue(math.isclose(r['expected_ka'],expected,rel_tol=1e-12))
                    self.assertTrue(math.isclose(r['actual_ka'],expected,rel_tol=.005,abs_tol=1e-5))
                    self.assertTrue(math.isclose(r['prefault_u_pu'],r['source_voltage_pu'],rel_tol=1e-5,abs_tol=1e-5))
                    for ch in r['channels']:self.assertEqual(ch['unit'],ch['expected_unit'])
                    source_count+=1
                for r in case['loss_differentials']:
                    side,key=r['fault_side'],r['channel']
                    zero=next(x for x in case['rows'] if x['lossless_control'] and x['fault_side']==side)
                    lossy=next(x for x in case['rows'] if not x['lossless_control'] and x['fault_side']==side and x['scenario']=='baseline')
                    want=lossy['reference'][key]-zero['reference'][key];actual=lossy['actual'][key]-zero['actual'][key]
                    self.assertEqual(r['reference_change_ka'],want);self.assertEqual(r['measured_change_ka'],actual)
                    self.assertTrue(r['conditioned'] and r['passed']);self.assertGreaterEqual(abs(want),1e-6)
                    self.assertTrue(math.isclose(actual,want,rel_tol=.02,abs_tol=1e-7))
                    self.assertFalse(math.isclose(0.,want,rel_tol=.02,abs_tol=1e-7));diff_count+=1
        self.assertEqual(source_count,336);self.assertEqual(diff_count,168)

    def test_native_configuration_and_solver_guards(self):
        names={'HV':'errlf','MV':'allowedBusErrMv','LV':'allowedBusErrLv'}
        for d in (self.low,self.high):
            self.assertEqual(d['solver_accuracy_guard_checks'],1008);self.assertEqual(d['read_only_method_template']['iopt_mde'],3)
            method={e['attribute']:e for e in d['short_circuit_command']['metadata']}
            self.assertEqual(method['iopt_mde']['value'],3)
            for key in ('Rf','Xf'):self.assertEqual(method[key]['value'],0.);self.assertEqual(method[key]['unit'].strip(),'Ohm')
            for case in d['cases']:
                c=case['control']
                for r in case['rows']:
                    typ=r['retained_type'];element=r['retained_element'];supply=r['retained_supply']
                    for key,v in dict(strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],r1pu=c['r1'],x1pu=c['x1'],itrdr=.5,itrdl=.5).items():
                        self.assertTrue(math.isclose(typ[key],v,rel_tol=1e-5,abs_tol=1e-8),key)
                    self.assertEqual((typ['itrmt'],typ['itrldf'],typ['iHyster'],typ['itapch']),(0,0,0,0))
                    self.assertEqual(typ['iIntDelta'],int(c['family']=='physical_delta'))
                    for key in ('pfe','curmg'):
                        self.assertTrue(math.isclose(typ[key],0. if r['lossless_control'] else c[key],rel_tol=1e-5,abs_tol=1e-8))
                    self.assertEqual(element['outserv'],0);self.assertEqual(supply['outserv'],0);self.assertEqual(supply['usetp'],1.)
                    self.assertEqual(supply['x0tx1'],r['source_x0_ratio'])
                    for key,want in (('re0tr_h',r['neutral_h_ohm']),('re0tr_l',r['neutral_l_ohm'])):
                        self.assertTrue(math.isclose(element[key],want,rel_tol=1e-5,abs_tol=1e-8))
                    self.assertEqual(set(r['solver_accuracy_readbacks']),set(names))
                    for level,e in r['solver_accuracy_readbacks'].items():
                        self.assertEqual(e['attribute'],names[level]);self.assertEqual(e['unit'],'kVA');self.assertTrue(0<e['value']<=.001000001)
            self.assertFalse(next(e for e in d['solver_accuracy_discovery'] if e['attribute']=='erreq')['verified'])

    def test_gate_chain_and_embedded_raw_claims_are_preserved(self):
        previous=load('FT-57_lossy_fault_response_lab_pc.json')
        for role,d in (('low',self.low),('high',self.high)):
            prefix='scripts/FT-59/'+role+'/'
            self.assertEqual(load(prefix+'FT57_prerequisite.json'),previous)
            proof=load(prefix+'endpoint_source_changes.json')
            self.assertEqual(proof['endpoint'],role);self.assertEqual(proof['gate_sha256'],d['FT57_prerequisite_sha256'])
            self.assertFalse(proof['support_changed'] or proof['defaults_changed'])
        self.assertEqual(load('scripts/FT-59/high/LOW_prerequisite.json'),self.low)
        source=next(r for r in self.p['archived_files'] if r['path']=='FT-59_low_loss_fault_lab_pc.json')
        self.assertEqual(source['supplied_sha256'],self.high['LOW_prerequisite_sha256'])
        self.assertEqual(self.low['FT57_prerequisite_sha256'],self.high['FT57_prerequisite_sha256'])

    def test_report_outputs_and_missing_console_categories(self):
        for role,d in (('low',self.low),('high',self.high)):
            text=(E/('FT-59_'+role+'_loss_console_report_lab_pc.txt')).read_text(encoding='utf-8')
            self.assertEqual(len(text.splitlines()),13385)
            self.assertEqual(text.count('3-Phase Short-Circuit'),252);self.assertEqual(text.count('Single Phase to Ground'),252)
            self.assertEqual(text.count('Short-Circuit Calculation / Method'),504)
            progress=re.findall(r'^LOSSY_FAULT_PROGRESS: (\d+)/26 profiles, (\d+)/1008 command executions$',text,re.M)
            self.assertEqual([int(i) for i,_ in progress],list(range(1,27)))
            count=0
            for (_,observed),case in zip(progress,d['cases']):
                count+=2*len(case['source_controls'])+4*len(case['rows']);self.assertEqual(int(observed),count)
            self.assertEqual(count,1008)
            self.assertIn('LOSSY_FAULT_ENDPOINT_'+role.upper()+'_',text)
            self.assertIn('LOSSY_FAULT_RESPONSE_RESULT_FILE:',text);self.assertIn('LOSSY_FAULT_RESPONSE_SCRIPTS_ZIP:',text)
            self.assertIn('"validation_passed": true',text)
            self.assertNotIn('info - Calculating load flow',text);self.assertNotIn('Python Script',text)
            self.assertNotIn('Operation Scenario',text);self.assertNotIn('Traceback',text)
            self.assertFalse(any(re.match(r'^(err|warn)\s*-',line) for line in text.splitlines()))
        self.assertIn('do not establish warning-free/error-free complete native histories',self.p['console_capture_limits'])

    def test_defaults_limits_and_historical_failures_unchanged(self):
        for d in (self.low,self.high,self.p):self.assertFalse(d['defaults_changed'] or d['creator_support_changed'])
        for phrase in ('Yzn electrical response','complete Table 12/RMS/EMT response equivalence','loaded/nonlinear combined faults',
                       'arbitrary loss/impedance cross-sampling','physical core/limb behavior','inrush/remanence/hysteresis',
                       'unrestricted Block sizing/sampling','clock-angle/phasor certification'):
            self.assertIn(phrase,self.p['unsupported'])
        disclosures=' '.join(self.p['disclosures'])
        for phrase in ('not byte-identical','not every native attribute','not reconstructed','four LOW and five HIGH','Rounded native report tables'):
            self.assertIn(phrase,disclosures)
        self.assertEqual(load('FT-58_provenance.json')['initial_conversion_error_count'],324)
        self.assertFalse(load('FT-58_sequenced_mapping_lab_pc.json')['validation_passed'])
        self.assertEqual(load('FT-57_provenance.json')['console_warning_count'],2)
        self.assertFalse(load('FT-56_lossy_initial_failure_lab_pc.json')['success'])
