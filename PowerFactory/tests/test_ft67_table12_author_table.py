"""Verify the FT-67 archive and score its raw EMT traces of the author saturation table again."""

import copy
from functools import lru_cache
import hashlib
import json
import math
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

import numpy as np

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import EVIDENCE, evidence_bytes
from evidence_privacy import assert_sanitized_evidence

FOLDER = "FT-67_table12_author_table"
TESTED_COMMIT = "cb04268b850485259370dbdf8b87783d6e1a793b"
D_MATRIX_SHA256 = {
    "creation/launch_1_sealed.json": "0b3071fac4645f724ca3f0c4d283819596654d1096850c245cc6dfdcdb0f369f",
    "emt/sealed/pilot_sealed.json": "50ff9b90ecb2c870663cd94c98d205012966c9fadc4a7bdf6bb00d5b02131729",
    "emt/sealed/main_sealed.json": "af233d720092c5e44eb57de735b9d8f956b0052c61949d4fe870e295eed5c193",
}
D_ROWS = {"pilot": "pilot_20261229T161720Z", "main": "main_20261229T164350Z"}
D_RUNS = {"pilot": 6, "main": 22}


@lru_cache(maxsize=None)
def archived(s_name):
    """Return the decompressed bytes of one archived file."""
    return evidence_bytes(f"{FOLDER}/{s_name}")


@lru_cache(maxsize=None)
def read_json(s_name):
    """Return one archived JSON file."""
    return json.loads(archived(s_name))


@lru_cache(maxsize=None)
def runs(s_launch):
    """Return the sealed row, the raw record and the archived score of every run of one launch."""
    l_records = [json.loads(s) for s in archived(
        f"emt/lab_results/{s_launch}/{D_ROWS[s_launch]}_rows.ndjson").splitlines()]
    return list(zip(read_json(f"emt/sealed/{s_launch}_sealed.json")["rows"], l_records,
                    read_json(f"emt/score_v2_{s_launch}.json")["runs"], strict=True))


def load_module(s_name):
    """
    Run one archived script as a module without writing a cache file into the evidence folder.

    Inputs:
        - s_name (str): Path of the script inside the FT-67 folder.

    Outputs:
        - ModuleType: Loaded module, registered in sys.modules under its file name.
    """
    p_script = EVIDENCE / FOLDER / s_name
    o_module = ModuleType(p_script.stem)
    o_module.__file__ = str(p_script)
    sys.modules[p_script.stem] = o_module
    exec(compile(archived(s_name), str(p_script), "exec"), o_module.__dict__)
    return o_module


def load_scoring(s_folder):
    """Load one scoring version. Its scripts import each other by file name only while they are loaded."""
    with patch.dict(sys.modules), patch.object(sys, "path", list(sys.path)):
        load_module("emt/emt_reference.py")
        load_module(f"emt/{s_folder}table_reference.py")
        return load_module(f"emt/{s_folder}table_score.py")


def matches(actual, expected):
    """Return True if a readback equals its sealed value within the tolerance of the sealed runner."""
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9) for a, b in zip(actual, expected))
    if isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    return actual == expected


