"""Evidence is stored once per content, large records are compressed, and every link resolves to a stored file."""
import hashlib
import unittest
from collections import defaultdict

from evidence_files import (EVIDENCE, archived_name, evidence_bytes, evidence_path, evidence_text, stored_at_links,
                            stored_files)

SIZE_LIMIT_BYTES = 256 * 1024
WITHOUT_MANIFEST = {"FT-35_zip_rms_diagnostic_lab_pc.json", "FT-37_zip_rms_multiseed_lab_pc.json"}


class EvidenceFilesTest(unittest.TestCase):
    def test_no_byte_identical_copies(self):
        # Compares decompressed content, so a .gz copy of a plain file is found as well.
        d_names = defaultdict(list)
        for p_stored in stored_files():
            s_name = archived_name(p_stored)
            d_names[hashlib.sha256(evidence_bytes(s_name)).hexdigest()].append(p_stored.relative_to(EVIDENCE).as_posix())
        l_copies = [l_names for l_names in d_names.values() if len(l_names) > 1]
        self.assertEqual(l_copies, [], "Keep one copy and add stored_at to the provenance entries of the others")

    def test_large_text_records_are_compressed(self):
        # The manifests stay readable without a tool.
        l_large = [archived_name(p) for p in stored_files() if p.suffix in (".json", ".txt")
                   and not p.name.endswith("provenance.json") and p.stat().st_size >= SIZE_LIMIT_BYTES]
        self.assertEqual(l_large, [], "Store as .gz and add stored_at to the provenance entry")

    def test_compressed_files_are_linked_and_carry_no_header_metadata(self):
        set_compressed = {p.relative_to(EVIDENCE).as_posix() for p in stored_files() if p.suffix == ".gz"}
        self.assertEqual(len(set_compressed), 57)
        for s_stored in sorted(set_compressed):
            with self.subTest(path=s_stored):
                s_archived = s_stored.removesuffix(".gz")
                self.assertFalse((EVIDENCE / s_archived).exists())
                if s_archived not in WITHOUT_MANIFEST:
                    self.assertEqual(stored_at_links()[s_archived], s_stored)
                # No flags and no time stamp. The header could otherwise hold a file name or a comment.
                self.assertEqual((EVIDENCE / s_stored).read_bytes()[3:8], bytes(5))

    def test_links_point_from_archived_paths_to_stored_files(self):
        d_links = stored_at_links()
        self.assertEqual(sum(s_stored != s_archived + ".gz" for s_archived, s_stored in d_links.items()), 193)
        for s_archived, s_stored in d_links.items():
            with self.subTest(path=s_archived):
                self.assertFalse((EVIDENCE / s_archived).exists())
                self.assertTrue((EVIDENCE / s_stored).is_file())
                self.assertNotIn(s_stored, d_links)  # no chains

    def test_reading_plain_linked_and_compressed_files(self):
        s_plain = "README.md"
        self.assertEqual(evidence_bytes(s_plain), (EVIDENCE / s_plain).read_bytes())
        self.assertEqual(evidence_text(s_plain), (EVIDENCE / s_plain).read_text(encoding="utf-8"))
        s_archived, s_stored = "scripts/FT-59/high/LOW_prerequisite.json", "FT-59_low_loss_fault_lab_pc.json"
        self.assertEqual(evidence_path(s_archived).name, s_stored + ".gz")
        self.assertEqual(evidence_bytes(s_archived), evidence_bytes(EVIDENCE / s_stored))
        self.assertTrue(evidence_text(s_stored).startswith("{"))


if __name__ == "__main__":
    unittest.main()
