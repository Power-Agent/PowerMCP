import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'seed'))
import test_lab_lossy_fault_response_check as fixture
import lab_lossy_fault_response_check as seed
from characteristics import author_table,current,excitation_reactance,sinusoidal_rms
import prepare_fault_endpoint as endpoint
import lab_remaining_mapping_check as mapping
import prepare_evidence as evidence
import audit_block_boundaries as block


class RemainingTest(unittest.TestCase):
    def gate(self):
        w=fixture.world()
        with patch.object(seed.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')):
            d=seed.run(w,lambda _:None)
        d['script_sha256']={n:seed.base.sha((HERE/'seed'/n).read_bytes()) for n in seed.RUNTIME}
        return d

    def test_polynomial_odd_continuous_knee_and_slope(self):
        for xmlin in (80.,240.):
            for psi in (1.2,1.225,1.25):
                for air in (.1,.15,.3):
                    knee=16/15*psi
                    for x in (0.,.5,knee,2.):self.assertAlmostEqual(current(-x,xmlin,air,psi),-current(x,xmlin,air,psi))
                    a=current(knee-1e-7,xmlin,air,psi);b=current(knee+1e-7,xmlin,air,psi)
                    self.assertTrue(math.isclose((b-a)/2e-7,1/air,rel_tol=1e-5))

    def test_source_table_is_explicitly_not_rms_quadrature(self):
        i,u=author_table(240.,.15,1.225)
        self.assertEqual(len(i),15);self.assertEqual(u[:2],[0.,1.11])
        self.assertTrue(all(b>a for a,b in zip(i,i[1:])))
        a=sinusoidal_rms(1.5,240.,.15,1.225,4096);b=sinusoidal_rms(1.5,240.,.15,1.225,8192)
        self.assertTrue(math.isclose(a,b,rel_tol=1e-6))
        self.assertFalse(math.isclose(a,i[-1],rel_tol=.01))

    def test_characteristic_matches_independent_native_equation(self):
        # Existing FT-41 evaluator uses the documented internal flux-scale form.
        spec=importlib.util.spec_from_file_location('prior_sat',HERE/'references/lab_transformer_emt_lossy_saturation_check.py')
        prior=importlib.util.module_from_spec(spec);spec.loader.exec_module(prior)
        for f in (-2.,-1.3,0.,.9,1.3,2.):
            self.assertTrue(math.isclose(current(f,240.,.15,1.225),prior.reference_current(f,240.,.15,1.225,15,2),rel_tol=1e-12,abs_tol=1e-12))

    def test_invalid_inputs_rejected(self):
        for x in (float('nan'),float('inf')):
            with self.assertRaises(ValueError):current(x,240.,.15,1.225)
        with self.assertRaises(ValueError):excitation_reactance(dict(pfe=1000.,sn=1.,curmg=1.))

    def test_evidence_archive_hash_and_path_gates(self):
        import io,zipfile,hashlib
        def archive(name):
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,'w') as z:z.writestr(name,'hello')
            return stream.getvalue()
        raw=archive('code.py');record=dict(configured_scripts_zip_sha256=hashlib.sha256(raw).hexdigest(),
            script_sha256={'code.py':hashlib.sha256(b'hello').hexdigest()})
        self.assertEqual(evidence.checked_archive(raw,record),{'code.py':b'hello'})
        with self.assertRaises(ValueError):evidence.checked_archive(raw+b' ',record)
        evil=archive('../escape.py');record['configured_scripts_zip_sha256']=hashlib.sha256(evil).hexdigest()
        with self.assertRaises(ValueError):evidence.checked_archive(evil,record)

    def test_redaction_is_not_publication_approval(self):
        texts=[r'\<user>.IntUser\test.IntPrj',r'C:\Users\<user>\artifact.json',r'\\<lab-host>\EES\Studenten\<user>\file']
        clean=evidence.redactor(texts)
        for text in texts:
            value=clean(text)
            self.assertNotIn('sampleaccount',value);self.assertNotIn('samplehost',value);self.assertNotIn('samplestudent',value)

    def test_mapping_plan_and_scalar_array_checker(self):
        p=json.loads((HERE/'mapping_plan.json').read_text())
        self.assertGreater(len(p['controls']),100)
        self.assertFalse(p['support_changed'] or p['defaults_changed'])
        self.assertTrue(mapping.equal([1.,2.],[1.,2.]))
        self.assertFalse(mapping.equal([1.,2.],[1.]))
        self.assertFalse(mapping.equal(float('nan'),1.))

    def test_temporary_mapping_never_calculates_and_cleans(self):
        w=fixture.world();w.PrintPlain=lambda _:None
        original=Path.read_text
        p=json.loads((HERE/'mapping_plan.json').read_text())
        controls=[next(c for c in p['controls'] if c['mapping_family']==f) for f in ('Yzn','saturation_table')]
        def read(path,*args,**kwargs):
            if path==HERE/'mapping_plan.json':return json.dumps(dict(p,controls=controls))
            return original(path,*args,**kwargs)
        with patch.object(seed.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')),patch.object(Path,'read_text',read):
            r=mapping.run(w,lambda _:None)
        self.assertTrue(r['success'],r.get('error'))
        self.assertFalse(r['validation_passed'] or r['calculations_run'])
        self.assertTrue(r['cleanup_ok'])
        self.assertEqual(len(r['mapping_rows']),2)
        self.assertEqual(r['existing_before'],r['existing_after'])

    def test_mapping_write_failure_preserves_existing_objects(self):
        w=fixture.world();w.PrintPlain=lambda _:None
        original=fixture.Node.SetAttribute
        def rejected(node,key,value):
            if key=='r1pu' and 'MCP Remaining Map ' in node.GetFullName():return 1
            return original(node,key,value)
        with patch.object(seed.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')),patch.object(fixture.Node,'SetAttribute',rejected):
            r=mapping.run(w,lambda _:None)
        self.assertFalse(r['success'])
        self.assertTrue(r['cleanup_ok'])
        self.assertEqual(r['existing_before'],r['existing_after'])

    def test_foreign_create_identity_never_written_or_deleted(self):
        w=fixture.world();w.PrintPlain=lambda _:None
        original=fixture.Node.CreateObject
        source=next(t for t in w.project.GetContents('*.TypTr2',1) if t.GetAttribute('loc_name')=='EvEMTBench Test Type 110-20')
        def foreign(node,cls,label):
            return source if label.startswith('MCP Remaining Map ') else original(node,cls,label)
        with patch.object(seed.base,'load_config',return_value=dict(project=w.project.GetFullName(),study_case='Case 1')),patch.object(fixture.Node,'CreateObject',foreign):
            r=mapping.run(w,lambda _:None)
        self.assertFalse(r['success']);self.assertIn('foreign object',r['error'])
        self.assertTrue(r['cleanup_ok']);self.assertEqual(r['existing_before'],r['existing_after'])

    def test_block_boundary_audit_does_not_promote_ratings(self):
        rows=block.build()['rows'];self.assertEqual(len(rows),24)
        self.assertTrue(all(r['response_validated'] is False for r in rows))
        lookup={(r['rating_mva'],r['hv_kv']):r for r in rows}
        self.assertFalse(lookup[(40.,345.)]['selector_accepts'])
        self.assertTrue(lookup[(math.nextafter(40.,math.inf),345.)]['selector_accepts'])
        self.assertEqual(lookup[(800.,345.)]['lv_kv'],21.)
        self.assertEqual(lookup[(math.nextafter(800.,math.inf),345.)]['lv_kv'],27.)
        self.assertFalse(lookup[(math.nextafter(1200.,math.inf),345.)]['selector_accepts'])

    def test_failed_or_unvalidated_ft57_rejected(self):
        d=self.gate()
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'gate.json'
            for key in ('success','validation_passed','cleanup_ok'):
                candidate=dict(d,**{key:False});p.write_text(json.dumps(candidate))
                with self.assertRaises(ValueError):endpoint.prerequisite(p)
            d['script_sha256']['lab_lossy_fault_reference.py']='0'*64
            p.write_text(json.dumps(d))
            with self.assertRaises(ValueError):endpoint.prerequisite(p)

    def test_endpoint_materialization_and_unchanged_tolerances(self):
        import subprocess
        d=self.gate()
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'gate.json';p.write_text(json.dumps(d))
            for name in ('low','high'):
                target=endpoint.prepare(p,name,Path(t)/name)
                frozen=json.loads((target/'lossy_fault_validation_plan.json').read_text())
                self.assertEqual(len(frozen['controls']),26)
                self.assertTrue(all(c['loss_sample']==name for c in frozen['controls']))
                self.assertEqual(frozen['fault_acceptance'],d['plan']['fault_acceptance'])
                self.assertEqual(frozen['differential_acceptance'],d['plan']['differential_acceptance'])
                # Exercise full isolated fake workflow at EACH endpoint, not just syntax.
                subprocess.run([sys.executable,'-B','-m','unittest','test_lab_lossy_fault_response_check','-q'],cwd=target,check=True)
                with self.assertRaises(ValueError):endpoint.prepare(p,name,target)


if __name__=='__main__':unittest.main()
