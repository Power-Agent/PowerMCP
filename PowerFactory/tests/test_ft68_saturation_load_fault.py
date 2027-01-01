"""Verify the FT-68 archive and score its raw EMT traces with load and a cleared earth fault again."""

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

FOLDER = "FT-68_saturation_load_fault"
TESTED_COMMIT = "b4d5d9dffa134cb427a2c2d3a186acbf04ae503d"
MATRIX_SHA256 = "af7148dcc743033255d5c81cbb221998af6e4e2330d666be1aec0a4ee252c15a"
S_RESULTS = "emt/lab_results/main/main_20261229T174305Z"


@lru_cache(maxsize=None)
def archived(s_name):
    """Return the decompressed bytes of one archived file."""
    return evidence_bytes(f"{FOLDER}/{s_name}")


@lru_cache(maxsize=None)
def read_json(s_name):
    """Return one archived JSON file."""
    return json.loads(archived(s_name))


@lru_cache(maxsize=None)
def runs():
    """Return the sealed row, the raw record and the archived score of every run."""
    l_records = [json.loads(s) for s in archived(f"{S_RESULTS}_rows.ndjson").splitlines()]
    return list(zip(read_json("emt/sealed/load_fault_sealed.json")["rows"], l_records,
                    read_json("emt/load_fault_score.json")["runs"], strict=True))


def load_scoring():
    """
    Run the archived scripts as modules without writing cache files into the evidence folder.

    Inputs:
        None.

    Outputs:
        - ModuleType: Scoring module. Its attributes matrix and lr hold the pass marks and the reference.

    Notes:
        - imports (text): The scripts import each other by file name, which works only while they are loaded.
    """
    with patch.dict(sys.modules), patch.object(sys, "path", list(sys.path)):
        for s_name in ("emt_reference", "table_reference", "loaded_reference", "load_fault_matrix", "load_fault_score"):
            p_script = EVIDENCE / FOLDER / "emt" / f"{s_name}.py"
            o_module = sys.modules[s_name] = ModuleType(s_name)
            o_module.__file__ = str(p_script)
            exec(compile(archived(f"emt/{s_name}.py"), str(p_script), "exec"), o_module.__dict__)
    return o_module


