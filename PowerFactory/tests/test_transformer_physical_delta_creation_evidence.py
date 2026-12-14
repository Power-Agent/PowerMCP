"""FT-54 complete supplied captures; offline verification, not an engine rerun."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence

E=Path(__file__).resolve().parents[1]/'evidence'
P=E/'FT-54_raw/previews'
C=E/'FT-54_raw/creations'


def load(path):
    return json.loads(evidence_path(path).read_text(encoding='utf-8'))


def documents(path):
    remaining=path.read_text(encoding='utf-8').strip()
    docs=[]
    while remaining:
        value,end=json.JSONDecoder().raw_decode(remaining)
        docs.append(value)
        remaining=remaining[end:].strip()
    return docs


def plan_hash(args,response):
    p=args['parameters']
    payload=dict(component='transformer',catalog_id=response['catalog_id'],resolved_item=response['item'])
    for k in ('voltage_class','vector_group','clock_number','transformer_name','type_name','high_voltage_bus_name','low_voltage_bus_name','seed','out_of_service'):
        payload[k]=p[k]
    payload.update(rated_power_mva=float(p['rated_power_mva']),nominal_frequency_hz=float(p['nominal_frequency_hz']),requested_grid_name=p['grid_name'],
        resolved_grid=response['target']['grid'],resolved_high_voltage_bus=response['target']['high_voltage_bus'],resolved_low_voltage_bus=response['target']['low_voltage_bus'])
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


class PhysicalDeltaCreationEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.before=load(E/'FT-54_creator_baseline_lab_pc.json')
        self.after=load(E/'FT-54_creator_verify_lab_pc.json')
        self.previews=load(P/'FT54_previews_capture_manifest.json')['previews']
        self.creations=load(C/'FT54_creation_capture_manifest.json')['creation_objects']

    def test_hashes_sanitization_and_support_disclosures(self):
        p=load(E/'FT-54_provenance.json')
        self.assertIn('not an independent engine rerun',p['classification'])
        self.assertFalse(p['defaults_changed'])
        self.assertGreaterEqual(len(p['archived_files']),140)
        self.assertIn('Integrated electrical-response certification',p['unsupported'])
        for item in p['archived_files']:
            raw=evidence_path(item['path']).read_bytes().replace(b'\r\n',b'\n')
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'],item['path'])
            assert_sanitized_evidence(self, raw)
        for phrase in ('client-compiled','nt2ag','Summary Grid','rejected PSCAD','not separately supplied','nine scenario warnings'):
            self.assertIn(phrase,' '.join(p['disclosures']))

    def test_runtime_reconstructions_and_original_baseline_hash(self):
        p=load(E/'FT-54_provenance.json')
        scripts=[i for i in p['archived_files'] if 'runtime_sha256' in i]
        self.assertEqual(len(scripts),3)
        for item in scripts:
            name=Path(item['path']).name
            expected=self.after['launcher_sha256'] if name=='lab_physical_delta_creator_verify.py' else self.after['script_sha256'][name]
            self.assertEqual(expected,item['runtime_sha256'])
            self.assertTrue(item['reconstruction_hash_matches'])
            self.assertEqual(item['reconstruction_sha256'],expected)
            self.assertNotIn('supplied_sha256',item)
            compile(evidence_path(item['path']).read_text(encoding='utf-8'),name,'exec')
        original=next(i for i in p['archived_files'] if i['path']=='FT-54_creator_baseline_lab_pc.json')
        self.assertEqual(original['supplied_sha256'],self.after['baseline_sha256'])
        self.assertEqual(self.before['script_sha256'],self.after['script_sha256'])

    def test_eight_preview_inputs_offloads_and_plan_hashes(self):
        requests=load(P/'physical_delta_creator_requests.json')
        audit={r['identity']:r for r in load(E/'FT-54_preview_plan_hash_audit.json')}
        self.assertEqual(len(self.previews),8)
        self.assertEqual(len({r['identity'] for r in self.previews}),8)
        for entry,request in zip(self.previews,requests):
            args=load(P/entry['input_file'])
            response=load(P/entry['extracted_native_response'])
            env=load(P/entry['extracted_client_envelope'])
            self.assertEqual(args,request)
            self.assertEqual(json.loads(env['result']),response)
            self.assertEqual(documents(P/entry['original_tool_output_offload']),[response,env])
            self.assertEqual(response['target']['transformer_name'],entry['identity'])
            self.assertTrue(response['success'])
            self.assertTrue(all(not response[k] for k in ('applied','type_created','transformer_created')))
            self.assertEqual(args['parameters']['confirmation'],'')
            self.assertTrue(args['parameters']['out_of_service'])
            self.assertFalse(args['parameters']['open_digsilent'])
            row=audit[entry['identity']]
            self.assertEqual(plan_hash(args,response),row['archived_sanitized_plan_sha256'])
            self.assertTrue(row['original_hash_verified_before_sanitization'])
            self.assertTrue(response['confirmation_required'].endswith(' plan='+row['original_plan_sha256']))

    def test_creations_match_approved_inputs_and_retained_values(self):
        previews={e['identity']:e for e in self.previews}
        self.assertEqual(len(self.creations),8)
        for entry in self.creations:
            pe=previews[entry['identity']]
            old=load(P/pe['input_file'])
            preview=load(P/pe['extracted_native_response'])
            old['parameters']['confirmation']=preview['confirmation_required']
            self.assertEqual(load(C/entry['creation_input']),old)
            result=load(C/entry['creation_native_response'])
            env=load(C/entry['creation_client_envelope'])
            self.assertEqual(documents(C/entry['creation_tool_output_offload']),[result,env])
            self.assertEqual(json.loads(env['result']),result)
            self.assertTrue(all(result[k] for k in ('success','applied','type_created','transformer_created')))
            self.assertEqual(result['confirmation_required'],preview['confirmation_required'])
            self.assertEqual(result['target'],preview['target'])
            self.assertEqual(result['created_type'],entry['type_full_path'])
            self.assertEqual(result['created_transformer'],entry['element_full_path'])
            for kind,key in (('type_attributes','retained_zero_sequence_attributes'),('derived_type_attributes','retained_zero_sequence_derived_attributes'),('element_attributes','retained_element_attributes')):
                for field,value in preview['item']['zero_sequence'][kind].items():
                    actual=result[key][field]
                    self.assertTrue(math.isclose(actual,value,rel_tol=1e-5,abs_tol=1e-7) if isinstance(value,(int,float)) else actual==value,field)

    def test_earlier_query_gaps_are_filled_only_by_final_verification(self):
        types=load(C/'creation_readback/readback_types_native_response.json')['results']
        elements=load(C/'creation_readback/readback_elements_native_response.json')['results']
        self.assertEqual((len(types),len(elements)),(8,8))
        for row in types:
            self.assertFalse(row.get('errors'))
            for field in ('nt2ag','uk0tr','ur0tr'):
                self.assertNotIn(field,row['values'])
                self.assertIn(field,self.after['state']['types'][row['full_name']])
            for field,value in row['values'].items():
                actual=self.after['state']['types'][row['full_name']].get(field)
                # Positive-sequence split inputs were not part of reader snapshots.
                expected=.5 if field in ('itrdr','itrdl') else actual
                self.assertTrue(math.isclose(value,expected,rel_tol=1e-5,abs_tol=1e-7) if isinstance(value,(int,float)) else value==expected,field)
        for row in elements:
            self.assertNotIn('bushv',row['values'])
            self.assertNotIn('buslv',row['values'])
            for field in ('bushv','buslv'):
                self.assertIn(field,self.after['state']['elements'][row['full_name']])

    def test_312_final_type_checks_and_declared_measurement_controls(self):
        self.assertEqual(len(self.after['rows']),8)
        count=0
        for row in self.after['rows']:
            self.assertTrue(row['passed'])
            actual=self.after['state']['types'][row['type']]
            self.assertEqual(actual['iIntDelta'],1)
            for field,expected in row['expected_type'].items():
                value=actual[field]
                self.assertTrue(math.isclose(value,expected,rel_tol=1e-5,abs_tol=1e-7) if isinstance(expected,(int,float)) else value==expected,field)
                count+=1
            label=row['label']
            x1=math.sqrt(.15**2-.00405**2)
            h,l,t=complex(.0015,.35*x1),complex(.00255,.65*x1),int(label[-1])*complex(.0009,.18)
            self.assertEqual(actual['iLimb'],int(label[1]))
            for suffix,z in dict(hls=h+l-l*l/(l+t),hlo=h+t,lho=l+t).items():
                self.assertTrue(math.isclose(actual['r0pu_'+suffix],z.real,rel_tol=1e-5,abs_tol=1e-7))
                self.assertTrue(math.isclose(actual['x0pu_'+suffix],z.imag,rel_tol=1e-5,abs_tol=1e-7))
        self.assertEqual(count,312)

    def test_existing_fields_context_and_exact_inventory_additions(self):
        before,after=self.before['state'],self.after['state']
        self.assertTrue(self.after['success'] and self.after['existing_recorded_fields_and_inventory_unchanged'])
        for key in ('project','case','scenario','calculation_relevant_physical_grids'):
            self.assertEqual(before[key],after[key])
        self.assertEqual(len(after['calculation_relevant_physical_grids']),11)
        added=self.after['added_paths']
        self.assertEqual({k:len(v) for k,v in added.items()},dict(types=8,elements=8,cubicles=16,switches=16))
        for kind in ('types','elements','buses','grids','cubicles','switches'):
            self.assertEqual({p:after[kind].get(p) for p in before[kind]},before[kind])
            self.assertEqual(set(after[kind])-set(before[kind]),set(added.get(kind,[])))
        newphysical=set(added['elements'])|set(added['cubicles'])|set(added['switches'])
        self.assertEqual(set(after['physical_inventory']),set(before['physical_inventory'])|newphysical)
        for report in (self.before,self.after):
            self.assertFalse(report['model_writes'] or report['calculations_run'])

    def test_connections_switches_and_historical_disclosures(self):
        state=self.after['state']
        for row in self.after['rows']:
            tr=state['elements'][row['transformer']]
            self.assertEqual(tr['outserv'],1)
            self.assertEqual(tr['typ_id'],row['type'])
            for k in ('neutConfig','cgnd_h','cgnd_l','re0tr_h','xe0tr_h','re0tr_l','xe0tr_l'):
                self.assertEqual(tr[k],0)
            for field,side,v in (('bushv','HV',380),('buslv','LV',110)):
                cub=tr[field]
                self.assertEqual(state['cubicles'][cub]['obj_id'],row['transformer'])
                bus=cub.rsplit('\\',1)[0]
                self.assertTrue(bus.endswith(f'MCP YNyn {side} {v} {int(row["frequency_hz"])}.ElmTerm'))
                self.assertEqual(state['buses'][bus],dict(uknom=v,outserv=1))
                switches=[s for p,s in state['switches'].items() if p.rsplit('\\',1)[0]==cub]
                self.assertEqual(switches,[dict(on_off=1,aUsage='cbk')])
        text=(E/'FT-54_preflight_client_transcript.txt').read_text(encoding='utf-8')
        self.assertIn('PowerMCP-PSCAD',text)
        self.assertIn('Tool execution failed',text)
        # Captured pending status is historical, not rewritten to today's claim.
        first=load(P/self.previews[0]['extracted_native_response'])
        self.assertIn('pending',first['item']['zero_sequence']['validation'])


if __name__=='__main__':
    unittest.main()
