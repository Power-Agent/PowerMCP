"""Offline reproduction of the FT-61 Table 12 corner traces; never imports PowerFactory."""
import collections
import hashlib
import importlib.util
import json
import math
import unittest
from pathlib import Path

from evidence_files import evidence_bytes

FT61 = Path(__file__).resolve().parents[1] / "evidence" / "FT-61_table12_emt_corners"
spec = importlib.util.spec_from_file_location("ft61_table12", FT61 / "lab_table12_emt_corner_check_v2.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def key(row_spec):
    return (row_spec["frequency_hz"], row_spec["loss_mode"], row_spec["psi0"], row_spec["xmair_factor_of_uk"])


class Table12CornerEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = json.loads((FT61 / "table12_frozen.json").read_bytes())
        cls.result = json.loads(evidence_bytes(FT61 / "native_result.json"))

    def test_frozen_matrix_covers_table12_endpoints(self):
        self.assertEqual(probe.MATRIX_SHA256, hashlib.sha256((FT61 / "table12_frozen.json").read_bytes()).hexdigest())
        corners = {key(s) for s in self.matrix["rows"]}
        self.assertEqual(corners, {(hz, loss, psi0, x) for hz in (50.0, 60.0) for loss in ("lossless", "lossy")
                                   for psi0 in (1.20, 1.25) for x in (1.0, 2.0)})
        for s in self.matrix["rows"]:
            self.assertEqual(s["ksat"], 15)
            self.assertTrue(math.isclose(s["xmair_pu"], s["xmair_factor_of_uk"] * self.matrix["source_type"]["uktr_pct"] / 100))

    def test_launch2_passes_and_reproduces_offline(self):
        r = self.result
        for flag in ("success", "response_passed", "restored", "cleanup_ok", "existing_types_unchanged", "source_unchanged"):
            self.assertTrue(r[flag], flag)
        self.assertEqual(r["remaining_objects"], [])
        self.assertEqual(r["matrix_sha256"], probe.MATRIX_SHA256)
        want = collections.Counter((key(s), v) for s in self.matrix["rows"] for v in s["voltages_pu"])
        got = collections.Counter((key(row["spec"]), row["voltage_setpoint_pu"]) for row in r["rows"])
        self.assertEqual(got, want)   # row ids are ambiguous; full specs are unique
        saturated = 0
        for row in r["rows"]:
            self.assertIn(row["spec"], self.matrix["rows"])
            derived = probe.analyze(row["trace"], row["retained_type"], 2, row["spec"])
            self.assertTrue(derived["reference_passed"])
            self.assertEqual(derived["saturation_exercised"], row["analysis"]["saturation_exercised"])
            for actual, saved in zip(derived["phases"], row["analysis"]["phases"]):
                self.assertTrue(math.isclose(actual["max_abs_error_pu"], saved["max_abs_error_pu"], rel_tol=1e-9, abs_tol=1e-15))
            if row["voltage_setpoint_pu"] == 1.6:
                self.assertTrue(derived["saturation_exercised"])
                saturated += 1
            self.assertTrue(row["passed"])
        self.assertEqual(saturated, 16)

    def test_launch1_failure_is_retained(self):
        r = json.loads((FT61 / "launch1_result.json").read_bytes())
        self.assertFalse(r["success"])
        self.assertFalse(r["calculations_run"])
        self.assertEqual(r["rows"], [])
        self.assertTrue(r["restored"])
        self.assertTrue(r["cleanup_ok"])
        self.assertIn("Copy identity mismatch", r["error"])

    def test_provenance_hashes(self):
        prov = json.loads((FT61 / "provenance.json").read_bytes())
        for name, digest in prov["archived_files"].items():
            self.assertEqual(hashlib.sha256(evidence_bytes(FT61 / name)).hexdigest(), digest, name)
        self.assertEqual(prov["script_as_run"]["launch2_supplied_sha256"], self.result["script_sha256"])


if __name__ == "__main__":
    unittest.main()
