"""Verify the frozen FT-62 verdict and the separate Block post-run analysis."""

import hashlib
import json
import math
from types import ModuleType
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import evidence_bytes

FOLDER = "FT-62_block_zero_sequence"
FT60 = "FT-60_block_rf_local_batch"
TESTED_COMMIT = "9ef9e5050e531f1976fd473181145cea5ac14ebf"
MATRIX_SHA256 = "9e9ec4b91884be2e7fc28be999c47bcdbd9bf220d6ce30d6826d6425aa4fb66a"


def read_json(path):
    return json.loads(evidence_bytes(path))


def load_reference():
    """Load the archived reference and analysis through the evidence resolver."""
    modules = {}
    with patch.dict("sys.modules"):
        import sys

        for name in ("combined_reference", "rf_block_reference", "ft62_post_run_analysis"):
            module = ModuleType(name)
            path = f"{FOLDER}/{name}.py"
            exec(compile(evidence_bytes(path), path, "exec"), module.__dict__)
            sys.modules[name] = modules[name] = module
    return modules["ft62_post_run_analysis"], modules["rf_block_reference"]


class FT62BlockZeroSequenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json(f"{FOLDER}/provenance.json")
        cls.frozen = read_json(f"{FOLDER}/ft62_frozen.json")
        cls.result = read_json(f"{FOLDER}/native_result.json")
        cls.analysis, cls.reference = load_reference()

    def test_hashes_and_recorded_verdict(self):
        def digest(data):
            return hashlib.sha256(data).hexdigest()

        p = self.provenance
        self.assertEqual(p["tested_creator_commit"], TESTED_COMMIT)
        self.assertEqual(p["launches"], 1)
        self.assertTrue(p["frozen_verdict"])
        for entry in p["archived_files"]:
            self.assertEqual(digest(evidence_bytes(entry["path"])), entry["sha256"], entry["path"])
        for name, sha256 in p["related_evidence_sha256"].items():
            self.assertEqual(digest(evidence_bytes(name)), sha256, name)
        for name, sha256 in self.frozen["package_sha256"].items():
            self.assertEqual(digest(evidence_bytes(f"{FOLDER}/{name}")), sha256, name)
        self.assertEqual(digest(evidence_bytes(f"{FOLDER}/ft62_frozen.json")), MATRIX_SHA256)
        self.assertEqual(p["matrix_sha256"], MATRIX_SHA256)
        self.assertEqual(self.result["matrix_sha256"], MATRIX_SHA256)
        self.assertEqual(self.result["runner_sha256"], self.frozen["package_sha256"]["rf_block_validation.py"])
        self.assertEqual(self.result["reference_sha256"], self.frozen["package_sha256"]["rf_block_reference.py"])
        self.assertEqual(digest(evidence_bytes(f"{FOLDER}/native_result.json")),
                         p["sanitisation"]["archived_result_sha256"])
        for sha256 in p["private_artifact_sha256"].values():
            self.assertRegex(sha256, r"^[0-9a-f]{64}$")
        self.assertTrue(self.result["success"])
        self.assertTrue(self.result["full_inventory_unchanged"])
        self.assertEqual(self.result["full_inventory_before_sha256"], self.result["full_inventory_after_sha256"])
        self.assertEqual(self.result["inventory_before_count"], 5269)
        self.assertTrue(self.result["context_restored"])
        self.assertEqual(self.result["errors_before"], self.result["errors_after"])
        self.assertEqual(len(self.result["warnings_after"]) - len(self.result["warnings_before"]), 16)

    def test_rescore_all_faults_and_controls_from_recorded_currents(self):
        results = {row["fixture"]: row for row in self.result["rows"]}
        self.assertEqual(len(results), 16)
        count = 0
        for frozen in self.frozen["rows"]:
            native = results.pop(frozen["id"])
            self.assertTrue(native["success"] and native["readback_passed"] and native["inventory_passed"])
            self.assertTrue(native["context_restored"] and native["load_flow"]["success"])
            self.assertEqual(native["cleanup_errors"], [])
            self.assertEqual(native["native_error_count_after"], 0)
            for key, expected in frozen["type_readback"].items():
                actual = native["type_readback"][key]
                if isinstance(expected, float):
                    self.assertTrue(math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6), key)
                else:
                    self.assertEqual(actual, expected, key)
            self.assertEqual(native["element_readback"], frozen["element_readback"])
            point = frozen["parameters"]
            reference = self.reference.block_fixture(
                point["rated_power_mva"], point["high_voltage_kv"], int(point["nominal_frequency_hz"])
            )
            for kind, case in frozen["cases"].items():
                with self.subTest(fixture=frozen["id"], kind=kind):
                    record = native[kind]
                    actual = self.analysis.measured_currents(record, kind)
                    self.assertEqual(record["rf_ohm"], case["rf_ohm"])
                    for model, checks_key, expected_pass in (
                        ("retained_delta_load", "checks", True),
                        ("old_defaults", "old_default_checks", False),
                    ):
                        expected = case[model]
                        checks = record[checks_key]
                        self.assertEqual(set(actual), set(checks))
                        self.assertEqual(set(actual), set(expected))
                        passes = []
                        for key, value in expected.items():
                            tolerance = max(1e-7, 0.005 * abs(value))
                            error = abs(actual[key] - value)
                            passed = math.isfinite(error) and error <= tolerance
                            self.assertAlmostEqual(reference["cases"][kind][model][key], value, places=12)
                            self.assertEqual(checks[key]["actual"], actual[key])
                            self.assertEqual(checks[key]["expected"], value)
                            self.assertEqual(checks[key]["tolerance"], tolerance)
                            self.assertEqual(checks[key]["absolute_error"], error)
                            self.assertEqual(checks[key]["passed"], passed)
                            passes.append(passed)
                        self.assertEqual(all(passes), expected_pass)
                    self.assertTrue(record["success"] and record["old_defaults_rejected"])
                    count += 1
        self.assertFalse(results)
        self.assertEqual(count, 32)

    def test_post_run_analysis(self):
        a62 = self.analysis.analyse(self.frozen, self.result, ft62=True)
        a60 = self.analysis.analyse(read_json(f"{FT60}/rf_block_frozen.json"),
                                    read_json(f"{FT60}/native_result.json"), ft62=False)
        for name, actual in (("FT62", a62), ("FT60", a60)):
            archived = self.provenance["post_run_analysis"][name]
            self.assertEqual(actual["case_counts"], {"SLG": 16, "LLG": 16})
            self.assertEqual(actual["zero_r0_rejected"], archived["zero_r0_rejected"])
            for key, value in actual["max_relative_error"].items():
                self.assertAlmostEqual(value, archived["max_relative_error"][key], places=12)
        self.assertAlmostEqual(a62["max_relative_error"]["frozen"], 1.4381284e-3, places=10)
        self.assertLess(a62["max_relative_error"]["direct_nominal"], 1e-7)
        self.assertLess(a62["max_relative_error"]["direct"], 6e-8)
        self.assertAlmostEqual(a60["max_relative_error"]["readback_shunt"], 2.1743266e-5, places=11)
        self.assertLess(a60["max_relative_error"]["direct"], 6e-8)
        self.assertEqual(set(a62["zero_r0_rejected"]), {
            f"FT62-{rating}-{hv}-{hz} LLG"
            for rating in (40, 200) for hv in (110, 345) for hz in (50, 60)
        })
        self.assertAlmostEqual(a62["zero_r0_max_error_over_tolerance"], 3.77450786, places=7)
        self.assertEqual(a60["zero_r0_rejected"], [])

    def test_current_creator_matches_all_frozen_type_fields(self):
        self.assertEqual(len(self.frozen["rows"]), 16)
        for row in self.frozen["rows"]:
            with self.subTest(fixture=row["id"]):
                plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-62", **row["options"])
                self.assertEqual(plan["parameters"], row["parameters"])
                zero = plan["zero_sequence"]
                fields = plan["powerfactory_attributes"] | zero["type_attributes"] | zero["derived_type_attributes"]
                p = plan["parameters"]
                fields["r1pu"] = p["winding_losses_kw"] / (1000 * p["rated_power_mva"])
                fields["x1pu"] = math.sqrt((p["short_circuit_voltage_pct"] / 100) ** 2 - fields["r1pu"] ** 2)
                self.assertEqual(set(fields), set(row["type_readback"]))
                for key, value in fields.items():
                    expected = row["type_readback"][key]
                    if isinstance(expected, float):
                        self.assertAlmostEqual(value, expected, places=12, msg=key)
                    else:
                        self.assertEqual(value, expected, key)
                self.assertEqual(dict(zero["element_attributes"], outserv=1), row["element_readback"])
