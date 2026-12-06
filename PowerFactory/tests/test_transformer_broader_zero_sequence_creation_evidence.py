"""FT-45 compiled pasted evidence, with explicit missing-field/raw-capture limits."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def load(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


class BroaderZeroCreationEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.data = load("FT-45_integrated_broader_zero_sequence_creation_lab_pc.json")

    def assert_fields(self, actual, expected):
        for field, value in expected.items():
            if isinstance(value, (int, float)):
                self.assertTrue(math.isclose(actual[field], value, rel_tol=1e-5, abs_tol=1e-7), field)
            else:
                self.assertEqual(actual[field], value, field)

    def test_hashes_sanitization_and_disclosures(self):
        provenance = load("FT-45_provenance.json")
        self.assertEqual(len(provenance["supplied_attachments"]), 3)
        for item in provenance["archived_files"]:
            raw = (EVIDENCE / item["path"]).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["archived_sha256"])
            assert_sanitized_evidence(self, raw)
        self.assertFalse(self.data["exact_creation_arguments_archived"])
        self.assertFalse(self.data["complete_native_creation_responses_attached"])
        self.assertEqual(set(self.data["independent_type_readback_missing_fields"]), {"it0mt", "itrdr", "itrdl"})
        self.assertIn("not a complete raw client capture", self.data["classification"])
        self.assertIn("Final active physical-grid selection was not captured", " ".join(self.data["limits"]))

    def test_all_four_creation_summaries_and_independent_readbacks(self):
        d = self.data
        for key in ("previews", "creation_summaries", "element_readbacks", "subsequent_type_readbacks"):
            self.assertEqual(len(d[key]), 4)
        for p, c, e, typ in zip(d["previews"], d["creation_summaries"], d["element_readbacks"], d["subsequent_type_readbacks"]):
            self.assertTrue(p["success"])
            self.assertFalse(p["applied"])
            self.assertTrue(all(c[k] for k in ("success", "applied", "type_created", "transformer_created")))
            self.assertEqual(c["confirmation_required"], p["confirmation_required"])
            self.assertEqual(c["created_type"], typ["full_name"])
            self.assertEqual(c["created_transformer"], e["full_name"])
            self.assertEqual(e["typ_id"], typ["full_name"])
            self.assertEqual(e["outserv"], 1)
            expected = dict(p["item"]["powerfactory_attributes"])
            expected.update(p["item"]["zero_sequence"]["type_attributes"])
            expected.update(p["item"]["zero_sequence"]["derived_type_attributes"])
            missing = set(expected) - set(typ["values"])
            self.assertEqual(missing, set(d["independent_type_readback_missing_fields"]))
            self.assert_fields(typ["values"], {k:v for k,v in expected.items() if k not in missing})
            self.assert_fields(e, p["item"]["zero_sequence"]["element_attributes"])
            self.assert_fields(c["retained_element_attributes"], p["item"]["zero_sequence"]["element_attributes"])
            for field, bus in (("bushv", "high_voltage_bus"), ("buslv", "low_voltage_bus")):
                self.assertEqual(e[field].rsplit("\\", 1)[0], p["target"][bus])
                self.assertTrue(e[field].endswith(".StaCubic"))

    def test_final_buses_sources_and_context(self):
        for group in self.data["final_grid_readbacks"]:
            hz = group["grid"]["frnom"]
            self.assertIn(hz, (50., 60.))
            self.assertEqual(len(group["buses"]), 4)
            self.assertEqual(sorted(round(b["uknom"], 5) for b in group["buses"]), [.4, 20., 20., 110.])
            for bus in group["buses"]:
                self.assertEqual(bus["outserv"], 1)
                self.assertEqual(bus["full_name"].rsplit("\\", 1)[0], group["grid"]["full_name"])
        before = load("FT-44_zero_sequence_fault_reference_lab_pc.json")["existing_types_before"]
        for source in self.data["final_source_baselines"]:
            self.assert_fields(source["values"], {k: before[source["full_name"]][k] for k in source["values"]})
        context = self.data["final_context"]
        self.assertEqual(context["project"]["full_name"], r"\<user>.IntUser\test.IntPrj")
        self.assertEqual(context["study_case"]["full_name"], context["project"]["full_name"] + r"\Study Cases.IntPrjfolder\Case 1.IntCase")
        self.assertFalse(self.data["calculations_run_reported"])
