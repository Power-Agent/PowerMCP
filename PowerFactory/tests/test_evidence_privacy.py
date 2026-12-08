"""Synthetic identities only: privacy tests must not disclose real identifiers."""
import json
import unittest
from pathlib import Path
from evidence_privacy import assert_sanitized_evidence, unredacted_identities


class EvidencePrivacyTest(unittest.TestCase):
    def test_redacted_paths_and_public_urls_are_allowed(self):
        samples = [r'C:\Users\<user>\AppData\Local\PowerMCP', r'Z:\Studenten\<user>\results',
                   'C:/Users/<user>/results', r'\<user>.IntUser\test.IntPrj',
                   r'\\<user>\test.IntPrj', r'\\<lab-host>\EES\Studenten\<user>\results',
                   r'\\<host>\share\results', 'https://github.com/example/project',
                   r're.sub(pattern, r"\g<1><user>.IntUser", value)',
                   r'\\Library.IntPrjfolder\\Equipment Type Library.IntPrjfolder',
                   r'\\Lib.IntLibrary\\Dynamics\\model.BlkDef',
                   r'\\u0027DataObject\\u0027 object has no attribute \\u0027outserv\\u0027']
        for sample in samples:
            self.assertEqual(unredacted_identities(sample), [])

    def test_unknown_user_directories_are_rejected(self):
        for sample in (r'C:\Users\fixture-account-17\results', 'C:/Users/fixture-account-17/results',
                       r'Z:\Studenten\fixture-account-17\results', r'c:\uSeRs\fixture-account-17\results'):
            self.assertTrue(unredacted_identities(sample))

    def test_unknown_native_project_accounts_are_rejected(self):
        for sample in (r'\fixture-account-17.IntUser\test.IntPrj', r'\\fixture-account-17.IntUser\test.IntPrj'):
            self.assertTrue(unredacted_identities(sample))

    def test_unknown_unc_hosts_are_rejected(self):
        for sample in (r'\\fixture-host-17\share\results', '//fixture-host-17/share/results'):
            self.assertTrue(unredacted_identities(sample))

    def test_nested_json_and_bytes_cannot_hide_local_identity_structure(self):
        for sample in (r'C:\Users\fixture-account-17\results', r'\\fixture-host-17\share\results',
                       r'\fixture-account-17.IntUser\test.IntPrj'):
            for _ in range(4):
                self.assertTrue(unredacted_identities(sample.encode('utf-8')))
                sample = json.dumps({'result': sample})
        sample = r'C:\Users\<user>\AppData\Local\PowerMCP'
        for _ in range(4):
            self.assertEqual(unredacted_identities(sample), [])
            sample = json.dumps({'result': sample})

    def test_noncanonical_angle_brackets_are_not_a_redaction(self):
        for sample in (r'C:\Users\<fixture-account-17>\results', r'\<fixture-account-17>.IntUser\test.IntPrj',
                       r'\\<fixture-host-17>\share\results'):
            self.assertTrue(unredacted_identities(sample))

    def test_native_library_exception_does_not_allow_arbitrary_hosts(self):
        for sample in (r'\\fixture-host-17.IntLibrary\Dynamics\results',
                       r'\\Lib.IntLibrary\private-share\results'):
            self.assertTrue(unredacted_identities(sample))

    def test_failure_messages_do_not_republish_the_identity(self):
        with self.assertRaises(AssertionError) as error:
            assert_sanitized_evidence(self, r'C:\Users\fixture-account-17\results')
        self.assertNotIn('fixture-account-17', str(error.exception))
        self.assertIn('user directory', str(error.exception))

    def test_current_transformer_evidence_corpus_remains_redacted(self):
        evidence = Path(__file__).resolve().parents[1] / 'evidence'
        files = set()
        for number in range(40, 61):
            files.update(p for p in evidence.glob(f'FT-{number}*') if p.is_file())
            for folder in evidence.glob(f'FT-{number}*'):
                if folder.is_dir():
                    files.update(p for p in folder.rglob('*') if p.is_file())
        self.assertGreater(len(files), 200)
        for path in sorted(files):
            self.assertEqual(unredacted_identities(path.read_bytes()), [], path.name)
