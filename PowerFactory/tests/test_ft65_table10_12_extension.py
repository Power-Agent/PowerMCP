"""Verify the FT-65 archive and score its raw fault currents and EMT traces again."""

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

FOLDER = "FT-65_table10_12_extension"
TESTED_COMMIT = "cd1c394d5eba57066d2e0b6a339b2dc516fba47f"
D_MATRIX_SHA256 = {
    "faults/launch_1_sealed.json": "4ff7b0787f808edaec2992d54a5290b8da52e437e1e255b005be3cdfa4107f82",
    "faults/launch_2_sealed.json": "15dc98c27d48a9c4be65a196f87dae96d29dfdb2670afaaaace183f70480de54",
    "emt/sealed/stage3_sealed.json": "e72b10ab7b46d29923cee9d97af4ebcadb8a160914f5d5bcd7e68bc42cb80895",
}
D_FIXTURES = {1: 56, 2: 8}
D_ROWS = {"pilot": "pilot_20261228T183631Z", "main": "main_20261228T184923Z"}


@lru_cache(maxsize=None)
def archived(s_name):
    """Return the decompressed bytes of one archived file."""
    return evidence_bytes(f"{FOLDER}/{s_name}")


@lru_cache(maxsize=None)
def read_json(s_name):
    """Return one archived JSON file."""
    return json.loads(archived(s_name))


@lru_cache(maxsize=None)
def traces(s_launch):
    """Return the recorded EMT rows of one launch."""
    return [json.loads(s) for s in archived(f"emt/results/{s_launch}/{D_ROWS[s_launch]}_rows.ndjson").splitlines()]


