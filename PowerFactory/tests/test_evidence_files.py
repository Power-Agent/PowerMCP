"""Evidence is stored once per content, and every stored_at link resolves to the archived bytes."""
import hashlib
import unittest
from collections import defaultdict

from evidence_files import EVIDENCE, evidence_path, stored_at_links


class EvidenceFilesTest(unittest.TestCase):
    def test_no_byte_identical_copies(self):
        d_paths = defaultdict(list)
        for p_file in EVIDENCE.rglob("*"):
            if p_file.is_file() and "__pycache__" not in p_file.parts:  # local bytecode is not evidence
                s_hash = hashlib.sha256(p_file.read_bytes()).hexdigest()
                d_paths[s_hash].append(p_file.relative_to(EVIDENCE).as_posix())
        l_copies = [sorted(l_paths) for l_paths in d_paths.values() if len(l_paths) > 1]
        self.assertEqual(l_copies, [], "Keep one copy and add stored_at to the provenance entries of the others")

    def test_links_point_from_removed_copies_to_stored_files(self):
        d_links = stored_at_links()
        self.assertEqual(len(d_links), 190)
        for s_archived, s_kept in d_links.items():
            with self.subTest(path=s_archived):
                self.assertFalse((EVIDENCE / s_archived).exists())
                self.assertTrue((EVIDENCE / s_kept).is_file())
                self.assertNotIn(s_kept, d_links)  # no chains

    def test_paths_resolve_with_and_without_a_link(self):
        s_archived, s_kept = next(iter(stored_at_links().items()))
        self.assertEqual(evidence_path(s_archived), EVIDENCE / s_kept)
        self.assertEqual(evidence_path(EVIDENCE / s_archived), EVIDENCE / s_kept)
        self.assertEqual(evidence_path(s_kept), EVIDENCE / s_kept)


if __name__ == "__main__":
    unittest.main()
