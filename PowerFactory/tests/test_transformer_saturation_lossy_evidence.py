"""Offline reproduction of complete FT-41 traces; never imports PowerFactory."""
import hashlib
import importlib.util
import json
import math
import unittest
from pathlib import Path
from evidence_files import evidence_bytes, evidence_text

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
spec = importlib.util.spec_from_file_location("ft41_lossy", EVIDENCE / "scripts/lab_transformer_emt_lossy_saturation_check.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class LossyEvidenceTest(unittest.TestCase):
    def test_complete_matrix_and_reproduction(self):
        data = json.loads(evidence_text("FT-41_transformer_saturation_emt_lossy_lab_pc.json"))
        self.assertTrue(data["success"])
        self.assertTrue(data["restored"])
        self.assertTrue(data["cleanup_ok"])
        self.assertEqual(data["remaining_objects"], [])
        self.assertTrue(data["source_unchanged"])
        cases = {(r["model"], r["voltage_setpoint_pu"], r["time_step_s"]) for r in data["rows"]}
        self.assertEqual(cases, {(m,v,t) for m in ("linear", "polynomial") for v in (.8,1.6) for t in (50e-6,25e-6)})
        self.assertEqual(len(data["rows"]), 8)
        for row in data["rows"]:
            typ = row["retained_type"]
            for key, value in data["preserved_no_load_inputs"].items():
                self.assertEqual(typ[key], value)
            derived = probe.analyze(row["trace"], typ, typ["itrmt"])
            self.assertTrue(derived["reference_passed"])
            self.assertEqual(derived["saturation_exercised"], row["analysis"]["saturation_exercised"])
            for actual, saved in zip(derived["phases"], row["analysis"]["phases"]):
                for key in ("max_abs_error_pu", "loss_branch_max_abs_error_pu", "omitted_loss_max_abs_error_pu"):
                    self.assertTrue(math.isclose(actual[key], saved[key], rel_tol=1e-6, abs_tol=1e-10))
            self.assertEqual(len(derived["reference_trace"]), len(row["analysis"]["reference_trace"]))
            for actual, saved in zip(derived["reference_trace"], row["analysis"]["reference_trace"]):
                self.assertTrue(all(math.isclose(a,b,rel_tol=1e-7,abs_tol=1e-10) for a,b in zip(actual,saved)))

    def test_line_ending_safe_provenance(self):
        data = json.loads((EVIDENCE / "FT-41_provenance.json").read_text())
        self.assertEqual(data["archived_hash_basis"], "UTF-8 text bytes with CRLF normalized to LF only")
        for item in data["archived_files"]:
            raw = evidence_bytes(item["path"])
            self.assertEqual(hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), item["archived_sha256"], item["path"])
            self.assertEqual(hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
                             hashlib.sha256(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n").replace(b"\r\n", b"\n")).hexdigest())


if __name__ == "__main__":
    unittest.main()
