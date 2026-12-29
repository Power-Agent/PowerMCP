"""Offline checks of YNd5, Yzn5, seeded Table 10 to 12 sampling and saturation for all classes."""

import itertools
import math
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
import test_transformer_type_library as fixtures
import test_transformer_yzn_creator as yzn_fixtures


PLAN = DIgSILENTAgent._evemtbench_transformer_plan
T_20KV_MVA = (.16, .25, .4, .63, 1., 1.6)
T_110KV_MVA = (20., 25., 31.5, 40., 50., 63., 80.)
T_345KV_MVA = (100., 160., 200., 250., 300., 400., 500., 600., 800.)
T_380KV_MVA = (100., 160., 200., 250., 300., 400., 500.)
# Generator rating, transformer ratings of the same LV band and LV level in kV.
T_BLOCK_BANDS = (
    (40., (20., 25., 31.5, 40.), 6.3), (200., (50., 63., 80., 100., 160., 200.), 10.5),
    (800., (250., 300., 400., 500., 600., 800.), 21.), (1200., (1000., 1200.), 27.),
)
T_NAMEPLATE = ("short_circuit_voltage_pct", "winding_losses_kw", "no_load_losses_kw", "no_load_current_pct")


def configurations():
    """
    List every transformer configuration of the extension with its expected Table 10 row.

    Outputs:
        - list: Tuples of plan arguments, keyword arguments, limb count, R0/R1 interval,
          X0/X1 interval and magnetising ratio interval.
    """
    l_rows = []
    t_fixed = (100., 100.)
    for f_mva in T_20KV_MVA:
        l_rows.append((("20/0.4", f_mva, "Dyn", 5), {}, 3, (1.2, 1.8), (.95, 1.), t_fixed))
    for f_mva in (.16, .25):
        l_rows.append((("20/0.4", f_mva, "Yzn", 5), {}, 3, (.45, .54), (.07, .11), (3., 10.)))
    for i_clock in (5, 11):
        for s_class, f_mva in [("110/20", f_mva) for f_mva in T_110KV_MVA] + [("110/11", 20.)]:
            for i_limbs, t_r0, t_x0 in ((3, (1.5, 2.8), (.85, 1.)), (5, (1.05, 1.1), (.95, 1.05))):
                l_rows.append(((s_class, f_mva, "YNd", i_clock), dict(limb_count=i_limbs),
                               i_limbs, t_r0, t_x0, t_fixed))
        for f_mva in T_345KV_MVA:
            i_limbs, t_r0, t_x0 = (3, (1.8, 2.), (.85, .95)) if f_mva <= 350 else (5, (1., 1.1), (.95, 1.05))
            l_rows.append((("345/25", f_mva, "YNd", i_clock), {}, i_limbs, t_r0, t_x0, t_fixed))
        for (f_generator, t_mva, _), f_hv in itertools.product(T_BLOCK_BANDS, (110., 345.)):
            for f_mva in t_mva:
                if f_mva < 40:
                    i_limbs, t_r0, t_x0 = 3, (1., 3.), (.85, 1.)
                elif f_mva <= 200:
                    i_limbs = 3
                    t_r0, t_x0 = ((1.5, 2.8), (.85, 1.)) if f_hv == 110. else ((1.8, 2.), (.85, .95))
                else:
                    i_limbs, t_r0, t_x0 = 5, (1., 1.1), (.95, 1.05)
                l_rows.append((("Block", f_mva, "YNd", i_clock),
                               dict(generator_rated_power_mva=f_generator, high_voltage_kv=f_hv),
                               i_limbs, t_r0, t_x0, t_fixed))
    for f_mva in T_380KV_MVA:
        for i_limbs, b_delta, t_x0, t_shunt in (
            (3, True, (1.8, 3.), (1., 2.4)), (3, False, (5., 10.), (3., 10.)),
            (5, True, (2., 5.), (1., 2.4)), (5, False, (10., 100.), (10., 100.)),
        ):
            l_rows.append((("380/110", f_mva, "YNyn", 0), dict(limb_count=i_limbs, delta_sampling_branch=b_delta),
                           i_limbs, (.95, 1.05), t_x0, t_shunt))
    return l_rows


