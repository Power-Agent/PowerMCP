"""Synthetic identities only: privacy tests must not disclose real identifiers."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import evidence_files
from evidence_files import archived_name, evidence_bytes, stored_files
from evidence_privacy import assert_sanitized_evidence, unredacted_identities
from test_transformer_mapping_sequence_evidence import scan_bytes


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

    def test_spaced_project_accounts_are_rejected(self):
        for sample in (r'\fixture account 17.IntUser\test.IntPrj', r'\\fixture account 17.IntUser\test.IntPrj'):
            self.assertTrue(unredacted_identities(sample))
        self.assertEqual(unredacted_identities(r'\<user>.IntUser\test.IntPrj'), [])

    def test_unc_host_after_escaped_newline_is_rejected(self):
        for prefix in ('line one\n', 'cell\t', 'end\r'):
            sample = json.dumps({'log': prefix + r'\\fixture-host-17\share\results'})
            self.assertTrue(unredacted_identities(sample), sample)

    def test_user_directory_on_placeholder_share_is_rejected(self):
        for sample in (r'\\<lab-host>\EES\Studenten\fixture-account-17\results',
                       r'\\<host>\share\Users\fixture-account-17\results',
                       json.dumps({'path': r'\\<lab-host>\EES\Studenten\fixture-account-17\results'})):
            self.assertTrue(unredacted_identities(sample), sample)
        self.assertEqual(unredacted_identities(r'\\<lab-host>\EES\Studenten\<user>\results'), [])

    def test_identities_in_compressed_records_are_found(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(evidence_files, 'EVIDENCE', Path(folder)), \
                patch.object(evidence_files, 'stored_at_links', dict):
            sample = json.dumps({'path': r'C:\Users\fixture-account-17\results'}).encode()
            (Path(folder) / 'record.json.gz').write_bytes(gzip.compress(sample, mtime=0))
            names = [archived_name(p) for p in stored_files()]
            self.assertEqual(names, ['record.json'])
            self.assertTrue(unredacted_identities(evidence_bytes(names[0])))

    def test_current_evidence_corpus_remains_redacted(self):
        # Every archived file, including evidence/scripts and FT-01 onwards. Compressed files are scanned decompressed.
        files = [archived_name(p) for p in stored_files()]
        self.assertGreater(len(files), 550)
        for relative in files:
            # FT-58 records one exact escaped-CRLF literal normalisation; it fails if that literal changes.
            data = scan_bytes(relative, evidence_bytes(relative))
            self.assertEqual(unredacted_identities(data), [], relative)
