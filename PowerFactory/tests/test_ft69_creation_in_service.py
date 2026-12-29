"""Verify the FT-69 archive and compare its raw values with separately calculated predictions."""

from functools import lru_cache
import hashlib
import importlib
import json
import math
import sys
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import EVIDENCE, evidence_bytes
from evidence_privacy import assert_sanitized_evidence

FOLDER = "FT-69_creation_in_service"
TESTED_COMMIT = "5c1d154ef50dfee6f54daae7d3eae5bfa1360d8d"
MATRIX_SHA256 = "d7afdc2ece9294282768a7fc5742a7c7cfccfecaa9f00c284404821c5fadc526"
# Folders of the archived reference and the network equations it imports.
T_REFERENCE = ("FT-60_combined_local_batch", "FT-60_block_rf_local_batch", "FT-64_table10_midpoint_coverage",
               "FT-65_table10_12_extension/faults")


@lru_cache(maxsize=None)
def archived(s_name):
    """Return the bytes of one archived file."""
    return evidence_bytes(f"{FOLDER}/{s_name}")


@lru_cache(maxsize=None)
def read_json(s_name):
    """Return one archived JSON file."""
    return json.loads(archived(s_name))


def load_reference():
    """Return the reference of FT-65 and the network equations of FT-64 without writing cache files."""
    with patch.dict(sys.modules), patch.object(sys, "dont_write_bytecode", True), patch.object(
            sys, "path", [str(EVIDENCE / s) for s in T_REFERENCE] + sys.path):
        return importlib.import_module("stage2_reference"), importlib.import_module("draft_reference")


def matches(actual, expected):
    """Return True if a readback equals its sealed value within the tolerance of the sealed runner."""
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9) for a, b in zip(actual, expected))
    if isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    return actual == expected


