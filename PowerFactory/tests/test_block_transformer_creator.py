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
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = saturation_fixtures.SaturationCreatorTest.setUp

    def options(self, rating=40., generator=40., hv=110., **changes):
        result = dict(voltage_class="Block", rated_power_mva=rating, generator_rated_power_mva=generator,
            high_voltage_kv=hv, vector_group="YNd", clock_number=11, seed=42, out_of_service=True)
        result.update(changes)
        return result

    def zero_options(self, rating=40., hv=110., **changes):
        ratios = (1.05, 1.) if rating > 200. else (2.15, .925) if hv == 110. else (1.9, .9)
        options = self.options(rating, rating, hv, zero_sequence_model="block_ynd11_equivalent",
                               r0_r1_ratio=ratios[0], x0_x1_ratio=ratios[1])
        options.update(changes)
        return options

    def test_block_zero_sequence_discovery(self):
        agent = agent_module.DIgSILENTAgent
        catalog = agent.list_evemtbench_components("transformer")
        block = catalog["restricted_block_creation"]
        self.assertEqual(block["zero_sequence_model"], "block_ynd11_equivalent")
        self.assertEqual(block["zero_sequence_rules"], [
            dict(when=dict(rated_power_mva=dict(lt=40), limb_count=3),
                 x0_x1_ratio=dict(min=.85, max=1.), r0_r1_ratio=dict(min=1., max=3.)),
            dict(when=dict(rated_power_mva=dict(min=40, max=200), high_voltage_kv=110, limb_count=3),
                 x0_x1_ratio=dict(min=.85, max=1.), r0_r1_ratio=dict(min=1.5, max=2.8)),
            dict(when=dict(rated_power_mva=dict(min=40, max=200), high_voltage_kv=345, limb_count=3),
                 x0_x1_ratio=dict(min=.85, max=.95), r0_r1_ratio=dict(min=1.8, max=2.)),
            dict(when=dict(rated_power_mva=dict(gt=200), limb_count=5),
                 x0_x1_ratio=dict(min=.95, max=1.05), r0_r1_ratio=dict(min=1., max=1.1)),
        ])
        self.assertEqual(block["source_tables"], [10, 11])

    def test_sixteen_block_zero_sequence_readbacks(self):
        # Independent rounded Table 10/11 hand checks in transformer-base pu.
        rows = (
            (40., 6.3, 110., 3, .008466, .115568),
            (40., 6.3, 345., 3, .007481, .112444),
            (200., 10.5, 110., 3, .006773, .138719),
            (200., 10.5, 345., 3, .005985, .134970),
            (800., 21., 110., 5, .002310, .179987),
            (800., 21., 345., 5, .002310, .179987),
            (1200., 27., 110., 5, .001890, .179991),
            (1200., 27., 345., 5, .001890, .179991),
        )
        with patch.dict(fixtures.DEFAULTS, {
            "TypTr2": dict(fixtures.DEFAULTS["TypTr2"], zx0hl_n=100., rtox0_n=0.),
        }):
            for rating, lv, hv, limbs, r0, x0 in rows:
                for hz in (50., 60.):
                    with self.subTest(rating=rating, hv=hv, hz=hz):
                        folder, grid, high, low, app = self.network(hv, lv)
                        grid.SetAttribute("frnom", hz)
                        default_options = self.options(rating, rating, hv, nominal_frequency_hz=hz)
                        default = self.call(app, **default_options)
                        self.assertEqual(default, self.call(app, zero_sequence_model="unchanged", **default_options))
                        options = self.zero_options(rating, hv, nominal_frequency_hz=hz)
                        preview = self.call(app, **options)
                        self.assertTrue(preview["success"], preview)
                        self.assertNotIn("zero_sequence", default["item"])
                        for key, value in default["item"].items():
                            self.assertEqual(preview["item"][key], value)
                        token = preview["confirmation_required"]
                        self.assertNotEqual(token, default["confirmation_required"])
                        stale = self.call(app, confirmation=default["confirmation_required"], **options)
                        self.assertFalse(stale["success"], stale)
                        self.assertEqual(self.transformer_types(folder), [])
                        result = self.call(app, confirmation=token, **options)
                        self.assertTrue(result["success"], result)
                        typ, tr = self.transformer_types(folder)[0], grid["ElmTr2"][0]
                        self.assertIs(tr.GetAttribute("typ_id"), typ)
                        self.assertEqual(tr.GetAttribute("outserv"), 1)
                        self.assertEqual(typ.GetAttribute("iLimb"), limbs)
                        self.assertAlmostEqual(typ.GetAttribute("r0pu"), r0, delta=0.00000051)
                        self.assertAlmostEqual(typ.GetAttribute("x0pu"), x0, delta=0.00000051)
                        self.assertAlmostEqual(typ.GetAttribute("ur0tr"), 100 * typ.GetAttribute("r0pu"))
                        self.assertAlmostEqual(typ.GetAttribute("uk0tr"), 100 * (
                            typ.GetAttribute("r0pu") ** 2 + typ.GetAttribute("x0pu") ** 2
                        ) ** .5)
                        for field in ("itrdr0", "itrdl0", "itrdr0_lv", "itrdl0_lv"):
                            self.assertEqual(typ.GetAttribute(field), .5)
                        self.assertEqual(typ.GetAttribute("zx0hl_n"), 100.)
                        self.assertEqual(typ.GetAttribute("rtox0_n"), 0.)
                        for field in ("neutConfig", "cgnd_h", "re0tr_h", "xe0tr_h"):
                            self.assertEqual(tr.GetAttribute(field), 0)

    def test_block_zero_sequence_rejections(self):
        cases = (
            dict(r0_r1_ratio=None), dict(x0_x1_ratio=None), dict(r0_r1_ratio=2.2),
            dict(x0_x1_ratio=1.0), dict(r0_r1_ratio=True), dict(x0_x1_ratio="0.925"),
            dict(r0_r1_ratio=float("nan")), dict(x0_x1_ratio=float("inf")),
            dict(rated_power_mva=39.), dict(rated_power_mva=50.), dict(high_voltage_kv=380.),
            dict(seed=43), dict(nominal_frequency_hz=55.), dict(out_of_service=False),
            dict(saturation_model="native_polynomial"), dict(clock_number=5),
            dict(voltage_class="110/20", generator_rated_power_mva=None, high_voltage_kv=None),
        )
        with patch.object(agent_module.DIgSILENTAgent, "_get_application") as connect:
            for changes in cases:
                with self.subTest(changes=changes):
                    result = self.direct(**self.zero_options(**changes))
                    self.assertFalse(result["success"], result)
            wrong_band = self.direct(**self.zero_options(800., 345., r0_r1_ratio=1.9, x0_x1_ratio=.9))
            self.assertIn("requires explicit midpoint", wrong_band["message"])
            connect.assert_not_called()

    def test_block_zero_sequence_readback_failures_roll_back(self):
        with patch.dict(fixtures.DEFAULTS, {
            "TypTr2": dict(fixtures.DEFAULTS["TypTr2"], zx0hl_n=100., rtox0_n=0.),
        }):
            for field in ("iLimb", "r0pu", "itrdr0", "cgnd_h"):
                with self.subTest(field=field):
                    folder, grid, high, low, app = self.network(345., 21.)
                    (grid if field == "cgnd_h" else folder).reject_attribute = field
                    options = self.zero_options(800., 345.)
                    preview = self.call(app, **options)
                    self.assertTrue(preview["success"], preview)
                    result = self.call(app, confirmation=preview["confirmation_required"], **options)
                    self.assertFalse(result["success"], result)
                    self.assertTrue(result["rolled_back"], result)
                    self.assertIn(field, result["message"])
                    self.assertEqual(self.transformer_types(folder), [])
                    self.assertEqual(grid["ElmTr2"], [])
                    self.assertEqual(high["StaCubic"], [])
                    self.assertEqual(low["StaCubic"], [])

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
        pairs = "Block supports only FT-46 voltage pairs"
        cases = ((dict(generator_rated_power_mva=None), "explicit finite generator_rated_power_mva"),
                 (dict(high_voltage_kv=None), "explicit high_voltage_kv=110 or 345"),
                 (dict(generator_rated_power_mva=True), "explicit finite generator_rated_power_mva"),
                 (dict(high_voltage_kv=True), "explicit high_voltage_kv=110 or 345"),
                 (dict(generator_rated_power_mva=41), pairs), (dict(high_voltage_kv=380), "explicit high_voltage_kv=110 or 345"),
                 (dict(rated_power_mva=50), pairs), (dict(seed=0), pairs), (dict(clock_number=5), pairs),
                 (dict(vector_group="YNyn"), pairs), (dict(out_of_service=False), "requires out_of_service=True"),
                 (dict(zero_sequence_model="ynd11_equivalent"), "requires unchanged saturation"),
                 (dict(saturation_model="native_polynomial"), "requires unchanged saturation"))
        # Call the creator directly under this patch: a removed check would reach the mocked connection.
        with patch.object(agent_module.DIgSILENTAgent, "_get_application") as connect:
            for changes, message in cases:
                with self.subTest(changes=changes):
                    result = self.direct(**self.options(**changes))
                    self.assertFalse(result["success"], result)
                    self.assertIn(message, result["message"])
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
                result = self.direct(**changes)
                self.assertFalse(result["success"])
                self.assertIn("only valid for Block", result["message"])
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
        preview = self.call(app, **self.options())
        create = fixtures.FakeObject.CreateObject
        commit = fixtures.FakeObject.WriteChangesToDb
        def cannot_delete(parent, class_name, name):
            obj = create(parent, class_name, name)
            if class_name == "ElmTr2":
                obj.delete_fails = True
            return obj
        def element_commit_fails(obj):
            # Fails at the final element commit, after the type and outserv=1 were written.
            return 1 if obj.class_name == "ElmTr2" else commit(obj)
        with patch.object(fixtures.FakeObject, "CreateObject", cannot_delete), \
                patch.object(fixtures.FakeObject, "WriteChangesToDb", element_commit_fails):
            result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertFalse(result["rolled_back"], result)
        self.assertTrue(result["type_created"])
        self.assertTrue(result["transformer_created"])
        self.assertEqual(len(grid["ElmTr2"]), 1)
        survivor = grid["ElmTr2"][0]
        self.assertEqual(result["remaining_transformer"], survivor.GetFullName())
        self.assertEqual(len(self.transformer_types(folder)), 1)
        self.assertIs(survivor.GetAttribute("typ_id"), self.transformer_types(folder)[0])
        self.assertEqual(survivor.GetAttribute("outserv"), 1)
