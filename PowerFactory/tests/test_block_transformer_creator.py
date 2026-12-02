"""Bounded block nameplates; no physical sizing or electrical-response claims."""
import unittest
import json
from pathlib import Path
from unittest.mock import patch
import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
import test_transformer_saturation_creator as saturation_fixtures


class BlockCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = saturation_fixtures.SaturationCreatorTest.setUp

    def options(self, rating=40., generator=40., hv=110., **changes):
        result = dict(voltage_class="Block", rated_power_mva=rating, generator_rated_power_mva=generator,
            high_voltage_kv=hv, vector_group="YNd", clock_number=11, seed=42, out_of_service=True)
        result.update(changes)
        return result

    def test_voltage_band_boundaries(self):
        rule = agent_module.DIgSILENTAgent._block_generator_voltage
        for rating, lv in ((1., 6.3), (40., 6.3), (40.00001, 10.5), (200., 10.5),
                           (200.00001, 21.), (800., 21.), (800.00001, 27.), (1200., 27.)):
            self.assertEqual(rule(rating), lv)
        for value in (None, True, "40", 0, -1, 1201, float("nan"), float("inf")):
            with self.assertRaises(RuntimeError):
                rule(value)

    def test_sixteen_preview_confirmation_readbacks(self):
        for rating, lv in ((40., 6.3), (200., 10.5), (800., 21.), (1200., 27.)):
            for hv in (110., 345.):
                for hz in (50., 60.):
                    with self.subTest(rating=rating, hv=hv, hz=hz):
                        folder, grid, high, low, app = self.network(hv, lv)
                        grid.SetAttribute("frnom", hz)
                        options = self.options(rating, rating, hv, nominal_frequency_hz=hz)
                        preview = self.call(app, **options)
                        self.assertTrue(preview["success"], preview)
                        self.assertFalse(preview["applied"])
                        self.assertEqual(self.transformer_types(folder), [])
                        self.assertNotIn("zero_sequence", preview["item"])
                        self.assertNotIn("saturation", preview["item"])
                        result = self.call(app, confirmation=preview["confirmation_required"], **options)
                        self.assertTrue(result["success"], result)
                        typ, tr = self.transformer_types(folder)[0], grid["ElmTr2"][0]
                        self.assertEqual(tr.GetAttribute("outserv"), 1)
                        self.assertIs(tr.GetAttribute("typ_id"), typ)
                        for k, v in preview["item"]["powerfactory_attributes"].items():
                            if isinstance(v, (int, float)):
                                self.assertAlmostEqual(typ.GetAttribute(k), v)
                            else:
                                self.assertEqual(typ.GetAttribute(k), v)
                        self.assertEqual(tr.GetAttribute("cgnd_h"), 1)

    def test_invalid_controls_rejected_before_connection(self):
        with patch.object(agent_module.DIgSILENTAgent, "_get_application") as connect:
            for changes in (dict(generator_rated_power_mva=None), dict(high_voltage_kv=None),
                            dict(generator_rated_power_mva=True), dict(high_voltage_kv=True),
                            dict(generator_rated_power_mva=41), dict(high_voltage_kv=380),
                            dict(rated_power_mva=50), dict(seed=0), dict(clock_number=5),
                            dict(vector_group="YNyn"), dict(out_of_service=False),
                            dict(zero_sequence_model="ynd11_equivalent"), dict(saturation_model="native_polynomial")):
                result = self.call(None, **self.options(**changes))
                self.assertFalse(result["success"], result)
            connect.assert_not_called()

    def test_generator_rating_separate_and_confirmation_bound(self):
        folder, grid, high, low, app = self.network(110., 6.3)
        preview = self.call(app, **self.options(generator=30.))
        self.assertTrue(preview["success"], preview)
        self.assertEqual(preview["item"]["parameters"]["rated_power_mva"], 40.)
        self.assertEqual(preview["item"]["block_voltage_selection"]["generator_rated_power_mva"], 30.)
        result = self.call(app, confirmation=preview["confirmation_required"], **self.options(generator=35.))
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(self.transformer_types(folder), [])

    def test_existing_defaults_unchanged_and_nonblock_rejects_block_inputs(self):
        folder, grid, high, low, app = self.network()
        default = self.call(app)
        explicit = self.call(app, generator_rated_power_mva=None, high_voltage_kv=None)
        self.assertEqual(default, explicit)
        self.assertNotIn("block_voltage_selection", default["item"])
        with patch.object(agent_module.DIgSILENTAgent, "_get_application") as connect:
            for changes in (dict(generator_rated_power_mva=40.), dict(high_voltage_kv=110.)):
                result = self.call(None, **changes)
                self.assertFalse(result["success"])
            connect.assert_not_called()

    def test_readback_failure_rolls_back(self):
        p = patch.dict(fixtures.DEFAULTS, {"TypTr2": dict(fixtures.DEFAULTS["TypTr2"], itrldf=1)})
        p.start()
        self.addCleanup(p.stop)
        folder, grid, high, low, app = self.network(110., 6.3)
        folder.reject_attribute = "itrldf"
        preview = self.call(app, **self.options())
        result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertTrue(result["rolled_back"], result)
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])

    def test_ft47_status_preserves_numbers_and_invalidates_old_plan(self):
        evidence = Path(__file__).resolve().parents[1]/"evidence/FT-47_block_creator_readback_lab_pc.json"
        agent = agent_module.DIgSILENTAgent
        for capture in json.loads(evidence.read_text(encoding="utf-8"))["creation_responses"]:
            old = capture["item"]
            p = old["parameters"]
            selection = old["block_voltage_selection"]
            current = agent._evemtbench_transformer_plan("Block",p["rated_power_mva"],p["nominal_frequency_hz"],
                "YNd",11,old["name"],42,generator_rated_power_mva=selection["generator_rated_power_mva"],high_voltage_kv=p["high_voltage_kv"])
            self.assertEqual(current["powerfactory_attributes"],old["powerfactory_attributes"])
            self.assertEqual(current["parameters"],old["parameters"])
            self.assertIn("FT-47",current["block_voltage_selection"]["validation"])
            self.assertNotEqual(current["block_voltage_selection"]["validation"],selection["validation"])
        folder,grid,high,low,app=self.network(110.,6.3)
        preview=self.call(app,**self.options())
        original=agent._evemtbench_transformer_plan
        def historical(*args,**kwargs):
            plan=original(*args,**kwargs)
            plan["block_voltage_selection"]["validation"]="Historical pending status"
            return plan
        with patch.object(agent,"_evemtbench_transformer_plan",side_effect=historical):
            result=self.call(app,confirmation=preview["confirmation_required"],**self.options())
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match",result["message"])
        self.assertEqual(self.transformer_types(folder),[])

    def test_partial_element_rollback_preserves_block_type(self):
        folder, grid, high, low, app = self.network(110., 6.3)
        grid.reject_attribute = "outserv"
        preview = self.call(app, **self.options())
        create = fixtures.FakeObject.CreateObject
        def cannot_delete(parent, class_name, name):
            obj = create(parent, class_name, name)
            if class_name == "ElmTr2":
                obj.delete_fails = True
            return obj
        with patch.object(fixtures.FakeObject, "CreateObject", cannot_delete):
            result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertFalse(result["rolled_back"], result)
        self.assertTrue(result["type_created"])
        self.assertEqual(len(grid["ElmTr2"]), 1)
        self.assertEqual(result["remaining_transformer"], grid["ElmTr2"][0].GetFullName())
        self.assertEqual(len(self.transformer_types(folder)), 1)
        self.assertIs(grid["ElmTr2"][0].GetAttribute("typ_id"), self.transformer_types(folder)[0])