class FT69CreationInServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in cls.provenance["archived_files"]}
        cls.plan, cls.result = read_json("launch_1_sealed.json"), read_json("native_result.json")
        cls.cases = list(zip(cls.plan["rows"], cls.result["rows"], strict=True))

    def failed_values(self, d_flow, d_expected, f_share=1.):
        """
        Compare one load flow with a prediction.

        Inputs:
            - d_flow (dict), d_expected (dict): Voltage in pu, powers in MW and Mvar and voltage angle in degrees.
            - f_share (float): Part of the sealed limits to apply.

        Outputs:
            - list: Names of the values (str) outside the limits.
        """
        d_limits = self.plan["tolerances"]
        self.assertEqual(d_flow.keys(), d_expected.keys())
        l_failed = []
        for s_field, f_expected in d_expected.items():
            f_limit = {"voltage_pu": d_limits["voltage_abs_pu"], "lv_minus_hv_deg": d_limits["angle_abs_deg"]}.get(
                s_field, max(d_limits["power_abs_mva"], d_limits["power_relative"] * abs(f_expected)))
            if not abs(d_flow[s_field] - f_expected) <= f_share * f_limit:
                l_failed.append(s_field)
        return l_failed

    def test_hashes_and_privacy(self):
        for s_name, s_sha256 in self.archived.items():
            with self.subTest(file=s_name):
                self.assertEqual(hashlib.sha256(archived(s_name)).hexdigest(), s_sha256)
                assert_sanitized_evidence(self, archived(s_name).decode("utf-8"))
        assert_sanitized_evidence(self, archived("provenance.json").decode("utf-8"))
        self.assertEqual(self.archived["launch_1_sealed.json"], MATRIX_SHA256)
        self.assertEqual({d["creator_commit"] for d in (self.plan, self.result)} | {
            self.provenance["tested_creator_commit"]}, {TESTED_COMMIT})
        # Every stored file of the folder is named in the manifest.
        set_stored = {p.name for p in (EVIDENCE / FOLDER).iterdir() if p.is_file()}
        set_linked = {d["path"].removeprefix(FOLDER + "/") for d in self.provenance["archived_files"]
                      if "stored_at" in d}
        self.assertEqual(set_stored | set_linked, set(self.archived) | {"provenance.json"})
        self.assertEqual(len(set_linked), 2)

    def test_launch_ran_the_sealed_package(self):
        d_launch, d_result = self.provenance["launch"], self.result
        self.assertEqual((d_result["matrix_sha256"], d_launch["matrix_sha256"]), (MATRIX_SHA256,) * 2)
        self.assertEqual({d_result["runner_sha256"], d_launch["runner_sha256"]}, {self.archived["native_runner.py"]})
        for s_name, s_sha256 in self.plan["package_sha256"].items():
            self.assertEqual(self.archived[s_name], s_sha256, s_name)
        self.assertTrue(d_result["success"] and d_result["inventory_passed"] and d_result["context_restored"])
        self.assertEqual(d_result["inventory_before_sha256"], d_result["inventory_after_sha256"])
        self.assertEqual((d_result["errors_before"], d_result["errors_after"]), ([], []))
        self.assertEqual(len({s for s in d_result["warnings_before"] + d_result["warnings_after"]}), 1)
        self.assertEqual((len(self.cases), d_launch["cases"], d_launch["load_flows"]), (12, 12, 48))
        l_options = [d["options"] for d in self.plan["rows"]]
        self.assertEqual({(d["vector_group"], d["clock_number"]) for d in l_options},
                         {("Dyn", 5), ("Yzn", 5), ("YNd", 5), ("YNd", 11), ("YNyn", 0)})
        self.assertEqual([sum(d["zero_sequence_model"] == s for d in l_options)
                          for s in ("table10_midpoint", "table10_sampled")], [5, 7])
        self.assertEqual([sum(d.get("saturation_model") == s for d in l_options)
                          for s in (None, "table12_polynomial", "table12_author_table")], [4, 4, 4])

    def test_both_ways_give_the_predicted_transformer(self):
        for d_row, d_native in self.cases:
            d_expected = d_row["load_flow"] | {"lv_minus_hv_deg": d_row["angle"]["lv_minus_hv_deg"]}
            d_ways = d_native["ways"]
            with self.subTest(case=d_row["id"]):
                self.assertEqual((d_native["id"], d_native["success"]), (d_row["id"], True))
                self.assertEqual(d_row["element_readback"]["outserv"], 0)
                for s_way, i_state, i_warnings in (("creator", 0, 3), ("by_hand", 1, 0)):
                    d_way = d_ways[s_way]
                    # First reading after the creator, before the runner wrote anything to the transformer.
                    self.assertEqual((d_way["outserv_after_creation"], len(d_way["warnings"])), (i_state, i_warnings))
                    self.assertEqual((d_way["failed"], d_way["cleanup_errors"]), ([], []))
                    self.assertTrue(d_way["inventory_passed"] and d_way["context_restored"])
                    self.assertEqual(d_way["commands"], ["ComLdf:three-phase", "ComLdf:balanced"])
                    for s_record, s_plan in (("transformer", "element_readback"),
                                             ("transformer_type", "type_readback")):
                        d_read = d_way["readback"][s_record]
                        self.assertEqual(d_read.keys(), d_row[s_plan].keys())
                        for s_field, value in d_row[s_plan].items():
                            self.assertTrue(matches(d_read[s_field], value), s_field)
                    self.assertEqual(self.failed_values(d_way["load_flow"], d_expected, 1e-3), [])
                    # A wrong clock number would give the opposite angle.
                    d_wrong = d_expected | {"lv_minus_hv_deg": d_row["angle"]["control_lv_minus_hv_deg"]}
                    self.assertEqual(self.failed_values(d_way["load_flow"], d_wrong), ["lv_minus_hv_deg"])
                for s_record in ("readback", "load_flow", "grid_inventory"):
                    self.assertEqual(d_ways["creator"][s_record], d_ways["by_hand"][s_record], s_record)
                self.assertEqual(sum(d["class"] == "ElmTr2" for d in d_ways["creator"]["grid_inventory"].values()), 1)

    def test_default_and_planted_error_were_tested(self):
        self.assertEqual([i for i, (d_row, _) in enumerate(self.cases, 1) if d_row["omit_out_of_service"]], [1])
        l_planted = [i for i, (d_row, _) in enumerate(self.cases, 1) if d_row["planted_error"]]
        self.assertEqual(l_planted, [5])
        for i, (_, d_native) in enumerate(self.cases, 1):
            self.assertEqual("planted_error" in d_native["ways"]["creator"], i == 5)
        d_planted = self.cases[4][1]["ways"]["creator"]["planted_error"]
        # The transformer was in service when the error came, and nothing was left afterwards.
        (s_path, i_outserv), = d_planted["state_when_raised"]
        self.assertTrue(s_path.endswith(".ElmTr2"))
        self.assertEqual(i_outserv, 0)
        self.assertIn("rolled_back=True", d_planted["message"])
        self.assertTrue(d_planted["unchanged"])
        self.assertEqual(d_planted["objects_before"], d_planted["objects_after"])

    def test_reference_without_the_creator_gives_the_sealed_predictions(self):
        o_reference, o_network = load_reference()
        d_catalogue = json.loads((EVIDENCE.parent / "data" / "evemtbench_transformers.json").read_bytes())
        for d_row, _ in self.cases:
            d_options, d_params = d_row["options"], d_row["parameters"]
            with self.subTest(case=d_row["id"]):
                t_row = next(t for t in o_reference.T_ROWS if t[0] == d_row["row"])
                i_seed = None if d_options["zero_sequence_model"] == "table10_midpoint" else d_options["seed"]
                d_expected = o_reference.fixture(
                    d_catalogue, o_network, t_row,
                    t_row[4].index((d_params["rated_power_mva"], d_params["high_voltage_kv"])),
                    d_options["clock_number"], d_params["nominal_frequency_hz"], i_seed)
                self.assertEqual(d_expected["parameters"], d_params)
                for s_part, s_field in ((s, f) for s in ("load_flow", "angle") for f in d_row[s]):
                    if s_field != "control_model":
                        self.assertAlmostEqual(d_expected[s_part][s_field], d_row[s_part][s_field], places=9)
                # Saturation, star point and service state are options on top of this reference.
                for s_part in ("type_readback", "element_readback"):
                    for s_field, value in d_expected[s_part].items():
                        if s_field not in ("itrmt", "re0tr_h", "outserv"):
                            self.assertTrue(matches(d_row[s_part][s_field], value), s_field)

    def test_changed_values_fail(self):
        d_row, d_native = self.cases[4]
        d_expected = d_row["load_flow"] | {"lv_minus_hv_deg": d_row["angle"]["lv_minus_hv_deg"]}
        d_flow = d_native["ways"]["creator"]["load_flow"]
        for s_field, f_change in (("voltage_pu", 2e-5), ("lv_minus_hv_deg", .02),
                                  ("p_feed_mw", .006 * d_expected["p_feed_mw"])):
            self.assertEqual(self.failed_values(d_flow | {s_field: d_flow[s_field] + f_change}, d_expected), [s_field])

    def test_current_creator_matches_the_tested_fields(self):
        for d_row in self.plan["rows"]:
            with self.subTest(case=d_row["id"]):
                d_plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-69", **d_row["options"])
                self.assertEqual(d_plan["parameters"], d_row["parameters"])
                d_zero, d_saturation = d_plan["zero_sequence"], d_plan.get("saturation", {})
                d_type = (d_plan["powerfactory_attributes"] | d_zero["type_attributes"]
                          | d_zero["derived_type_attributes"] | d_saturation.get("type_attributes", {}))
                for s_field, value in d_type.items():
                    self.assertTrue(matches(d_row["type_readback"][s_field], value), s_field)
                for s_field, value in d_zero["element_attributes"].items():
                    self.assertEqual(d_row["element_readback"][s_field], value, s_field)


if __name__ == "__main__":
    unittest.main()
