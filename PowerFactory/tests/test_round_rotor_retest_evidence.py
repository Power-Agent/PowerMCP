"""Offline FT-39 checks; no licensed engine, writes or calculations."""
import base64
import copy
import importlib.util
import json
import math
import unittest
from pathlib import Path

import Agent_DIgSILENT as agent_module

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
SPEC = importlib.util.spec_from_file_location("rr_capture", EVIDENCE / "scripts/decode_round_rotor_capture.py")
decoder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(decoder)


class RoundRotorRetestTest(unittest.TestCase):
    def setUp(self):
        self.capture = json.loads((EVIDENCE / "FT-39_round_rotor_creator_retest_lab_pc.json").read_text(encoding="utf-8"))
        self.responses = {k: v["response"] for k, v in self.capture["raw_saved_tool_outputs"].items()}

    def assert_times_match(self, actual, item):
        checks = []
        for derived, writable, numerator, denominator in (
                ("tds", "tds0", "xds", "xd"), ("tqs", "tqs0", "xqs", "xq"),
                ("tdss", "tdss0", "xdss", "xds"), ("tqss", "tqss0", "xqss", "xqs")):
            self.assertTrue(all(math.isfinite(actual[k]) for k in (derived, writable, numerator, denominator)))
            self.assertGreater(actual[denominator], 0)
            predicted = actual[writable] * actual[numerator] / actual[denominator]
            expected = item["powerfactory_derived_attributes"][derived]
            open_expected = item["powerfactory_attributes"][writable]
            for a, b in ((predicted, actual[derived]), (actual[derived], expected), (actual[writable], open_expected)):
                self.assertTrue(math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-6))
            checks.append((derived, predicted, actual[derived], expected))
        return checks

    def test_complete_saved_responses_and_disclosed_gaps(self):
        report = self.capture
        self.assertEqual(set(self.responses), {"preview", "creation", "new_type_readback"})
        for entry in report["raw_saved_tool_outputs"].values():
            self.assertEqual(decoder.first_response(entry["decoded_utf8"]), entry["response"])
            self.assertNotIn("payload_base64", entry)
        self.assertTrue(report["capture_gaps"])
        self.assertIn("new-machine readback", report["capture_gaps"][0])
        pv, cr, typ = (self.responses[k] for k in ("preview", "creation", "new_type_readback"))
        self.assertTrue(pv["success"])
        for key in ("applied", "type_created", "machine_created"):
            self.assertFalse(pv[key])
            self.assertTrue(cr[key])
        self.assertTrue(cr["success"])
        self.assertEqual(pv["confirmation_required"], cr["confirmation_required"])
        self.assertEqual(typ["returned_count"], 1)
        self.assertEqual(typ["results"][0]["full_name"], cr["created_type"])
        self.assertFalse(typ["results"][0].get("errors"))
        machine = cr["retained_element_attributes"]
        self.assertEqual(machine["typ_id"], cr["created_type"])
        self.assertEqual((machine["pgini"], machine["qgini"], machine["outserv"]), (60., 5., 1))
        summary = report["verification_summary"]
        self.assertEqual(summary["created_machine"], cr["created_machine"])
        self.assertEqual(summary["destination_before"]["bus_outserv"], 1)
        self.assertEqual(summary["destination_after"]["bus_outserv"], 1)
        self.assertEqual(summary["destination_before"]["grid_frequency_hz"], 50)
        self.assertEqual(summary["destination_after"]["grid_frequency_hz"], 50)

    def test_all_twelve_mapping_comparisons_and_current_sampler(self):
        item = self.responses["preview"]["item"]
        actual = self.responses["new_type_readback"]["results"][0]["values"]
        self.assertEqual((actual["iturbo"], actual["sgn"], actual["ugn"]), (1, 100., 10.5))
        calculated = self.assert_times_match(actual, item)
        recorded = {r["derived_attribute"]: r for r in self.capture["locally_calculated_comparisons"]["checks"]}
        self.assertEqual(len(recorded), 4)
        for name, predicted, retained, expected in calculated:
            for field, value in (("predicted", predicted), ("retained", retained), ("preview_expected", expected)):
                self.assertTrue(math.isclose(recorded[name][field], value, rel_tol=1e-12, abs_tol=1e-12))
            for flag in ("prediction_vs_retained", "retained_vs_preview", "writable_vs_preview"):
                self.assertEqual(recorded[name][flag], "PASS")
        current = agent_module.DIgSILENTAgent._evemtbench_synchronous_machine_plan(
            "round_rotor", 100., "MCP RR Retest Type 20261201", 42)
        for group in ("parameters", "powerfactory_attributes", "powerfactory_derived_attributes"):
            self.assertEqual(current[group].keys(), item[group].keys())
            for key, value in current[group].items():
                if isinstance(value, (int, float)):
                    self.assertTrue(math.isclose(item[group][key], value, rel_tol=1e-12, abs_tol=1e-12))
                else:
                    self.assertEqual(item[group][key], value)

    def test_changed_time_input_does_not_pass(self):
        actual = copy.deepcopy(self.responses["new_type_readback"]["results"][0]["values"])
        actual["tds0"] *= .5
        with self.assertRaises(AssertionError):
            self.assert_times_match(actual, self.responses["preview"]["item"])

    def test_decoder_sanitizes_inside_base64_and_checks_wrappers(self):
        response = dict(success=True, path=r"\operator.IntUser\test.IntPrj", value=.818575)
        text = json.dumps(response) + "\n" + json.dumps(dict(result=json.dumps(response)))
        saved = dict(source_path=r"C:\Users\operator\AppData\out.txt",
                     payload_base64=base64.b64encode(text.encode()).decode())
        source = dict(raw_saved_tool_outputs={k: dict(saved) for k in ("preview", "creation", "new_type_readback")},
                      capture_gaps=["Inline context missing"], share=r"\\example-host\EES\Studenten\operator\out.json")
        decoded = decoder.decode_capture(source, "historical-source-hash")
        self.assertEqual(decoded["share"], r"\\<lab-host>\EES\Studenten\<user>\out.json")
        self.assertEqual(decoded["capture_gaps"], source["capture_gaps"])
        self.assertNotIn("operator", json.dumps(decoded))
        for entry in decoded["raw_saved_tool_outputs"].values():
            self.assertEqual(entry["response"]["value"], response["value"])
            self.assertEqual(decoder.first_response(entry["decoded_utf8"]), entry["response"])
        with self.assertRaises(ValueError):
            decoder.first_response(json.dumps(response) + '\n{"result":"{}"}')
        source["raw_saved_tool_outputs"]["preview"]["payload_base64"] = "!invalid!"
        with self.assertRaises(ValueError):
            decoder.decode_capture(source, "hash")

    def test_discovery_limits_status_to_tested_creation_case(self):
        listing = agent_module.DIgSILENTAgent.list_evemtbench_components("synchronous_machine")
        self.assertTrue(listing["success"])
        status = listing["powerfactory"]["status"]
        for phrase in ("FT-39", "100 MVA", "seed 42", "dynamic", "salient-pole"):
            self.assertIn(phrase, status)


if __name__ == "__main__":
    unittest.main()