def plan(t_point, i_seed=42, f_hz=50., **d_options):
    """
    Build one offline plan.

    Inputs:
        - t_point (tuple): Voltage class, rating in MVA, vector group and clock number.
        - i_seed (int), f_hz (float): Request seed and nominal frequency.
        - d_options (dict): Further plan arguments.

    Outputs:
        - dict: Resolved transformer item.
    """
    s_class, f_mva, s_group, i_clock = t_point
    return PLAN(s_class, f_mva, f_hz, s_group, i_clock, "Type", i_seed, **d_options)


class Table10Table12ExtensionTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = yzn_fixtures.YznCreatorTest.setUp

    def check_item(self, d_item, t_row, b_sampled):
        """
        Check the zero-sequence data of one plan against hand-written Table 10 values.

        Inputs:
            - d_item (dict): Resolved transformer item.
            - t_row (tuple): One entry of configurations().
            - b_sampled (bool): True for table10_sampled and false for table10_midpoint.
        """
        t_point, _, i_limbs, t_r0, t_x0, t_shunt = t_row
        d_zero, d_params = d_item["zero_sequence"], d_item["parameters"]
        d_type = d_zero["type_attributes"]
        for f_value, (f_low, f_high) in ((d_zero["r0_r1_ratio"], t_r0), (d_zero["x0_x1_ratio"], t_x0),
                                         (d_type["zx0hl_n"], t_shunt)):
            if b_sampled:
                self.assertTrue(f_low <= f_value <= f_high, (f_value, f_low, f_high))
            else:
                self.assertAlmostEqual(f_value, (f_low + f_high) / 2, places=10)
        f_r1_pu = d_params["winding_losses_kw"] / (1000 * d_params["rated_power_mva"])
        f_x1_pu = math.sqrt((d_params["short_circuit_voltage_pct"] / 100) ** 2 - f_r1_pu ** 2)
        self.assertAlmostEqual(d_type["r0pu"], d_zero["r0_r1_ratio"] * f_r1_pu, places=12)
        self.assertAlmostEqual(d_type["x0pu"], d_zero["x0_x1_ratio"] * f_x1_pu, places=12)
        f_hv_share = .9 if t_point[2] in ("YNyn", "Yzn") else .5
        self.assertEqual((d_type["iLimb"], d_type["iIntDelta"], d_type["rtox0_n"], d_type["itrdr0"], d_type["itrdl0"]),
                         (i_limbs, 0, 0., f_hv_share, f_hv_share))
        d_ground = {
            "Dyn": dict(neutConfig=0, cgnd_l=0, re0tr_l=0., xe0tr_l=0.),
            "YNd": dict(neutConfig=0, cgnd_h=0, re0tr_h=0., xe0tr_h=0.),
            "YNyn": dict(neutConfig=0, cgnd_h=0, re0tr_h=0., xe0tr_h=0., cgnd_l=0, re0tr_l=0., xe0tr_l=0.),
            "Yzn": dict(neutConfig=0, cgnd_h=1, re0tr_h=0., xe0tr_h=0., cgnd_l=0, re0tr_l=0., xe0tr_l=0., nntap=0),
        }[t_point[2]]
        self.assertEqual(d_zero["element_attributes"], d_ground)
        self.assertEqual(d_item["powerfactory_attributes"]["nt2ag"], t_point[3])

    def test_midpoint_and_sampled_values_for_every_configuration(self):
        l_rows = configurations()
        self.assertEqual(len(l_rows), 158)
        for t_row, f_hz in itertools.product(l_rows, (50., 60.)):
            t_point, d_selectors = t_row[:2]
            with self.subTest(point=t_point, selectors=d_selectors, hz=f_hz):
                d_midpoint = plan(t_point, f_hz=f_hz, zero_sequence_model="table10_midpoint",
                                  saturation_model="table12_polynomial", **d_selectors)
                self.check_item(d_midpoint, t_row, False)
                for i_seed in (0, 7, 42):
                    d_item = plan(t_point, i_seed, f_hz, zero_sequence_model="table10_sampled",
                                  saturation_model="table12_polynomial", **d_selectors)
                    self.check_item(d_item, t_row, True)
                    d_params, d_sat = d_item["parameters"], d_item["saturation"]
                    d_type = d_sat["type_attributes"]
                    self.assertTrue(1.2 <= d_type["psi0"] <= 1.25)
                    f_factor = d_type["xmair"] / (d_params["short_circuit_voltage_pct"] / 100)
                    self.assertTrue(1 - 1e-12 <= f_factor <= 2 + 1e-12, f_factor)
                    self.assertEqual((d_type["itrmt"], d_type["ksat"], d_type["itrldf"], d_type["iHyster"]),
                                     (2, 15, 0, 0))
                    f_iron_pu = d_params["no_load_losses_kw"] / (1000 * d_params["rated_power_mva"])
                    f_reactive_pu = math.sqrt((d_params["no_load_current_pct"] / 100) ** 2 - f_iron_pu ** 2)
                    self.assertAlmostEqual(d_sat["derived_type_attributes"]["gm1"], f_iron_pu, places=12)
                    self.assertAlmostEqual(d_sat["derived_type_attributes"]["xmlin"] * f_reactive_pu, 1., places=10)

    def test_streams_are_separate_and_reproducible(self):
        for t_row in configurations():
            t_point, d_selectors = t_row[:2]
            b_block = t_point[0] == "Block"
            with self.subTest(point=t_point, selectors=d_selectors):
                d_zero_only = plan(t_point, 7, zero_sequence_model="table10_sampled", **d_selectors)
                d_both = plan(t_point, 7, zero_sequence_model="table10_sampled",
                              saturation_model="table12_polynomial", **d_selectors)
                self.assertEqual(d_zero_only, {k: v for k, v in d_both.items() if k != "saturation"})
                self.assertEqual(d_both, plan(t_point, 7, zero_sequence_model="table10_sampled",
                                              saturation_model="table12_polynomial", **d_selectors))
                if not b_block:
                    d_base = plan(t_point, 7)
                    self.assertEqual(d_zero_only["parameters"], d_base["parameters"])
                    self.assertEqual(d_zero_only["powerfactory_attributes"], d_base["powerfactory_attributes"])
        # These literals fail if the seed derivation, draw order or rounding changes.
        d_item = plan(("110/20", 40., "YNd", 5), 7, zero_sequence_model="table10_sampled",
                      saturation_model="table12_polynomial", limb_count=3)
        self.assertEqual(
            (d_item["zero_sequence"]["r0_r1_ratio"], d_item["zero_sequence"]["x0_x1_ratio"],
             d_item["saturation"]["type_attributes"]["psi0"], d_item["saturation"]["xmair_factor_of_uk"]),
            (1.795895, .881709, 1.216046, 1.668566))

    def test_samples_fill_the_published_intervals(self):
        t_point = ("Block", 1200., "YNd", 5)
        d_selectors = dict(generator_rated_power_mva=1000., high_voltage_kv=345.)
        l_items = [plan(t_point, i_seed, zero_sequence_model="table10_sampled",
                        saturation_model="table12_polynomial", **d_selectors) for i_seed in range(400)]
        for s_label, l_values, f_low, f_high in (
            ("uk", [d["parameters"]["short_circuit_voltage_pct"] for d in l_items], 16., 20.),
            ("copper", [d["parameters"]["winding_losses_kw"] for d in l_items], 1680., 2640.),
            ("iron", [d["parameters"]["no_load_losses_kw"] for d in l_items], 480., 720.),
            ("current", [d["parameters"]["no_load_current_pct"] for d in l_items], .14, .22),
            ("r0", [d["zero_sequence"]["r0_r1_ratio"] for d in l_items], 1., 1.1),
            ("x0", [d["zero_sequence"]["x0_x1_ratio"] for d in l_items], .95, 1.05),
            ("psi0", [d["saturation"]["type_attributes"]["psi0"] for d in l_items], 1.2, 1.25),
            ("xmair", [d["saturation"]["xmair_factor_of_uk"] for d in l_items], 1., 2.),
        ):
            with self.subTest(quantity=s_label):
                f_span = f_high - f_low
                self.assertTrue(f_low <= min(l_values) < f_low + .05 * f_span)
                self.assertTrue(f_high - .05 * f_span < max(l_values) <= f_high)
                self.assertAlmostEqual((sum(l_values) / len(l_values) - f_low) / f_span, .5, delta=.06)

    def test_block_intervals_match_main_classes_and_fixed_midpoints(self):
        d_database = DIgSILENTAgent._load_evemtbench_database()
        d_block = d_database["restricted_block_creation"]
        d_fixed = {d["rated_power_mva"]: d for d in d_block["ratings"]}
        d_sampled = {d["rated_power_mva"]: d for d in d_block["sampled_ratings"]}
        self.assertEqual(d_fixed.keys(), d_sampled.keys())
        self.assertEqual(len(d_sampled), 18)
        for f_mva, d_rating in d_sampled.items():
            for s_field in T_NAMEPLATE:
                d_range = d_rating[s_field]
                f_middle = d_range["value"] if "value" in d_range else (d_range["min"] + d_range["max"]) / 2
                self.assertAlmostEqual(f_middle, d_fixed[f_mva][s_field]["value"], places=9, msg=(f_mva, s_field))
        i_compared = 0
        for s_class in ("110/20", "345/25"):
            for d_rating in d_database["classes"][s_class]["ratings"]:
                for s_field in T_NAMEPLATE:
                    self.assertEqual(d_rating[s_field], d_sampled[d_rating["rated_power_mva"]][s_field])
                i_compared += 1
        self.assertEqual(i_compared, 16)

    def test_ynd5_differs_from_ynd11_only_by_clock(self):
        for t_row in configurations():
            t_point, d_selectors = t_row[:2]
            if t_point[2] != "YNd" or t_point[3] != 5:
                continue
            for s_model in ("table10_midpoint", "table10_sampled"):
                with self.subTest(point=t_point, selectors=d_selectors, model=s_model):
                    d_options = dict(zero_sequence_model=s_model, saturation_model="table12_polynomial", **d_selectors)
                    d_five, d_eleven = plan(t_point, **d_options), plan(t_point[:3] + (11,), **d_options)
                    self.assertEqual((d_five.pop("clock_number"), d_eleven.pop("clock_number")), (5, 11))
                    self.assertEqual((d_five["powerfactory_attributes"].pop("nt2ag"),
                                      d_eleven["powerfactory_attributes"].pop("nt2ag")), (5, 11))
                    self.assertEqual(d_five, d_eleven)

    def test_configurations_name_their_own_evidence(self):
        for t_point, d_options, b_extension in (
            (("110/20", 40., "YNd", 11), dict(limb_count=3), False),
            (("110/20", 40., "YNd", 5), dict(limb_count=3), True),
            (("110/20", 40., "YNd", 11), dict(limb_count=3, saturation_model="table12_polynomial"), True),
            (("20/0.4", .16, "Dyn", 5), {}, False),
            (("20/0.4", .16, "Yzn", 5), {}, True),
        ):
            with self.subTest(point=t_point, options=d_options):
                s_text = str(plan(t_point, zero_sequence_model="table10_midpoint", **d_options))
                self.assertEqual(("FT-65" in s_text, "FT-64" in s_text), (b_extension, not b_extension))
                self.assertNotIn("pending", s_text)
        s_text = str(plan(("110/20", 40., "YNd", 11), limb_count=3, zero_sequence_model="table10_sampled"))
        self.assertIn("FT-65", s_text)
        self.assertNotIn("FT-64", s_text)
        s_text = str(plan(("Block", 50., "YNd", 5), zero_sequence_model="table10_midpoint",
                          generator_rated_power_mva=100., high_voltage_kv=110.))
        self.assertIn("FT-65", s_text)
        self.assertNotIn("FT-64", s_text)
        self.assertNotIn("FT-46", s_text)

    def test_explicit_saturation_point(self):
        d_options = dict(zero_sequence_model="table10_midpoint", saturation_model="table12_polynomial", limb_count=5)
        for f_psi0_pu, f_factor in ((1.2, 1), (1.25, 2), (1.2125, 1.5)):
            d_item = plan(("110/20", 40., "YNd", 11), saturation_psi0_pu=f_psi0_pu,
                          saturation_xmair_factor_of_uk=f_factor, **d_options)
            d_type = d_item["saturation"]["type_attributes"]
            self.assertEqual(d_type["psi0"], f_psi0_pu)
            self.assertAlmostEqual(d_type["xmair"], f_factor * d_item["parameters"]["short_circuit_voltage_pct"] / 100)

    def test_rejections_before_connection(self):
        d_common = dict(voltage_class="110/20", rated_power_mva=40., clock_number=5, limb_count=3, out_of_service=True,
                        zero_sequence_model="table10_sampled", saturation_model="table12_polynomial")
        d_block = dict(voltage_class="Block", rated_power_mva=50., generator_rated_power_mva=100.,
                       high_voltage_kv=110., limb_count=None)
        t_cases = (
            (dict(out_of_service=False), "out_of_service=True"),
            (dict(out_of_service=False, saturation_model="unchanged"), "out_of_service=True"),
            (dict(zero_sequence_model="unchanged", limb_count=None), "requires zero_sequence_model"),
            (dict(zero_sequence_model="ynd11_equivalent", limb_count=None, r0_r1_ratio=2.15, x0_x1_ratio=.925),
             "requires zero_sequence_model"),
            (dict(r0_r1_ratio=2.), "manual ratios"), (dict(limb_count=None), "limb_count"),
            (dict(limb_count=4), "limb_count"), (dict(limb_count=True), "limb_count"),
            (dict(clock_number=1), "advertised"), (dict(clock_number=0, vector_group="YNyn"), "advertised"),
            (dict(delta_sampling_branch=True), "delta_sampling_branch"),
            (dict(zero_sequence_model="table10_midpoint", seed=7), "seed=42"),
            (dict(nominal_frequency_hz=55.), "50 or 60"),
            (dict(saturation_psi0_pu=1.2), "both saturation inputs or neither"),
            (dict(saturation_xmair_factor_of_uk=1), "both saturation inputs or neither"),
            (dict(saturation_psi0_pu=1.19, saturation_xmair_factor_of_uk=1), "saturation_psi0_pu"),
            (dict(saturation_psi0_pu=1.26, saturation_xmair_factor_of_uk=1), "saturation_psi0_pu"),
            (dict(saturation_psi0_pu=1.2, saturation_xmair_factor_of_uk=2.01), "saturation_xmair_factor_of_uk"),
            (dict(saturation_psi0_pu=1.2, saturation_xmair_factor_of_uk=.99), "saturation_xmair_factor_of_uk"),
            (dict(saturation_psi0_pu=1.2, saturation_xmair_factor_of_uk=True), "saturation_xmair_factor_of_uk"),
            (dict(saturation_psi0_pu=float("nan"), saturation_xmair_factor_of_uk=1), "saturation_psi0_pu"),
            (dict(saturation_psi0_pu="1.2", saturation_xmair_factor_of_uk=1), "saturation_psi0_pu"),
            (dict(voltage_class="20/0.4", rated_power_mva=.4, vector_group="Yzn", limb_count=None), "vector_group"),
            (dict(voltage_class="20/0.4", rated_power_mva=.16, vector_group="Yzn"), "Do not supply limb_count"),
            (d_block | dict(limb_count=3), "Do not supply limb_count"),
            (d_block | dict(generator_rated_power_mva=40.), "same generator voltage band"),
            (d_block | dict(zero_sequence_model="table10_midpoint", clock_number=11, saturation_model="unchanged"),
             "Use block_ynd11_equivalent"),
            (d_block | dict(zero_sequence_model="unchanged", saturation_model="unchanged"), "YNd11"),
        )
        with patch.object(DIgSILENTAgent, "_get_application") as o_connect:
            for d_changes, s_text in t_cases:
                with self.subTest(changes=d_changes):
                    d_result = self.direct(**(d_common | d_changes))
                    self.assertFalse(d_result["success"], d_result)
                    self.assertIn(s_text, d_result["message"])
            o_connect.assert_not_called()

    def test_write_and_readback_for_every_connection(self):
        d_block = dict(voltage_class="Block", rated_power_mva=50., vector_group="YNd",
                       generator_rated_power_mva=100., high_voltage_kv=345.)
        for f_hv, f_lv, d_options in (
            (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.4, vector_group="Dyn", clock_number=5)),
            (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.25, vector_group="Yzn", clock_number=5)),
            (110., 20., dict(voltage_class="110/20", rated_power_mva=20., vector_group="YNd", clock_number=5,
                             limb_count=3)),
            (110., 20., dict(voltage_class="110/20", rated_power_mva=20., vector_group="YNd", clock_number=11,
                             limb_count=5)),
            (345., 10.5, d_block | dict(clock_number=5)), (345., 10.5, d_block | dict(clock_number=11)),
            (380., 110., dict(voltage_class="380/110", rated_power_mva=100., vector_group="YNyn", clock_number=0,
                              limb_count=5, delta_sampling_branch=False)),
        ):
            for s_model, s_saturation in itertools.product(
                    ("table10_midpoint", "table10_sampled"), ("unchanged", "table12_polynomial")):
                if s_model == "table10_midpoint" and s_saturation == "unchanged" and (
                        d_options["rated_power_mva"] == .4 or d_options == d_block | dict(clock_number=11)):
                    continue
                with self.subTest(options=d_options, model=s_model, saturation=s_saturation):
                    o_folder, d_grid, _, _, o_app = self.network(f_hv, f_lv)
                    d_request = dict(d_options, zero_sequence_model=s_model, saturation_model=s_saturation,
                                     out_of_service=True, seed=42)
                    d_preview = self.call(o_app, **d_request)
                    self.assertTrue(d_preview["success"], d_preview)
                    self.assertEqual(self.transformer_types(o_folder), [])
                    d_created = self.call(o_app, **d_request, confirmation=d_preview["confirmation_required"])
                    self.assertTrue(d_created["success"], d_created)
                    o_type = self.transformer_types(o_folder)[0]
                    d_expected = dict(d_preview["item"]["zero_sequence"]["type_attributes"])
                    d_expected.update(d_preview["item"].get("saturation", {}).get("type_attributes", {}))
                    self.assertEqual(d_expected["itrmt"], 2 if s_saturation != "unchanged" else 0)
                    d_expected["nt2ag"] = d_options["clock_number"]
                    for s_field, value in d_expected.items():
                        self.assertAlmostEqual(o_type.GetAttribute(s_field), value, msg=s_field)
                    self.assertEqual(d_grid["ElmTr2"][0].GetAttribute("outserv"), 1)
                    d_ground = d_preview["item"]["zero_sequence"]["element_attributes"]
                    d_element = d_created["retained_element_attributes"]
                    self.assertEqual({s_field: d_element[s_field] for s_field in d_ground}, d_ground)

    def test_token_binds_the_resolved_values(self):
        o_folder, _, _, _, o_app = self.network()
        d_request = dict(rated_power_mva=40., clock_number=5, limb_count=3, seed=7, out_of_service=True,
                         zero_sequence_model="table10_sampled", saturation_model="table12_polynomial")
        s_token = self.call(o_app, **d_request)["confirmation_required"]
        for d_change in (dict(seed=8), dict(clock_number=11), dict(limb_count=5), dict(saturation_model="unchanged"),
                         dict(saturation_psi0_pu=1.2, saturation_xmair_factor_of_uk=1)):
            with self.subTest(change=d_change):
                d_result = self.call(o_app, **(d_request | d_change), confirmation=s_token)
                self.assertFalse(d_result["success"], d_result)
                self.assertIn("confirmation must exactly match", d_result["message"])
        self.assertEqual(self.transformer_types(o_folder), [])

    def test_zero_sequence_change_during_saturation_write_rolls_back(self):
        o_folder, d_grid, _, _, o_app = self.network()
        d_request = dict(rated_power_mva=40., clock_number=5, limb_count=3, out_of_service=True,
                         zero_sequence_model="table10_midpoint", saturation_model="table12_polynomial")
        s_token = self.call(o_app, **d_request)["confirmation_required"]
        original = fixtures.FakeObject.__setattr__

        def disturb(o_self, s_name, value):
            """Overwrite the zero-sequence reactance when the air-core reactance is written."""
            original(o_self, s_name, value)
            if s_name == "xmair":
                original(o_self, "x0pu", .03)

        with patch.object(fixtures.FakeObject, "__setattr__", disturb):
            d_result = self.call(o_app, **d_request, confirmation=s_token)
        self.assertFalse(d_result["success"], d_result)
        self.assertIn("x0pu", d_result["message"])
        self.assertTrue(d_result["rolled_back"], d_result)
        self.assertEqual(self.transformer_types(o_folder), [])
        self.assertEqual(d_grid["ElmTr2"], [])

    def test_discovery_names_the_extension_evidence(self):
        d_listing = DIgSILENTAgent.list_evemtbench_components("transformer")
        d_extension = d_listing["table10_table12_extension"]
        self.assertEqual(d_extension["zero_sequence_models"], ["table10_midpoint", "table10_sampled"])
        self.assertEqual(d_extension["saturation_model"], "table12_polynomial")
        self.assertIn("FT-65", d_extension["validation"])
        self.assertIn("FT-68", d_extension["validation"])
        self.assertIn("under load", d_extension["limitations"])
        t_advertised = {(s_class, s_group, i_clock) for s_class, d_groups in d_extension["connections"].items()
                        for s_group, l_clocks in d_groups.items() for i_clock in l_clocks}
        self.assertEqual(t_advertised, {(t_row[0][0], *t_row[0][2:]) for t_row in configurations()})


if __name__ == "__main__":
    unittest.main()
