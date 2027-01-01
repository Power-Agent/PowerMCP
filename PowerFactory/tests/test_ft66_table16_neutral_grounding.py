"""Verify the FT-66 archive and score its raw earth faults and EMT traces again."""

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

FOLDER = "FT-66_table16_neutral_grounding"
TESTED_COMMIT = "ab1648a3ca8613dc6700a69a288185333fcc354d"
S_FAULTS, S_EMT = "faults/launch_1_sealed.json", "emt/sealed_v3/stage3_sealed.json"
D_MATRIX_SHA256 = {
    S_FAULTS: "4a0ac47f27eb1fe545c1ba6f7fdb32d41e1df7e77860a0dd2f74ed07b2fbf0bf",
    S_EMT: "24f334db574ad303cfe2076f9e65edee3821681dfa4c047d999691ccf4204459",
}
S_FIRST = "emt/lab_results/main_v2/main_20261229T141600Z"
S_REPEATED = "emt/lab_results/main_v3/main_20261229T143114Z"


@lru_cache(maxsize=None)
def archived(s_name):
    """Return the decompressed bytes of one archived file."""
    return evidence_bytes(f"{FOLDER}/{s_name}")


@lru_cache(maxsize=None)
def read_json(s_name):
    """Return one archived JSON file."""
    return json.loads(archived(s_name))


@lru_cache(maxsize=None)
def traces(s_name):
    """Return the recorded EMT rows of one launch."""
    return [json.loads(s) for s in archived(s_name).splitlines()]


def load_module(s_name):
    """
    Run one archived script as a module without writing a cache file into the evidence folder.

    Inputs:
        - s_name (str): Path of the script inside the FT-66 folder.

    Outputs:
        - ModuleType: Loaded module, registered in sys.modules under its file name.
    """
    p_script = EVIDENCE / FOLDER / s_name
    o_module = ModuleType(p_script.stem)
    o_module.__file__ = str(p_script)
    sys.modules[p_script.stem] = o_module
    exec(compile(archived(s_name), str(p_script), "exec"), o_module.__dict__)
    return o_module


def matches(actual, expected):
    """Return True if a readback equals its sealed value within the tolerance of the sealed runner."""
    if isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    return actual == expected


def planned_fields(d_element):
    """Return all fields that the creator writes to one grounding element or requires from PowerFactory."""
    return {**d_element.get("structural_attributes", {}), **d_element["attributes"],
            **d_element.get("required_native_state", {})}


