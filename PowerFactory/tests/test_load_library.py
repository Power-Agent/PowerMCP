import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import Agent_DIgSILENT as agent_module
from test_transformer_type_library import FakeApplication, FakeObject


class EvEMTBenchLoadTest(unittest.TestCase):
    def test_zip_sampling_is_reproducible_bounded_and_preserves_default_power(self):
        agent = agent_module.DIgSILENTAgent
        specs = agent._load_evemtbench_load_database()["catalog_only"]["load_model_coefficients"]
        for voltage in (20.0, 110.0, 345.0):
            for seed in range(100):
                _, baseline = agent._evemtbench_load_plan(voltage, "Load", seed)
                _, item = agent._evemtbench_load_plan(voltage, "Load", seed, "zip")
                self.assertEqual(item["powerfactory_attributes"], baseline["powerfactory_attributes"])
                self.assertEqual(item, agent._evemtbench_load_plan(voltage, "Load", seed, "zip")[1])
                for key, value in item["zip_coefficients"].items():
                    self.assertGreaterEqual(value, specs[key]["min"] - 1e-12)
                    self.assertLessEqual(value, specs[key]["max"] + 1e-12)
                for prefix in ("kP", "kQ"):
                    self.assertAlmostEqual(sum(item["zip_coefficients"][f"{prefix}_{term}"]
                                               for term in ("Z", "I", "P")), 1.0)
                self.assertNotIn("cP", item["type_attributes"])
                self.assertNotIn("cQ", item["type_attributes"])

    def test_zip_preview_and_confirm_create_dedicated_type(self):
        grid, bus, app = self.network()
        parameters = dict(load_model="zip", type_name="Research ZIP Type", out_of_service=True)
        preview = self.call(app, **parameters)
        self.assertTrue(preview["success"], preview)
        self.assertFalse(preview["applied"])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])
        self.assertEqual(grid["ElmLod"], [])
        result = self.call(app, confirmation=preview["confirmation_required"], **parameters)
        self.assertTrue(result["success"], result)
        self.assertTrue(result["type_created"])
        typ = app.equipment_folder["IntPrjfolder"][0]["TypLod"][0]
        self.assertIs(grid["ElmLod"][0].GetAttribute("typ_id"), typ)
        self.assertEqual(grid["ElmLod"][0].GetAttribute("outserv"), 1)
        self.assertEqual(result["retained_powerfactory_attributes"]["typ_id"], typ.GetFullName())
        self.assertIn("constant-impedance RMS response", preview["item"]["limitations"][-1])
        self.assertIn("zip_rms", preview["item"]["limitations"][-1])
        for key, value in preview["item"]["type_attributes"].items():
            self.assertAlmostEqual(typ.GetAttribute(key), value)
        for key, value in preview["item"]["derived_type_attributes"].items():
            self.assertAlmostEqual(typ.GetAttribute(key), value)

    def test_zip_stale_model_type_seed_or_coefficients_create_nothing(self):
        grid, bus, app = self.network()
        baseline = self.call(app)
        changed = self.call(app, load_model="zip", type_name="ZIP", confirmation=baseline["confirmation_required"])
        self.assertFalse(changed["success"])
        preview = self.call(app, load_model="zip", type_name="ZIP")
        for changes in ({"type_name": "Other ZIP"}, {"seed": 43}, {"load_model": "constant_power", "type_name": ""}):
            options = dict(load_model="zip", type_name="ZIP")
            options.update(changes)
            result = self.call(app, confirmation=preview["confirmation_required"], **options)
            self.assertFalse(result["success"], result)
        agent = agent_module.DIgSILENTAgent
        original = agent._evemtbench_load_plan
        def changed_plan(*args, **kwargs):
            kind, item = original(*args, **kwargs)
            item = copy.deepcopy(item)
            item["type_attributes"]["aP"] += 0.01
            return kind, item
        with patch.object(agent, "_evemtbench_load_plan", side_effect=changed_plan):
            result = self.call(app, load_model="zip", type_name="ZIP", confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(bus["StaCubic"], [])

    def test_zip_rejects_bad_inputs_and_existing_types(self):
        grid, bus, app = self.network()
        for changes in ({"load_model": "other"}, {"load_model": "zip"},
                        {"load_model": "zip", "type_name": "x" * 41},
                        {"type_name": "unused"}, {"load_model": None}):
            result = self.call(app, **changes)
            self.assertFalse(result["success"], result)
        folder = app.equipment_folder.CreateObject("IntPrjfolder", "Load Types")
        typ = folder.CreateObject("TypLod", "Existing")
        result = self.call(app, load_model="zip", type_name="existing")
        self.assertFalse(result["success"])
        self.assertIn("already exists", result["message"])
        self.assertEqual(folder["TypLod"], [typ])

    def test_zip_failure_removes_only_new_type_and_connections(self):
        for rejected in ("aP", "plini", "typ_id"):
            grid, bus, app = self.network()
            folder = app.equipment_folder.CreateObject("IntPrjfolder", "Load Types")
            existing = folder.CreateObject("TypLod", "Keep This Type")
            if rejected == "aP":
                app.equipment_folder.reject_attribute = rejected
            else:
                grid.reject_attribute = rejected
            preview = self.call(app, load_model="zip", type_name="ZIP")
            result = self.call(app, load_model="zip", type_name="ZIP", confirmation=preview["confirmation_required"])
            self.assertFalse(result["success"], result)
            self.assertTrue(result["rolled_back"], result)
            self.assertEqual(folder["TypLod"], [existing])
            self.assertEqual(grid["ElmLod"], [])
            self.assertEqual(bus["StaCubic"], [])

    def test_zip_derived_readback_failure_rolls_back_new_folder(self):
        grid, bus, app = self.network()
        preview = self.call(app, load_model="zip", type_name="ZIP")
        original = FakeObject.GetAttribute
        def wrong_derived(obj, key):
            if obj.class_name == "TypLod" and key == "cP":
                return 999.0
            return original(obj, key)
        with patch.object(FakeObject, "GetAttribute", wrong_derived):
            result = self.call(app, load_model="zip", type_name="ZIP", confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])

    def test_zip_infeasible_source_ranges_fail_before_connection(self):
        agent = agent_module.DIgSILENTAgent
        database = copy.deepcopy(agent._load_evemtbench_load_database())
        for term in ("Z", "I", "P"):
            database["catalog_only"]["load_model_coefficients"][f"kP_{term}"] = {"min": 2, "max": 3}
        with patch.object(agent, "_load_evemtbench_load_database", return_value=database), \
                patch.object(agent, "_get_application") as connect:
            result = agent.create_evemtbench_component("load", dict(
                voltage_kv=20, load_name="Load", bus_name="Bus", load_model="zip", type_name="ZIP"))
        self.assertFalse(result["success"])
        self.assertIn("no feasible solution", result["message"])
        connect.assert_not_called()

    def test_unified_listing_discovers_optional_zip_inputs(self):
        metadata = agent_module.DIgSILENTAgent.list_evemtbench_components("load")["creation_parameters"]
        self.assertEqual(metadata["load_model"]["default"], "constant_power")
        self.assertEqual(metadata["type_name"]["default"], "")

    def test_default_creation_does_not_create_or_assign_a_type(self):
        grid, bus, app = self.network()
        preview = self.call(app)
        result = self.call(app, confirmation=preview["confirmation_required"])
        self.assertTrue(result["success"])
        self.assertFalse(result["type_created"])
        self.assertIsNone(grid["ElmLod"][0].GetAttribute("typ_id"))
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])

    def test_zip_confirmation_binds_type_destination_folder(self):
        grid, bus, app = self.network()
        preview = self.call(app, load_model="zip", type_name="ZIP")
        folder = app.equipment_folder.CreateObject("IntPrjfolder", "Load Types")
        result = self.call(app, load_model="zip", type_name="ZIP", confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(folder["TypLod"], [])

    def test_zip_reports_failed_type_or_element_cleanup(self):
        for failed_class in ("TypLod", "ElmLod"):
            with self.subTest(failed_class=failed_class):
                grid, bus, app = self.network()
                grid.reject_attribute = "plini"
                preview = self.call(app, load_model="zip", type_name="ZIP")
                create = FakeObject.CreateObject
                def failing_delete(parent, class_name, name):
                    obj = create(parent, class_name, name)
                    if class_name == failed_class:
                        obj.delete_fails = True
                    return obj
                with patch.object(FakeObject, "CreateObject", failing_delete):
                    result = self.call(app, load_model="zip", type_name="ZIP", confirmation=preview["confirmation_required"])
                self.assertFalse(result["success"])
                self.assertFalse(result["rolled_back"])
                self.assertTrue(result["type_created"])
                self.assertEqual(result["remaining_type"], "ZIP")
                self.assertEqual(len(app.equipment_folder["IntPrjfolder"][0]["TypLod"]), 1)
                if failed_class == "ElmLod":
                    self.assertIn("remaining_load", result)

    def network(self, voltage=20.0):
        equipment = FakeObject(None, "IntPrjfolder", "Equipment Type Library")
        grid = FakeObject(None, "ElmNet", "Grid")
        bus = grid.CreateObject("ElmTerm", "Load Bus")
        bus.SetAttribute("uknom", voltage)
        return grid, bus, FakeApplication(equipment, grid)

    def call(self, app, **kwargs):
        arguments = {
            "voltage_kv": 20.0,
            "load_name": "Research Load",
            "bus_name": "Load Bus",
            "seed": 42,
            "open_digsilent": False,
        }
        arguments.update(kwargs)
        with patch.object(
            agent_module.DIgSILENTAgent,
            "_get_application",
            return_value=app,
        ):
            return agent_module.DIgSILENTAgent.create_evemtbench_load(
                **arguments
            )

    def test_database_validates_and_filters_voltage_classes(self):
        database = agent_module.DIgSILENTAgent._load_evemtbench_load_database()
        result = agent_module.DIgSILENTAgent.list_evemtbench_load_profiles(
            345.0
        )

        self.assertEqual(database["schema_version"], 1)
        self.assertTrue(result["success"], result.get("message"))
        self.assertEqual(result["returned_count"], 1)
        self.assertEqual(result["results"][0]["voltage_class"], "345")
        self.assertEqual(
            result["results"][0]["active_power_mw"],
            {"min": 9.0, "max": 326.0},
        )

    def test_twenty_kv_preview_is_reproducible_and_physically_consistent(self):
        grid, bus, app = self.network()

        first = self.call(app)
        second = self.call(app)

        self.assertTrue(first["success"], first.get("message"))
        self.assertFalse(first["applied"])
        self.assertFalse(first["load_created"])
        self.assertEqual(first["item"], second["item"])
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(bus["StaCubic"], [])
        parameters = first["item"]["parameters"]
        apparent = math.hypot(
            parameters["active_power_mw"],
            parameters["reactive_power_mvar"],
        )
        self.assertAlmostEqual(
            apparent,
            parameters["apparent_power_mva"],
            places=5,
        )
        self.assertGreaterEqual(apparent, 0.1)
        self.assertLessEqual(apparent, 1.6)
        if parameters["power_factor_mode"] == "inductive":
            self.assertGreaterEqual(parameters["power_factor"], 0.8)
            self.assertGreaterEqual(parameters["reactive_power_mvar"], 0.0)
        else:
            self.assertGreaterEqual(parameters["power_factor"], 0.95)
            self.assertLess(parameters["reactive_power_mvar"], 0.0)

    def test_confirmation_creates_connected_load(self):
        grid, bus, app = self.network(voltage=110.0)
        preview = self.call(app, voltage_kv=110.0, out_of_service=True)

        result = self.call(
            app,
            voltage_kv=110.0,
            confirmation=preview["confirmation_required"],
            out_of_service=True,
        )

        self.assertTrue(result["success"], result.get("message"))
        self.assertTrue(result["applied"])
        self.assertTrue(result["load_created"])
        load = grid["ElmLod"][0]
        self.assertIs(load.GetAttribute("bus1"), bus["StaCubic"][0])
        self.assertEqual(load.GetAttribute("outserv"), 1)
        for attribute, expected in preview["item"][
            "powerfactory_attributes"
        ].items():
            self.assertEqual(load.GetAttribute(attribute), expected)

    def test_validation_rejects_unsupported_or_mismatched_voltage(self):
        _, _, app = self.network()
        unsupported = self.call(app, voltage_kv=30.0)
        _, _, mismatch_app = self.network(voltage=110.0)
        mismatch = self.call(mismatch_app)

        self.assertFalse(unsupported["success"])
        self.assertIn("must be one of", unsupported["message"])
        self.assertFalse(mismatch["success"])
        self.assertIn("is 110 kV; expected 20 kV", mismatch["message"])

    def test_wrong_confirmation_creates_nothing(self):
        grid, bus, app = self.network()

        result = self.call(app, confirmation="CREATE SOMETHING ELSE")

        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(bus["StaCubic"], [])

    def test_failed_attribute_verification_rolls_back_connections(self):
        grid, bus, app = self.network()
        grid.reject_attribute = "plini"
        preview = self.call(app)

        result = self.call(
            app,
            confirmation=preview["confirmation_required"],
        )

        self.assertFalse(result["success"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(bus["StaCubic"], [])

    def test_confirmation_is_bound_to_load_name_bus_seed_and_state(self):
        grid, bus, app = self.network()
        alternate_bus = grid.CreateObject("ElmTerm", "Other Load Bus")
        alternate_bus.SetAttribute("uknom", 20.0)
        preview = self.call(app)

        changed_requests = (
            {"load_name": "Renamed Load"},
            {"bus_name": "Other Load Bus"},
            {"seed": 43},
            {"out_of_service": True},
        )
        for changes in changed_requests:
            with self.subTest(changes=changes):
                result = self.call(
                    app,
                    confirmation=preview["confirmation_required"],
                    **changes,
                )
                self.assertFalse(result["success"])
                self.assertIn("confirmation must exactly match", result["message"])
                self.assertEqual(grid["ElmLod"], [])
                self.assertEqual(bus["StaCubic"], [])
                self.assertEqual(alternate_bus["StaCubic"], [])


class EvEMTBenchRmsZipTest(unittest.TestCase):
    call = EvEMTBenchLoadTest.call

    def test_invalid_rms_catalog_rejected_before_connection(self):
        agent = agent_module.DIgSILENTAgent
        original = agent._load_evemtbench_load_database()
        invalid = []
        for value in (None, [], "invalid"):
            data = copy.deepcopy(original)
            data["powerfactory"]["rms_zip_model"] = value
            invalid.append(data)
        data = copy.deepcopy(original)
        del data["powerfactory"]["rms_zip_model"]
        invalid.append(data)
        for field in ("voltage_kv", "grid_frequency_hz", "type_attributes", "scope"):
            data = copy.deepcopy(original)
            del data["powerfactory"]["rms_zip_model"][field]
            invalid.append(data)
        for field, value in (("voltage_kv", "20"), ("grid_frequency_hz", 60),
                             ("grid_frequency_hz", True), ("grid_frequency_hz", float("nan")),
                             ("limitations", "")):
            data = copy.deepcopy(original)
            data["powerfactory"]["rms_zip_model"][field] = value
            invalid.append(data)
        for field, value in (("tpu", .1), ("t1", "0"), ("loddy", True),
                             ("i_nln", 2), ("kqf", float("inf")), ("unexpected", 0)):
            data = copy.deepcopy(original)
            data["powerfactory"]["rms_zip_model"]["type_attributes"][field] = value
            invalid.append(data)
        with tempfile.TemporaryDirectory() as folder, patch.object(agent, "_get_application") as connect:
            path = Path(folder) / "loads.json"
            for index, data in enumerate(invalid):
                with self.subTest(case=index):
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with patch.object(agent, "_evemtbench_load_database_file", str(path)):
                        result = agent.create_evemtbench_component("load", dict(
                            voltage_kv=20., load_name="Load", bus_name="Bus",
                            type_name="RMS", load_model="zip_rms"))
                    self.assertFalse(result["success"])
                    self.assertIn("rms_zip_model", result["message"])
            connect.assert_not_called()

    def test_current_status_describes_tested_cases_without_widening_scope(self):
        agent = agent_module.DIgSILENTAgent
        listing = agent.list_evemtbench_components("load")
        config = listing["powerfactory"]["rms_zip_model"]
        for record in ("FT-37", "FT-38"):
            self.assertIn(record, config["validation"])
        self.assertIn("six sampled ZIP cases", config["validation"])
        self.assertIn("seeds 0 (inductive) and 4 (capacitive)", config["validation"])
        for limitation in ("full sampled domain", "transient recovery", "nonzero time-constant",
                           "other voltage/frequency", "unbalanced RMS", "EMT", "run_rms_simulation"):
            self.assertIn(limitation, config["limitations"])
        self.assertEqual(config["voltage_kv"], 20.)
        self.assertEqual(config["grid_frequency_hz"], 50.)
        self.assertEqual(listing["creation_parameters"]["load_model"]["default"], "constant_power")
        _, plan = agent._evemtbench_load_plan(20., "Load", 4, "zip_rms")
        status = " ".join(plan["limitations"])
        self.assertIn("FT-37", status)
        self.assertIn("FT-38", status)
        self.assertIn("not the full sampled domain", status)
        self.assertIn("FT-36; no simulation was run on that load", status)
        self.assertIn("server run_rms_simulation", status)

    def test_status_refresh_preserves_values_and_legacy_plans_but_requires_fresh_rms_token(self):
        agent = agent_module.DIgSILENTAgent
        database = copy.deepcopy(agent._load_evemtbench_load_database())
        config = database["powerfactory"]["rms_zip_model"]
        config["validation"] = "Earlier evidence status"
        config["limitations"] = "Earlier evidence limitations"
        grid, bus, app = self.network()
        options = dict(load_model="zip_rms", type_name="RMS")
        with patch.object(agent, "_load_evemtbench_load_database", return_value=database):
            previous = self.call(app, **options)
            legacy = {mode: agent._evemtbench_load_plan(20., "Load", 4, mode)[1]
                      for mode in ("constant_power", "zip")}
        fresh = self.call(app, **options)
        for field in ("powerfactory_attributes", "zip_coefficients", "type_attributes", "derived_type_attributes"):
            self.assertEqual(previous["item"][field], fresh["item"][field])
        for mode, previous_plan in legacy.items():
            self.assertEqual(previous_plan, agent._evemtbench_load_plan(20., "Load", 4, mode)[1])
        rejected = self.call(app, confirmation=previous["confirmation_required"], **options)
        self.assertFalse(rejected["success"])
        self.assertIn("confirmation must exactly match", rejected["message"])
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])
        created = self.call(app, confirmation=fresh["confirmation_required"], **options)
        self.assertTrue(created["success"], created)

    def network(self, voltage=20., frequency=50.):
        grid, bus, app = EvEMTBenchLoadTest.network(self, voltage)
        grid.SetAttribute("frnom", frequency)
        return grid, bus, app

    def test_rms_plan_keeps_seeded_power_and_zip_coefficients(self):
        agent = agent_module.DIgSILENTAgent
        for seed in range(100):
            _, default = agent._evemtbench_load_plan(20., "Load", seed)
            _, zip_lf = agent._evemtbench_load_plan(20., "Load", seed, "zip")
            _, rms = agent._evemtbench_load_plan(20., "Load", seed, "zip_rms")
            self.assertEqual(rms["powerfactory_attributes"], default["powerfactory_attributes"])
            self.assertEqual(rms["zip_coefficients"], zip_lf["zip_coefficients"])
            self.assertEqual(rms["derived_type_attributes"], zip_lf["derived_type_attributes"])
            self.assertEqual(rms["type_attributes"]["loddy"], 100)
            self.assertEqual(rms["type_attributes"]["i_nln"], 1)
            self.assertEqual(rms, agent._evemtbench_load_plan(20., "Load", seed, "zip_rms")[1])

    def test_rms_preview_and_creation_verify_all_settings(self):
        grid, bus, app = self.network()
        options = dict(load_model="zip_rms", type_name="RMS ZIP", out_of_service=True)
        preview = self.call(app, **options)
        self.assertTrue(preview["success"], preview)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["item"]["resolved_grid_frequency_hz"], 50.)
        self.assertEqual(grid["ElmLod"], [])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])
        result = self.call(app, confirmation=preview["confirmation_required"], **options)
        self.assertTrue(result["success"], result)
        typ = app.equipment_folder["IntPrjfolder"][0]["TypLod"][0]
        for key, value in preview["item"]["type_attributes"].items():
            self.assertAlmostEqual(typ.GetAttribute(key), value)
            self.assertAlmostEqual(result["retained_type_attributes"][key], value)
        self.assertIs(grid["ElmLod"][0].GetAttribute("typ_id"), typ)
        self.assertEqual(grid["ElmLod"][0].GetAttribute("outserv"), 1)
        self.assertEqual(grid.GetAttribute("frnom"), 50.)

    def test_legacy_models_do_not_write_rms_settings_or_require_50hz(self):
        for mode in ("constant_power", "zip"):
            with self.subTest(mode=mode):
                grid, bus, app = self.network(frequency=60.)
                options = dict(load_model=mode, type_name="ZIP" if mode == "zip" else "")
                preview = self.call(app, **options)
                self.assertTrue(preview["success"], preview)
                self.assertNotIn("rms_configuration", preview["item"])
                self.assertNotIn("resolved_grid_frequency_hz", preview["item"])
                for key in ("loddy", "i_nln", "t1", "tpf", "tqf", "tpu", "tqu", "kpf", "kqf"):
                    self.assertNotIn(key, preview["item"].get("type_attributes", {}))
                result = self.call(app, confirmation=preview["confirmation_required"], **options)
                self.assertTrue(result["success"], result)
                self.assertEqual(grid.GetAttribute("frnom"), 60.)

    def test_wrong_voltage_or_missing_type_fails_before_connection(self):
        agent = agent_module.DIgSILENTAgent
        with patch.object(agent, "_get_application") as connect:
            for voltage, typ in ((110., "RMS"), (345., "RMS"), (20., ""), (20., "x" * 41)):
                with self.subTest(voltage=voltage, typ=typ):
                    result = agent.create_evemtbench_component("load", dict(
                        voltage_kv=voltage, load_name="Load", bus_name="Bus",
                        load_model="zip_rms", type_name=typ))
                    self.assertFalse(result["success"])
            connect.assert_not_called()

    def test_non50_or_invalid_grid_frequency_cannot_create_objects(self):
        for frequency in (60., 0., float("nan"), float("inf"), None, "invalid", object()):
            with self.subTest(frequency=frequency):
                grid, bus, app = self.network(frequency=frequency)
                result = self.call(app, load_model="zip_rms", type_name="RMS")
                self.assertFalse(result["success"], result)
                self.assertIn("requires a 50 Hz destination grid", result["message"])
                self.assertEqual(grid["ElmLod"], [])
                self.assertEqual(app.equipment_folder["IntPrjfolder"], [])

    def test_changed_mode_or_grid_frequency_cannot_reuse_confirmation(self):
        for initial, changed in (("zip", "zip_rms"), ("zip_rms", "zip")):
            grid, bus, app = self.network()
            preview = self.call(app, load_model=initial, type_name="ZIP")
            result = self.call(app, load_model=changed, type_name="ZIP",
                               confirmation=preview["confirmation_required"])
            self.assertFalse(result["success"])
            self.assertIn("confirmation must exactly match", result["message"])
            self.assertEqual(grid["ElmLod"], [])
        grid, bus, app = self.network()
        preview = self.call(app, load_model="zip_rms", type_name="RMS")
        grid.SetAttribute("frnom", 60.)
        result = self.call(app, load_model="zip_rms", type_name="RMS",
                           confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertEqual(app.equipment_folder["IntPrjfolder"], [])

    def test_changed_rms_settings_require_fresh_confirmation(self):
        agent = agent_module.DIgSILENTAgent
        grid, bus, app = self.network()
        preview = self.call(app, load_model="zip_rms", type_name="RMS")
        database = copy.deepcopy(agent._load_evemtbench_load_database())
        database["powerfactory"]["rms_zip_model"]["type_attributes"]["tpu"] = .1
        with patch.object(agent, "_load_evemtbench_load_database", return_value=database):
            result = self.call(app, load_model="zip_rms", type_name="RMS",
                               confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertIn("confirmation must exactly match", result["message"])
        self.assertEqual(grid["ElmLod"], [])

    def test_rms_readback_failure_rolls_back_new_type_and_connections(self):
        for rejected in ("loddy", "i_nln", "plini"):
            with self.subTest(rejected=rejected):
                grid, bus, app = self.network()
                (grid if rejected == "plini" else app.equipment_folder).reject_attribute = rejected
                preview = self.call(app, load_model="zip_rms", type_name="RMS")
                result = self.call(app, load_model="zip_rms", type_name="RMS",
                                   confirmation=preview["confirmation_required"])
                self.assertFalse(result["success"], result)
                self.assertTrue(result["rolled_back"], result)
                self.assertEqual(app.equipment_folder["IntPrjfolder"], [])
                self.assertEqual(grid["ElmLod"], [])
                self.assertEqual(bus["StaCubic"], [])

    def test_partial_rms_load_cleanup_preserves_referenced_type(self):
        grid, bus, app = self.network()
        grid.reject_attribute = "plini"
        preview = self.call(app, load_model="zip_rms", type_name="RMS")
        create = FakeObject.CreateObject
        def cannot_delete(parent, cls, name):
            obj = create(parent, cls, name)
            if cls == "ElmLod":
                obj.delete_fails = True
            return obj
        with patch.object(FakeObject, "CreateObject", cannot_delete):
            result = self.call(app, load_model="zip_rms", type_name="RMS",
                               confirmation=preview["confirmation_required"])
        self.assertFalse(result["success"])
        self.assertFalse(result["rolled_back"])
        self.assertTrue(result["type_created"])
        self.assertIn("remaining_load", result)
        self.assertEqual(len(app.equipment_folder["IntPrjfolder"][0]["TypLod"]), 1)

    def test_discovery_advertises_restricted_rms_without_changing_defaults(self):
        listing = agent_module.DIgSILENTAgent.list_evemtbench_components("load")
        self.assertEqual(listing["creation_parameters"]["load_model"]["default"], "constant_power")
        self.assertEqual(listing["powerfactory"]["supported_load_models"], ["constant_power", "zip", "zip_rms"])
        self.assertEqual(listing["powerfactory"]["rms_zip_model"]["grid_frequency_hz"], 50.)


if __name__ == "__main__":
    unittest.main()
