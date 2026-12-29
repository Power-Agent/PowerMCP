"""Offline checks of the saturation table that the author script writes (table12_author_table)."""

import itertools
import json
import math
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
from evidence_files import evidence_bytes
import test_table10_table12_extension as extension
import test_transformer_type_library as fixtures
import test_transformer_yzn_creator as yzn_fixtures


S_MODEL = "table12_author_table"
T_TABLE_FIELDS = ("satcur", "satflux", "iInterPol", "smoothfac")
L_FLUX_PU = [0., 1.11, 1.2, 1.225, 1.25, 1.275, 1.3, 1.325, 1.35, 1.375, 1.4, 1.425, 1.45, 1.475, 1.5]


def author_current(f_flux_pu, f_xmlin_pu, f_xmair_pu, f_psi0_pu):
    """
    Evaluate the polynomial in the form of the author script with ksat = 15.

    Inputs:
        - f_flux_pu (float): Peak flux in per unit.
        - f_xmlin_pu (float), f_xmair_pu (float): Linear and air-core reactance in per unit.
        - f_psi0_pu (float): Knee flux linkage in per unit.

    Outputs:
        - float: Peak magnetising current in per unit.

    Notes:
        - form (text): The logarithm and exponential follow the author script, so this is not a copy of the
          expression in the creator.
    """
    f_knee_pu = 16 / 15 * f_psi0_pu
    f_inner_pu = f_knee_pu * math.exp(-math.log((f_xmlin_pu / f_xmair_pu - 1) / 16) / 15)
    if f_flux_pu <= f_knee_pu:
        return f_flux_pu / f_xmlin_pu * (1 + (f_flux_pu / f_inner_pu) ** 15)
    return f_knee_pu / f_xmlin_pu * (1 + (f_knee_pu / f_inner_pu) ** 15) + (f_flux_pu - f_knee_pu) / f_xmair_pu


class SaturationAuthorTableTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)

    def setUp(self):
        yzn_fixtures.YznCreatorTest.setUp(self)
        d_type = dict(fixtures.DEFAULTS["TypTr2"], satcur=[], satflux=[], iInterPol=0, smoothfac=0.)
        o_patch = patch.dict(fixtures.DEFAULTS, {"TypTr2": d_type})
        o_patch.start()
        self.addCleanup(o_patch.stop)

    def assert_close(self, l_actual, l_expected, f_relative=1e-9):
        self.assertEqual(len(l_actual), len(l_expected))
        for f_actual, f_expected in zip(l_actual, l_expected):
            self.assertTrue(math.isclose(f_actual, f_expected, rel_tol=f_relative, abs_tol=1e-12),
                            (f_actual, f_expected))

    def test_table_matches_the_values_that_powerfactory_kept(self):
        d_recipe = DIgSILENTAgent._load_evemtbench_database()["saturation"]["author_table"]
        l_rows = json.loads(evidence_bytes("FT-60_local/results/table12_licence_stop.json"))["mapping_rows"]
        self.assertEqual(len(l_rows), 6)
        for d_row in l_rows:
            d_control = d_row["control"]
            d_native = {d["attribute"]: d.get("value") for d in d_row["metadata"]}
            with self.subTest(control=d_control["id"]):
                l_current, l_flux = DIgSILENTAgent._author_saturation_table(
                    d_recipe, d_control["xmlin_reference"], d_control["xmair"], d_control["psi0"], d_control["ksat"])
                self.assertEqual(l_flux, L_FLUX_PU)
                self.assert_close(l_current, d_native["satcur"])
                self.assert_close(l_flux, d_native["satflux"])
                self.assertEqual((d_native["iInterPol"], d_native["smoothfac"]),
                                 (d_recipe["interpolation_code"], d_recipe["smoothing_factor_pct"]))

    def test_every_configuration_and_table12_corner(self):
        i_tables = 0
        for t_row, f_psi0_pu, f_factor in itertools.product(
                extension.configurations(), (1.2, 1.25), (1., 2.)):
            t_point, d_selectors = t_row[:2]
            for s_zero, t_seeds in (("table10_midpoint", (42,)), ("table10_sampled", (0, 7))):
                for i_seed in t_seeds:
                    d_item = extension.plan(
                        t_point, i_seed, zero_sequence_model=s_zero, saturation_model=S_MODEL,
                        saturation_psi0_pu=f_psi0_pu, saturation_xmair_factor_of_uk=f_factor, **d_selectors)
                    d_params, d_type = d_item["parameters"], d_item["saturation"]["type_attributes"]
                    f_iron_pu = d_params["no_load_losses_kw"] / (1000 * d_params["rated_power_mva"])
                    f_xmlin_pu = 1 / math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_iron_pu ** 2)
                    f_xmair_pu = f_factor * d_params["short_circuit_voltage_pct"] / 100
                    l_expected = [0., 1.11 / f_xmlin_pu] + [
                        author_current(f_flux_pu, f_xmlin_pu, f_xmair_pu, f_psi0_pu) for f_flux_pu in L_FLUX_PU[2:]]
                    self.assert_close(d_type["satcur"], l_expected)
                    self.assertEqual(d_type["satflux"], L_FLUX_PU)
                    self.assertTrue(all(f_b > f_a for f_a, f_b in zip(d_type["satcur"], d_type["satcur"][1:])))
                    self.assertEqual({k: v for k, v in d_type.items() if k not in ("satcur", "satflux")},
                                     dict(itrmt=3, itrldf=0, iHyster=0, iIntDelta=0, iInterPol=1, smoothfac=10.))
                    i_tables += 1
        self.assertEqual(i_tables, 158 * 4 * 3)

    def test_same_draws_as_the_polynomial(self):
        for t_row, f_hz, i_seed in itertools.product(extension.configurations(), (50., 60.), (0, 42)):
            t_point, d_selectors = t_row[:2]
            d_options = dict(zero_sequence_model="table10_sampled", **d_selectors)
            d_table = extension.plan(t_point, i_seed, f_hz, saturation_model=S_MODEL, **d_options)
            d_polynomial = extension.plan(t_point, i_seed, f_hz, saturation_model="table12_polynomial", **d_options)
            d_new, d_old = d_table.pop("saturation"), d_polynomial.pop("saturation")
            self.assertEqual(d_table, d_polynomial)
            self.assertEqual(d_new["curve_parameters"],
                             {s_name: d_old["type_attributes"][s_name] for s_name in ("psi0", "ksat", "xmair")})
            for s_field in ("sampling", "xmair_factor_of_uk", "derived_type_attributes", "element_attributes"):
                self.assertEqual(d_new[s_field], d_old[s_field])
            self.assertNotIn("curve_parameters", d_old)

    def requests(self):
        """Return bus voltages and creation options for one transformer of every connection."""
        return (
            (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.4, vector_group="Dyn", clock_number=5)),
            (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.25, vector_group="Yzn", clock_number=5)),
            (110., 20., dict(voltage_class="110/20", rated_power_mva=20., vector_group="YNd", clock_number=11,
                             limb_count=3)),
            (380., 110., dict(voltage_class="380/110", rated_power_mva=100., vector_group="YNyn", clock_number=0,
                              limb_count=5, delta_sampling_branch=False)),
            (345., 10.5, dict(voltage_class="Block", rated_power_mva=50., vector_group="YNd", clock_number=5,
                              generator_rated_power_mva=100., high_voltage_kv=345.)),
        )

    def test_complete_table_is_committed_before_the_mode(self):
        original_set, original_attribute = fixtures.FakeObject.SetAttribute, fixtures.FakeObject.__setattr__
        original_commit = fixtures.FakeObject.WriteChangesToDb
        l_events = []

        def record_set(o_self, s_name, value):
            """Record table fields and the mode while they are written."""
            if o_self.class_name == "TypTr2" and s_name in T_TABLE_FIELDS + ("itrmt",):
                l_events.append((s_name, o_self.attributes["itrmt"]))
            original_set(o_self, s_name, value)

        def record_attribute(o_self, s_name, value):
            """Record writes that use the attribute syntax."""
            if s_name in T_TABLE_FIELDS + ("itrmt",):
                l_events.append((s_name, o_self.attributes["itrmt"]))
            original_attribute(o_self, s_name, value)

        def record_commit(o_self):
            """Record database writes of the type."""
            if o_self.class_name == "TypTr2":
                l_events.append(("commit", o_self.attributes["itrmt"]))
            return original_commit(o_self)

        for f_hv, f_lv, d_options in self.requests():
            for s_zero in ("table10_midpoint", "table10_sampled"):
                with self.subTest(options=d_options, zero=s_zero):
                    o_folder, d_grid, _, _, o_app = self.network(f_hv, f_lv)
                    d_request = dict(d_options, zero_sequence_model=s_zero, saturation_model=S_MODEL, seed=42,
                                     out_of_service=True)
                    d_preview = self.call(o_app, **d_request)
                    self.assertTrue(d_preview["success"], d_preview)
                    self.assertIn("table of the author script", d_preview["message"])
                    self.assertEqual(self.transformer_types(o_folder), [])
                    l_events.clear()
                    with patch.object(fixtures.FakeObject, "SetAttribute", record_set), \
                            patch.object(fixtures.FakeObject, "__setattr__", record_attribute), \
                            patch.object(fixtures.FakeObject, "WriteChangesToDb", record_commit):
                        d_created = self.call(o_app, **d_request, confirmation=d_preview["confirmation_required"])
                    self.assertTrue(d_created["success"], d_created)
                    self.assertEqual(l_events[-7:], [(s_name, 0) for s_name in T_TABLE_FIELDS]
                                     + [("commit", 0), ("itrmt", 0), ("commit", 3)])
                    d_expected = d_preview["item"]["saturation"]["type_attributes"]
                    o_type, = self.transformer_types(o_folder)
                    self.assertEqual({s_name: o_type.GetAttribute(s_name) for s_name in d_expected}, d_expected)
                    self.assertEqual(d_created["retained_saturation_attributes"], d_expected)
                    self.assertEqual(d_grid["ElmTr2"][0].GetAttribute("outserv"), 1)

    def test_changed_or_rejected_table_rolls_back(self):
        original_set, original_commit = fixtures.FakeObject.SetAttribute, fixtures.FakeObject.WriteChangesToDb

        def rejected_commit(o_self):
            """Refuse the database write once the table is filled."""
            original_commit(o_self)
            return 1 if o_self.class_name == "TypTr2" and o_self.attributes["satcur"] else 0

        def changed_set(s_field, change):
            """Return a write function that alters one table field."""
            return lambda o_self, s_name, value: original_set(
                o_self, s_name, change(value) if s_name == s_field else value)

        for s_label, d_patch, s_text in (
            ("one point missing", dict(SetAttribute=changed_set("satcur", lambda l: l[:-1])), "satcur"),
            ("one point changed", dict(SetAttribute=changed_set("satcur", lambda l: l[:1] + [l[1] * 1.0001] + l[2:])),
             "satcur"),
            ("flux not kept", dict(SetAttribute=changed_set("satflux", lambda l: [])), "satflux"),
            ("spline kept", dict(SetAttribute=changed_set("iInterPol", lambda i: 0)), "iInterPol"),
            ("smoothing changed", dict(SetAttribute=changed_set("smoothfac", lambda f: 0.)), "smoothfac"),
            ("commit refused", dict(WriteChangesToDb=rejected_commit), "table commit failed"),
        ):
            with self.subTest(case=s_label):
                o_folder, d_grid, _, _, o_app = self.network()
                d_request = dict(rated_power_mva=40., clock_number=5, limb_count=3, out_of_service=True,
                                 zero_sequence_model="table10_midpoint", saturation_model=S_MODEL)
                s_token = self.call(o_app, **d_request)["confirmation_required"]
                with patch.multiple(fixtures.FakeObject, **d_patch):
                    d_result = self.call(o_app, **d_request, confirmation=s_token)
                self.assertFalse(d_result["success"], d_result)
                self.assertIn(s_text, d_result["message"])
                self.assertTrue(d_result["rolled_back"], d_result)
                self.assertEqual(self.transformer_types(o_folder), [])
                self.assertEqual(d_grid["ElmTr2"], [])

    def test_rejections_before_connection(self):
        d_common = dict(voltage_class="110/20", rated_power_mva=40., clock_number=5, limb_count=3, out_of_service=True,
                        zero_sequence_model="table10_sampled", saturation_model=S_MODEL)
        with patch.object(DIgSILENTAgent, "_get_application") as o_connect:
            for d_changes, s_text in (
                (dict(out_of_service=False), "out_of_service=True"),
                (dict(zero_sequence_model="unchanged", limb_count=None), S_MODEL + " requires zero_sequence_model"),
                (dict(saturation_psi0_pu=1.2), "both saturation inputs or neither"),
                (dict(saturation_psi0_pu=1.26, saturation_xmair_factor_of_uk=1), "saturation_psi0_pu"),
                (dict(saturation_model="table12_table"), S_MODEL),
                (dict(saturation_model="unchanged", saturation_psi0_pu=1.2), S_MODEL),
            ):
                with self.subTest(changes=d_changes):
                    d_result = self.direct(**(d_common | d_changes))
                    self.assertFalse(d_result["success"], d_result)
                    self.assertIn(s_text, d_result["message"])
            o_connect.assert_not_called()

    def test_token_separates_table_and_polynomial(self):
        o_folder, _, _, _, o_app = self.network()
        d_request = dict(rated_power_mva=40., clock_number=5, limb_count=3, seed=7, out_of_service=True,
                         zero_sequence_model="table10_sampled")
        s_polynomial = self.call(o_app, **d_request, saturation_model="table12_polynomial")["confirmation_required"]
        d_result = self.call(o_app, **d_request, saturation_model=S_MODEL, confirmation=s_polynomial)
        self.assertFalse(d_result["success"], d_result)
        self.assertIn("confirmation must exactly match", d_result["message"])
        self.assertEqual(self.transformer_types(o_folder), [])

    def test_discovery_and_limitations_state_the_validation(self):
        d_table = DIgSILENTAgent.list_evemtbench_components("transformer")["saturation"]["author_table"]
        self.assertEqual(d_table["saturation_model"], S_MODEL)
        s_item = str(extension.plan(("110/20", 40., "YNd", 11), limb_count=3, saturation_model=S_MODEL,
                                    zero_sequence_model="table10_midpoint")["saturation"]["limitations"])
        for s_text in (d_table["validation"], s_item):
            self.assertIn("FT-67", s_text)
            self.assertIn("FT-68", s_text)
            self.assertNotIn("No EMT run", s_text)
        self.assertIn("Other faults have not been tested", s_item)
        self.assertNotIn("FT-65", s_item)


if __name__ == "__main__":
    unittest.main()
