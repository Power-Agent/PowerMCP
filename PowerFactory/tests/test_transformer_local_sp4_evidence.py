"""FT-60 offline evidence arithmetic/privacy; never import configured scripts."""
import ast
import hashlib
import itertools
import json
import math
import re
import unittest
from collections import Counter
from functools import lru_cache
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence
from test_transformer_lossy_fault_evidence import solve,fault_reference as prior_fault_reference
from test_transformer_lossy_linear_evidence import nodal_reference,TOL

E=Path(__file__).resolve().parents[1]/'evidence'
P=json.loads((E/'FT-60_local/provenance.json').read_text(encoding='utf-8'))
ATTEMPTS={a['role']:a for a in P['attempts']}


@lru_cache(maxsize=2)
def load(role):return json.loads((E/ATTEMPTS[role]['result_path']).read_text(encoding='utf-8'))


def scoped(state):
    state=json.loads(json.dumps(state));parent=r'\<user>.IntUser\test.IntPrj\Study Cases.IntPrjfolder\Case 1.IntCase\Graphics Board.SetDesktop'
    allowed={parent+'\\'+label+'.SetTabgroup':label for label in ('Docked Tab Group','Docked Tab Group (1)','Floating Tab Group (1)')}
    objects=state['objects']
    if len({o['path'] for o in objects})!=len(objects) or state['object_count']!=len(objects) or state['class_counts']!=dict(Counter(o['class_name'] for o in objects)):
        raise AssertionError('Recorded inventory counts differ')
    for row in objects:
        if row['path'] in allowed:
            if row['class_name']!='SetTabgroup' or row['parent']!=parent or row['attributes']!={'loc_name':dict(available=True,value=allowed[row['path']],unit=' ',description='Name')}:
                raise AssertionError('Unexpected fields in exact GUI exception')
    state['objects']=[o for o in objects if o['path'] not in allowed]
    state['object_count']=len(state['objects']);state['class_counts']=dict(Counter(o['class_name'] for o in state['objects']))
    return state


def fault_reference(c,scenario,lossless):
    g=0. if lossless else c['pfe']/(1000*c['sn']);i=0. if lossless else c['curmg']/100
    y=complex(g,-math.sqrt(i*i-g*g));z=complex(c['r1'],c['x1'])/2
    # Full passive nodal T with source impedance, not the runner's scalar reduction.
    source=.1*complex(.1,1)/math.sqrt(1.01)
    positive=solve([[1/z,-1/z,0],[-1/z,2/z+y,-1/z],[0,-1/z,1/z+1/source]],[1,0,0])[0]
    outlet=solve([[1/z,-1/z],[-1/z,2/z+y]],[0,1/z])[0]
    zero=complex(c['r0']*scenario['rscale'],c['x0']*scenario['xscale'])+3*complex(scenario['rn_pu'],scenario['xn_pu'])
    a=complex(-.5,math.sqrt(3)/2);transform=[[1,1,1],[1,a*a,a],[1,a,a*a]]
    inverse=[[1/3,1/3,1/3],[1/3,a/3,a*a/3],[1/3,a*a/3,a/3]]
    matrix=[[sum(transform[j][k]*v*inverse[k][l] for k,v in enumerate((zero,positive,positive))) for l in range(3)] for j in range(3)]
    ib=c['sn']/(math.sqrt(3)*c['lv'])
    phases=solve(matrix,[outlet,outlet*a*a,outlet*a]);earth=abs(outlet/matrix[0][0])*ib
    return dict(three_phase_ka=abs(phases[0])*ib,earth_fault_ka=earth,hv_I0_ka=0.,lv_I0_ka=earth/3)


def compare(testcase,actual,expected):
    testcase.assertEqual(set(actual),set(expected))
    for key,v in expected.items():
        group='voltage' if key.endswith('_u_pu') else 'current' if key.endswith('_i_ka') else 'power'
        t=TOL[group];testcase.assertTrue(math.isclose(actual[key],v,rel_tol=t['relative'],abs_tol=t['absolute']),key)


