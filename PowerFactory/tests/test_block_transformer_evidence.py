"""FT-46 native type retention only; not creator or electrical response."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def load(name):
    return json.loads((EVIDENCE/name).read_text(encoding="utf-8"))


class BlockEvidenceTest(unittest.TestCase):
    def test_hashes_sanitization_and_preflight(self):
        provenance = load("FT-46_provenance.json")
        self.assertEqual(len(provenance["supplied_attachments"]), 2)
        for item in provenance["archived_files"]:
            raw = (EVIDENCE/item["path"]).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["archived_sha256"])
            assert_sanitized_evidence(self, raw)
        stopped = load("FT-46_block_voltage_preflight_lab_pc.json")
        self.assertFalse(stopped["success"])
        self.assertEqual(stopped["rows"], [])
        self.assertEqual(stopped["remaining_objects"], [])
        self.assertFalse(stopped["calculations_run"])

    def test_sixteen_voltage_midpoint_roundtrips_and_preservation(self):
        data = load("FT-46_block_voltage_mapping_lab_pc.json")
        for key in ("success", "existing_types_unchanged", "type_inventory_unchanged", "context_unchanged", "cleanup_ok"):
            self.assertTrue(data[key])
        self.assertEqual(data["remaining_objects"], [])
        self.assertEqual(data["cleanup_errors"], [])
        self.assertFalse(data["calculations_run"])
        self.assertFalse(data["creator_support_changed"])
        self.assertEqual(len(data["rows"]), 16)
        expected = {(sn, hv, lv, hz) for sn,lv in ((40.,6.3),(200.,10.5),(800.,21.),(1200.,27.)) for hv in (110.,345.) for hz in (50.,60.)}
        self.assertEqual({(r["profile"]["rating"],r["profile"]["hv"],r["profile"]["lv"],r["frequency_hz"]) for r in data["rows"]}, expected)
        for row in data["rows"]:
            self.assertTrue(row["passed"])
            p = row["profile"]
            generator = p["generator_rated_power_mva"]
            voltage = 6.3 if generator <= 40 else 10.5 if generator <= 200 else 21. if generator <= 800 else 27.
            self.assertEqual(p["lv"], voltage)
            r1 = p["pcu"]/(1000*p["rating"])
            x1 = math.sqrt((p["uk"]/100)**2-r1*r1)
            for key, value in dict(row["requested"], **row["expected_derived"], r1pu=r1, x1pu=x1).items():
                actual = row["retained"][key]
                if isinstance(value, (int, float)):
                    self.assertTrue(math.isclose(actual, value, rel_tol=1e-5, abs_tol=1e-7), key)
                else:
                    self.assertEqual(actual, value)
        self.assertIn("not integrated creator", data["success_meaning"])
