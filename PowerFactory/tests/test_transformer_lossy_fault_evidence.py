"""FT-57 arithmetic/provenance regression; never execute configured Lab scripts."""
import ast
import hashlib
import json
import math
import re
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence
from test_transformer_lossy_linear_evidence import nodal_reference as no_load_reference

E=Path(__file__).resolve().parents[1]/'evidence'


def load(name):return json.loads(evidence_path(name).read_text(encoding='utf-8'))


def solve(matrix,rhs):
    a=[list(r)+[v] for r,v in zip(matrix,rhs)]
    for column in range(len(a)):
        pivot=max(range(column,len(a)),key=lambda i:abs(a[i][column]))
        a[column],a[pivot]=a[pivot],a[column]
        value=a[column][column]
        if abs(value)<1e-20:raise AssertionError('Singular independent reference')
        a[column]=[v/value for v in a[column]]
        for i in range(len(a)):
            if i==column:continue
            coefficient=a[i][column]
            a[i]=[x-coefficient*y for x,y in zip(a[i],a[column])]
    return [r[-1] for r in a]


def passive_network(fault,opposite,shunt,source):
    """Unit-current injection at a three-node passive T, source impedance grounded."""
    a,b,s=1/fault,1/opposite,1/source
    v=solve([[a,-a,0],[-a,a+b+shunt,-b],[0,-b,b+s]],[1,0,0])
    return v[0],v[2]/source


def fault_reference(c,row):
    side=row['fault_side'];other='LV' if side=='HV' else 'HV'
    g=0. if row['lossless_control'] else c['pfe']/(1000*c['sn'])
    excitation=0. if row['lossless_control'] else c['curmg']/100
    y=complex(g,-math.sqrt(excitation*excitation-g*g))
    leakage=complex(c['r1'],c['x1'])/2
    # Independent prefault nodal equations: fixed slack terminal=1 pu, open outlet.
    centre,outlet=solve([[2/leakage+y,-1/leakage],[-1/leakage,1/leakage]],[1/leakage,0])
    source=.1*complex(.1,1)/math.sqrt(1.01)
    positive,_=passive_network(leakage,leakage,y,source)
    rh=3*row['neutral_h_ohm']/(c['hv']**2/c['sn'])
    rl=3*row['neutral_l_ohm']/(c['lv']**2/c['sn'])
    transfer=0j
    if c['low']=='YN':
        if c['family']=='physical_delta':
            h=complex(.0015,.35*c['x1']);l=complex(.00255,.65*c['x1'])
            t=c['delta_impedance_scale']*complex(.0009,.18)
        else:
            total=complex(c['r0'],c['x0']);h=.9*total;l=.1*total;t=1j*c['mag_ratio']*abs(total)
        h+=rh;l+=rl
        fault,opposite=(h,l) if side=='HV' else (l,h)
        zero,transfer=passive_network(fault,opposite,1/t,row['source_x0_ratio']*source)
    else:
        if c['low']!='D' or side!='HV':raise AssertionError('Unsupported independent fault reference')
        zero=complex(c['r0'],c['x0'])+rh
    i0=outlet/(2*positive+zero)
    kv=c['hv'] if side=='HV' else c['lv'];otherkv=c['lv'] if other=='LV' else c['hv']
    bases={side:c['sn']/(math.sqrt(3)*kv),other:c['sn']/(math.sqrt(3)*otherkv)}
    currents={side:abs(i0)*bases[side],other:abs(i0*transfer)*bases[other]}
    return dict(three_phase_ka=abs(outlet/positive)*bases[side],earth_fault_ka=3*abs(i0)*bases[side],
                hv_I0_ka=currents['HV'],lv_I0_ka=currents['LV'])


class LossyFaultEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=load('FT-57_lossy_fault_response_lab_pc.json');cls.p=load('FT-57_provenance.json')

    def test_hashes_runtime_reconciliation_and_privacy(self):
        self.assertEqual(len(self.p['archived_files']),25)
        for entry in self.p['archived_files']:
            raw=evidence_path(entry['path']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),entry['archived_sha256'],entry['path'])
            assert_sanitized_evidence(self,raw)
            if entry['path'].endswith('.py'):ast.parse(raw.decode('utf-8'))
        assert_sanitized_evidence(self,(E/'FT-57_provenance.json').read_bytes())
        self.assertEqual(self.p['entry_count'],23);self.assertTrue(self.p['all_entries_archived'])
        self.assertEqual(self.p['supplied_zip_sha256'],self.d['configured_scripts_zip_sha256'])
        self.assertEqual(len(self.p['runtime_hash_reconciliation']),21)
        for e in self.p['runtime_hash_reconciliation']:
            self.assertTrue(e['matches'])
            for key in ('supplied_entry_sha256','prepared_entry_sha256'):
                self.assertEqual(e['recorded_sha256'],e[key])
            self.assertEqual(self.d['script_sha256'][e['name']],e['recorded_sha256'])
        runtime=load('scripts/FT-57/runtime_manifest.json')
        self.assertEqual(runtime,self.d['script_sha256'])
        bundle=load('scripts/FT-57/fault_bundle_manifest.json')
        self.assertEqual(len(bundle),25)
        self.assertEqual({k:bundle[k] for k in runtime},runtime)
        self.assertEqual(len(set(bundle)-set(runtime)),4)

    def test_coverage_completion_and_scoped_preservation(self):
        d=self.d
        for k in ('success','diagnostic_completed','validation_passed','restored','cleanup_ok',
                  'existing_recorded_fields_and_inventory_unchanged','solver_accuracy_preflight_passed'):
            self.assertIs(d[k],True)
        self.assertIsNone(d.get('error'));self.assertEqual(d['phase'],'completed')
        self.assertEqual(d['remaining_objects'],[]);self.assertEqual(d['cleanup_errors'],[])
        self.assertEqual(d['existing_before'],d['existing_after'])
        self.assertEqual(d['command_counts'],dict(ComLdf=504,ComShc=504))
        self.assertEqual(d['calculation_executions'],1008)
        self.assertEqual(d['actual_counts'],d['plan']['planned_counts'])
        self.assertEqual(d['actual_counts'],dict(types=26,source_control_rows=168,fault_pairs=168,
            load_flow_executions=504,short_circuit_executions=504,total_executions=1008,loss_differential_checks=84))
        self.assertEqual([c['control'] for c in d['cases']],d['plan']['controls'])
        previous=load('FT-56_lossy_linear_batch_lab_pc.json')
        expected=[c for c in previous['plan']['controls'] if c['loss_sample']=='mid']
        self.assertEqual(d['plan']['controls'],expected)
        self.assertEqual({c['control']['family'] for c in d['cases']},{'YNyn','Block','physical_delta'})
        self.assertEqual({c['control']['frequency_hz'] for c in d['cases']},{50.,60.})
        self.assertTrue(all(c['measurements_completed'] and c['reference_passed'] for c in d['cases']))

    def test_all_faults_against_independent_nodal_reference(self):
        self.assertEqual(self.d['plan']['fault_acceptance']['relative'],.005)
        self.assertEqual(self.d['plan']['fault_acceptance']['absolute_ka'],1e-5)
        count=0
        for case in self.d['cases']:
            c=case['control']
            for row in case['rows']:
                expected=fault_reference(c,row)
                self.assertTrue(row['reference_passed'])
                for key,v in expected.items():
                    self.assertTrue(math.isclose(row['reference'][key],v,rel_tol=1e-11,abs_tol=1e-11),key)
                    self.assertTrue(math.isclose(row['actual'][key],v,rel_tol=.005,abs_tol=1e-5),key)
                    self.assertTrue(row['checks'][key]['passed']);count+=1
                port='hv_I0_ka' if row['fault_side']=='HV' else 'lv_I0_ka'
                self.assertTrue(math.isclose(3*row['actual'][port],row['actual']['earth_fault_ka'],rel_tol=.005,abs_tol=1e-5))
                for ch in row['channels']:
                    self.assertEqual(ch['unit'],ch['expected_unit']);self.assertTrue(math.isfinite(ch['value']))
        self.assertEqual(count,672)

    def test_all_no_load_gates_and_unchanged_tolerances(self):
        tol=dict(voltage=dict(relative=1e-5,absolute=1e-5),current=dict(relative=.005,absolute=1e-7),power=dict(relative=.005,absolute=2e-6))
        self.assertEqual(self.d['tolerances'],tol);self.assertEqual(self.d['plan']['no_load_acceptance'],tol)
        count=0
        for case in self.d['cases']:
            for row in case['rows']:
                c=dict(case['control'],pfe=0.,curmg=0.) if row['lossless_control'] else case['control']
                supply='LV' if row['fault_side']=='HV' else 'HV'
                expected=no_load_reference(c,supply,0.)
                for name in ('no_load_before_3psc','no_load_before_spgf'):
                    r=row[name]
                    for key,v in expected.items():
                        self.assertTrue(math.isclose(r['reference'][key],v,rel_tol=1e-8,abs_tol=1e-8),key)
                        group='voltage' if key.endswith('_u_pu') else 'current' if key.endswith('_i_ka') else 'power'
                        self.assertTrue(math.isclose(r['actual'][key],v,rel_tol=tol[group]['relative'],abs_tol=tol[group]['absolute']),key)
                        self.assertTrue(r['checks'][key]['passed'])
                    count+=1
        self.assertEqual(count,336)

    def test_source_controls_verify_voltage_without_fitted_inputs(self):
        count=0
        for case in self.d['cases']:
            for r in case['source_controls']:
                c=case['control'];kv=c['hv'] if r['supply_side']=='HV' else c['lv']
                expected=r['source_voltage_pu']*10*c['sn']/(math.sqrt(3)*kv)
                self.assertTrue(r['passed'])
                self.assertIn(r['source_voltage_pu'],(1.,.97));self.assertIn(r['kind'],('3psc','spgf'))
                self.assertTrue(math.isclose(r['expected_ka'],expected,rel_tol=1e-12))
                self.assertTrue(math.isclose(r['actual_ka'],expected,rel_tol=.005,abs_tol=1e-5))
                self.assertTrue(math.isclose(r['prefault_u_pu'],r['source_voltage_pu'],rel_tol=1e-5,abs_tol=1e-5))
                for ch in r['channels']:self.assertEqual(ch['unit'],ch['expected_unit'])
                count+=1
        self.assertEqual(count,168)

    def test_incremental_loss_checks_cannot_hide_omitted_loss_branch(self):
        tolerance=self.d['plan']['differential_acceptance']
        self.assertEqual((tolerance['relative'],tolerance['absolute_ka'],tolerance['conditioning_multiple']),(.02,1e-7,10.))
        count=0
        for case in self.d['cases']:
            for r in case['loss_differentials']:
                side,key=r['fault_side'],r['channel']
                zero=next(x for x in case['rows'] if x['lossless_control'] and x['fault_side']==side)
                lossy=next(x for x in case['rows'] if not x['lossless_control'] and x['fault_side']==side and x['scenario']=='baseline')
                want=lossy['reference'][key]-zero['reference'][key];actual=lossy['actual'][key]-zero['actual'][key]
                self.assertEqual(r['reference_change_ka'],want);self.assertEqual(r['measured_change_ka'],actual)
                self.assertGreaterEqual(abs(want),1e-6);self.assertTrue(r['conditioned'] and r['passed'])
                self.assertTrue(math.isclose(actual,want,rel_tol=.02,abs_tol=1e-7))
                self.assertFalse(math.isclose(0.,want,rel_tol=.02,abs_tol=1e-7));count+=1
        self.assertEqual(count,84)

    def test_native_configuration_and_solver_guards(self):
        self.assertEqual(self.d['solver_accuracy_guard_checks'],1008)
        names={'HV':'errlf','MV':'allowedBusErrMv','LV':'allowedBusErrLv'}
        self.assertEqual(self.d['read_only_method_template']['iopt_mde'],3)
        for case in self.d['cases']:
            c=case['control']
            for r in case['rows']:
                typ=r['retained_type'];element=r['retained_element'];supply=r['retained_supply']
                for key,v in dict(strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],r1pu=c['r1'],x1pu=c['x1'],itrdr=.5,itrdl=.5).items():
                    self.assertTrue(math.isclose(typ[key],v,rel_tol=1e-5,abs_tol=1e-8),key)
                self.assertEqual((typ['itrmt'],typ['itrldf'],typ['iHyster'],typ['itapch']),(0,0,0,0))
                self.assertEqual(typ['iIntDelta'],int(c['family']=='physical_delta'))
                for key in ('pfe','curmg'):
                    self.assertTrue(math.isclose(typ[key],0. if r['lossless_control'] else c[key],rel_tol=1e-5,abs_tol=1e-8))
                self.assertEqual(element['outserv'],0);self.assertEqual(supply['outserv'],0)
                self.assertEqual(supply['x0tx1'],r['source_x0_ratio']);self.assertEqual(supply['usetp'],1.)
                # Native input storage is float32; use the runner's existing
                # write/readback precision, not equality or altered response limits.
                for key,want in (('re0tr_h',r['neutral_h_ohm']),('re0tr_l',r['neutral_l_ohm'])):
                    self.assertTrue(math.isclose(element[key],want,rel_tol=1e-5,abs_tol=1e-8))
                self.assertEqual(set(r['solver_accuracy_readbacks']),set(names))
                for level,e in r['solver_accuracy_readbacks'].items():
                    self.assertEqual(e['attribute'],names[level]);self.assertEqual(e['unit'],'kVA')
                    self.assertTrue(0<e['value']<=.001000001)
                self.assertEqual({x['scenario'] for x in case['rows']},{'baseline','source_X0_x4','fault_side_neutral_R'})
        self.assertFalse(next(x for x in self.d['solver_accuracy_discovery'] if x['attribute']=='erreq')['verified'])

    def test_console_warnings_counts_and_capture_gap_are_preserved(self):
        text=(E/'FT-57_lossy_fault_console_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(len(text.splitlines()),8327)
        self.assertEqual(text.count('warn - The operation scenario data is incomplete'),2)
        self.assertEqual(text.count('info - Calculating load flow'),504)
        self.assertEqual(text.count('info - Load flow calculation successful'),504)
        self.assertEqual(text.count('info - Short-circuit calculation started'),504)
        self.assertEqual(text.count('info - Short-circuit calculation successfully executed'),504)
        self.assertNotIn('Traceback',text);self.assertFalse(any(re.match(r'^err\s*-',l) for l in text.splitlines()))
        case=re.search(r'MCP Lossy [a-f0-9]{8}',self.d['temporary_command']['path']).group()
        self.assertIn(case+' activated.',text);self.assertIn(case+' deactivated.',text)
        self.assertIn("Python Script 'MCP Lossy Fault Response Check' successfully executed",text)
        for marker in ('LOSSY_FAULT_PROGRESS','LOSSY_FAULT_RESPONSE_RESULT_FILE','LOSSY_FAULT_RESPONSE_SCRIPTS_ZIP','"diagnostic_completed"'):
            self.assertNotIn(marker,text)
        self.assertIn('not reconstructed',self.p['console_capture_gap'])
        self.assertIn('Recycle Bin',text)

    def test_defaults_unsupported_and_historical_failures_unchanged(self):
        for d in (self.d,self.p):self.assertFalse(d['defaults_changed'] or d['creator_support_changed'])
        for phrase in ('Yzn','loaded faults','loss endpoints and arbitrary sampled combinations','physical core/limb behavior',
            'saturation/RMS/EMT combinations','inrush/remanence/hysteresis','unrestricted Block sizing/sampling',
            'complete Table 12 characteristic/sampling','clock-angle/phasor certification'):
            self.assertIn(phrase,self.p['unsupported'])
        self.assertFalse(load('FT-56_lossy_initial_failure_lab_pc.json')['success'])
        self.assertFalse(load('FT-56_accuracy_preflight_stop_lab_pc.json')['success'])
        self.assertFalse(load('FT-56_solver_accuracy_lab_pc.json')['all_rows_reference_passed'])
        disclosure=' '.join(self.p['disclosures'])
        for phrase in ('not byte-identical','not every native attribute','not reconstructed','four offline'):
            self.assertIn(phrase,disclosure+' '+self.p['console_capture_gap'])
