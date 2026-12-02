"""Compiled FT-42 evidence checks, not a licensed integration rerun."""
import hashlib
import json
import math
import unittest
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


class SaturationCreationEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((EVIDENCE / "FT-42_integrated_saturation_creation_lab_pc.json").read_text(encoding="utf-8"))

    def test_preview_creation_and_type_readback(self):
        p, c, typ = (self.data[k] for k in ("preview_response", "creation_response", "independent_type_readback"))
        self.assertTrue(p["success"])
        self.assertFalse(p["applied"])
        self.assertTrue(all(c[k] for k in ("success", "applied", "type_created", "transformer_created")))
        self.assertEqual(p["confirmation_required"], c["confirmation_required"])
        self.assertEqual(typ["total_count"], 1)
        self.assertEqual(typ["full_name"], c["created_type"])
        expected = dict(p["item"]["powerfactory_attributes"])
        expected.update(p["item"]["saturation"]["type_attributes"])
        expected.update(p["item"]["saturation"]["derived_type_attributes"])
        missing = set(expected) - set(typ["values"])
        self.assertEqual(missing, {"nt2ph", "it0mt", "itrdr", "itrdl"})
        for field, value in expected.items():
            if field in missing:  # Explicitly disclosed capture gaps, not readback claims.
                continue
            actual = typ["values"][field]
            if isinstance(value, (int, float)):
                self.assertTrue(math.isclose(actual, value, rel_tol=1e-6, abs_tol=1e-6), field)
            else:
                self.assertEqual(actual, value, field)
        for field in ("pfe", "curmg"):
            self.assertGreater(typ["values"][field], 0)
        values = typ["values"]
        g = values["pfe"]/(1000*values["strn"])
        self.assertTrue(math.isclose(values["gm1"], g, rel_tol=1e-6))
        self.assertTrue(math.isclose(values["xmlin"], 1/math.sqrt((values["curmg"]/100)**2-g*g), rel_tol=1e-6))

    def test_element_connections_and_service_state(self):
        c, e = self.data["creation_response"], self.data["independent_element_readback"]
        self.assertEqual(e["total_count"], 1)
        self.assertEqual(e["full_name"], c["created_transformer"])
        self.assertEqual(e["values"]["typ_id"], c["created_type"])
        self.assertEqual(e["values"]["bushv"], c["target"]["high_voltage_bus"])
        self.assertEqual(e["values"]["buslv"], c["target"]["low_voltage_bus"])
        self.assertEqual(e["values"]["outserv"], 1)
        for field, expected in c["item"]["saturation"]["element_attributes"].items():
            self.assertEqual(e["values"][field], expected)

    def test_capture_gaps_and_historical_defect_are_disclosed(self):
        self.assertEqual(self.data["classification"], "Compiled contributor-pasted responses; not a saved raw client capture")
        self.assertFalse(self.data["exact_creation_arguments_archived"])
        self.assertFalse(self.data["integrated_response_validation_claimed"])
        self.assertIn("Saturation and full Table 10", self.data["preview_response"]["message"])
        self.assertIn("pending", self.data["creation_response"]["item"]["saturation"]["limitations"][1])

    def test_canonical_hashes_and_sanitization(self):
        provenance = json.loads((EVIDENCE / "FT-42_provenance.json").read_text(encoding="utf-8"))
        for item in provenance["archived_files"]:
            raw = (EVIDENCE / item["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), item["archived_sha256"])
        text = json.dumps(self.data)
        for identifier in ("ic84yhos", "KrishnaPoyil", "EESL170"):
            self.assertNotIn(identifier.lower(), text.lower())


if __name__ == "__main__":
    unittest.main()