class FT67Table12AuthorTableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in cls.provenance["archived_files"]}
        cls.score = load_scoring("")
        cls.table = cls.score.table

    def find(self, s_launch, s_part):
        """Return the first run of a launch whose name contains the text."""
        return next(t for t in runs(s_launch) if s_part in t[0]["id"])

    def analyse(self, d_row, d_record, a_trace=None):
        """Compare one trace with all curves of the archived reference."""
        a_trace = np.array(d_record["trace"]) if a_trace is None else a_trace
        return self.table.analyse(a_trace, d_record["type_readback"], d_row["curve_parameters"],
                                  self.table.window_start(d_row["source"]))

    def test_hashes_and_privacy(self):
        for s_name, s_sha256 in self.archived.items():
            with self.subTest(file=s_name):
                self.assertEqual(hashlib.sha256(archived(s_name)).hexdigest(), s_sha256)
                assert_sanitized_evidence(self, archived(s_name).decode("utf-8"))
        assert_sanitized_evidence(self, archived("provenance.json").decode("utf-8"))
        for s_name, s_sha256 in D_MATRIX_SHA256.items():
            self.assertEqual(self.archived[s_name], s_sha256)
            self.assertEqual(read_json(s_name)["creator_commit"], TESTED_COMMIT)
        self.assertEqual(self.provenance["tested_creator_commit"], TESTED_COMMIT)
        # Every stored file of the folder is named in the manifest.
        set_stored = {p.relative_to(EVIDENCE / FOLDER).as_posix().removesuffix(".gz")
                      for p in (EVIDENCE / FOLDER).rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        set_linked = {d["path"].removeprefix(FOLDER + "/") for d in self.provenance["archived_files"]
                      if not d.get("stored_at", FOLDER).startswith(FOLDER)}
        self.assertEqual(set_stored | set_linked, set(self.archived) | {"provenance.json"})
        self.assertEqual(len(set_linked), 3)

    def test_creation_launch_ran_the_sealed_package(self):
        d_plan, d_result = read_json("creation/launch_1_sealed.json"), read_json("creation/native_result.json")
        d_launch = self.provenance["creation_launch"]
        self.assertEqual((d_result["matrix_sha256"], d_launch["matrix_sha256"]),
                         (D_MATRIX_SHA256["creation/launch_1_sealed.json"],) * 2)
        self.assertEqual(d_result["creator_commit"], TESTED_COMMIT)
        for s_name, s_sha256 in d_plan["package_sha256"].items():
            self.assertEqual(self.archived[f"creation/{s_name}"], s_sha256, s_name)
        self.assertEqual(d_result["runner_sha256"], self.archived["creation/native_runner.py"])
        self.assertTrue(d_result["success"] and d_result["inventory_passed"] and d_result["context_restored"])
        self.assertEqual(d_result["inventory_before_sha256"], d_result["inventory_after_sha256"])
        self.assertEqual((d_result["errors_before"], d_result["errors_after"]), ([], []))
        self.assertEqual(len(d_plan["rows"]), 8)
        for d_row, d_native in zip(d_plan["rows"], d_result["rows"], strict=True):
            with self.subTest(case=d_row["id"]):
                self.assertEqual(d_native["id"], d_row["id"])
                self.assertTrue(d_native["success"] and d_native["readback_passed"] and d_native["context_restored"])
                self.assertEqual((d_native["cleanup_errors"], d_native["labels"]), ([], d_plan["labels"]))
                for s_record, s_plan in (("transformer_type", "type_readback"), ("transformer", "element_readback")):
                    d_read = d_native["readback"][s_record]
                    self.assertEqual(d_read.keys(), d_row[s_plan].keys())
                    for s_field, value in d_row[s_plan].items():
                        self.assertTrue(matches(d_read[s_field], value), s_field)
                self.assertEqual((d_read["outserv"], len(d_native["readback"]["transformer_type"]["satcur"])), (1, 15))

    def test_emt_launches_ran_the_sealed_package(self):
        for s_launch, i_runs in D_RUNS.items():
            d_summary = read_json(f"emt/lab_results/{s_launch}/{D_ROWS[s_launch]}_summary.json")
            d_launch = self.provenance["emt_launches"][s_launch]
            with self.subTest(launch=s_launch):
                self.assertEqual(d_summary["matrix_sha256"], D_MATRIX_SHA256[f"emt/sealed/{s_launch}_sealed.json"])
                self.assertEqual(d_summary["runner_sha256"], self.archived["emt/sealed/emt_runner.py"])
                self.assertEqual(d_summary["rows_sha256"],
                                 self.archived[f"emt/lab_results/{s_launch}/{D_ROWS[s_launch]}_rows.ndjson"])
                for s_field in ("matrix_sha256", "runner_sha256", "rows_sha256"):
                    self.assertEqual(d_summary[s_field], d_launch[s_field])
                self.assertTrue(d_summary["success"] and d_summary["context_restored"])
                self.assertEqual((d_summary["project_differences"], d_summary["errors_after"]), ([], []))
                self.assertEqual((len(runs(s_launch)), d_launch["runs"], d_launch["runs_passed"]), (i_runs,) * 3)
            for d_row, d_record, _ in runs(s_launch):
                with self.subTest(run=d_row["id"]):
                    self.assertEqual(d_record["id"], d_row["id"])
                    self.assertTrue(d_record["success"] and d_record["readback_passed"])
                    self.assertEqual((d_record["cleanup_errors"], d_record["new_errors"]), ([], []))
                    self.assertFalse(any(d_record["residual_flux"].values()))
                    for s_scope in ("type", "element"):
                        for s_field, value in d_row[f"{s_scope}_fields"].items():
                            self.assertTrue(matches(d_record[f"{s_scope}_readback"][s_field], value), s_field)

    def test_every_trace_follows_the_table_with_rounded_corners(self):
        for s_launch in D_RUNS:
            d_marks = read_json(f"emt/sealed/{s_launch}_sealed.json")["acceptance"]
            for d_row, d_record, d_score in runs(s_launch):
                with self.subTest(run=d_row["id"]):
                    d_error = self.analyse(d_row, d_record)["error_over_limit"]
                    self.assertTrue(d_score["success"])
                    self.assertEqual(d_error.keys(), d_score["error_over_limit"].keys())
                    for s_curve, f_error in d_score["error_over_limit"].items():
                        self.assertAlmostEqual(d_error[s_curve], f_error, delta=1e-6 * max(f_error, 1), msg=s_curve)
                    self.assertLess(d_error["rounded"], .076)
                    self.assertGreater(min(d_error["flux_rms_base"], d_error["current_rms_base"]), 21)
                    s_kind = d_row.get("kind", str(d_row["source"]["voltage_pu"]))
                    for s_curve in d_marks["controls_that_must_miss"][s_kind]:
                        self.assertGreater(d_error[s_curve], d_marks["control_error_over_limit"], s_curve)
                    if s_kind == "1.0":
                        self.assertGreater(d_error["polynomial"], 41)
                        a_no_load = self.table.no_load_current(np.array(d_record["trace"]), d_record["type_readback"])
                        for f_no_load in a_no_load / (d_record["type_readback"]["curmg"] / 100):
                            self.assertAlmostEqual(f_no_load, 1, delta=4e-4)

    def test_smoothing_rule_from_the_pilot_holds_in_the_main_launch(self):
        l_ids = []
        for s_launch in D_RUNS:
            for d_row, d_record, _ in runs(s_launch):
                d_type = d_record["type_readback"]
                if d_row["source"]["voltage_pu"] != 1.15 or not d_type["smoothfac"]:
                    continue
                with self.subTest(run=d_row["id"]):
                    d_error = self.analyse(d_row, d_record)["error_over_limit"]
                    self.assertGreater(min(d_error["table"], d_error["double_range"]), 12 * d_error["rounded"])
                    # The segment to the right is never longer, so the runs do not separate the two descriptions.
                    a_width = np.diff(d_type["satflux"])
                    self.assertTrue((np.diff(a_width) < 1e-9).all())
                l_ids.append((s_launch, d_row["stage2_id"]))
        self.assertEqual([sum(s == s_launch for s, _ in l_ids) for s_launch in D_RUNS], [2, 6])
        self.assertEqual(len({s for _, s in l_ids}), 8)

    def test_iron_losses_of_three_limbs_leave_out_the_zero_sequence_voltage(self):
        d_largest = {"1.15": 0., "inrush": 0.}
        for d_row, d_record, _ in runs("main"):
            d_type = d_record["type_readback"]
            (s_rule,), _ = self.table.ref.rules(d_type)
            if s_rule != "projected" or d_row["kind"] == "1.0":
                continue
            with self.subTest(run=d_row["id"]):
                a_trace = np.array(d_record["trace"])
                a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
                a_trace = a_trace[a_trace[:, 0] >= self.table.window_start(d_row["source"])]
                a_flux, a_current = a_trace[:, 1::2], a_trace[:, 2::2]
                a_core = self.table.predicted_current(
                    "rounded", s_rule, a_flux, np.zeros(a_flux.shape), d_type, d_row["curve_parameters"])
                a_voltage = np.diff(a_flux, axis=0) / np.diff(a_trace[:, 0])[:, None] / (2 * math.pi * d_type["frnom"])
                a_loss = (a_current[1:] + a_current[:-1] - a_core[1:] - a_core[:-1]) / 2
                f_with = np.abs(a_loss - d_type["gm1"] * a_voltage).max()
                f_without = np.abs(a_loss - d_type["gm1"] * (a_voltage - a_voltage.mean(1, keepdims=True))).max()
                self.assertLess(f_without, 4e-6)
                self.assertGreater(f_with, 9 * f_without)
                self.assertLess(f_with, 8e-4 * np.abs(a_current).max())
                d_largest[d_row["kind"]] = max(d_largest[d_row["kind"]], f_with)
        d_archived = self.provenance["reference_deviation"]["largest_current_difference_pu"]
        self.assertAlmostEqual(d_largest["1.15"], d_archived["1.15 pu"], delta=5e-7)
        self.assertAlmostEqual(d_largest["inrush"], d_archived["energisation"], delta=5e-6)

    def test_time_domain_score_of_one_run_per_core_rule(self):
        for s_launch, s_part in (("pilot", "Dyn5 | Dyn5 | 0.16 MVA | 20 kV | 50 Hz | seed 1 | 1.15 pu | smoothing 10"),
                                 ("main", "seed 6 | 1.15 pu"), ("main", "seed 7 | energised")):
            d_row, d_record, d_score = self.find(s_launch, s_part)
            with self.subTest(run=d_row["id"]):
                f_error = self.score.time_domain(
                    np.array(d_record["trace"]), d_row, d_record["type_readback"], "rounded")
                self.assertAlmostEqual(f_error, d_score["time_domain_relative"], places=6)
                self.assertLess(f_error, .0042)

    def test_changed_currents_and_a_changed_table_fail(self):
        d_row, d_record, _ = self.find("main", "seed 7 | 1.15 pu")
        a_trace = np.array(d_record["trace"])
        a_trace[:, 4] *= 1.02
        self.assertGreater(self.analyse(d_row, d_record, a_trace)["error_over_limit"]["rounded"], 1)
        # The flux reaches the segment between 1.11 and 1.2 pu, which ends at the third table point.
        d_changed = copy.deepcopy(d_record)
        d_changed["type_readback"]["satcur"][2] *= 1.05
        self.assertGreater(self.analyse(d_row, d_changed)["error_over_limit"]["rounded"], 1)
        self.assertFalse(self.score.equal(d_changed["type_readback"]["satcur"], d_row["type_fields"]["satcur"]))
        self.assertTrue(self.score.equal(d_record["type_readback"]["satcur"], d_row["type_fields"]["satcur"]))
        # The verdict reports a wrong current. The failed curve is enough, so the slow solver is not needed.
        d_marks = read_json("emt/sealed/main_sealed.json")["acceptance"]
        with patch.object(self.score, "time_domain", return_value=0.):
            self.assertEqual(self.score.verdict(np.array(d_record["trace"]), d_row, d_record["type_readback"],
                                                d_marks)[0], [])
            self.assertIn("table", self.score.verdict(a_trace, d_row, d_record["type_readback"], d_marks)[0])

    def test_first_scoring_version_is_kept(self):
        o_first, d_first = load_scoring("scoring_v1/"), read_json("emt/scoring_v1/score_pilot.json")
        for (d_row, d_record, _), d_score in zip(runs("pilot"), d_first["runs"], strict=True):
            with self.subTest(run=d_row["id"]):
                d_error = o_first.table.analyse(np.array(d_record["trace"]), d_record["type_readback"],
                                                d_row["curve_parameters"])["error_over_limit"]
                for s_curve in ("table", "rounded"):
                    self.assertAlmostEqual(d_error[s_curve], d_score["error_over_limit"][s_curve], places=6)
                # Neither no rounding nor the first range describes the runs with smoothing at 1.15 pu.
                b_smooth = "1.15 pu | smoothing 10" in d_row["id"]
                self.assertEqual(min(d_error["table"], d_error["rounded"]) > 1, b_smooth)

    def test_current_creator_matches_the_tested_fields(self):
        d_types = {}
        for d_row in read_json("creation/launch_1_sealed.json")["rows"]:
            with self.subTest(case=d_row["id"]):
                d_plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-67", **d_row["options"])
                self.assertEqual(d_plan["parameters"], d_row["parameters"])
                d_saturation, d_zero = d_plan["saturation"], d_plan["zero_sequence"]
                self.assertEqual(d_saturation["curve_parameters"], d_row["curve_parameters"])
                d_fields = (d_plan["powerfactory_attributes"] | d_zero["type_attributes"]
                            | d_zero["derived_type_attributes"] | d_saturation["type_attributes"])
                for s_field, value in d_fields.items():
                    self.assertTrue(matches(d_row["type_readback"][s_field], value), s_field)
                for s_field, value in d_zero["element_attributes"].items():
                    self.assertEqual(d_row["element_readback"][s_field], value, s_field)
                self.assertIn("FT-67", " ".join(d_saturation["limitations"]))
                d_types[d_row["id"]] = d_row["type_readback"]
        # The EMT runner wrote the same values, apart from the smoothing factor of two pilot runs.
        for s_launch in D_RUNS:
            for d_row, _, _ in runs(s_launch):
                d_written = dict(d_row["type_fields"], smoothfac=10.)
                self.assertEqual(d_written, d_types[d_row["stage2_id"]], d_row["id"])


if __name__ == "__main__":
    unittest.main()
