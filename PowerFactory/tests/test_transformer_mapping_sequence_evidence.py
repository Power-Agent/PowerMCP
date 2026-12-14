"""Both mapping attempts: independent arithmetic/readback only; no Lab script import."""
import ast
import hashlib
import json
import math
import re
import unittest
from collections import Counter
from pathlib import Path
from evidence_files import evidence_path
from evidence_privacy import assert_sanitized_evidence,unredacted_identities

E=Path(__file__).resolve().parents[1]/'evidence'


def load(name):return json.loads(evidence_path(name).read_text(encoding='utf-8'))


def independent_table(c):
    # Internal-flux-scale form of the documented polynomial, independent of the
    # configured script's algebraic coefficient evaluator. No measured-data fit.
    g=c['pfe']/(1000*c['sn']);xmlin=1/math.sqrt((c['curmg']/100)**2-g*g)
    k=15.;knee=(k+1)/k*c['psi0'];air=c['xmair']
    internal=knee*math.exp(-math.log((xmlin/air-1)/(k+1))/k)
    def amps(psi):
        if psi<=knee:return psi/xmlin*(1+(psi/internal)**k)
        ik=knee/xmlin*(1+(knee/internal)**k)
        return ik+(psi-knee)/air
    flux=[0.,1.11]+[1.2+i*.025 for i in range(13)]
    return [0.,1.11/xmlin]+[amps(v) for v in flux[2:]],flux


def metadata(row):return {m['attribute']:m for m in row['metadata']}


def scan_bytes(path,raw):
    if path=='scripts/FT-58/initial/prepare_evidence.py':
        # A generated Python test contains escaped CRLF bytes, not a UNC path.
        # Normalize that exact literal only; never suppress a file or host match.
        slash=bytes([92])
        fragment=b"b'"+slash*2+b'r'+slash*2+b"n',b'"+slash*2+b"n'"
        if raw.count(fragment)!=1:raise AssertionError('Expected exact escape fragment changed')
        return raw.replace(fragment,b"b'CRLF',b'LF'")
    return raw


class MappingSequenceEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.initial=load('FT-58_initial_mapping_lab_pc.json')
        cls.final=load('FT-58_sequenced_mapping_lab_pc.json')
        cls.p=load('FT-58_provenance.json')

    def test_hashes_sanitization_and_all_supplied_zip_entries(self):
        self.assertEqual(len(self.p['archived_files']),80)
        for item in self.p['archived_files']:
            raw=evidence_path(item['path']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),item['archived_sha256'],item['path'])
            assert_sanitized_evidence(self,scan_bytes(item['path'],raw))
            if item['path'].endswith('.py'):ast.parse(raw.decode('utf-8'))
        assert_sanitized_evidence(self,(E/'FT-58_provenance.json').read_bytes())
        self.assertEqual(self.p['privacy_scan_normalizations'][0]['path'],'scripts/FT-58/initial/prepare_evidence.py')
        self.assertEqual(self.p['privacy_scan_normalizations'][0]['count'],1)
        self.assertEqual([a['entry_count'] for a in self.p['attempts']],[40,35])
        self.assertEqual(sum(len(a['runtime_hash_reconciliation']) for a in self.p['attempts']),73)
        for a in self.p['attempts']:
            d=load(a['result_path']);prefix='scripts/FT-58/'+a['attempt']+'/'
            self.assertEqual(a['supplied_zip_sha256'],d['configured_scripts_zip_sha256'])
            self.assertTrue(a['all_entries_archived'])
            self.assertEqual(sum(r['path'].startswith(prefix) for r in self.p['archived_files']),a['entry_count'])
            declared=load(prefix+'manifest.json')
            self.assertEqual(declared,d['script_sha256'])
            for entry in a['runtime_hash_reconciliation']:
                self.assertTrue(entry['matches'])
                self.assertEqual(entry['recorded_sha256'],d['script_sha256'][entry['name']])
                self.assertEqual(entry['recorded_sha256'],entry['supplied_entry_sha256'])
                self.assertEqual(entry['recorded_sha256'],entry['prepared_entry_sha256'])

    def test_literal_scan_normalization_does_not_hide_identity_paths(self):
        path='scripts/FT-58/initial/prepare_evidence.py'
        raw=(E/path).read_bytes()
        self.assertEqual(unredacted_identities(scan_bytes(path,raw)),[])
        extra=raw+b'\n'+bytes([92,92])+b'sample-host'+bytes([92])+b'sample-share\n'
        self.assertTrue(unredacted_identities(scan_bytes(path,extra)))
        self.assertTrue(unredacted_identities(scan_bytes('other.py',raw)))

    def test_both_original_flags_coverage_and_scoped_preservation(self):
        self.assertEqual(self.initial['plan'],self.final['plan'])
        for d in (self.initial,self.final):
            self.assertIs(d['success'],True);self.assertIs(d['validation_passed'],False)
            self.assertFalse(d['calculations_run'] or d['defaults_changed'] or d['creator_support_changed'])
            self.assertTrue(d['cleanup_ok'] and d['existing_recorded_fields_and_inventory_unchanged'])
            self.assertEqual(d['cleanup_errors'],[]);self.assertEqual(d['remaining_objects'],[])
            self.assertEqual(d['existing_before'],d['existing_after'])
            self.assertEqual(len(d['mapping_rows']),170)
            self.assertEqual(Counter(r['control']['mapping_family'] for r in d['mapping_rows']),Counter(Yzn=8,saturation_table=162))
            self.assertEqual([r['control'] for r in d['mapping_rows']],d['plan']['controls'])
            self.assertTrue(all(r['mapping_passed'] for r in d['mapping_rows']))
        self.assertNotIn('native_conversion_error_free',self.initial)
        self.assertEqual(self.initial['existing_before'],self.final['existing_before'])

    def test_independent_scalar_table_reproduction_both_attempts(self):
        count=0
        for d in (self.initial,self.final):
            for row in d['mapping_rows']:
                c=row['control']
                if c['mapping_family']!='saturation_table':continue
                expected_i,expected_f=independent_table(c);m=metadata(row)
                for key,expected in (('satcur',expected_i),('satflux',expected_f)):
                    actual=m[key]['value'];self.assertEqual(len(actual),15)
                    self.assertTrue(all(math.isfinite(x) for x in actual))
                    self.assertTrue(all(y>x for x,y in zip(actual,actual[1:])))
                    for x,y in zip(actual,expected):self.assertTrue(math.isclose(x,y,rel_tol=1e-5,abs_tol=1e-8))
                self.assertEqual(m['itrmt']['value'],3);count+=1
        self.assertEqual(count,324)

    def test_original_errors_are_preserved_not_reclassified(self):
        text=(E/'FT-58_initial_mapping_console_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(len(text.splitlines()),1152)
        self.assertEqual(len(re.findall(r'^err\s*-',text,re.M)),324)
        self.assertEqual(text.count('at least three points'),162)
        self.assertEqual(text.count('must be in increasing order'),162)
        named=re.findall(r'^err\s*-.*?(MCP Remaining Map [a-f0-9]{12})',text,re.M)
        self.assertEqual(len(set(named)),162);self.assertEqual(set(Counter(named).values()),{2})
        expected={r['path'].split('\\')[-1].removesuffix('.TypTr2') for r in self.initial['mapping_rows'] if r['control']['mapping_family']=='saturation_table'}
        self.assertEqual(set(named),expected)
        self.assertEqual(text.count('warn - The operation scenario data is incomplete'),1)
        self.assertIn('Recycle Bin',text)
        self.assertIn("Python Script 'MCP Remaining Transformer Mapping' started",text)
        self.assertIn("Python Script 'MCP Remaining Transformer Mapping' successfully executed",text)
        self.assertIn('"success": true',text);self.assertIn('"validation_passed": false',text)

    def test_write_sequence_is_recorded_and_corrected(self):
        expected=['satcur','satflux','iInterPol','smoothfac','commit_complete_inactive_table','itrmt','commit_table_mode']
        for row in self.initial['mapping_rows']:
            if row['control']['mapping_family']=='saturation_table':
                self.assertEqual([t['attribute'] for t in row['transitions'][-5:]],['itrmt','satcur','satflux','iInterPol','smoothfac'])
        for row in self.final['mapping_rows']:
            if row['control']['mapping_family']!='saturation_table':continue
            transitions=row['transitions']
            self.assertEqual([t.get('attribute',t.get('operation')) for t in transitions],expected)
            self.assertTrue(all(t['mode_during_write']==0 for t in transitions[:4]))
            self.assertTrue(all(t.get('write_return',t.get('return_code')) in (None,0) for t in transitions))
            self.assertEqual(transitions[5]['requested'],3)

    def test_native_error_monitor_runs_through_cleanup(self):
        d=self.final
        self.assertTrue(d['native_error_monitor_verified'] and d['native_conversion_error_free'])
        self.assertEqual(d['initial_native_error_count'],0);self.assertEqual(d['new_native_errors'],[])
        self.assertEqual(d['native_error_checks'],5047);self.assertEqual(d['last_native_error_check'],'after_cleanup')
        self.assertNotIn('error',d)
        self.assertEqual(d['previous_attempt']['native_console_error_count'],324)
        self.assertIn('not native validation',d['previous_attempt']['classification'])

    def test_native_readbacks_and_peak_metadata_not_rms_claim(self):
        for d in (self.initial,self.final):
            for row in d['mapping_rows']:
                c=row['control'];m=metadata(row)
                self.assertFalse(any('error' in entry for entry in row['metadata']))
                for key,v in dict(strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],
                    tr2cn_h=c['high'],tr2cn_l=c['low'],nt2ag=c['clock'],iLimb=c['limbs'],r1pu=c['r1'],x1pu=c['x1'],
                    r0pu=c['r0'],x0pu=c['x0'],pfe=c['pfe'],curmg=c['curmg'],zx0hl_n=c['mag_ratio'],itapch=0,iHyster=0,itrldf=0).items():
                    actual=m[key]['value']
                    self.assertTrue(math.isclose(actual,v,rel_tol=1e-5,abs_tol=1e-8) if isinstance(v,(int,float)) else actual==v,key)
                if c['mapping_family']=='saturation_table':
                    self.assertEqual(m['satcur']['unit'].strip(),'p.u.');self.assertEqual(m['satflux']['unit'].strip(),'p.u.')
                    self.assertIn('current (peak)',m['satcur']['description'].lower())
                    self.assertIn('flux (peak)',m['satflux']['description'].lower())
                    self.assertEqual(m['iInterPol']['value'],1);self.assertEqual(m['smoothfac']['value'],10.)
                else:self.assertEqual(m['itrmt']['value'],0)

    def test_console_capture_limits_and_partial_excerpt(self):
        partial=(E/'FT-58_initial_console_partial_pasted_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(len(partial.splitlines()),872)
        self.assertEqual(len(re.findall(r'^err\s*-',partial,re.M)),289)
        self.assertNotIn('REMAINING_MAPPING_RESULT_FILE:',partial)
        final=(E/'FT-58_sequenced_console_pasted_lab_pc.txt').read_text(encoding='utf-8')
        self.assertEqual(len(final.splitlines()),173)
        self.assertEqual([int(x) for x in re.findall(r'^SEQUENCED_MAPPING_PROGRESS: (\d+)/170$',final,re.M)],list(range(1,171)))
        self.assertIn('SEQUENCED_MAPPING_RESULT_FILE:',final);self.assertIn('SEQUENCED_MAPPING_SCRIPTS_ZIP:',final)
        self.assertIn('"native_conversion_error_free": true',final)
        self.assertNotIn('Python Script',final);self.assertNotIn('Activating Project',final)
        self.assertFalse(any(re.match(r'^(err|warn)\s*-',line) for line in final.splitlines()))
        self.assertIn('does not establish a warning-free full console',self.p['sequenced_console_capture_gap'])

    def test_embedded_previous_attempts_and_runtime_provenance(self):
        embedded=load('scripts/FT-58/sequenced/previous_mapping_result.json')
        self.assertEqual(embedded,self.initial)
        self.assertEqual(evidence_path('scripts/FT-58/sequenced/previous_mapping_console.txt').read_text(encoding='utf-8'),
            (E/'FT-58_initial_mapping_console_lab_pc.txt').read_text(encoding='utf-8'))
        initial=next(r for r in self.p['archived_files'] if r['path']=='FT-58_initial_mapping_lab_pc.json')
        self.assertEqual(initial['supplied_sha256'],self.final['previous_attempt']['json_sha256'])
        self.assertEqual((E/'scripts/FT-58/initial/lab_remaining_mapping_check.py').read_bytes(),
            evidence_path('scripts/FT-58/sequenced/previous_lab_remaining_mapping_check.py.txt').read_bytes())
        a=load('scripts/FT-58/initial/manifest.json');b=load('scripts/FT-58/sequenced/manifest.json')
        shared=set(a)&set(b);self.assertEqual(len(shared),28)
        self.assertTrue(all(a[k]==b[k] for k in shared))

    def test_defaults_support_and_historical_evidence_stay_unchanged(self):
        self.assertFalse(self.p['defaults_changed'] or self.p['creator_support_changed'])
        for phrase in ('Yzn electrical response','complete Table 12/RMS/EMT response equivalence','physical core/limb behavior',
                       'inrush/remanence/hysteresis','loaded nonlinear/fault combinations','unrestricted Block sizing/sampling'):
            self.assertIn(phrase,self.p['unsupported'])
        disclosures=' '.join(self.p['disclosures'])
        for phrase in ('not byte-identical','not an RMS integral','not every native attribute','not reclassify','73 recorded runtime hashes'):
            self.assertIn(phrase,disclosures)
        self.assertEqual(load('FT-57_provenance.json')['console_warning_count'],2)
        self.assertFalse(load('FT-56_lossy_initial_failure_lab_pc.json')['success'])
