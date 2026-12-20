"""Verify the frozen FT-63 creation and readback result without PowerFactory."""

import hashlib
import json
import math
import struct
import unittest

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import evidence_bytes

FOLDER = "FT-63_saturation_creator_corners"
FT61 = "FT-61_table12_emt_corners/native_result.json"
MATRIX_SHA256 = "fbdac0cd111c74e9e3b166293d124c6610298cf8d28d48a5436503dd2b14fe03"
TESTED_COMMIT = "bb16809a0dc1efa8641c05537aa5e41d351f570b"


def digest(path):
    return hashlib.sha256(evidence_bytes(path)).hexdigest()


class FT63SaturationReadbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance, cls.matrix, cls.native = (
            json.loads(evidence_bytes(f"{FOLDER}/{name}.json"))
            for name in ("provenance", "ft63_frozen", "native_result")
        )

    def assert_fields(self, actual, expected):
        self.assertEqual(actual.keys(), expected.keys())
        tolerance = self.matrix["readback_tolerances"]
        for field, value in expected.items():
            reading = actual[field]
            if isinstance(value, float):
                self.assertTrue(math.isclose(reading, value, rel_tol=tolerance["relative"],
                                             abs_tol=tolerance["absolute"]), (field, reading, value))
            else:
                self.assertEqual(reading, value, field)

    def test_hashes_and_recorded_verdict(self):
        p, m, n = self.provenance, self.matrix, self.native
        self.assertEqual(p["tested_creator_commit"], TESTED_COMMIT)
        self.assertEqual(m["tested_creator_commit"], TESTED_COMMIT)
        self.assertEqual(digest(f"{FOLDER}/ft63_frozen.json"), MATRIX_SHA256)
        self.assertEqual(p["matrix_sha256"], n["matrix_sha256"])
        self.assertEqual(n["matrix_sha256"], MATRIX_SHA256)
        self.assertEqual(p["launches"], 1)
        self.assertTrue(p["frozen_verdict"] and n["success"])
        self.assertEqual(p["rejected_v1"]["native_launches"], 0)
        self.assertEqual(p["rejected_v1"]["matrix_sha256"], m["supersedes"]["matrix_sha256"])
        for entry in p["archived_files"]:
            self.assertEqual(digest(entry["path"]), entry["sha256"], entry["path"])
        for name, sha256 in p["related_evidence_sha256"].items():
            self.assertEqual(digest(name), sha256, name)
        self.assertEqual(p["related_evidence_sha256"], m["evidence_sha256"])
        for name, sha256 in m["package_sha256"].items():
            if name == "launcher_template.py":
                self.assertEqual(p["private_artifact_sha256"]["launcher_template"], sha256)
            else:
                self.assertEqual(digest(f"{FOLDER}/{name}"), sha256, name)
        self.assertEqual(n["runner_sha256"], m["package_sha256"]["ft63_readback.py"])
        self.assertEqual(digest(f"{FOLDER}/native_result.json"), p["sanitisation"]["archived_result_sha256"])
        for sha256 in p["private_artifact_sha256"].values():
            self.assertRegex(sha256, r"^[0-9a-f]{64}$")
        self.assertEqual(n["inventory_before_count"], 5269)
        self.assertTrue(n["full_inventory_unchanged"] and n["inventory_passed"] and n["context_restored"])
        self.assertEqual(n["full_inventory_before_sha256"], n["full_inventory_after_sha256"])
        self.assertEqual(n["inventory_before_sha256"], n["inventory_after_sha256"])
        self.assertEqual(n["errors_before"], n["errors_after"])
        self.assertEqual(n["errors_after"], [])
        self.assertEqual(len(n["warnings_after"]) - len(n["warnings_before"]), 8)
        self.assertEqual(set(n["warnings_after"]), set(n["warnings_before"]))

    def test_all_readbacks_from_raw_fields_and_ft61_native_values(self):
        lab = json.loads(evidence_bytes(FT61))
        retained = {}
        for row in lab["rows"]:
            spec = row["spec"]
            if spec["loss_mode"] == "lossy":
                key = (spec["frequency_hz"], spec["psi0"], spec["xmair_factor_of_uk"])
                retained.setdefault(key, []).append(row)
        self.assertEqual(len(retained), 8)
        self.assertEqual(len(self.native["rows"]), 8)
        self.assertEqual(len(self.matrix["rows"]), 8)
        count = 0
        names = set()
        for frozen, record in zip(self.matrix["rows"], self.native["rows"], strict=True):
            with self.subTest(fixture=frozen["id"]):
                self.assertEqual(record["fixture"], frozen["id"])
                self.assertTrue(record["success"] and record["readback_passed"] and record["context_restored"])
                self.assertTrue(record["inventory_passed"])
                self.assertEqual(record["cleanup_errors"], [])
                self.assertEqual(record["calculations_run"], 0)
                self.assertEqual(record["native_error_count_after"], 0)
                actual = dict(record["type_readback"])
                name = actual.pop("loc_name")
                self.assertRegex(name, r"^FT63 [0-9a-f]{8} type$")
                names.add(name)
                element = record["element_readback"]
                want = frozen["type_readback"]
                self.assert_fields(actual, want)
                self.assert_fields(element, frozen["element_readback"])
                count += len(actual) + len(element)
                self.assert_fields({"frnom": record["grid_frequency_hz"]}, {"frnom": want["frnom"]})
                self.assert_fields(record["hv_bus_readback"], {"uknom": want["utrn_h"], "outserv": 0})
                self.assert_fields(record["lv_bus_readback"], {"uknom": want["utrn_l"], "outserv": 0})
                opts = frozen["options"]
                key = (opts["nominal_frequency_hz"], opts["saturation_psi0_pu"],
                       opts["saturation_xmair_factor_of_uk"])
                self.assertEqual({row["voltage_setpoint_pu"] for row in retained[key]}, {0.8, 1.6})
                self.assertEqual(len(retained[key]), 2)
                for lab_row in retained[key]:
                    self.assertTrue(lab_row["passed"])
                    for field, value in lab_row["retained_type"].items():
                        if field == "loc_name":
                            continue
                        if isinstance(value, float):
                            self.assertEqual(struct.pack(">d", actual[field]), struct.pack(">d", value), field)
                        else:
                            self.assertEqual(actual[field], value, field)
        self.assertEqual(count, 320)
        self.assertEqual(len(names), 8)

    def test_current_creator_plan_matches_frozen_fields(self):
        for row in self.matrix["rows"]:
            with self.subTest(fixture=row["id"]):
                options = dict(row["options"])
                self.assertTrue(options.pop("out_of_service"))
                plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-63", **options)
                s = plan["saturation"]
                fields = plan["powerfactory_attributes"] | s["type_attributes"] | s["derived_type_attributes"]
                fields["r1pu"] = fields["pcutr"] / (1000 * fields["strn"])
                fields["x1pu"] = math.sqrt((fields["uktr"] / 100) ** 2 - fields["r1pu"] ** 2)
                expected = dict(row["type_readback"])
                # Tap defaults are checked on native readback and are absent from the write plan.
                self.assertEqual(expected.pop("nntap0"), 0)
                self.assert_fields(fields, expected)
                element = dict(row["element_readback"])
                self.assertEqual(element.pop("nntap"), 0)
                self.assert_fields(dict(s["element_attributes"], outserv=1), element)

    def test_lab_readback_matches_ft61_source_and_creator_splits(self):
        lab = json.loads(evidence_bytes(f"{FOLDER}/FT61_lab_source_type_readback.json"))
        ft61 = json.loads(evidence_bytes(FT61))
        source = ft61["original_types"][ft61["source_type"]]
        actual = {field: record["actual"] for field, record in lab["ft61_source"].items()}
        self.assertEqual(len(actual), 29)
        self.assertEqual(actual, source)

        earlier = {field: record["actual"] for field, record in lab["earlier_readback"].items()}
        self.assertEqual(earlier, {"nt2ph": 3, "it0mt": 0})
        splits = {field: record["actual"] for field, record in lab["creator_split"].items()}
        self.assertEqual(splits.keys(), {"itrdr0", "itrdl0", "itrdr0_lv", "itrdl0_lv"})
        self.assertEqual(len(self.matrix["rows"]), 8)
        tolerance = 1e-7
        differences = []
        for row in self.matrix["rows"]:
            with self.subTest(fixture=row["id"]):
                options = dict(row["options"])
                options.pop("out_of_service")
                plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-63", **options)
                saturation = plan["saturation"]
                fields = saturation["type_attributes"] | saturation["derived_type_attributes"]
                for field, reading in splits.items():
                    difference = abs(reading - fields[field])
                    self.assertLessEqual(difference, tolerance, field)
                    differences.append(difference)
        summary = self.provenance["lab_source_type_readback"]
        self.assertEqual(summary["fields_matched"], len(actual) + len(earlier) + len(splits))
        self.assertEqual(summary["split_absolute_tolerance"], tolerance)
        self.assertEqual(summary["largest_split_difference"], max(differences))
