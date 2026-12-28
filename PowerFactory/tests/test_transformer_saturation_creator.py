"""Restricted native saturation creation; fake engine only, no Lab response claims."""
import json
import math
import unittest
from unittest.mock import patch

import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
from evidence_files import evidence_bytes

DEFAULTS, FakeObject = fixtures.DEFAULTS, fixtures.FakeObject


class SaturationCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)

    def setUp(self):
        defaults = dict(DEFAULTS["TypTr2"], itrldf=0, iLimb=3, iIntDelta=0, iHyster=0,
            psi0=1.1, ksat=3, xmair=0., itrdl0=.9, itrdr0=.9)
        p = patch.dict(DEFAULTS, {"TypTr2": defaults})
        p.start()
        self.addCleanup(p.stop)
        original = FakeObject.GetAttribute
        def derived(obj, field):
            if obj.class_name == "TypTr2":
                a = obj.attributes
                if field in ("itrdl0_lv", "itrdr0_lv"):
                    return 1 - a[field.removesuffix("_lv")]
                if field in ("xmlin", "gm1"):
                    g = a["pfe"]/(1000*a["strn"])
                    return g if field == "gm1" else 1/math.sqrt((a["curmg"]/100)**2-g*g)
            return original(obj, field)
        p = patch.object(FakeObject, "GetAttribute", derived)
        p.start()
        self.addCleanup(p.stop)

    def options(self, **changes):
        return dict(saturation_model="native_polynomial", out_of_service=True, **changes)

    def test_fixed_plan_preserves_all_original_samples(self):
        agent = agent_module.DIgSILENTAgent
        args = ("110/20", 20., 60., "YNd", 11, "Type", 42)
        default = agent._evemtbench_transformer_plan(*args)
        explicit = agent._evemtbench_transformer_plan(*args, saturation_model="unchanged")
        enabled = agent._evemtbench_transformer_plan(*args, saturation_model="native_polynomial")
        self.assertEqual(default, explicit)
        self.assertNotIn("saturation", default)
        self.assertEqual(default["powerfactory_attributes"], enabled["powerfactory_attributes"])
        self.assertEqual(default["parameters"], enabled["parameters"])
        self.assertEqual(enabled["saturation"]["type_attributes"]["psi0"], 1.225)
        self.assertEqual(enabled["saturation"]["type_attributes"]["xmair"], .15)

    def test_lossy_corners_match_ft61_and_retain_type(self):
        evidence = json.loads(evidence_bytes("FT-61_table12_emt_corners/native_result.json"))
        rows = [row for row in evidence["rows"] if row["spec"]["loss_mode"] == "lossy"]
        self.assertEqual(len(rows), 16)
        compared = set()
        for row in rows:
            spec = row["spec"]
            hz, psi0, factor = spec["frequency_hz"], spec["psi0"], spec["xmair_factor_of_uk"]
            with self.subTest(hz=hz, psi0=psi0, factor=factor, voltage=row["voltage_setpoint_pu"]):
                folder, grid, hv, lv, app = self.network()
                grid.SetAttribute("frnom", hz)
                options = self.options(nominal_frequency_hz=hz, saturation_psi0_pu=psi0,
                                       saturation_xmair_factor_of_uk=factor)
                preview = self.call(app, **options)
                self.assertTrue(preview["success"], preview)
                plan = preview["item"]
                sat = plan["saturation"]
                fields = (plan["powerfactory_attributes"] | sat["type_attributes"]
                          | sat["derived_type_attributes"])
                fields["r1pu"] = fields["pcutr"] / (1000 * fields["strn"])
                fields["x1pu"] = math.sqrt((fields["uktr"] / 100) ** 2 - fields["r1pu"] ** 2)
                retained = row["retained_type"]
                self.assertEqual(set(retained) - fields.keys(), {"loc_name", "nntap0"})
                for field in retained.keys() & fields.keys():
                    expected = retained[field]
                    if isinstance(expected, (int, float)):
                        self.assertTrue(math.isclose(fields[field], expected, rel_tol=1e-6, abs_tol=1e-8), field)
                    else:
                        self.assertEqual(fields[field], expected, field)
                self.assertEqual(sat["type_attributes"]["xmair"], factor * fields["uktr"] / 100)

                point = (hz, psi0, factor)
                if point in compared:
                    continue
                compared.add(point)
                self.assertEqual(self.transformer_types(folder), [])
                created = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertTrue(created["success"], created)
                actual = created["retained_saturation_attributes"] | created["retained_saturation_derived_attributes"]
                self.assertEqual(actual.keys(), (sat["type_attributes"] | sat["derived_type_attributes"]).keys())
                for field, value in (sat["type_attributes"] | sat["derived_type_attributes"]).items():
                    self.assertAlmostEqual(actual[field], value, msg=field)
                self.assertEqual(grid["ElmTr2"][0].GetAttribute("outserv"), 1)
                element = created["retained_element_attributes"]
                self.assertEqual(element["outserv"], 1)
                self.assertEqual({field: element[field] for field in sat["element_attributes"]},
                                 sat["element_attributes"])
        self.assertEqual(len(compared), 8)

    def test_corner_inputs_rejected_before_connection(self):
        agent = agent_module.DIgSILENTAgent
        args = dict(voltage_class="110/20", rated_power_mva=20., nominal_frequency_hz=50., vector_group="YNd",
                    clock_number=11, transformer_name="T", type_name="Type", high_voltage_bus_name="HV",
                    low_voltage_bus_name="LV", seed=42, **self.options(saturation_psi0_pu=1.2,
                                                                    saturation_xmair_factor_of_uk=1))
        changes = (
            dict(saturation_psi0_pu=None), dict(saturation_xmair_factor_of_uk=None),
            dict(saturation_psi0_pu=1.225), dict(saturation_xmair_factor_of_uk=1.5),
            dict(saturation_psi0_pu="1.20"), dict(saturation_xmair_factor_of_uk=True),
            dict(saturation_psi0_pu=float("nan")), dict(saturation_xmair_factor_of_uk=float("inf")),
            dict(saturation_model="unchanged"), dict(saturation_model="unchanged", saturation_psi0_pu=None),
            dict(saturation_model="unchanged", saturation_xmair_factor_of_uk=None),
            dict(seed=0), dict(nominal_frequency_hz=55), dict(out_of_service=False),
            dict(zero_sequence_model="ynd11_equivalent", r0_r1_ratio=2.15, x0_x1_ratio=.925),
        )
        with patch.object(agent, "_get_application") as connect:
            for change in changes:
                with self.subTest(change=change):
                    result = agent.create_evemtbench_component("transformer", args | change)
                    self.assertFalse(result["success"], result)
            connect.assert_not_called()

    def test_corner_token_is_bound_and_corner_write_failure_rolls_back(self):
        folder, grid, hv, lv, app = self.network(with_type_folder=False)
        old = self.call(app, **self.options())
        options = self.options(saturation_psi0_pu=1.2, saturation_xmair_factor_of_uk=1)
        preview = self.call(app, **options)
        self.assertTrue(preview["success"], preview)
        self.assertNotEqual(old["confirmation_required"], preview["confirmation_required"])
        for change in (dict(saturation_psi0_pu=1.25), dict(saturation_xmair_factor_of_uk=2)):
            result = self.call(app, confirmation=preview["confirmation_required"], **(options | change))
            self.assertFalse(result["success"], result)
            self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(self.transformer_types(folder), [])
        folder.reject_attribute = "xmair"
        result = self.call(app, confirmation=preview["confirmation_required"], **options)
        self.assertFalse(result["success"], result)
        self.assertTrue(result["rolled_back"], result)
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])
        self.assertEqual(hv["StaCubic"], [])
        self.assertEqual(lv["StaCubic"], [])

    def test_preview_confirmation_and_retained_values(self):
        folder, grid, hv, lv, app = self.network()
        preview = self.call(app, **self.options())
        self.assertTrue(preview["success"], preview)
        self.assertFalse(preview["applied"])
        self.assertEqual(self.transformer_types(folder), [])
        created = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertTrue(created["success"], created)
        typ = self.transformer_types(folder)[0]
        for field in ("pfe", "curmg", "pcutr", "uktr"):
            self.assertAlmostEqual(typ.GetAttribute(field), preview["item"]["powerfactory_attributes"][field])
        self.assertEqual(typ.GetAttribute("itrmt"), 2)
        self.assertEqual(typ.GetAttribute("itrldf"), 0)
        self.assertEqual(created["retained_saturation_attributes"]["iLimb"], 3)
        self.assertEqual(grid["ElmTr2"][0].GetAttribute("outserv"), 1)
        self.assertEqual(created["retained_element_attributes"]["cgnd_h"], 0)

    def test_unsupported_points_and_combinations_rejected_before_connection(self):
        agent = agent_module.DIgSILENTAgent
        args = dict(voltage_class="110/20", rated_power_mva=20., nominal_frequency_hz=60., vector_group="YNd",
            clock_number=11, transformer_name="T", type_name="Type", high_voltage_bus_name="HV", low_voltage_bus_name="LV",
            seed=42, out_of_service=True, saturation_model="native_polynomial")
        changes = [dict(seed=0), dict(seed=43), dict(nominal_frequency_hz=50), dict(rated_power_mva=25),
            dict(vector_group="YNyn"), dict(clock_number=5), dict(saturation_model="other"), dict(saturation_model=True),
            dict(out_of_service=False), dict(zero_sequence_model="ynd11_equivalent", r0_r1_ratio=2.15, x0_x1_ratio=.925)]
        with patch.object(agent, "_get_application") as connect:
            for change in changes:
                with self.subTest(change=change):
                    result = agent.create_evemtbench_component("transformer", dict(args, **change))
                    self.assertFalse(result["success"], result)
            connect.assert_not_called()

    def test_mode_change_invalidates_confirmation(self):
        folder, grid, hv, lv, app = self.network()
        preview = self.call(app, out_of_service=True)
        result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(self.transformer_types(folder), [])

    def test_saturation_or_grounding_failure_rolls_back(self):
        for field in ("psi0", "xmair", "ksat", "iLimb", "cgnd_h"):
            with self.subTest(field=field):
                folder, grid, hv, lv, app = self.network(with_type_folder=False)
                (grid if field == "cgnd_h" else folder).reject_attribute = field
                # iLimb already has 3 as default, so block the nondefault model as well.
                if field == "iLimb":
                    DEFAULTS["TypTr2"]["iLimb"] = 5
                preview = self.call(app, **self.options())
                result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
                self.assertFalse(result["success"], result)
                self.assertTrue(result["rolled_back"], result)
                self.assertEqual(grid["ElmTr2"], [])
                self.assertEqual(hv["StaCubic"], [])
                self.assertEqual(lv["StaCubic"], [])
                DEFAULTS["TypTr2"]["iLimb"] = 3

    def test_discovery_keeps_default_and_exposes_limits(self):
        result = agent_module.DIgSILENTAgent.list_evemtbench_components("transformer")
        self.assertEqual(result["creation_parameters"]["saturation_model"]["default"], "unchanged")
        self.assertEqual(result["partial_table_12_mapping"]["seed"], 42)
        self.assertEqual(result["unmapped_source_tables"], [10, 12])
        self.assertIn("FT-42", result["partial_table_12_mapping"]["validation"])
        corners = result["partial_table_12_mapping"]["lossy_corners"]
        for field, values in (("saturation_psi0_pu", [1.2, 1.25]), ("saturation_xmair_factor_of_uk", [1, 2])):
            self.assertIsNone(result["creation_parameters"][field]["default"])
            self.assertEqual(corners[field], values)
        self.assertEqual(corners["nominal_frequencies_hz"], [50., 60.])
        self.assertTrue(corners["paired_inputs_required"])

    def test_preview_text_distinguishes_selected_mode_from_defaults(self):
        folder, grid, hv, lv, app = self.network()
        enabled = self.call(app, **self.options())
        default = self.call(app, out_of_service=True)
        self.assertIn("Restricted native polynomial equivalent selected", enabled["message"])
        self.assertIn("Saturation settings remain unchanged", default["message"])
        self.assertNotIn("Saturation and full Table 10", enabled["message"])
        self.assertIn("Complete paper saturation", enabled["message"])
        self.assertNotIn("saturation", default["item"])

    def test_status_text_change_requires_fresh_confirmation(self):
        folder, grid, hv, lv, app = self.network()
        preview = self.call(app, **self.options())
        agent = agent_module.DIgSILENTAgent
        original = agent._evemtbench_transformer_plan
        def changed(*args, **kwargs):
            item = original(*args, **kwargs)
            item["saturation"]["limitations"].append("Additional validation-status disclosure")
            return item
        with patch.object(agent, "_evemtbench_transformer_plan", side_effect=changed):
            result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])

    def test_derived_readback_failure_rolls_back(self):
        folder, grid, hv, lv, app = self.network(with_type_folder=False)
        preview = self.call(app, **self.options())
        original = FakeObject.GetAttribute
        def incorrect(obj, field):
            if obj.class_name == "TypTr2" and field == "gm1":
                return 0.
            return original(obj, field)
        with patch.object(FakeObject, "GetAttribute", incorrect):
            result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(folder["IntPrjfolder"], [])

    def test_surviving_element_preserves_its_referenced_type(self):
        folder, grid, hv, lv, app = self.network()
        grid.reject_attribute = "cgnd_h"
        preview = self.call(app, **self.options())
        create = FakeObject.CreateObject
        def cannot_delete(parent, class_name, label):
            obj = create(parent, class_name, label)
            if class_name == "ElmTr2":
                obj.delete_fails = True
            return obj
        with patch.object(FakeObject, "CreateObject", cannot_delete):
            result = self.call(app, confirmation=preview["confirmation_required"], **self.options())
        self.assertFalse(result["success"])
        self.assertFalse(result["rolled_back"])
        self.assertIn("remaining_transformer", result)
        self.assertEqual(len(self.transformer_types(folder)), 1)


if __name__ == "__main__":
    unittest.main()