class LocalEvidenceTest(unittest.TestCase):
    def test_hashes_complete_runtime_reconciliation_and_privacy(self):
        self.assertEqual(len(P['attempts']),16);self.assertEqual(len(P['archived_files']),114)
        for item in P['archived_files']:
            raw=evidence_path(item['path']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'],item['path'])
            assert_sanitized_evidence(self,raw)
            if item.get('source_name','').endswith('.py'):ast.parse(raw.decode('utf-8'))
        assert_sanitized_evidence(self,(E/'FT-60_local/provenance.json').read_bytes())
        self.assertTrue(P['originals_verified_unchanged']);self.assertFalse(P['defaults_changed'] or P['creator_support_changed'])
        records={r['path']:r for r in P['archived_files']}
        for attempt in P['attempts']:
            for entry in attempt['runtime_hashes']:
                self.assertEqual(entry['recorded_sha256'],entry['verified_sha256'])
                self.assertEqual(entry['verified_sha256'],records[entry['archived_path']]['original_sha256'])
            for entry in attempt['zip_entries']:self.assertEqual(entry['raw_sha256'],records[entry['archived_path']]['original_sha256'])
        self.assertGreater(sum(len(a['runtime_hashes']) for a in P['attempts']),200)

    def test_baseline_and_original_sp4_failed_verdict_not_overridden(self):
        b=load('baseline');self.assertTrue(b['state_unchanged'] and b['inventory_query_complete'] and b['state_reads_complete'])
        self.assertFalse(b['calculations_run'] or b['model_writes_performed'])
        d=load('sp4_native');self.assertFalse(d['success'] or d['validation_passed']);self.assertEqual(d['calculation_executions'],240)
        self.assertEqual(scoped(d['existing_before']['scoped_snapshot']),scoped(d['existing_after']['scoped_snapshot']))
        first=load('assessment_initial');self.assertFalse(first['scoped_assessment_passed'])
        final=load('assessment_final');self.assertTrue(final['scoped_assessment_passed']);self.assertFalse(final['native_verdict_overridden'] or final['powerfactory_called'] or final['calculations_rerun'])

    def test_table12_mapping_is_not_emt_validation(self):
        d=load('table12_licence_stop');self.assertTrue(d['mapping_passed']);self.assertEqual(len(d['mapping_rows']),6)
        self.assertFalse(d['success'] or d['validation_passed']);self.assertEqual(d['completed_emt_runs'],0)
        self.assertTrue(any('licen' in e.lower() for e in d['native_errors_new']))
        self.assertTrue(d['restored'] and d['cleanup_ok']);self.assertEqual(d['remaining_objects'],[])

    def test_scoped_sp4_numerical_results_independent_of_failed_native_verdict(self):
        d=load('sp4_native');pairs=gates=0
        for case in d['cases']:
            for row in case['rows']:
                expected=prior_fault_reference(case['control'],row)
                for key,v in expected.items():
                    self.assertTrue(math.isclose(row['reference'][key],v,rel_tol=1e-10,abs_tol=1e-11))
                    self.assertTrue(math.isclose(row['actual'][key],v,rel_tol=.005,abs_tol=1e-5))
                pairs+=1
                for key in ('no_load_before_3psc','no_load_before_spgf'):
                    c=dict(case['control'],pfe=0.,curmg=0.) if row['lossless_control'] else case['control']
                    supply='LV' if row['fault_side']=='HV' else 'HV'
                    compare(self,row[key]['actual'],nodal_reference(c,supply,0.));gates+=1
        self.assertEqual((pairs,gates),(40,80));self.assertFalse(d['success'] or d['validation_passed'])

    def test_truncation_false_cleanup_and_exact_target_correction_preserved(self):
        d=load('lossy_truncation');self.assertFalse(d['success']);self.assertTrue(d['cleanup_ok']);self.assertEqual(d['remaining_objects'],[])
        self.assertFalse(d['strict_non_gui_recorded_state_unchanged']);self.assertEqual(len(d['all_inventory_changes']['added']),1)
        target=d['all_inventory_changes']['added'][0]
        self.assertEqual(len(target.rsplit('\\',1)[1].removesuffix('.TypTr2')),40)
        self.assertEqual(len(d['owned_root_paths'][0].rsplit('\\',1)[1].removesuffix('.TypTr2')),45)
        fixed=load('exact_cleanup');self.assertTrue(fixed['success'] and fixed['qualified_recorded_state_restored'] and fixed['failed_json_preserved'])
        self.assertEqual(fixed['target'],target);self.assertEqual(fixed['delete_calls'],1)

    def test_no_load_failure_and_solver_diagnostic_keep_acceptance(self):
        d=load('lossy_no_load_stop');self.assertFalse(d['success']);self.assertEqual(d['executed_command_counts'],dict(ComLdf=11,ComShc=10))
        self.assertEqual([k for k,v in d['failed_no_load_gate']['checks'].items() if not v['passed']],['LV_i_ka'])
        self.assertGreater(d['failed_no_load_gate']['actual']['LV_i_ka'],1e-7)
        a=load('solver_diagnostic');self.assertTrue(a['success'] and a['diagnostic_completed']);self.assertFalse(a['validation_passed'])
        self.assertEqual([r['all_reference_checks_passed'] for r in a['rows']],[False,True,True,True,False])
        self.assertEqual(a['acceptance_unchanged']['no_load'],TOL)
        self.assertEqual(a['rows'][1]['requested'],dict(errlf=.0001,allowedBusErrMv=.0001,allowedBusErrLv=.0001,erreq=.1))

    def test_complete_native_counts_and_strict_state(self):
        for role,total in (('yzn_linear',448),('lossy_full',400),('corners',960),('loaded_final',192)):
            d=load(role)
            for key in ('success','mapping_passed','diagnostic_completed','validation_passed','restored','cleanup_ok','scripts_unchanged','strict_non_gui_recorded_state_unchanged'):self.assertIs(d[key],True)
            self.assertEqual(d['actual_counts'],d['plan']['planned_counts']);self.assertEqual(d['actual_counts']['total_calculation_commands'],total)
            self.assertEqual(d['remaining_objects'],[]);self.assertEqual(d['native_errors_new'],[]);self.assertEqual(d['cleanup_errors'],[])
            self.assertEqual(scoped(d['existing_before']),scoped(d['existing_after']))
        self.assertFalse(load('loaded_final')['full_recorded_state_unchanged'])

    def test_all_yzn_faults_and_no_load_gates_independent(self):
        count=0
        for role in ('yzn_linear','lossy_full','corners'):
            d=load(role)
            for case in d['cases']:
                c=case['control']
                for row in case['rows']:
                    lossless=role=='yzn_linear' or row['lossless_control']
                    values=fault_reference(c,row['scenario'],lossless)
                    for key,v in values.items():
                        self.assertTrue(math.isclose(row['reference'][key],v,rel_tol=1e-11,abs_tol=1e-11))
                        self.assertTrue(math.isclose(row['actual'][key],v,rel_tol=.005,abs_tol=1e-5));count+=1
                    for key in ('no_load_before_3psc','no_load_before_spgf'):
                        gate=row[key];control=dict(c,pfe=0.,curmg=0.) if lossless else c
                        expected=nodal_reference(control,'HV',0.)
                        if role=='yzn_linear':
                            # The older lossless gate only recorded terminal voltages.
                            for k in ('HV_u_pu','LV_u_pu'):
                                measured=gate.get('actual',gate).get(k)
                                if measured is not None:self.assertTrue(math.isclose(measured,expected[k],rel_tol=1e-5,abs_tol=1e-5))
                        else:
                            compare(self,gate['actual'],expected);self.assertTrue(gate['passed'])
                self.assertTrue(case['reference_passed'])
                for row in case['increments']:
                    self.assertTrue(row['passed'])
                for row in case['decoupling']:self.assertTrue(row['passed'])
        self.assertEqual(count,(96+84+224)*4)

    def test_corner_pair_coverage_source_endpoints_and_limits(self):
        p=load('corners')['plan'];self.assertEqual(len(p['controls']),32)
        for sn,hz in itertools.product((.16,.25),(50.,60.)):
            rows=[r for r in p['controls'] if r['sn']==sn and r['frequency_hz']==hz]
            for a,b in itertools.combinations(p['design']['factors'],2):self.assertEqual({(r['corner_bits'][a],r['corner_bits'][b]) for r in rows},set(itertools.product((0,1),repeat=2)))
            self.assertEqual({(r['corner_bits']['copper_loss'],r['corner_bits']['r0_ratio'],r['corner_bits']['x0_ratio']) for r in rows},set(itertools.product((0,1),repeat=3)))
            for r in rows:
                for field,key,scale in (('pcu','P_k',1),('pfe','P_l',1),('curmg','I_l',100),('uk','u_k',100)):
                    limits=r['source_nameplate'][key];self.assertIn(r[field],{scale*limits['min'],scale*limits['max']})
                self.assertAlmostEqual(math.hypot(r['r1'],r['x1']),r['uk']/100)
        self.assertIn('Not the full',p['design']['exclusions'])

    def test_loaded_def_stop_and_checkpoint_failure_not_spliced(self):
        d=load('loaded_def_stop');self.assertFalse(d['success']);self.assertEqual(d['executed_command_counts'],{})
        mode=next(m for m in d['fresh_load_metadata']['HV'] if m['attribute']=='mode_inp');self.assertEqual(mode['value'],'DEF')
        io=load('loaded_io_stop');self.assertFalse(io['success'] or io['validation_passed']);self.assertEqual(io['executed_command_counts'],dict(ComLdf=79))
        self.assertIn('[WinError 5]',io['error']);self.assertEqual(sum('actual' in r for c in io['cases'] for r in c['rows']),79)
        self.assertTrue(io['cleanup_ok'] and io['strict_non_gui_recorded_state_unchanged']);self.assertFalse(io['full_recorded_state_unchanged'])
        self.assertEqual(scoped(io['existing_before']),scoped(io['existing_after']))
        for v in io['native_pq_mode_verification'].values():self.assertTrue(v['passed']);self.assertEqual(v['before']['value'],'DEF')
        temporary=load('loaded_io_temporary');self.assertFalse(temporary['success']);self.assertFalse(temporary['diagnostic_completed'])
        self.assertNotEqual(ATTEMPTS['loaded_io_temporary']['original_sha256'],ATTEMPTS['loaded_final']['original_sha256'])

    def test_loaded_all_192_rows_and_128_regulation_checks(self):
        d=load('loaded_final');count=regulation=0
        self.assertEqual(d['plan']['acceptance'],TOL)
        for case in d['cases']:
            self.assertEqual(len(case['rows']),6)
            for row in case['rows']:
                expected=nodal_reference(case['control'],row['supply_side'],row['loading_pu'])
                for key,value in expected.items():self.assertTrue(math.isclose(row['reference'][key],value,rel_tol=1e-10,abs_tol=1e-10))
                compare(self,row['actual'],expected);self.assertTrue(row['reference_passed']);count+=1
                self.assertTrue(all(v['passed'] for v in row['checks'].values()))
            for r in case['regulation']:
                self.assertTrue(r['passed']);self.assertTrue(math.isclose(r['actual_drop_pu'],r['reference_drop_pu'],rel_tol=1e-5,abs_tol=1e-5));regulation+=1
        self.assertEqual((count,regulation),(192,128))

    def test_retry_recovery_model_invariance_and_artifact_preservation(self):
        d=load('loaded_final');events=d['checkpoint_io']['retry_events']
        self.assertEqual(len(events),4);self.assertTrue(all(e['winerror']==5 and e['attempt']==1 and e['will_retry'] for e in events))
        self.assertEqual(d['checkpoint_io']['max_attempts'],6);self.assertAlmostEqual(d['checkpoint_io']['maximum_backoff_seconds'],3.85)
        for k in ('failed_loaded_attempt_preserved','checkpoint_failed_artifacts_preserved','previous_batch_unchanged'):self.assertIs(d[k],True)
        for role in ('lossy_full','corners','loaded_final'):
            r=load(role);self.assertAlmostEqual(r['model_equation_setting_read_only']['value'],.1)
            self.assertFalse(any(w['attribute']=='erreq' for w in r['writes']))
            self.assertTrue(all(s['target']==.0001 for s in r['solver_accuracy']))

    def test_warnings_and_supplied_capture_limits_remain_explicit(self):
        for a in P['attempts']:
            console=a['console']
            self.assertTrue(console['capture_limit'])
            if console['path']:
                text=(E/console['path']).read_text(encoding='utf-8')
                self.assertEqual(len(re.findall(r'^warn\s*-',text,re.M)),console['warning_lines'])
                self.assertEqual('RESULT_FILE:' in text,console['has_final_result_marker'])
        for role in ('loaded_final','loaded_io_stop','corners','solver_diagnostic','lossy_full'):
            self.assertEqual(ATTEMPTS[role]['console']['warning_lines'],2)
        self.assertFalse(ATTEMPTS['loaded_io_stop']['console']['has_final_result_marker'])
        self.assertIsNone(ATTEMPTS['table12_licence_stop']['console']['path'])

    def test_exact_gui_exception_rejects_equipment_or_extra_layout_changes(self):
        before=load('loaded_final')['existing_before'];after=load('loaded_final')['existing_after']
        mutated=json.loads(json.dumps(after));next(r for r in mutated['objects'] if r['class_name']=='TypTr2')['attributes']['pfe']['value']+=1
        self.assertNotEqual(scoped(before),scoped(mutated))
        mutated=json.loads(json.dumps(after));row=next(r for r in mutated['objects'] if r['path'].endswith(r'Case 1.IntCase\Graphics Board.SetDesktop\Docked Tab Group.SetTabgroup'));row['attributes']['extra']=dict(value=1)
        with self.assertRaises(AssertionError):scoped(mutated)

    def test_no_native_or_configured_script_imports(self):
        self.assertIn('Yzn creator/catalog support',P['unsupported']);self.assertFalse(P['defaults_changed'] or P['creator_support_changed'])
        source=Path(__file__).read_text(encoding='utf-8');tree=ast.parse(source)
        modules=[n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        self.assertFalse(any(m.startswith(('powerfactory','yp_core','yc_core','yr_checkpoint')) for m in modules))

    def test_no_high_confidence_credential_patterns_in_new_archive(self):
        patterns=[re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
                  re.compile(rb'\bgh[pousr]_[A-Za-z0-9]{30,}\b'),
                  re.compile(rb'\bAKIA[A-Z0-9]{16}\b'),re.compile(rb'\bBearer [A-Za-z0-9._-]{24,}\b')]
        for item in P['archived_files']:
            raw=evidence_path(item['path']).read_bytes()
            for pattern in patterns:self.assertIsNone(pattern.search(raw),'Credential-like material in '+item['path'])


if __name__=='__main__':unittest.main()
