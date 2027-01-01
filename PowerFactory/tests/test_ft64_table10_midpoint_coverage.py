"""Verify the FT-64 archive, its recorded verdicts and an independent rescore of the raw values."""

import copy
from functools import lru_cache
import hashlib
import json
import math
from types import ModuleType
import unittest

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import evidence_bytes

FOLDER = "FT-64_table10_midpoint_coverage"
TESTED_COMMIT = "3aa5c85b71edfcb1f9b240338a8a56f6a9e4dcd3"
MATRIX_SHA256 = {
    1: "bbd6fe9da585d792bf5b3822c21c6792ee68e8b4728728509dd6277533d16155",
    2: "6ffd2720da1cfefac5c0e51cb960e0277575cd585d155ca004cc81aedff38eeb",
    3: "7a6827e71767dec4f34b68021707a5f6d6389f2c64484692e25f177a6f30ba32",
}
FIXTURES = {1: 56, 2: 56, 3: 112}


@lru_cache(maxsize=None)
def read_json(name):
    return json.loads(evidence_bytes(f"{FOLDER}/{name}"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def matches(actual, expected):
    if isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    return actual == expected


def find_record_problems(d_sealed, d_native):
    """
    Compare the recorded setup and result fields of one fixture with its sealed row. The independent rescore
    scores the currents m:Ikss:A to C, so the summary channel m:Ikss is compared with the scored phase A here.

    Inputs:
        - d_sealed (dict): Fixture row of the sealed launch matrix.
        - d_native (dict): Recorded native row of the same fixture.

    Outputs:
        - list: Names of the fields (str) that differ from the sealed row. Empty if all fields agree.
    """
    d_params = d_sealed["parameters"]
    d_buses = d_native["bus_readback"]
    d_checks = {
        "grid_frequency_hz": matches(d_native["grid_frequency_hz"], d_params["nominal_frequency_hz"]),
        "commands": d_native["commands"] == ["ComLdf:loaded"] + [f"ComShc:{s}" for s in d_sealed["cases"]],
        "load_flow.scope": d_native["load_flow"]["scope"] == d_sealed["load_flow_scope"],
        "load_flow.success": d_native["load_flow"]["success"] is True,
    }
    for s_side, s_key in (("HV", "high_voltage_kv"), ("LV", "low_voltage_kv")):
        d_checks[f"{s_side}.uknom"] = matches(d_buses[s_side]["uknom"], d_params[s_key])
        d_checks[f"{s_side}.outserv"] = d_buses[s_side]["outserv"] == 0
    for s_kind, d_case in d_sealed["cases"].items():
        d_fault = d_native[s_kind]
        d_currents = d_fault["raw_fault_bus_ka"]
        d_checks[f"{s_kind}.success"] = d_fault["success"] is True
        d_checks[f"{s_kind}.rf_ohm"] = matches(d_fault["rf_ohm"], d_case["rf_ohm"])
        d_checks[f"{s_kind}.m:Ikss"] = matches(d_currents["m:Ikss"], d_currents["m:Ikss:A"])
    return [s_name for s_name, b_agrees in d_checks.items() if not b_agrees]


class FT64Table10MidpointCoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.launches = {n: (read_json(f"launch_{n}_sealed.json"), read_json(f"native_result_launch_{n}.json"))
                        for n in FIXTURES}
        cls.rescore = ModuleType("ft64_independent_rescore")
        path = f"{FOLDER}/ft64_independent_rescore.py"
        exec(compile(evidence_bytes(path), path, "exec"), cls.rescore.__dict__)

    def test_hashes_and_recorded_verdicts(self):
        p = self.provenance
        self.assertEqual(p["tested_creator_commit"], TESTED_COMMIT)
        archived = {entry["path"]: entry["sha256"] for entry in p["archived_files"]}
        for path, sha256 in archived.items():
            data = evidence_bytes(path)
            self.assertEqual(digest(data), sha256, path)
            self.assertNotRegex(data, rb"[A-Z]:\\+Users", path)
        for number, (matrix, result) in self.launches.items():
            with self.subTest(launch=number):
                run = p["launches"][number - 1]
                self.assertEqual(archived[f"{FOLDER}/launch_{number}_sealed.json"], MATRIX_SHA256[number])
                self.assertEqual((run["matrix_sha256"], result["matrix_sha256"]), (MATRIX_SHA256[number],) * 2)
                self.assertEqual((matrix["creator_commit"], result["creator_commit"]), (TESTED_COMMIT,) * 2)
                self.assertEqual((matrix["launch"], result["launch"], run["launch"]), (number,) * 3)
                for name, sha256 in matrix["package_sha256"].items():
                    self.assertEqual(archived[f"{FOLDER}/{name}"], sha256, name)
                self.assertEqual(result["runner_sha256"], matrix["package_sha256"]["native_runner.py"])
                self.assertEqual(archived[f"{FOLDER}/native_result_launch_{number}.json"],
                                 p["sanitisation"][f"launch_{number}"]["archived_result_sha256"])
                self.assertEqual(json.dumps(result).count(".IntUser"), json.dumps(result).count("<user>.IntUser"))
                self.assertTrue(result["success"] and result["sealed"] and run["frozen_verdict"])
                self.assertTrue(result["inventory_passed"] and result["context_restored"])
                self.assertEqual(result["inventory_before_count"], 5271)
                self.assertEqual(result["inventory_before_sha256"], result["inventory_after_sha256"])
                self.assertEqual(result["full_inventory_unchanged"], run["full_inventory_unchanged"])
                self.assertEqual(result["full_inventory_unchanged"], number != 1)
                self.assertEqual(result["errors_before"], result["errors_after"])
                self.assertEqual(len(result["warnings_after"]) - len(result["warnings_before"]), FIXTURES[number])

    def test_every_fixture_passed_readback_and_gates(self):
        fixtures = set()
        for number, (matrix, result) in self.launches.items():
            self.assertEqual(len(result["rows"]), FIXTURES[number])
            for frozen, native in zip(matrix["rows"], result["rows"], strict=True):
                with self.subTest(launch=number, fixture=frozen["id"]):
                    fixtures.add(frozen["id"])
                    self.assertEqual(native["fixture"], frozen["id"])
                    self.assertTrue(native["success"] and native["readback_passed"])
                    self.assertTrue(native["inventory_passed"] and native["context_restored"])
                    self.assertEqual(native["inventory_after_sha256"], result["inventory_before_sha256"])
                    self.assertEqual((native["cleanup_errors"], native["native_error_count_after"]), ([], 0))
                    self.assertEqual(find_record_problems(frozen, native), [])
                    for part in ("type_readback", "element_readback"):
                        self.assertEqual(native[part].keys(), frozen[part].keys())
                        for key, expected in frozen[part].items():
                            self.assertTrue(matches(native[part][key], expected), (key, native[part][key], expected))
        self.assertEqual(len(fixtures), 224)

    def test_record_checks_catch_planted_errors(self):
        """
        Plant one wrong value at a time in a valid record and expect exactly that field to be reported.

        Inputs:
            None.

        Outputs:
            None. The test fails if a planted error is missed or another field is reported.
        """
        matrix, result = self.launches[1]
        d_sealed = matrix["rows"][0]
        l_planted = [
            ("grid_frequency_hz", ("grid_frequency_hz",), 60.0),
            ("HV.uknom", ("bus_readback", "HV", "uknom"), 24.0),
            ("LV.uknom", ("bus_readback", "LV", "uknom"), 0.48),
            ("LV.outserv", ("bus_readback", "LV", "outserv"), 1),
            ("commands", ("commands",), ["ComLdf:loaded"]),
            ("load_flow.scope", ("load_flow", "scope"), "no load"),
            ("load_flow.success", ("load_flow", "success"), False),
            ("SLG.success", ("SLG", "success"), False),
            ("SLG.rf_ohm", ("SLG", "rf_ohm"), 0.0),
            ("LLG.rf_ohm", ("LLG", "rf_ohm"), 1.0),
            ("SLG.m:Ikss", ("SLG", "raw_fault_bus_ka", "m:Ikss"), 0.0),
            ("LLG.m:Ikss", ("LLG", "raw_fault_bus_ka", "m:Ikss"), 9.0),
        ]
        for s_name, l_path, wrong in l_planted:
            with self.subTest(field=s_name):
                d_native = copy.deepcopy(result["rows"][0])
                # Walk to the parent of the field and replace only this value.
                d_parent = d_native
                for s_key in l_path[:-1]:
                    d_parent = d_parent[s_key]
                d_parent[l_path[-1]] = wrong
                self.assertEqual(find_record_problems(d_sealed, d_native), [s_name])

    def test_independent_rescore_of_raw_values(self):
        for number, (matrix, result) in self.launches.items():
            with self.subTest(launch=number):
                actual = self.rescore.rescore(matrix, result)
                archived = self.provenance["independent_rescore"][f"launch_{number}"]
                self.assertEqual(actual.keys(), archived.keys())
                for key, value in archived.items():
                    if isinstance(value, float):
                        self.assertAlmostEqual(actual[key], value, places=12, msg=key)
                    else:
                        self.assertEqual(actual[key], value, key)
                self.assertEqual((actual["slg_faults"], actual["llg_faults"]), (56, 56))
                self.assertEqual((actual["faults_accepted"], actual["controls_rejected"]), (112, 112))
                self.assertLess(actual["max_relative_load_flow"], 3e-7)
                self.assertLess(actual["max_relative_fault"], 1.1e-7)
        archived = self.provenance["independent_rescore"]
        self.assertEqual([archived[f"launch_{n}"]["r0_zero_rejected"] for n in FIXTURES], [58, 0, 36])
        self.assertEqual([archived[f"launch_{n}"]["equal_ynyn_split_rejected"] for n in FIXTURES], [0, 112, 0])

    def test_rescore_rejects_changed_records(self):
        matrix, result = self.launches[1]
        changed = copy.deepcopy(result)
        changed["rows"][0]["SLG"]["raw_fault_bus_ka"]["m:Ikss:A"] *= 1.01
        self.assertEqual(self.rescore.rescore(matrix, changed)["faults_accepted"], 111)
        changed = copy.deepcopy(result)
        changed["rows"][0]["load_flow"]["checks"]["p_loss_mw"]["actual"] *= 1.01
        self.assertGreater(self.rescore.rescore(matrix, changed)["max_relative_load_flow"], 9e-3)
        for change in (lambda rows: rows.pop(), lambda rows: rows[0].pop("LLG")):
            changed = copy.deepcopy(result)
            change(changed["rows"])
            with self.assertRaises(ValueError):
                self.rescore.rescore(matrix, changed)

    def test_current_creator_matches_the_tested_type_fields(self):
        for number, (matrix, _) in self.launches.items():
            for row in matrix["rows"]:
                with self.subTest(launch=number, fixture=row["id"]):
                    plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-64", **row["options"])
                    self.assertEqual(plan["parameters"], row["parameters"])
                    zero = plan.get("zero_sequence", {})
                    fields = (plan["powerfactory_attributes"] | zero.get("type_attributes", {})
                              | zero.get("derived_type_attributes", {}))
                    self.assertGreater(len(fields), 10)
                    for key, value in fields.items():
                        self.assertTrue(matches(row["type_readback"][key], value), key)
                    for key, value in zero.get("element_attributes", {}).items():
                        self.assertEqual(row["element_readback"][key], value, key)
                    self.assertNotIn("pending", json.dumps(plan))


if __name__ == "__main__":
    unittest.main()