class FT66Table16NeutralGroundingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in cls.provenance["archived_files"]}
        cls.matrix, cls.result = read_json(S_FAULTS), read_json("faults/native_result.json")
        cls.emt = read_json(S_EMT)
        # The scripts import each other by file name, so they stay registered only while they are loaded.
        with patch.dict(sys.modules):
            cls.rescore = load_module("faults/rescore.py")
            load_module("emt/reference.py")
            load_module("emt/stage3_matrix.py")
            cls.score = load_module("emt/stage3_score.py")
            cls.diagnosis = load_module("emt/diagnosis_load.py")

    def verdict(self, d_row, d_record, a_trace=None):
        """Score one recorded EMT run with the archived script."""
        a_trace = np.array(d_record["trace"]) if a_trace is None else a_trace
        return self.score.verdict(a_trace, [d["channel"] for d in d_record["channels"]], d_row, self.emt)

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
        self.assertEqual(len(set_linked), 2)

    def test_fault_launch_ran_the_sealed_package(self):
        d_result, d_launch = self.result, self.provenance["fault_launch"]
        self.assertEqual((d_result["matrix_sha256"], d_launch["matrix_sha256"]), (D_MATRIX_SHA256[S_FAULTS],) * 2)
        self.assertEqual(d_result["creator_commit"], TESTED_COMMIT)
        for s_name, s_sha256 in self.matrix["package_sha256"].items():
            self.assertEqual(self.archived[f"faults/{s_name}"], s_sha256, s_name)
        self.assertEqual(d_result["runner_sha256"], self.archived["faults/native_runner.py"])
        self.assertTrue(d_result["success"] and d_result["inventory_passed"] and d_result["context_restored"])
        self.assertEqual(d_result["inventory_before_sha256"], d_result["inventory_after_sha256"])
        self.assertEqual(d_result["errors_before"], d_result["errors_after"])
        self.assertEqual(len(d_result["warnings_after"]) - len(d_result["warnings_before"]), 48)
        for d_row, d_native in zip(self.matrix["rows"], d_result["rows"], strict=True):
            with self.subTest(case=d_row["id"]):
                self.assertTrue(d_native["success"] and d_native["readback_passed"] and d_native["context_restored"])
                d_read = d_native["readback"]
                for s_field, value in d_row["type_readback"].items():
                    self.assertTrue(matches(d_read["transformer_type"][s_field], value), s_field)
                for s_field, value in d_row["element_readback"].items():
                    self.assertTrue(matches(d_read["transformer"][s_field], value), s_field)

    def test_independent_rescore_of_the_earth_faults(self):
        d_count, d_worst, l_problems = self.rescore.rescore(
            self.result["rows"], self.matrix["rows"], self.matrix["tolerances"])
        d_archived = self.provenance["independent_rescore"]
        self.assertEqual(l_problems, [])
        self.assertEqual(dict(d_count), d_archived["counts"])
        self.assertEqual(dict(d_count), {"cases": 48, "cases A": 32, "cases B": 16, "wrong models rejected": 96})
        self.assertEqual(d_worst.keys(), d_archived["largest_relative_differences"].keys())
        for s_name, f_value in d_archived["largest_relative_differences"].items():
            self.assertAlmostEqual(d_worst[s_name], f_value, places=12, msg=s_name)
            self.assertLess(f_value, 1e-4)

    def test_rescore_finds_planted_errors(self):
        for i_row, t_path, change in (
            (0, ("earth_fault", "raw_fault_bus", "m:Ikss:A"), lambda f: 1.01 * f),
            (0, ("earth_fault", "raw_fault_bus", "m:u:B"), lambda f: 1.01 * f),
            (0, ("earth_fault", "diagnostics", "neutral_earthing_element", "m:I0x3:bus1"), lambda f: f / 3),
            (0, ("load_flow", "actual", "voltage_pu"), lambda f: f + 2e-5),
            (0, ("healthy_network", "actual", "zero_sequence_voltage_pu"), lambda f: 2e-5),
            (0, ("commands",), lambda l: l[:-1]),
            (0, ("cleanup_errors",), lambda l: ["left over"]),
            (32, ("earth_fault", "actual", "transformer_hv_i0_ka"), lambda f: 1.01 * f),
        ):
            with self.subTest(result=t_path):
                d_native = copy.deepcopy(self.result["rows"][i_row])
                d_parent = d_native
                for s_key in t_path[:-1]:
                    d_parent = d_parent[s_key]
                d_parent[t_path[-1]] = change(d_parent[t_path[-1]])
                self.assertNotEqual(self.rescore.rescore(
                    [d_native], [self.matrix["rows"][i_row]], self.matrix["tolerances"])[2], [])

    def test_emt_launches_ran_the_recorded_packages(self):
        for s_name, s_sha256 in self.emt["scoring_sha256"].items():
            self.assertEqual(self.archived[f"emt/{s_name}"], s_sha256, s_name)
        for s_stem, s_launch in ((S_FIRST, "version_2"), (S_REPEATED, "version_3")):
            d_summary, d_launch = read_json(s_stem + "_summary.json"), self.provenance["emt_launches"][s_launch]
            with self.subTest(launch=s_launch):
                for s_field in ("matrix_sha256", "runner_sha256", "rows_sha256"):
                    self.assertEqual(d_summary[s_field], d_launch[s_field])
                self.assertTrue(d_summary["success"] and d_summary["context_restored"])
                self.assertEqual((d_summary["project_differences"], d_summary["errors_after"]), ([], []))
        d_repeated = self.provenance["emt_launches"]["version_3"]
        self.assertEqual(d_repeated["matrix_sha256"], D_MATRIX_SHA256[S_EMT])
        self.assertEqual(d_repeated["runner_sha256"], self.archived["emt/sealed_v3/emt_runner.py"])
        self.assertEqual(d_repeated["runner_sha256"], self.emt["runner_sha256"])
        self.assertEqual(d_repeated["rows_sha256"], self.archived[S_REPEATED + "_rows.ndjson"])
        # The archived runner turns back into the runner of the first launch when the recorded change is undone.
        d_change = self.provenance["emt_correction"]["runner_change"]
        s_runner = archived("emt/sealed_v3/emt_runner.py").decode("utf-8")
        self.assertEqual(s_runner.count(d_change["version_3"]), 1)
        self.assertEqual(
            hashlib.sha256(s_runner.replace(d_change["version_3"], d_change["version_2"]).encode()).hexdigest(),
            self.provenance["emt_launches"]["version_2"]["runner_sha256"])

    def test_repeated_emt_launch_passes(self):
        l_scores = read_json("emt/lab_results/main_v3_score.json")["runs"]
        self.assertEqual(len(l_scores), 8)
        for d_row, d_record, d_score in zip(self.emt["rows"], traces(S_REPEATED + "_rows.ndjson"), l_scores,
                                            strict=True):
            with self.subTest(run=d_row["id"]):
                self.assertEqual((d_record["id"], d_score["id"]), (d_row["id"],) * 2)
                self.assertTrue(d_record["success"] and d_record["readback_passed"] and d_record["context_restored"])
                self.assertEqual((d_record["cleanup_errors"], d_record["new_errors"]), ([], []))
                self.assertEqual(self.score.readback_problems(d_row, d_record), [])
                l_failed, d_figures = self.verdict(d_row, d_record)
                self.assertEqual((l_failed, d_score["success"]), ([], True))
                for s_kind in ("waveform", "phasor", "wrong_models"):
                    self.assertEqual(d_figures[s_kind].keys(), d_score[s_kind].keys())
                    for s_name, f_value in d_score[s_kind].items():
                        self.assertAlmostEqual(d_figures[s_kind][s_name], f_value, places=6, msg=s_name)
                self.assertLess(max(d_figures["waveform"].values()), .0046)
                self.assertLess(max(d_figures["phasor"].values()), 3.1e-4)
                self.assertLess(d_figures["healthy"], 2.5e-6)
                self.assertGreater(min(d_figures["wrong_models"].values()), .068)
                # The free sign and the free fault instant of the scoring were not needed.
                self.assertEqual((set(d_figures["current_sign"].values()), d_figures["fault_instant_in_steps"]),
                                 ({1.}, 0.))

    def test_emt_scoring_finds_planted_errors(self):
        d_row, d_record = self.emt["rows"][0], traces(S_REPEATED + "_rows.ndjson")[0]
        a_trace = np.array(d_record["trace"])
        l_channels = ["time_s"] + [d["channel"] for d in d_record["channels"]]
        for s_channel, f_factor, s_problem in (
            ("grounding_ka", 1.02, "waveform grounding_ka"), ("resistor_ka", 1.02, "waveform resistor_ka"),
            ("coil_ka", 1.02, "waveform coil_ka"), ("fault_ka", 1.02, "waveform fault_ka"),
            ("neutral_kv", -1., "waveform neutral_kv"), ("voltage_b_kv", 1.002, "healthy network"),
        ):
            with self.subTest(channel=s_channel):
                a_changed = a_trace.copy()
                a_changed[:, l_channels.index(s_channel)] *= f_factor
                self.assertIn(s_problem, self.verdict(d_row, d_record, a_changed)[0])
        d_changed = copy.deepcopy(d_record["readback"])
        d_changed["coil"]["X1"] *= 1.001
        self.assertEqual(self.score.readback_problems(d_row, {"readback": d_changed}), ["readback coil X1"])

    def test_first_emt_launch_is_kept_with_its_failure(self):
        l_scores = read_json("emt/lab_results/main_v2_score.json")["runs"]
        d_launch = self.provenance["emt_launches"]["version_2"]
        self.assertEqual({d["id"]: d["problems"] for d in l_scores if not d["success"]}, d_launch["failed"])
        self.assertEqual({s.split(" | ")[0] for s in d_launch["failed"]}, {"110 kV"})
        self.assertEqual((d_launch["runs_passed"], d_launch["runs"]), (4, 8))
        d_reduced = self.provenance["reduced_record"]
        self.assertEqual(d_reduced["full_record_sha256"], read_json(S_FIRST + "_summary.json")["rows_sha256"])
        l_records = traces(d_reduced["path"].removeprefix(FOLDER + "/"))
        for d_row, d_record, d_score in zip(self.emt["rows"], l_records, l_scores, strict=True):
            with self.subTest(run=d_row["id"]):
                self.assertEqual((d_record["id"], d_score["id"]), (d_row["id"],) * 2)
                d_sealed = self.diagnosis.largest_errors(d_row, d_record)
                d_used = self.diagnosis.largest_errors(self.diagnosis.load_of_the_first_launch(d_row), d_record)
                # Only the size of the test load separates the failed runs from the reference.
                self.assertEqual(d_sealed["healthy"] > 1e-3, not d_score["success"])
                self.assertLess(d_used["healthy"], 3e-6)
                self.assertLess(d_used["fault_current"], .005)

    def test_current_creator_matches_the_tested_values(self):
        d_elements = {}
        for d_row, d_native in zip(self.matrix["rows"], self.result["rows"], strict=True):
            with self.subTest(case=d_row["id"]):
                d_plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-66", **d_row["options"])
                self.assertEqual(d_plan["parameters"], d_row["parameters"])
                d_zero = d_plan["zero_sequence"]
                d_fields = (d_plan["powerfactory_attributes"] | d_zero["type_attributes"]
                            | d_zero["derived_type_attributes"])
                for s_field, value in d_fields.items():
                    self.assertTrue(matches(d_row["type_readback"][s_field], value), s_field)
                for s_field, value in d_zero["element_attributes"].items():
                    self.assertEqual(d_row["element_readback"][s_field], value, s_field)
                if d_row["part"] == "A":
                    d_options = dict(d_row["grounding"]["options"])
                    d_plan = DIgSILENTAgent._evemtbench_grounding_plan(
                        d_options.pop("voltage_kv"), d_options.pop("grounding_type"), "Offline FT-66", 42,
                        **d_options)[1]
                    d_elements[d_row["id"]] = {d["role"]: planned_fields(d) for d in d_plan["powerfactory_elements"]}
                    for s_role, d_fields in d_elements[d_row["id"]].items():
                        for s_field, value in d_fields.items():
                            if s_field in d_native["readback"][s_role]:
                                self.assertTrue(matches(d_native["readback"][s_role][s_field], value), s_field)
                s_text = json.dumps(d_plan)
                self.assertNotIn("pending", s_text)
                self.assertIn("FT-66", s_text)
        # The EMT runner wrote the same values.
        for d_row in self.emt["rows"]:
            with self.subTest(run=d_row["id"]):
                d_written = {d["role"]: d["fields"] for d in d_row["grounding_elements"]}
                self.assertEqual(d_written, d_elements[d_row["stage2_case"]])


if __name__ == "__main__":
    unittest.main()
