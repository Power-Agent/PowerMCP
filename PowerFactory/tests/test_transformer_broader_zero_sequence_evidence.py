"""Reproduce archived type/fault evidence offline; no engine required."""
import hashlib
import json
import math
import re
import unittest
from pathlib import Path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def load(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


class BroaderZeroEvidenceTest(unittest.TestCase):
    def test_hashes_sanitization_and_classification(self):
        for number in ("FT-43", "FT-44"):
            provenance = load(number + "_provenance.json")
            self.assertIn("not an independent rerun", provenance["classification"])
            self.assertRegex(provenance["supplied_sha256"], r"^[0-9a-f]{64}$")
            for item in provenance["archived_files"]:
                raw = (EVIDENCE / item["path"]).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item["archived_sha256"])
                assert_sanitized_evidence(self, raw)

    def test_mapping_roundtrips_and_scope(self):
        data = load("FT-43_zero_sequence_mapping_lab_pc.json")
        self.assertTrue(all(data[k] for k in ("success", "cleanup_ok", "existing_types_unchanged", "type_inventory_unchanged", "context_unchanged")))
        self.assertFalse(data["calculations_run"])
        self.assertFalse(data["creator_support_changed"])
        self.assertEqual(data["remaining_objects"], [])
        self.assertEqual(len(data["rows"]), 10)
        for row in data["rows"]:
            self.assertTrue(row["passed"])
            for key, expected in dict(row["requested"], **row["expected_derived"]).items():
                actual = row["retained"][key]
                if isinstance(expected, (float, int)):
                    self.assertTrue(math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-7), key)
                else:
                    self.assertEqual(actual, expected)
        self.assertIn("paper mapping remains unresolved", " ".join(data["limitations"]))

    def test_fault_reference_in_ohms_and_restoration(self):
        data = load("FT-44_zero_sequence_fault_reference_lab_pc.json")
        self.assertTrue(data["success"])
        self.assertTrue(data["existing_types_unchanged"])
        self.assertEqual(data["existing_types_before"], data["existing_types_after"])
        self.assertEqual(len(data["runs"]), 4)
        self.assertEqual({(r["profile"]["label"], r["frequency_hz"]) for r in data["runs"]},
                         {(p, f) for p in ("Dyn5 LV star", "YNd11 25MVA") for f in (50., 60.)})
        for run in data["runs"]:
            self.assertTrue(all(run[k] for k in ("success", "restored", "cleanup_ok", "method_template_unchanged")))
            self.assertEqual(run["remaining_objects"], [])
            self.assertEqual(run["method_code"], 3)
            self.assertTrue(run["source_only_control"]["passed"])
            self.assertEqual(len(run["rows"]), 4)
            base = run["rows"][0]
            for row in run["rows"]:
                t = row["retained_type_inputs"]
                self.assertEqual((t["pfe"], t["curmg"]), (0., 0.))
                self.assertTrue(row["passed"] and row["absolute_reference_passed"])
                u, sn = row["star_nominal_voltage_kv"], t["strn"]
                zb = u*u/sn
                source = run["source_inputs"]
                xs = u*u/source["snss"] / math.sqrt(1+source["rntxn"]**2)
                z1 = complex(t["r1pu"]*zb + xs*source["rntxn"], t["x1pu"]*zb + xs)
                z0 = complex(t["r0pu"]*zb + 3*row["neutral_resistance_ohm"], t["x0pu"]*zb)
                expected = {"three_phase_ka": u/math.sqrt(3)/abs(z1),
                            "earth_fault_ka": math.sqrt(3)*u/abs(2*z1+z0)}
                for key, value in expected.items():
                    self.assertTrue(math.isclose(row[key], value, rel_tol=.005, abs_tol=1e-5))
                    self.assertTrue(math.isclose(row["reference"][key], value, rel_tol=1e-12))
                self.assertTrue(math.isclose(3*row["hv_terminal_I0_ka"], row["earth_fault_ka"], rel_tol=.005, abs_tol=1e-5))
                self.assertEqual(row["lv_terminal_I0_ka"], 0.)
                self.assertTrue(math.isclose(row["three_phase_ka"], base["three_phase_ka"], rel_tol=.005))
                if row is not base:
                    self.assertLess(row["earth_fault_ka"], base["earth_fault_ka"]*.999)
