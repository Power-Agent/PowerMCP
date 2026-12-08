"""Bounded Dyn5 and 25 MVA YNd11 opt-ins; no licensed integration claims."""
import unittest
import json
from pathlib import Path
from unittest.mock import patch
import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
import test_transformer_saturation_creator as saturation_fixtures

POINTS = (
    dict(zero_sequence_model="dyn5_equivalent", voltage_class="20/0.4", rated_power_mva=.4,
         vector_group="Dyn", clock_number=5, r0_r1_ratio=1.5, x0_x1_ratio=.975),
    dict(zero_sequence_model="ynd11_25_equivalent", voltage_class="110/20", rated_power_mva=25.,
         vector_group="YNd", clock_number=11, r0_r1_ratio=2.15, x0_x1_ratio=.925),
)


class BroaderZeroCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    def setUp(self):
        saturation_fixtures.SaturationCreatorTest.setUp(self)
        p = patch.dict(fixtures.DEFAULTS, {
            "TypTr2": dict(fixtures.DEFAULTS["TypTr2"], zx0hl_n=100., rtox0_n=0.),
            "ElmTr2": dict(fixtures.DEFAULTS["ElmTr2"], cgnd_l=1, re0tr_l=0., xe0tr_l=0.)})
        p.start()
        self.addCleanup(p.stop)

    def test_plan_preserves_samples_and_default(self):
        agent = agent_module.DIgSILENTAgent
        for point in POINTS:
            for hz in (50., 60.):
                args = (point["voltage_class"], point["rated_power_mva"], hz,
                        point["vector_group"], point["clock_number"], "Type", 42)
                old = agent._evemtbench_transformer_plan(*args)
                options = {k: point[k] for k in ("zero_sequence_model", "r0_r1_ratio", "x0_x1_ratio")}
                new = agent._evemtbench_transformer_plan(*args, **options)
                self.assertNotIn("zero_sequence", old)
                self.assertEqual(old["powerfactory_attributes"], new["powerfactory_attributes"])
                self.assertEqual(old["parameters"], new["parameters"])
                self.assertEqual(new["zero_sequence"]["type_attributes"]["iIntDelta"], 0)
                self.assertIn("FT-45 compiled pasted evidence", " ".join(new["zero_sequence"]["limitations"]))

    def test_preview_confirmation_both_grounding_sides(self):
        for point in POINTS:
            for hz in (50., 60.):
                dyn = point["vector_group"] == "Dyn"
                folder, grid, hv, lv, app = self.network(20. if dyn else 110., .4 if dyn else 20.)
                grid.SetAttribute("frnom", hz)
                options = dict(point, nominal_frequency_hz=hz, out_of_service=True)
                preview = self.call(app, **options)
                self.assertTrue(preview["success"], preview)
                self.assertEqual(self.transformer_types(folder), [])
                result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertTrue(result["success"], result)
                zero = preview["item"]["zero_sequence"]
                tr, typ = grid["ElmTr2"][0], self.transformer_types(folder)[0]
                self.assertEqual(tr.GetAttribute("outserv"), 1)
                for field, value in zero["element_attributes"].items():
                    self.assertEqual(tr.GetAttribute(field), value)
                for field, value in dict(zero["type_attributes"], **zero["derived_type_attributes"]).items():
                    self.assertAlmostEqual(typ.GetAttribute(field), value)
                self.assertIn("cgnd_l" if dyn else "cgnd_h", zero["element_attributes"])

    def test_reject_unsupported_before_connect(self):
        agent = agent_module.DIgSILENTAgent
        scope = "require the advertised FT-44 rating/vector/clock"
        ratios = "require explicit FT-44 midpoint ratios"
        cases = ((dict(seed=43), scope), (dict(out_of_service=False), "requires out_of_service=True"),
                 (dict(clock_number=0), scope), (dict(rated_power_mva=40), scope),
                 (dict(nominal_frequency_hz=55), "nominal_frequency_hz must be 50 or 60"),
                 (dict(r0_r1_ratio=True), ratios), (dict(r0_r1_ratio=float("nan")), ratios),
                 (dict(r0_r1_ratio=1.6), ratios), (dict(x0_x1_ratio=None), ratios),
                 (dict(saturation_model="native_polynomial"), "native_polynomial supports only"))
        for point in POINTS:
            # Call the creator directly under this patch: a removed check would reach the mocked connection.
            with patch.object(agent, "_get_application") as connect:
                for change, message in cases:
                    with self.subTest(point=point["zero_sequence_model"], change=change):
                        options = dict(point, out_of_service=True)
                        options.update(change)
                        result = self.direct(**options)
                        self.assertFalse(result["success"], result)
                        self.assertIn(message, result["message"])
                connect.assert_not_called()

    def test_lv_grounding_failure_rolls_back(self):
        folder, grid, hv, lv, app = self.network(20., .4)
        grid.reject_attribute = "cgnd_l"
        options = dict(POINTS[0], out_of_service=True)
        preview = self.call(app, **options)
        result = self.call(app, confirmation=preview["confirmation_required"], **options)
        self.assertFalse(result["success"])
        self.assertTrue(result["rolled_back"], result)
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])
        self.assertEqual(hv["StaCubic"], [])
        self.assertEqual(lv["StaCubic"], [])

    def test_old_token_rejected_after_new_scope_status_change(self):
        folder, grid, hv, lv, app = self.network(20., .4)
        options = dict(POINTS[0], out_of_service=True)
        preview = self.call(app, **options)
        original = agent_module.DIgSILENTAgent._evemtbench_transformer_plan
        def changed(*args, **kwargs):
            item = original(*args, **kwargs)
            item["zero_sequence"]["limitations"].append("Status changed")
            return item
        with patch.object(agent_module.DIgSILENTAgent, "_evemtbench_transformer_plan", side_effect=changed):
            result = self.call(app, confirmation=preview["confirmation_required"], **options)
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(self.transformer_types(folder), [])

    def test_current_plan_preserves_historical_numbers_but_updates_status(self):
        agent = agent_module.DIgSILENTAgent
        data = json.loads((Path(__file__).resolve().parents[1] / "evidence/FT-45_integrated_broader_zero_sequence_creation_lab_pc.json").read_text(encoding="utf-8"))
        for p in data["previews"]:
            item = p["item"]
            current = agent._evemtbench_transformer_plan(p["voltage_class"], item["parameters"]["rated_power_mva"],
                item["parameters"]["nominal_frequency_hz"], item["selected_vector_group"], item["clock_number"],
                item["name"], p["seed"], zero_sequence_model=p["zero_sequence_model"],
                r0_r1_ratio=item["zero_sequence"]["r0_r1_ratio"], x0_x1_ratio=item["zero_sequence"]["x0_x1_ratio"])
            self.assertEqual(current["powerfactory_attributes"], item["powerfactory_attributes"])
            self.assertEqual(current["parameters"], item["parameters"])
            for key in ("type_attributes", "derived_type_attributes", "element_attributes"):
                self.assertEqual(current["zero_sequence"][key], item["zero_sequence"][key])
            self.assertIn("remains pending", " ".join(item["zero_sequence"]["limitations"]))
            self.assertIn("FT-45", " ".join(current["zero_sequence"]["limitations"]))
        listing = agent.list_evemtbench_components("transformer")
        self.assertEqual(listing["creation_parameters"]["zero_sequence_model"]["default"], "unchanged")
        self.assertIn("FT-45", listing["partial_table_10_mapping"]["additional_mode_constraints"])
