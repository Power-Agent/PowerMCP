"""FT-47 complete creation offloads/final aggregates, not missing historical envelopes."""
import hashlib
import json
import math
import unittest
from pathlib import Path
from evidence_privacy import assert_sanitized_evidence

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


def load(name):
    return json.loads((EVIDENCE/name).read_text(encoding="utf-8"))


def reference_path(value):
    if value.startswith("<l3>") and value.endswith("</l3>"):
        return value[4:-5]
    return value


class BlockCreationEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.data = load("FT-47_block_creator_readback_lab_pc.json")

    def test_hashes_sanitization_and_explicit_gaps(self):
        provenance = load("FT-47_provenance.json")
        self.assertRegex(provenance["supplied_zip_sha256"], r"^[0-9a-f]{64}$")
        for item in provenance["archived_files"]:
            raw = (EVIDENCE/item["path"]).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["archived_sha256"])
            assert_sanitized_evidence(self, raw)
        for key in ("historical_preview_envelopes_archived", "exact_creation_arguments_archived",
                    "immediate_individual_readback_envelopes_archived", "complete_precreation_baselines_archived",
                    "selected_active_physical_grid_captured", "calculations_run_reported"):
            self.assertFalse(self.data[key], key)
        self.assertIn("not before-state", " ".join(self.data["limits"]))

    def test_creation_matrix_and_all_planned_type_fields(self):
        d = self.data
        types = d["final_type_readback"]
        self.assertTrue(types["success"])
        self.assertEqual((types["total_count"], types["returned_count"]), (16,16))
        by_path = {r["full_name"]:r for r in types["results"]}
        self.assertEqual(len(by_path),16)
        self.assertEqual(len(d["creation_responses"]),16)
        matrix = set()
        for c in d["creation_responses"]:
            self.assertTrue(all(c[k] for k in ("success", "applied", "type_created", "transformer_created")))
            self.assertEqual(c["voltage_class"], "Block")
            self.assertEqual(c["zero_sequence_model"], "unchanged")
            self.assertEqual(c["seed"],42)
            self.assertRegex(c["confirmation_required"], r"plan=[0-9a-f]{64}$")
            item = c["item"]
            self.assertNotIn("zero_sequence", item)
            self.assertNotIn("saturation", item)
            attrs = item["powerfactory_attributes"]
            actual = by_path[c["created_type"]]["values"]
            self.assertFalse(set(attrs)-set(actual))
            for key, value in attrs.items():
                if isinstance(value, (int,float)):
                    self.assertTrue(math.isclose(actual[key], value, rel_tol=1e-5, abs_tol=1e-7), key)
                else:
                    self.assertEqual(actual[key],value)
            r1 = actual["pcutr"]/(1000*actual["strn"])
            x1 = math.sqrt((actual["uktr"]/100)**2-r1*r1)
            self.assertTrue(math.isclose(actual["r1pu"], r1, rel_tol=1e-5, abs_tol=1e-7))
            self.assertTrue(math.isclose(actual["x1pu"], x1, rel_tol=1e-5, abs_tol=1e-7))
            self.assertEqual((actual["tr2cn_h"], actual["tr2cn_l"], actual["nt2ag"]), ("YN","D",11.))
            for key in ("itrmt", "itrldf", "iHyster", "iIntDelta"):
                self.assertEqual(actual[key],0)
            self.assertIn("pending",item["block_voltage_selection"]["validation"])
            self.assertEqual(item["block_voltage_selection"]["generator_rated_power_mva"], attrs["strn"])
            matrix.add((attrs["strn"],attrs["utrn_h"],attrs["utrn_l"],attrs["frnom"]))
        self.assertEqual(matrix, {(r,h,v,f) for r,v in ((40.,6.3),(200.,10.5),(800.,21.),(1200.,27.)) for h in (110.,345.) for f in (50.,60.)})

    def test_elements_buses_frequencies_and_context(self):
        d = self.data
        elements, buses = d["final_element_readback"],d["final_bus_readback"]
        for response, count in ((elements,16),(buses,12)):
            self.assertTrue(response["success"])
            self.assertEqual((response["total_count"],response["returned_count"]),(count,count))
            self.assertEqual(len(response["results"]),count)
            self.assertTrue(all(r["values"]["outserv"]==1 for r in response["results"]))
        by_path = {r["full_name"]:r["values"] for r in elements["results"]}
        for c in d["creation_responses"]:
            elem = by_path[c["created_transformer"]]
            self.assertEqual(reference_path(elem["typ_id"]),c["created_type"])
            for field,bus in (("bushv","high_voltage_bus"),("buslv","low_voltage_bus")):
                cubicle = reference_path(elem[field])
                self.assertTrue(cubicle.endswith(".StaCubic"))
                self.assertEqual(cubicle.rsplit("\\",1)[0],c["target"][bus])
        for hz in (50,60):
            group = [r for r in buses["results"] if f"MCP Block Check {hz}Hz.ElmNet\\" in r["full_name"]]
            self.assertEqual(len(group),6)
            self.assertEqual(sorted(round(r["values"]["uknom"],5) for r in group),[6.3,10.5,21.,27.,110.,345.])
        grid_rows = [r for r in d["grid_frequency_readback"]["results"] if r["name"] in ("MCP Block Check 50Hz","MCP Block Check 60Hz")]
        self.assertEqual({(r["name"],r["values"]["frnom"]) for r in grid_rows},{("MCP Block Check 50Hz",50.),("MCP Block Check 60Hz",60.)})
        context = d["subsequent_active_objects"]
        self.assertEqual(context["project"]["full_name"],r"\<user>.IntUser\test.IntPrj")
        self.assertEqual(context["study_case"]["full_name"],context["project"]["full_name"]+r"\Study Cases.IntPrjfolder\Case 1.IntCase")
        for response in d["subsequent_source_readbacks"]:
            self.assertTrue(response["success"])
            self.assertEqual((response["total_count"],response["returned_count"]),(1,1))

    def test_archived_native_offloads_match_compiled_records(self):
        provenance = load("FT-47_provenance.json")
        raw_creates=[]
        for entry in provenance["selected_entries"]:
            if entry["archived_path"].endswith("export_capture_notes.txt"):
                continue
            text = (EVIDENCE/entry["archived_path"]).read_text(encoding="utf-8").lstrip()
            records=[]
            while text.strip():
                obj,end=json.JSONDecoder().raw_decode(text.lstrip())
                records.append(obj)
                text=text.lstrip()[end:]
            self.assertEqual(len(records),entry["record_count"])
            if records[0].get("transformer_created"):
                raw_creates.append(records[0])
        self.assertEqual(raw_creates,self.data["creation_responses"])
