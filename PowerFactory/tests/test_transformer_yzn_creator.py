"""Exercise the FT-60 allowlist and creator transaction without a native engine."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
import test_transformer_type_library as fixtures
from evidence_files import evidence_bytes
import test_transformer_saturation_creator as saturation_fixtures


class YznCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)

    def setUp(self):
        saturation_fixtures.SaturationCreatorTest.setUp(self)
        defaults = fixtures.DEFAULTS
        attrs = patch.dict(defaults, {
            "TypTr2": dict(defaults["TypTr2"], itapch=1, zx0hl_n=100., rtox0_n=0.),
            "ElmTr2": dict(defaults["ElmTr2"], cgnd_l=1, re0tr_l=0., xe0tr_l=0., nntap=0),
        })
        attrs.start()
        self.addCleanup(attrs.stop)

    def options(self, **changes):
        return dict(dict(voltage_class="20/0.4", rated_power_mva=.16, nominal_frequency_hz=50.,
                         vector_group="Yzn", clock_number=5, seed=0, out_of_service=True,
                         zero_sequence_model="yzn_ft60", yzn_profile="Yzn5_corner_0.16_50_000"), **changes)

    def test_exact_native_rows_preview_create_and_read_back(self):
        results = Path(__file__).resolve().parents[1] / "evidence/FT-60_local/results"
        listing = DIgSILENTAgent.list_evemtbench_components("transformer")
        advertised = listing["restricted_yzn_creation"]["profiles"]
        self.assertEqual(listing["creation_parameters"]["zero_sequence_model"]["default"], "unchanged")
        ids = set()
        for batch in ("yzn_linear", "lossy_full", "corners"):
            evidence = json.loads(evidence_bytes(results / f"{batch}.json"))
            self.assertTrue(evidence["success"])
            for row in evidence["mapping_rows"]:
                control = row["control"]
                profile = control["id"]
                ids.add(profile)
                with self.subTest(profile=profile):
                    options = self.options(yzn_profile=profile, rated_power_mva=control["sn"],
                                           nominal_frequency_hz=control["frequency_hz"])
                    folder, grid, hv, lv, app = self.network(20., .4)
                    grid.SetAttribute("frnom", control["frequency_hz"])
                    preview = self.call(app, **options)
                    self.assertTrue(preview["success"], preview)
                    self.assertFalse(preview["applied"])
                    self.assertEqual(self.transformer_types(folder), [])
                    self.assertEqual(grid["ElmTr2"], [])
                    assign = fixtures.FakeObject.SetAttribute

                    def require_out_of_service(obj, field, value):
                        if obj.GetClassName() == "ElmTr2" and field in ("bushv", "buslv", "typ_id"):
                            self.assertEqual(obj.GetAttribute("outserv"), 1)
                        return assign(obj, field, value)

                    with patch.object(fixtures.FakeObject, "SetAttribute", require_out_of_service):
                        result = self.call(app, confirmation=preview["confirmation_required"], **options)
                    self.assertTrue(result["applied"], result)
                    typ, = self.transformer_types(folder)
                    tr, = grid["ElmTr2"]
                    for datum in row["metadata"]:
                        field = datum["attribute"]
                        if field == "nntap0":
                            continue
                        value = datum["value"]
                        actual = typ.GetAttribute(field)
                        if isinstance(value, float):
                            self.assertAlmostEqual(actual, value, delta=max(1e-6, abs(value)*1e-6))
                        else:
                            self.assertEqual(actual, value)
                    self.assertIs(tr.GetAttribute("typ_id"), typ)
                    self.assertIs(tr.GetAttribute("bushv"), hv["StaCubic"][0])
                    self.assertIs(tr.GetAttribute("buslv"), lv["StaCubic"][0])
                    self.assertEqual([tr.GetAttribute(f) for f in ("outserv", "neutConfig", "cgnd_h", "cgnd_l")],
                                     [1, 0, 1, 0])
        self.assertEqual(len(ids), 56)
        self.assertEqual(ids, set(advertised))

    def test_rejects_unvalidated_inputs_before_connecting(self):
        names = dict(transformer_name="T", type_name="Type", high_voltage_bus_name="HV", low_voltage_bus_name="LV")
        changes = (dict(out_of_service=False), dict(seed=42), dict(rated_power_mva=.25),
                   dict(rated_power_mva=.16000000001), dict(nominal_frequency_hz=60.),
                   dict(voltage_class="110/20"), dict(vector_group="Dyn"), dict(clock_number=11),
                   dict(yzn_profile=None), dict(yzn_profile="Yzn5_corner_0.16_50_999"),
                   dict(yzn_profile=[]), dict(zero_sequence_model="unchanged"), dict(r0_r1_ratio=.45),
                   dict(x0_x1_ratio=.07), dict(saturation_model="native_polynomial"),
                   dict(physical_delta_control="C3D1"), dict(high_voltage_kv=20.))
        with patch.object(DIgSILENTAgent, "_get_application") as connect:
            for change in changes:
                with self.subTest(change=change):
                    result = DIgSILENTAgent.create_evemtbench_component("transformer", dict(self.options(**change), **names))
                    self.assertFalse(result["success"], result)
            connect.assert_not_called()

    def test_rejects_mismatched_grid_frequency(self):
        folder, grid, hv, lv, app = self.network(20., .4)
        grid.SetAttribute("frnom", 60.)
        result = self.call(app, **self.options())
        self.assertFalse(result["success"], result)
        self.assertIn("grid frequency", result["message"])
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])

    def test_confirmation_is_bound_to_profile(self):
        folder, grid, hv, lv, app = self.network(20., .4)
        grid.SetAttribute("frnom", 50.)
        preview = self.call(app, **self.options())
        result = self.call(app, confirmation=preview["confirmation_required"],
                           **self.options(yzn_profile="Yzn5_corner_0.16_50_001"))
        self.assertFalse(result["success"], result)
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid["ElmTr2"], [])

    def test_failed_commits_rollback_only_owned_objects(self):
        write = fixtures.FakeObject.WriteChangesToDb
        for rejected in ("TypTr2", "ElmTr2"):
            with self.subTest(rejected=rejected):
                folder, grid, hv, lv, app = self.network(20., .4, with_type_folder=False)
                grid.SetAttribute("frnom", 50.)
                existing = grid.CreateObject("ElmTr2", "Existing")
                cubicle = hv.CreateObject("StaCubic", "Existing")
                before = dict(existing.attributes)
                options = self.options()
                preview = self.call(app, **options)
                self.assertTrue(preview["success"], preview)

                def fail_commit(obj):
                    return 1 if obj.GetClassName() == rejected else write(obj)

                with patch.object(fixtures.FakeObject, "WriteChangesToDb", fail_commit):
                    assign = fixtures.FakeObject.SetAttribute

                    def require_out_of_service(obj, field, value):
                        if obj.GetClassName() == "ElmTr2" and field in ("bushv", "buslv", "typ_id"):
                            self.assertEqual(obj.GetAttribute("outserv"), 1)
                        return assign(obj, field, value)

                    with patch.object(fixtures.FakeObject, "SetAttribute", require_out_of_service):
                        result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertFalse(result["success"], result)
                self.assertTrue(result["rolled_back"], result)
                self.assertEqual(existing.attributes, before)
                self.assertEqual(grid["ElmTr2"], [existing])
                self.assertEqual(hv["StaCubic"], [cubicle])
                self.assertEqual(lv["StaCubic"], [])
                self.assertEqual(folder["IntPrjfolder"], [])