class FT68SaturationLoadFaultTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = read_json("provenance.json")
        cls.archived = {d["path"].removeprefix(FOLDER + "/"): d["sha256"] for d in cls.provenance["archived_files"]}
        cls.plan = read_json("emt/sealed/load_fault_sealed.json")
        cls.score = load_scoring()
        cls.lr = cls.score.lr

    def find(self, s_part):
        """Return the only run whose name contains the text."""
        (t_run,) = [t for t in runs() if s_part in t[0]["id"]]
        return t_run

    def model(self, d_row, d_record):
        """Return the reference for one run with the type fields that PowerFactory read back."""
        return self.lr.LoadedTransformer(dict(d_row, type_fields=d_record["readback"]["type"]))

    def reference(self, o_model):
        """Return the calculated run with the fault cleared at the current zero."""
        o_matrix = self.score.matrix
        return {"zero": o_model.simulate(o_matrix.F_STEP_S, o_matrix.F_STOP_S)}

    def verdict(self, d_row, d_record, l_trace, d_reference):
        """Apply the sealed pass marks to one trace."""
        return self.score.verdict(d_row, l_trace, d_record["readback"]["type"], self.plan["acceptance"], d_reference)

    def test_hashes_and_privacy(self):
        for s_name, s_sha256 in self.archived.items():
            with self.subTest(file=s_name):
                self.assertEqual(hashlib.sha256(archived(s_name)).hexdigest(), s_sha256)
                assert_sanitized_evidence(self, archived(s_name).decode("utf-8"))
        assert_sanitized_evidence(self, archived("provenance.json").decode("utf-8"))
        # Every stored file of the folder is named in the manifest.
        set_stored = {p.relative_to(EVIDENCE / FOLDER).as_posix().removesuffix(".gz")
                      for p in (EVIDENCE / FOLDER).rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        set_linked = {d["path"].removeprefix(FOLDER + "/") for d in self.provenance["archived_files"]
                      if not d.get("stored_at", FOLDER).startswith(FOLDER)}
        self.assertEqual(set_stored | set_linked, set(self.archived) | {"provenance.json"})
        self.assertEqual(len(set_linked), 3)

    def test_launch_ran_the_sealed_package(self):
        d_summary, d_launch = read_json(f"{S_RESULTS}_summary.json"), self.provenance["emt_launch"]
        self.assertEqual(self.archived["emt/sealed/load_fault_sealed.json"], MATRIX_SHA256)
        for s_field, s_expected in (("matrix_sha256", MATRIX_SHA256),
                                    ("runner_sha256", self.archived["emt/sealed/emt_runner.py"]),
                                    ("rows_sha256", self.archived[f"{S_RESULTS}_rows.ndjson"])):
            self.assertEqual((d_summary[s_field], d_launch[s_field]), (s_expected,) * 2)
        self.assertEqual({self.plan["creator_commit"], self.provenance["tested_creator_commit"]}, {TESTED_COMMIT})
        self.assertTrue(d_summary["success"] and d_summary["context_restored"])
        self.assertEqual((d_summary["project_differences"], d_summary["errors_after"]), ([], []))
        self.assertEqual((len(runs()), d_launch["runs"], d_launch["runs_passed"]), (8,) * 3)
        for d_row, d_record, _ in runs():
            with self.subTest(run=d_row["id"]):
                self.assertEqual(d_record["id"], d_row["id"])
                self.assertTrue(d_record["success"] and d_record["context_restored"])
                self.assertEqual((d_record["cleanup_errors"], d_record["new_errors"]), ([], []))
                self.assertFalse(any(d_record["residual_flux"].values()))
                d_expected = dict(d_row["fields"], type=d_row["type_fields"])
                self.assertEqual(d_record["readback"].keys(), d_expected.keys())
                for s_scope, d_fields in d_expected.items():
                    for s_field, value in d_fields.items():
                        self.assertTrue(self.score.same(d_record["readback"][s_scope][s_field], value), s_field)

    def test_recorded_current_follows_the_selected_curve(self):
        # On the recorded time steps, so that no interpolation cuts the corners of the table.
        for i_run, (d_row, d_record, _) in enumerate(runs()):
            with self.subTest(run=d_row["id"]):
                o_model = self.model(d_row, d_record)
                # A polynomial type holds no table, so the other curve needs the table of the paired run.
                o_model.d_type = runs()[i_run | 1][1]["readback"]["type"] | o_model.d_type
                a_trace = np.array(d_record["trace"])
                a_trace = a_trace[np.append(np.diff(a_trace[:, 0]) > 1e-9, True)]
                a_middle = (a_trace[1:, 0] + a_trace[:-1, 0]) / 2
                a_keep = np.all([np.abs(a_middle - f) > 8e-5
                                 for f in (d_row["fault_s"], d_row["prediction"]["clearing_s"])], 0)
                a_keep[0] = False
                f_error, f_curve, f_limb = (self.score.matrix.curve_error(o_model, a_trace, a_keep, s)
                                            for s in (None, "other curve", "wrong limb rule"))
                self.assertLess(f_error, .056)
                self.assertGreater(f_curve, 12)
                self.assertGreater(f_limb, 98)

    def test_fault_ends_at_the_current_zero(self):
        for d_row, d_record, d_score in runs():
            with self.subTest(run=d_row["id"]):
                self.assertEqual(d_record["readback"]["clearing"]["i_clearShc"], 0)
                self.assertEqual((d_score["clearing"], d_score["fault_sign"]), ("zero", 1))
                a_time, a_fault = np.array(d_record["trace"])[:, [0, 13]].T
                a_flows = np.abs(a_fault) > 1e-6 * np.abs(a_fault).max()
                f_end = a_time[np.nonzero(a_flows)[0][-1] + 1]
                self.assertAlmostEqual(f_end, d_row["prediction"]["clearing_s"], delta=1e-6)
                # The current flows on for more than 3 ms after the clearing command.
                self.assertGreater(f_end - d_row["clear_s"], 3e-3)
                self.assertGreater(d_score["samples_above_1_2"], 200)

    def test_score_of_the_polynomial_runs_and_their_start_value(self):
        for d_row, d_record, d_score in runs()[::2]:
            with self.subTest(run=d_row["id"]):
                o_model = self.model(d_row, d_record)
                l_failed, d_result = self.verdict(d_row, d_record, d_record["trace"], self.reference(o_model))
                self.assertEqual((l_failed, d_score["success"]), ([], True))
                for s_mark, f_error in d_score["errors"].items():
                    self.assertAlmostEqual(d_result["errors"][s_mark], f_error, places=5, msg=s_mark)
                # The magnetising current of a linear core at time zero explains the line current before the fault.
                o_linear = self.model(d_row, d_record)
                o_linear.f_curve = lambda a_flux, d_type: a_flux / d_type["xmlin"]
                with patch.object(o_model, "start", return_value=o_linear.start()):
                    d_linear = self.verdict(d_row, d_record, d_record["trace"], self.reference(o_model))[1]
                self.assertLess(6 * d_linear["errors"]["line current before"], d_score["errors"]["line current before"])

    def test_score_of_one_table_run_and_changed_traces(self):
        d_row, d_record, d_score = self.find("seed 3 | author table")
        d_reference = self.reference(self.model(d_row, d_record))
        l_failed, d_result = self.verdict(d_row, d_record, d_record["trace"], d_reference)
        self.assertEqual(l_failed, [])
        for s_mark, f_error in d_score["errors"].items():
            self.assertAlmostEqual(d_result["errors"][s_mark], f_error, places=5, msg=s_mark)
        for i_column, s_mark in ((3, "flux"), (4, "curve"), (7, "voltage after"), (10, "line current during"),
                                 (13, "fault current")):
            a_changed = np.array(d_record["trace"])
            a_changed[:, i_column] *= 1.02
            with self.subTest(changed=s_mark):
                self.assertIn(s_mark, self.verdict(d_row, d_record, a_changed.tolist(), d_reference)[0])

    def test_calculated_planted_errors(self):
        d_figures = self.provenance["planted_errors"]["smallest_and_largest"]
        self.assertEqual(set(d_figures), set(self.score.matrix.T_CONTROLS))
        for s_control, l_range in d_figures.items():
            l_errors = [d["prediction"]["controls"][s_control]["largest"] for d in self.plan["rows"]
                        if s_control in d["prediction"]["controls"]]
            self.assertEqual([min(l_errors), max(l_errors)], l_range)
            i_found = 4 if s_control == "no iron loss" else len(l_errors)
            self.assertEqual(sum(f > 1 for f in l_errors), i_found, s_control)
        # Two of them are calculated again for one run.
        d_row = self.find("seed 3 | polynomial")[0]
        d_reference = self.reference(self.lr.LoadedTransformer(d_row))
        for s_control in ("no load", "cleared immediately"):
            d_result = self.score.matrix.evaluate(d_row, self.score.matrix.planted(d_row, s_control), d_reference)
            self.assertTrue(math.isclose(d_result["largest"], d_row["prediction"]["controls"][s_control]["largest"],
                                         rel_tol=1e-3), s_control)

    def test_current_creator_matches_the_tested_types(self):
        d_known = {d["id"]: d for d in read_json("creation/launch_1_sealed.json")["rows"]}
        for d_row, _, _ in runs():
            s_model = "table12_" + ("author_table" if d_row["type_fields"]["itrmt"] == 3 else "polynomial")
            with self.subTest(run=d_row["id"]):
                d_plan = DIgSILENTAgent._evemtbench_transformer_plan(
                    type_name="Offline FT-68", **dict(d_known[d_row["stage2_id"]]["options"], saturation_model=s_model))
                d_saturation, d_zero = d_plan["saturation"], d_plan["zero_sequence"]
                d_fields = (d_plan["powerfactory_attributes"] | d_zero["type_attributes"]
                            | d_zero["derived_type_attributes"] | d_saturation["type_attributes"])
                for s_field, value in d_fields.items():
                    self.assertTrue(self.score.same(d_row["type_fields"][s_field], value), s_field)
                for s_field, value in d_zero["element_attributes"].items():
                    self.assertEqual(d_row["fields"]["element"][s_field], value, s_field)
                self.assertIn("FT-68", " ".join(d_saturation["limitations"]))
        self.assertEqual({len(d["type_fields"]["satcur"]) for d, _, _ in runs()[1::2]}, {15})


if __name__ == "__main__":
    unittest.main()
