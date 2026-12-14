"""FT-56 archived arithmetic/safety checks; never import or execute Lab scripts."""
import ast
import hashlib
import json
import math
import re
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence

E=Path(__file__).resolve().parents[1]/'evidence'
TOL=dict(voltage=dict(relative=1e-5,absolute=1e-5),current=dict(relative=.005,absolute=1e-7),
         power=dict(relative=.005,absolute=2e-6))


def load(name):
    return json.loads(evidence_path(name).read_text(encoding='utf-8'))


def nodal_reference(c,side,loading):
    """Independent nodal iteration, not the Lab runner's Thevenin reduction."""
    z=complex(c['r1'],c['x1'])/2
    g=c['pfe']/(1000*c['sn'])
    y=complex(g,-math.sqrt((c['curmg']/100)**2-g*g))
    s=complex(.95,math.sqrt(1-.95**2))*loading
    centre=receive=1+0j
    for _ in range(2000):
        old=centre,receive
        centre=(1/z+receive/z)/(2/z+y)
        receive=centre-z*(s/receive).conjugate()
        if max(abs(centre-old[0]),abs(receive-old[1]))<1e-14:
            break
    else:
        raise AssertionError('Independent nodal solver did not converge')
    feed_i=(1-centre)/z
    receive_i=(centre-receive)/z
    opposite='LV' if side=='HV' else 'HV'
    powers={side:feed_i.conjugate()*c['sn'],opposite:-receive*receive_i.conjugate()*c['sn']}
    currents={side:feed_i,opposite:receive_i}
    voltages={side:1.,opposite:abs(receive)}
    result=dict(p_loss_mw=sum(v.real for v in powers.values()),q_loss_mvar=sum(v.imag for v in powers.values()))
    for port in ('HV','LV'):
        kv=c['hv'] if port=='HV' else c['lv']
        result.update({port+'_u_pu':voltages[port],port+'_i_ka':abs(currents[port])*c['sn']/(math.sqrt(3)*kv),
            port+'_p_mw':powers[port].real,port+'_q_mvar':powers[port].imag})
    return result


class LossyLinearEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=load('FT-56_lossy_linear_batch_lab_pc.json')
        cls.p=load('FT-56_provenance.json')

    def test_hashes_runtime_reconciliation_and_sanitization(self):
        self.assertEqual(len(self.p['archived_files']),73)
        for item in self.p['archived_files']:
            raw=evidence_path(item['path']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'],item['path'])
            assert_sanitized_evidence(self,raw)
            if item['path'].endswith('.py'):
                ast.parse(raw.decode('utf-8'))
        self.assertEqual(len(self.p['attempts']),4)
        self.assertEqual(sum(len(a['runtime_hash_reconciliation']) for a in self.p['attempts']),58)
        for a in self.p['attempts']:
            d=load(a['result_path'])
            self.assertEqual(a['supplied_zip_sha256'],d['configured_scripts_zip_sha256'])
            self.assertTrue(a['all_entries_archived'])
            prefix='scripts/FT-56/'+a['attempt']+'/'
            self.assertEqual(sum(i['path'].startswith(prefix) for i in self.p['archived_files']),a['entry_count'])
            for entry in a['runtime_hash_reconciliation']:
                self.assertTrue(entry['matches'])
                self.assertEqual(entry['recorded_sha256'],entry['supplied_entry_sha256'])
                self.assertEqual(entry['recorded_sha256'],d['script_sha256'][entry['name']])
        self.assertFalse(self.p['creator_support_changed'] or self.p['defaults_changed'])

    def test_final_coverage_and_original_state(self):
        d=self.d
        for key in ('success','restored','cleanup_ok','existing_recorded_fields_and_inventory_unchanged','solver_accuracy_preflight_passed'):
            self.assertIs(d[key],True)
        self.assertIsNone(d.get('error'))
        self.assertEqual(d['cleanup_errors'],[])
        self.assertEqual(d['remaining_objects'],[])
        self.assertEqual(d['existing_before'],d['existing_after'])
        self.assertFalse(d['defaults_changed'] or d['creator_support_changed'])
        self.assertEqual(d['actual_counts'],dict(types=78,lossy_rows=468,lossless_rows=156,load_flow_executions=624))
        self.assertEqual(d['calculation_executions'],624)
        self.assertEqual(d['solver_accuracy_guard_checks'],624)
        self.assertEqual([c['control'] for c in d['cases']],d['plan']['controls'])
        self.assertEqual(len(d['cases']),78)
        self.assertTrue(all(c['passed'] and len(c['rows'])==8 for c in d['cases']))
        self.assertEqual({c['control']['family'] for c in d['cases']},{'YNyn','Block','physical_delta'})
        self.assertEqual({c['control']['frequency_hz'] for c in d['cases']},{50.,60.})

    def test_all_624_rows_against_independent_nodal_reference(self):
        self.assertEqual(self.d['tolerances'],TOL)
        rows=0
        for case in self.d['cases']:
            for r in case['rows']:
                c=dict(case['control'],pfe=0.,curmg=0.) if r['lossless_control'] else case['control']
                expected=nodal_reference(c,r['supply_side'],r['loading_mva_pu'])
                self.assertTrue(r['passed'])
                for key,want in expected.items():
                    self.assertTrue(math.isclose(want,r['reference'][key],rel_tol=1e-8,abs_tol=1e-8),key)
                    group='voltage' if key.endswith('_u_pu') else 'current' if key.endswith('_i_ka') else 'power'
                    self.assertTrue(math.isclose(r['actual'][key],want,rel_tol=TOL[group]['relative'],abs_tol=TOL[group]['absolute']),key)
                for channel in r['channels']:
                    self.assertEqual(channel['unit'],channel['expected_unit'])
                    self.assertTrue(math.isfinite(channel['value']))
                    self.assertNotIn('error',channel)
                if r['loading_mva_pu']:
                    demand=[r['reference_details']['load_p_mw'],r['reference_details']['load_q_mvar']]
                    for actual,want in zip(r['actual_load_pq'],demand):
                        self.assertTrue(math.isclose(actual,want,rel_tol=1e-5,abs_tol=2e-6))
                rows+=1
        self.assertEqual(rows,624)

    def test_solver_readbacks_and_model_equation_limit_not_changed(self):
        names={'HV':'errlf','MV':'allowedBusErrMv','LV':'allowedBusErrLv'}
        self.assertEqual({e['level'] for e in self.d['solver_accuracy_writes']},set(names))
        for e in self.d['solver_accuracy_writes']:
            self.assertEqual(e['attribute'],names[e['level']])
            self.assertEqual(e['unit'],'kVA')
            self.assertEqual(e['requested'],.001)
            self.assertLessEqual(e['retained_kva'],.001000001)
            self.assertLess(e['retained'],e['original'])
        model=next(e for e in self.d['solver_accuracy_discovery'] if e['attribute']=='erreq')
        self.assertFalse(model['verified'])
        for case in self.d['cases']:
            for row in case['rows']:
                self.assertEqual(set(row['solver_accuracy_readbacks']),set(names))
                for level,e in row['solver_accuracy_readbacks'].items():
                    self.assertEqual(e['attribute'],names[level])
                    self.assertEqual(e['unit'],'kVA')
                    self.assertTrue(0<e['value']<=.001000001)

    def test_initial_failure_and_solver_diagnostic_are_not_reclassified(self):
        failure=load('FT-56_lossy_initial_failure_lab_pc.json')
        self.assertFalse(failure['success'])
        self.assertEqual(failure['calculation_executions'],3)
        rows=failure['cases'][0]['rows']
        self.assertEqual([r['passed'] for r in rows],[True,True,False])
        self.assertEqual({k for k,v in rows[-1]['checks'].items() if not v['passed']},{'LV_i_ka','LV_q_mvar'})
        diagnostic=load('FT-56_solver_accuracy_lab_pc.json')
        self.assertTrue(diagnostic['success'] and diagnostic['diagnostic_completed'])
        self.assertEqual(diagnostic['classification'],'accuracy_sensitive_residual')
        self.assertFalse(diagnostic['all_rows_reference_passed'])
        self.assertEqual(diagnostic['calculation_executions'],11)
        for r in diagnostic['rows']:
            if r.get('accuracy_factor') in (1.,.1): self.assertFalse(r['passed'])
            if r.get('accuracy_factor') in (.01,.001): self.assertTrue(r['passed'])
        self.assertEqual(failure['tolerances'],diagnostic['tolerances'])
        self.assertEqual(diagnostic['tolerances'],self.d['tolerances'])
        for d in (failure,diagnostic):
            self.assertTrue(d['cleanup_ok'] and d['restored'])
            self.assertEqual(d['remaining_objects'],[])
            self.assertEqual(d['existing_before'],d['existing_after'])

    def test_preflight_stop_and_interim_checkpoint_are_preserved(self):
        stopped=load('FT-56_accuracy_preflight_stop_lab_pc.json')
        self.assertFalse(stopped['success'] or stopped['solver_accuracy_preflight_passed'])
        self.assertEqual(stopped['calculation_executions'],0)
        self.assertEqual(stopped['cases'],[])
        self.assertFalse(stopped.get('solver_accuracy_writes'))
        self.assertIn('MV bus-equation control',stopped['error'])
        self.assertTrue(stopped['cleanup_ok'] and stopped['restored'])
        self.assertEqual(stopped['existing_before'],stopped['existing_after'])
        interim=load('FT-56_lossy_batch_interim_checkpoint_lab_pc.json')
        self.assertFalse(interim['success'] or interim['restored'] or interim['cleanup_ok'])
        self.assertIsNone(interim.get('error'))
        self.assertEqual(interim['calculation_executions'],467)
        self.assertEqual(sum(r.get('passed',False) for c in interim['cases'] for r in c['rows']),467)
        self.assertEqual(interim['configured_scripts_zip_sha256'],self.d['configured_scripts_zip_sha256'])

    def test_console_warnings_calculation_count_and_capture_gap(self):
        text=(E/'FT-56_revised_lossy_batch_console_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(text.count('warn - The operation scenario data is incomplete'),2)
        self.assertEqual(text.count('info - Calculating load flow'),624)
        self.assertNotIn('Traceback',text)
        self.assertFalse(any(line.startswith('err ') for line in text.splitlines()))
        case=re.search(r'MCP Lossy [a-f0-9]{8}',self.d['temporary_command']['path']).group()
        self.assertIn(case+' activated.',text)
        self.assertIn(case+' deactivated.',text)
        self.assertIn("Python Script 'MCP Lossy Accurate Full Batch' successfully executed",text)
        self.assertNotIn('LOSSY_LINEAR_ACCURATE_BATCH_RESULT_FILE:',text)
        self.assertNotIn('"success": true',text)
        self.assertIn('omits printed result paths and final JSON summary',self.p['final_console_capture_gap'])
        earlier=(E/'FT-56_solver_accuracy_console_pasted_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(earlier.count('warn - The operation scenario data is incomplete'),2)

    def test_support_limits_remain_explicit(self):
        for phrase in ('Yzn','lossy fault/grounding interactions','physical core/limb behavior','saturation/RMS/EMT combinations',
                       'unrestricted Block sizing/sampling','complete Table 12 characteristic/sampling'):
            self.assertIn(phrase,self.p['unsupported'])
        for phrase in ('not byte-identical','not every native attribute','not all sample combinations'):
            self.assertIn(phrase,' '.join(self.p['disclosures']))