def load_module(s_name):
    """
    Run one archived script as a module without writing a cache file into the evidence folder.

    Inputs:
        - s_name (str): Path of the script inside the FT-65 folder.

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


def find_setup_problems(d_sealed, d_native):
    """
    Compare the recorded test setup of one fixture with its sealed row. The rescore checks the results.

    Inputs:
        - d_sealed (dict): Fixture row of the sealed launch matrix.
        - d_native (dict): Recorded native row of the same fixture.

    Outputs:
        - list: Names of the fields (str) that differ from the sealed row. Empty if all fields agree.
    """
    d_params, d_cases = d_sealed["parameters"], d_sealed.get("cases", {})
    l_loadflow = ["ComLdf:three-phase", "ComLdf:loaded"] if d_cases else []
    d_checks = {
        "fixture": d_native["fixture"] == d_sealed["id"],
        "readback_passed": d_native["readback_passed"] is True,
        "grid_frequency_hz": matches(d_native["grid_frequency_hz"], d_params["nominal_frequency_hz"]),
        "commands": d_native["commands"] == l_loadflow + [f"ComShc:{s}" for s in d_cases],
    }
    for s_side, s_key in (("HV", "high_voltage_kv"), ("LV", "low_voltage_kv")):
        d_checks[f"{s_side}.uknom"] = matches(d_native["bus_readback"][s_side]["uknom"], d_params[s_key])
        d_checks[f"{s_side}.outserv"] = d_native["bus_readback"][s_side]["outserv"] == 0
    for s_part in ("load_flow", "angle", *d_cases) if d_cases else ():
        d_checks[f"{s_part}.success"] = d_native[s_part]["success"] is True
    for s_kind, d_case in d_cases.items():
        d_checks[f"{s_kind}.rf_ohm"] = matches(d_native[s_kind]["rf_ohm"], d_case["rf_ohm"])
    return [s_name for s_name, b_agrees in d_checks.items() if not b_agrees]


class FT65Table10To12ExtensionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.launches = {i: (read_json(f"faults/launch_{i}_sealed.json"),
                            read_json(f"faults/native_result_launch_{i}.json")) for i in D_FIXTURES}
        cls.emt = read_json("emt/sealed/stage3_sealed.json")
        # The scripts import each other by file name, so they stay registered only while they are loaded.
        with patch.dict(sys.modules):
            cls.rescore = load_module("faults/stage2_rescore.py")
            cls.reference = load_module("emt/emt_reference.py")
            load_module("emt/stage3_matrix.py")
            cls.score = load_module("emt/stage3_score.py")

    def emt_runs(self):
        """Yield launch, sealed row, recorded row and archived score of all 24 EMT runs."""
        for s_launch in D_ROWS:
            for t_run in zip(self.emt["launches"][s_launch], traces(s_launch),
                             read_json(f"emt/stage3_score_v2_{s_launch}.json")["runs"], strict=True):
                yield (s_launch, *t_run)

    def test_hashes_and_privacy(self):
        d_archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in self.provenance["archived_files"]}
        for s_name, s_sha256 in d_archived.items():
            with self.subTest(file=s_name):
                self.assertEqual(hashlib.sha256(archived(s_name)).hexdigest(), s_sha256)
                assert_sanitized_evidence(self, archived(s_name).decode("utf-8"))
        assert_sanitized_evidence(self, archived("provenance.json").decode("utf-8"))
        for s_name, s_sha256 in D_MATRIX_SHA256.items():
            self.assertEqual(d_archived[s_name], s_sha256)
            self.assertEqual(read_json(s_name)["creator_commit"], TESTED_COMMIT)
        self.assertEqual(self.provenance["tested_creator_commit"], TESTED_COMMIT)
        # Every stored file of the folder is named in the manifest.
        set_stored = {p.relative_to(EVIDENCE / FOLDER).as_posix().removesuffix(".gz")
                      for p in (EVIDENCE / FOLDER).rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        set_linked = {d["path"].removeprefix(FOLDER + "/") for d in self.provenance["archived_files"]
                      if not d.get("stored_at", FOLDER).startswith(FOLDER)}
        self.assertEqual(set_stored | set_linked, set(d_archived) | {"provenance.json"})
        self.assertEqual(len(set_linked), 3)

    def test_fault_launches_ran_the_sealed_package(self):
        d_archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in self.provenance["archived_files"]}
        for i_launch, (d_matrix, d_result) in self.launches.items():
            with self.subTest(launch=i_launch):
                d_run = self.provenance["launches"][i_launch - 1]
                self.assertEqual((d_result["matrix_sha256"], d_run["matrix_sha256"]),
                                 (D_MATRIX_SHA256[f"faults/launch_{i_launch}_sealed.json"],) * 2)
                self.assertEqual((d_matrix["launch"], d_result["launch"], d_run["launch"]), (i_launch,) * 3)
                self.assertEqual(d_result["creator_commit"], TESTED_COMMIT)
                for s_name, s_sha256 in d_matrix["package_sha256"].items():
                    self.assertEqual(d_archived[f"faults/{s_name}"], s_sha256, s_name)
                self.assertEqual(d_result["runner_sha256"], d_matrix["package_sha256"]["native_runner.py"])
                self.assertTrue(d_result["success"] and d_result["sealed"] and d_run["success"])
                self.assertTrue(d_result["inventory_passed"] and d_result["context_restored"])
                self.assertEqual(d_result["inventory_before_sha256"], d_result["inventory_after_sha256"])
                self.assertEqual((d_result["full_inventory_unchanged"], d_run["full_inventory_unchanged"]),
                                 (i_launch == 2,) * 2)
                self.assertEqual((d_result["errors_before"], d_result["errors_after"]), ([], []))
                self.assertEqual(len(d_result["rows"]), D_FIXTURES[i_launch])
                self.assertEqual(len(d_result["warnings_after"]) - len(d_result["warnings_before"]),
                                 D_FIXTURES[i_launch])
                for d_sealed, d_native in zip(d_matrix["rows"], d_result["rows"], strict=True):
                    self.assertEqual(find_setup_problems(d_sealed, d_native), [], d_sealed["id"])

    def test_independent_rescore_of_the_fault_launches(self):
        for i_launch, (d_matrix, d_result) in self.launches.items():
            with self.subTest(launch=i_launch):
                d_count, d_worst, l_problems = self.rescore.rescore(d_result["rows"], d_matrix["rows"])
                d_archived = self.provenance["independent_rescore"][f"launch_{i_launch}"]
                self.assertEqual(l_problems, [])
                self.assertEqual(dict(d_count), d_archived["counts"])
                self.assertEqual(d_worst.keys(), d_archived["largest_differences"].keys())
                for s_name, f_value in d_archived["largest_differences"].items():
                    self.assertAlmostEqual(d_worst[s_name], f_value, places=12, msg=s_name)
                    self.assertLess(f_value, 3.2e-7)
                self.assertEqual(d_count["transformers"], D_FIXTURES[i_launch])
        d_count = self.provenance["independent_rescore"]["launch_1"]["counts"]
        self.assertEqual([d_count[s] for s in ("load flows", "angles", "SLG", "LLG", "wrong impedances rejected")],
                         [56, 56, 56, 56, 112])

    def test_fault_checks_find_planted_errors(self):
        d_matrix, d_result = self.launches[1]
        for t_path, wrong in (
            (("grid_frequency_hz",), 60.), (("commands",), ["ComLdf:loaded"]), (("readback_passed",), False),
            (("bus_readback", "LV", "uknom"), .48), (("bus_readback", "HV", "outserv"), 1),
            (("angle", "success"), False), (("load_flow", "success"), False), (("SLG", "success"), False),
            (("LLG", "rf_ohm"), 1.),
        ):
            with self.subTest(setup=t_path):
                d_native = copy.deepcopy(d_result["rows"][0])
                d_parent = d_native
                for s_key in t_path[:-1]:
                    d_parent = d_parent[s_key]
                d_parent[t_path[-1]] = wrong
                self.assertEqual(find_setup_problems(d_matrix["rows"][0], d_native), [".".join(t_path[-2:])])
        for t_path, change in (
            (("SLG", "raw_fault_bus_ka", "m:Ikss:A"), lambda f: 1.001 * f),
            (("load_flow", "actual", "p_loss_mw"), lambda f: 1.001 * f),
            (("angle", "lv_minus_hv_deg"), lambda f: f + 180),
            (("type_readback", "x0pu"), lambda f: 1.00001 * f),
            (("cleanup_errors",), lambda l: ["left over"]),
        ):
            with self.subTest(result=t_path):
                d_native = copy.deepcopy(d_result["rows"][0])
                d_parent = d_native
                for s_key in t_path[:-1]:
                    d_parent = d_parent[s_key]
                d_parent[t_path[-1]] = change(d_parent[t_path[-1]])
                self.assertEqual(len(self.rescore.rescore([d_native], d_matrix["rows"][:1])[2]), 1)

    def test_emt_launches_ran_the_sealed_package(self):
        d_archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in self.provenance["archived_files"]}
        d_types = {d["id"]: d for d in self.launches[2][0]["rows"]}
        set_runs = set()
        for i, s_launch in enumerate(D_ROWS):
            s_stem = f"emt/results/{s_launch}/{D_ROWS[s_launch]}"
            d_summary = read_json(s_stem + "_summary.json")
            with self.subTest(launch=s_launch):
                self.assertEqual(d_summary["matrix_sha256"], D_MATRIX_SHA256["emt/sealed/stage3_sealed.json"])
                self.assertEqual(d_summary["runner_sha256"], d_archived["emt/sealed/emt_runner.py"])
                self.assertEqual(d_summary["rows_sha256"], d_archived[s_stem + "_rows.ndjson"])
                self.assertEqual(d_summary["channels"], ["time_s", *self.score.T_CHANNELS])
                self.assertTrue(d_summary["success"] and d_summary["context_restored"])
                self.assertEqual((d_summary["project_differences"], d_summary["errors_after"]), ([], []))
                self.assertEqual(self.provenance["emt_launches"][i]["runs"], len(traces(s_launch)))
        for _, d_row, d_record, _ in self.emt_runs():
            with self.subTest(run=d_row["id"]):
                set_runs.add(d_row["id"])
                # The runner wrote the same fields as the creator plan of the saturation readback.
                self.assertEqual(d_row["type_fields"], d_types[d_row["stage2_fixture"]]["type_readback"])
                self.assertEqual(d_row["element_fields"], d_types[d_row["stage2_fixture"]]["element_readback"])
                self.assertTrue(d_record["success"] and d_record["readback_passed"] and d_record["context_restored"])
                self.assertEqual((d_record["cleanup_errors"], d_record["new_errors"]), ([], []))
                self.assertEqual(d_record["residual_flux"], dict(iResFlux=0, PsiresA=0., PsiresB=0., PsiresC=0.))
        self.assertEqual((len(set_runs), len({s.rsplit(" | ", 1)[0] for s in set_runs})), (24, 8))

    def test_core_rule_of_every_emt_trace(self):
        l_factors = []
        for _, d_row, d_record, d_score in self.emt_runs():
            with self.subTest(run=d_row["id"]):
                d_type = d_record["type_readback"]
                d_result = self.reference.analyse(np.array(d_record["trace"]), d_type,
                                                  self.score.matrix.window_start(d_row["source"]))
                s_rule = "delta_limb" if d_type["tr2cn_h"] == "D" else {3: "projected", 5: "full"}[d_type["iLimb"]]
                self.assertEqual((d_result["best_rule"], d_score["best_rule"]), (s_rule, s_rule))
                self.assertIn(s_rule, d_result["within_tolerance"])
                np.testing.assert_allclose(d_result["error_pu"][s_rule], d_score["error_pu"][s_rule], rtol=1e-6)
                self.assertLess(max(d_result["error_pu"][s_rule]), 6.3e-4)
                self.assertTrue(d_score["success"])
                self.assertLess(d_score["time_domain_relative"], .0042)
                # At 0.8 pu the core is not saturated, so most of these runs do not separate the rules.
                if not d_row["id"].endswith("steady_0.8"):
                    l_factors.append(d_result["next_rule_factor"])
                    self.assertGreater(l_factors[-1], 1300)
        self.assertEqual(len(l_factors), 16)

    def test_time_domain_score_of_one_run_per_connection(self):
        # The archived script scores all 24 runs. Four of them keep this test short.
        l_selected = [t for t in self.emt_runs() if t[0] == "main" and t[1]["id"].endswith("inrush_1.0")
                      and t[1]["stage2_fixture"].split(" | ")[1] in ("Dyn5", "Yzn5", "YNd11", "YNyn0")
                      and "seed 6" not in t[1]["id"]]
        self.assertEqual(len(l_selected), 4)
        for _, d_row, d_record, d_score in l_selected:
            with self.subTest(run=d_row["id"]):
                d_actual = self.score.score((d_row, d_record, self.emt["acceptance"]))
                self.assertEqual((d_actual["success"], d_actual["problems"]), (True, []))
                self.assertAlmostEqual(d_actual["time_domain_relative"], d_score["time_domain_relative"], places=6)

    def test_dyn5_core_without_delta_and_changed_current_fail(self):
        d_row, d_record = next(t[1:3] for t in self.emt_runs() if t[1]["id"].endswith("seed 1 | inrush_1.0"))
        d_type, d_marks = d_record["type_readback"], self.emt["acceptance"]
        a_trace = np.array(d_record["trace"])
        d_own = {"delta_limb": self.reference.simulate(d_type, d_row["source"], s_current_rule="delta_limb")}
        self.assertEqual(self.score.verdict(a_trace, d_row, d_type, d_own, d_marks)[0], set())
        a_changed = a_trace.copy()
        a_changed[:, 2::2] *= 1.02
        self.assertEqual(self.score.verdict(a_changed, d_row, d_type, d_own, d_marks)[0],
                         {"rule tolerance", "time domain"})
        # A star winding on the HV side gives the core the phase flux instead of the delta flux.
        d_star = {"delta_limb": self.reference.simulate(d_type | {"tr2cn_h": "YN"}, d_row["source"],
                                                        s_current_rule="full")}
        self.assertEqual(self.score.verdict(a_trace, d_row, d_type, d_star, d_marks)[0], {"time domain"})

    def test_first_scoring_version_is_kept_with_its_failure(self):
        d_first = read_json("emt/scoring_v1/stage3_score_pilot.json")
        l_failed = [d["id"] for d in d_first["runs"] if not d["success"]]
        d_scoring = self.provenance["emt_scoring"]
        self.assertEqual(l_failed, ["Dyn5 | Dyn5 | 0.16 MVA | 20 kV | 50 Hz | seed 1 | steady_1.6"])
        self.assertEqual(d_scoring["version_1"], dict(pilot_runs_passed=5, pilot_runs=6, failed=l_failed))
        self.assertEqual(d_scoring["version_2"], dict(runs_passed=24, runs=24))

    def test_current_creator_matches_the_tested_fields(self):
        for i_launch, (d_matrix, _) in self.launches.items():
            for d_row in d_matrix["rows"]:
                with self.subTest(launch=i_launch, fixture=d_row["id"]):
                    d_plan = DIgSILENTAgent._evemtbench_transformer_plan(type_name="Offline FT-65", **d_row["options"])
                    self.assertEqual(d_plan["parameters"], d_row["parameters"])
                    d_zero = d_plan["zero_sequence"]
                    d_fields = (d_plan["powerfactory_attributes"] | d_zero["type_attributes"]
                                | d_zero["derived_type_attributes"]
                                | d_plan.get("saturation", {}).get("type_attributes", {}))
                    self.assertEqual("saturation" in d_plan, i_launch == 2)
                    for s_field, value in d_fields.items():
                        self.assertTrue(matches(d_row["type_readback"][s_field], value), s_field)
                    for s_field, value in d_zero["element_attributes"].items():
                        self.assertEqual(d_row["element_readback"][s_field], value, s_field)
                    s_text = json.dumps(d_plan)
                    self.assertNotIn("pending", s_text)
                    self.assertIn("FT-65", s_text)


if __name__ == "__main__":
    unittest.main()
