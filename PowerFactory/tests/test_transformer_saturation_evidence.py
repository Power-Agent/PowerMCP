"""Offline FT-40 evidence reproduction; no licensed engine or simulation."""
import hashlib
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from evidence_files import evidence_bytes, evidence_text

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def archived_text_sha256(data):
    # Normalize only Git's CRLF conversion; preserve every other content byte.
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def load_module(label, filename):
    spec = importlib.util.spec_from_file_location(label, EVIDENCE / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = load_module("ft40_probe", "lab_transformer_emt_saturation_check.py")
with patch.dict(sys.modules, {"lab_transformer_emt_saturation_check": probe}):
    analysis = load_module("ft40_analysis", "analyze_transformer_emt_residual.py")


class SaturationEvidenceTest(unittest.TestCase):
    def test_archived_trace_reproduction_and_corrected_checker(self):
        data = json.loads(evidence_text("FT-40_transformer_saturation_emt_lab_pc.json"))
        derived = analysis.analyze(data)
        self.assertTrue(derived["all_traces_reproduced"])
        self.assertTrue(derived["all_response_checks_passed"])
        high = [r for r in derived["rows"] if r["model"] == "polynomial" and r["voltage_setpoint_pu"] == 1.6]
        self.assertEqual(len(high), 2)
        self.assertTrue(all(r["updated_response_checker"]["saturation_exercised"] for r in high))
        self.assertLess(max(p["projected_reference_max_abs_error_pu"] for r in high for p in r["phases"]), 1e-8)
        self.assertGreater(max(p["raw_reference_max_abs_error_pu"] for r in high for p in r["phases"]), .01)

    def test_provenance_hashes_and_disclosures(self):
        provenance = json.loads((EVIDENCE / "FT-40_provenance.json").read_text())
        self.assertEqual(provenance["archived_hash_basis"], "UTF-8 text bytes with CRLF normalized to LF only")
        for item in provenance["archived_files"]:
            self.assertEqual(archived_text_sha256(evidence_bytes(item["path"])), item["archived_sha256"], item["path"])
        self.assertFalse(provenance["updated_script_executed_on_lab_pc"])
        self.assertTrue(provenance["line_endings_normalized"])

    def test_hash_accepts_only_line_ending_conversion(self):
        original = b'{"value": 1}\n# comment\n'
        self.assertEqual(archived_text_sha256(original), archived_text_sha256(original.replace(b"\n", b"\r\n")))
        for changed in (original.replace(b"1", b"2"), original.replace(b"comment", b"modified"),
                        b"\xef\xbb\xbf" + original, original.replace(b"\n", b"\r")):
            self.assertNotEqual(archived_text_sha256(original), archived_text_sha256(changed))

    def test_preflight_is_not_response_evidence(self):
        data = json.loads(evidence_text("FT-40_emt_channel_discovery_lab_pc.json"))
        self.assertTrue(data["success"])
        self.assertFalse(data["response_test_run"])
        self.assertEqual(len(data["result_registration"]), 6)
        self.assertTrue(data["cleanup_ok"])


if __name__ == "__main__":
    unittest.main()
