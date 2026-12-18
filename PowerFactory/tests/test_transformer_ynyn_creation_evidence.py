"""FT-52 supplied captures: reproducible readback checks, not a licensed rerun."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_bytes, evidence_path, evidence_text
from evidence_privacy import assert_sanitized_evidence

E = Path(__file__).resolve().parents[1] / 'evidence'


def load(name):
    return json.loads(evidence_text(name))


def documents(path):
    remaining = path.read_text(encoding='utf-8').strip()
    result = []
    while remaining:
        value, end = json.JSONDecoder().raw_decode(remaining)
        result.append(value)
        remaining = remaining[end:].strip()
    return [json.loads(d['result']) if set(d) == {'result'} and isinstance(d['result'], str) else d for d in result]


def indexed(folder, pattern):
    result = {}
    for path in (E/'FT-52_raw'/folder).glob(pattern):
        docs = documents(path)
        assert len(docs) == 2 and docs[0] == docs[1], path
        name = docs[0]['target']['transformer_name']
        assert name not in result, name
        result[name] = docs[0]
    return result


class YnynCreationEvidenceTest(unittest.TestCase):
    def test_hashes_and_disclosures(self):
        provenance = load('FT-52_provenance.json')
        self.assertGreaterEqual(len(provenance['archived_files']), 26)
        for item in provenance['archived_files']:
            data = evidence_bytes(item['path']).replace(b'\r\n', b'\n')
            self.assertEqual(hashlib.sha256(data).hexdigest(), item['archived_sha256'], item['path'])
            assert_sanitized_evidence(self, data)
        disclosures = ' '.join(provenance['disclosures'])
        for phrase in ('72 attribute errors', 'Six preview', '25 scenario warnings', 'not an immutable', 'exact configured runtime', 'recorded fields'):
            self.assertIn(phrase, disclosures)
        self.assertFalse(provenance['defaults_changed'])
        self.assertIn('Physical internal delta iIntDelta=1', provenance['unsupported'])

    def test_complete_native_plans_and_confirmations(self):
        previews = indexed('previews', '*native_response.txt')
        creations = indexed('creations', 'creation_*native_response.txt')
        self.assertEqual(len(previews), 8)
        self.assertEqual(set(previews), set(creations))
        entries = load('FT-52_raw/creations/manifest.json')['creation_entries']
        inputs = {e['actual_transformer_name']: e['complete_creation_input']['parameters'] for e in entries}
        for name, preview in previews.items():
            created, args = creations[name], inputs[name]
            self.assertTrue(preview['success'])
            for field in ('applied', 'type_created', 'transformer_created'):
                self.assertFalse(preview[field])
                self.assertTrue(created[field])
            self.assertTrue(created['success'])
            self.assertEqual(args['confirmation'], preview['confirmation_required'])
            self.assertEqual(created['confirmation_required'], args['confirmation'])
            self.assertEqual(created['target'], preview['target'])
            self.assertEqual(args['zero_sequence_model'], 'ynyn_author_equivalent')
            self.assertEqual(args['saturation_model'], 'unchanged')
            self.assertTrue(args['out_of_service'])
            self.assertEqual(args['seed'], 42)
            self.assertEqual(args['rated_power_mva'], 100)
            self.assertEqual(args['voltage_class'], '380/110')
            for kind, retained in (('type_attributes', 'retained_zero_sequence_attributes'), ('derived_type_attributes', 'retained_zero_sequence_derived_attributes'), ('element_attributes', 'retained_element_attributes')):
                for field, expected in preview['item']['zero_sequence'][kind].items():
                    actual = created[retained][field]
                    if isinstance(expected, (float, int)):
                        self.assertTrue(math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-7), (name, field))
                    else:
                        self.assertEqual(actual, expected)
            zero = created['item']['zero_sequence']
            self.assertFalse(zero['physical_internal_delta'])
            self.assertEqual(zero['type_attributes']['iIntDelta'], 0)
            # Historical pending strings belong to the capture, not today's status.
            self.assertIn('pending', preview['item']['zero_sequence']['validation'])

    def test_independent_inventory_and_original_fields(self):
        before = load('FT-52_ynyn_creator_baseline_lab_pc.json')
        after = load('FT-52_ynyn_creator_verify_lab_pc.json')
        self.assertTrue(before['success'])
        self.assertTrue(after['success'])
        self.assertEqual(after['mode'], 'verify')
        self.assertTrue(after['existing_recorded_fields_unchanged'])
        original = next(i for i in load('FT-52_provenance.json')['archived_files'] if i['path'] == 'FT-52_ynyn_creator_baseline_lab_pc.json')
        self.assertEqual(after['baseline_sha256'], original['supplied_sha256'])
        for report in (before, after):
            self.assertFalse(report['calculations_run'])
            self.assertFalse(report['model_writes'])
        for field in ('project', 'case', 'scenario'):
            self.assertEqual(before['state'][field], after['state'][field])
        for kind, counts in {'types': (65,73), 'elements': (37,45), 'buses': (69,73), 'grids': (9,11)}.items():
            old, new = before['state'][kind], after['state'][kind]
            self.assertEqual((len(old), len(new)), counts)
            self.assertEqual({p:new[p] for p in old}, old)
            self.assertEqual(set(new)-set(old), set(after['added_paths'][kind]))
        self.assertEqual(set(after['state']['calculation_relevant_physical_grids'])-set(before['state']['calculation_relevant_physical_grids']), set(after['added_paths']['grids']))
        self.assertTrue(set(before['state']['calculation_relevant_physical_grids']) <= set(after['state']['calculation_relevant_physical_grids']))
        for kind in ('elements', 'buses'):
            for path in after['added_paths'][kind]:
                self.assertEqual(after['state'][kind][path]['outserv'], 1)
        self.assertEqual(len(after['rows']), 8)
        self.assertTrue(all(r['passed'] for r in after['rows']))

    def test_preserved_wrong_class_errors_and_duplicate_readback(self):
        folder = E/'FT-52_raw/creations'
        bad = documents(next(folder.glob('readback_01*')))[0]
        self.assertEqual(bad['total_count'], 8)
        self.assertEqual(sum(len(r['errors']) for r in bad['results']), 72)
        self.assertTrue(all(r['values']['e:outserv'] == 1 for r in bad['results']))
        good = documents(next(folder.glob('readback_02*')))[0]
        self.assertEqual(good['total_count'], 8)
        after = load('FT-52_ynyn_creator_verify_lab_pc.json')['state']['types']
        for row in good['results']:
            for field, value in row['values'].items():
                expected = .5 if field in ('itrdr', 'itrdl') else after[row['full_name']][field]
                if isinstance(value, (int, float)):
                    self.assertTrue(math.isclose(value, expected, rel_tol=1e-5, abs_tol=1e-7))
                else:
                    self.assertEqual(value, expected)
        # readback_04 was a byte-identical copy of creation_08, so its manifest entry links to that file.
        readback = next(i['path'] for i in load('FT-52_provenance.json')['archived_files'] if '/readback_04' in i['path'])
        self.assertEqual(documents(evidence_path(readback)), documents(next(folder.glob('creation_08*'))))
        self.assertEqual(len(load('FT-52_raw/creations/manifest.json')['mismatch_record']['six_filename_manifest_swaps']), 6)


if __name__ == '__main__':
    unittest.main()
