"""Regression tests for the PR #162 review findings on restricted transformer creation and rollback."""
import unittest
from unittest.mock import patch

import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
import test_transformer_broader_zero_sequence_creator as zero_fixtures

FakeObject = fixtures.FakeObject
NATIVE = dict(saturation_model="native_polynomial", out_of_service=True)
BLOCK = dict(voltage_class="Block", rated_power_mva=40., generator_rated_power_mva=40., high_voltage_kv=110.,
             vector_group="YNd", clock_number=11, seed=42, out_of_service=True)
DYN5 = dict(zero_fixtures.POINTS[0], out_of_service=True)
# (options, HV kV, LV kV) for each restricted mode exercised here.
MODES = {"Block": (BLOCK, 110., 6.3), "native_polynomial": (NATIVE, 110., 20.), "dyn5_equivalent": (DYN5, 20., .4)}


class ReviewFixTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = zero_fixtures.BroaderZeroCreatorTest.setUp

    def confirm(self, app, options):
        preview = self.call(app, **options)
        self.assertTrue(preview["success"], preview)
        return self.call(app, confirmation=preview["confirmation_required"], **options)

    def test_restricted_modes_reject_grid_frequency_mismatch(self):
        for mode, (options, hv, lv) in MODES.items():
            with self.subTest(mode=mode):
                folder, grid, high, low, app = self.network(hv, lv, frequency=50.)
                result = self.call(app, **options)   # plan is 60 Hz
                self.assertFalse(result["success"], result)
                self.assertIn("grid frequency (50 Hz)", result["message"])
                self.assertEqual(self.transformer_types(folder), [])

    def test_default_mode_frequency_behaviour_unchanged(self):
        folder, grid, high, low, app = self.network(frequency=50.)
        self.assertTrue(self.call(app)["success"])

    def test_restricted_modes_set_out_of_service_before_connecting(self):
        for mode, (options, hv, lv) in MODES.items():
            with self.subTest(mode=mode):
                folder, grid, high, low, app = self.network(hv, lv)
                writes = []
                original = FakeObject.SetAttribute
                def record(obj, name, value):
                    if obj.class_name == "ElmTr2":
                        writes.append((name, value))
                    return original(obj, name, value)
                preview = self.call(app, **options)
                with patch.object(FakeObject, "SetAttribute", record):
                    result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertTrue(result["success"], result)
                self.assertEqual(writes[0], ("outserv", 1), writes)
                self.assertLess(writes.index(("outserv", 1)), [n for n, _ in writes].index("bushv"))

    def test_leftover_cubicle_reports_incomplete_rollback(self):
        for mode, (options, hv, lv) in MODES.items():
            with self.subTest(mode=mode):
                folder, grid, high, low, app = self.network(hv, lv)
                grid.reject_attribute = "typ_id"
                create = FakeObject.CreateObject
                def stuck_cubicle(parent, class_name, name):
                    obj = create(parent, class_name, name)
                    if class_name == "StaCubic":
                        obj.delete_fails = True
                    return obj
                preview = self.call(app, **options)
                with patch.object(FakeObject, "CreateObject", stuck_cubicle):
                    result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertFalse(result["success"])
                self.assertIs(result["rolled_back"], False, result)
                self.assertTrue(high["StaCubic"] or low["StaCubic"])
                self.assertEqual(grid["ElmTr2"], [])
                # The type is kept and reported because element-side rollback did not complete.
                self.assertEqual(result["remaining_type"], "Research Transformer Type")
                self.assertEqual(len(self.transformer_types(folder)), 1)

    def test_survivor_lookup_failure_keeps_type_and_reports(self):
        folder, grid, high, low, app = self.network(110., 6.3)
        preview = self.call(app, **BLOCK)
        create, commit = FakeObject.CreateObject, FakeObject.WriteChangesToDb
        lookup = agent_module.DIgSILENTAgent._find_named_contents
        def cannot_delete(parent, class_name, name):
            obj = create(parent, class_name, name)
            obj.delete_fails = class_name == "ElmTr2"
            return obj
        def failing_lookup(parent, name, class_name):
            if class_name == "ElmTr2" and grid["ElmTr2"]:
                raise RuntimeError("grid handle invalidated")
            return lookup(parent, name, class_name)
        with patch.object(FakeObject, "CreateObject", cannot_delete), \
                patch.object(FakeObject, "WriteChangesToDb", lambda obj: 1 if obj.class_name == "ElmTr2" else commit(obj)), \
                patch.object(agent_module.DIgSILENTAgent, "_find_named_contents", staticmethod(failing_lookup)):
            result = self.call(app, confirmation=preview["confirmation_required"], **BLOCK)
        self.assertFalse(result["success"])
        self.assertIs(result["rolled_back"], False)
        self.assertIn("survivor lookup failed", result["message"])
        self.assertEqual(result["remaining_type"], "Research Transformer Type")
        self.assertEqual(len(self.transformer_types(folder)), 1)

    def test_renamed_survivor_keeps_referenced_type(self):
        folder, grid, high, low, app = self.network(110., 6.3)
        preview = self.call(app, **BLOCK)
        create = FakeObject.CreateObject
        def renamed(parent, class_name, name):
            if class_name == "ElmTr2":
                obj = create(parent, class_name, name + " x")
                obj.delete_fails = True
                return obj
            return create(parent, class_name, name)
        with patch.object(FakeObject, "CreateObject", renamed):
            result = self.call(app, confirmation=preview["confirmation_required"], **BLOCK)
        self.assertFalse(result["success"])
        self.assertIs(result["rolled_back"], False)
        survivor = grid["ElmTr2"][0]
        typ = self.transformer_types(folder)[0]
        self.assertIs(survivor.GetAttribute("typ_id"), typ)
        self.assertEqual(survivor.GetAttribute("outserv"), 1)

    def test_confirmation_binds_type_folder_in_every_mode(self):
        for mode, (options, hv, lv) in dict(MODES, default=(dict(), 110., 20.)).items():
            with self.subTest(mode=mode):
                folder, grid, high, low, app = self.network(hv, lv)
                preview = self.call(app, **options)
                self.assertTrue(preview["success"], preview)
                folder["IntPrjfolder"].clear()    # Transformer Types folder removed after preview
                result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertFalse(result["success"], result)
                self.assertIn("confirmation must exactly match", result["message"])
                self.assertEqual(folder["IntPrjfolder"], [])

    def test_voltage_class_message_lists_block(self):
        result = self.direct(voltage_class="block")
        self.assertFalse(result["success"])
        self.assertIn("Block", result["message"])


if __name__ == "__main__":
    unittest.main()
