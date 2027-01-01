"""Offline coverage of every new Table 10 and Block creator point."""

import hashlib
import itertools
import json
import math
import random
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
import test_transformer_type_library as fixtures
import test_transformer_saturation_creator as saturation_fixtures


BASELINE = (311, 1022, 'dbfa5b1bcf2ac231d1c8fb6c7c044636bb3ec2979a46a34b1ffa05cc90d16343')


class Table10MidpointTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = saturation_fixtures.SaturationCreatorTest.setUp

    def test_all_main_class_ratios_and_samples(self):
        points = []
        points.extend(("20/0.4", sn, "Dyn", 5, None, None, 1.5, .975, 3, 100.)
                      for sn in (.16, .25, .4, .63, 1., 1.6))
        for cls, sn in [("110/20", sn) for sn in (20., 25., 31.5, 40., 50., 63., 80.)] + [("110/11", 20.)]:
            points.append((cls, sn, "YNd", 11, 3, None, 2.15, .925, 3, 100.))
            points.append((cls, sn, "YNd", 11, 5, None, 1.075, 1., 5, 100.))
        for sn in (100., 160., 200., 250., 300., 400., 500., 600., 800.):
            rr, xr, limbs = (1.9, .9, 3) if sn <= 350 else (1.05, 1., 5)
            points.append(("345/25", sn, "YNd", 11, None, None, rr, xr, limbs, 100.))
        for sn in (100., 160., 200., 250., 300., 400., 500.):
            for limbs, branch, xr, mag in ((3, True, 2.4, 1.7), (3, False, 7.5, 6.5),
                                            (5, True, 3.5, 1.7), (5, False, 55., 55.)):
                points.append(("380/110", sn, "YNyn", 0, limbs, branch, 1., xr, limbs, mag))
        self.assertEqual(len(points) * 2, 118)
        for point, hz in itertools.product(points, (50., 60.)):
            cls, sn, group, clock, limbs, branch, rr, xr, resolved_limbs, mag = point
            with self.subTest(cls=cls, sn=sn, hz=hz, limbs=limbs, branch=branch):
                args = (cls, sn, hz, group, clock, "Type", 42)
                base = DIgSILENTAgent._evemtbench_transformer_plan(*args)
                item = DIgSILENTAgent._evemtbench_transformer_plan(
                    *args, zero_sequence_model="table10_midpoint", limb_count=limbs,
                    delta_sampling_branch=branch)
                self.assertEqual(item["parameters"], base["parameters"])
                self.assertEqual(item["powerfactory_attributes"], base["powerfactory_attributes"])
                self.assertGreater(item["parameters"]["no_load_losses_kw"], 0)
                zero = item["zero_sequence"]
                self.assertEqual((zero["r0_r1_ratio"], zero["x0_x1_ratio"]), (rr, xr))
                written, retained = zero["type_attributes"], zero["derived_type_attributes"]
                self.assertEqual((written["iLimb"], written["zx0hl_n"], written["iIntDelta"]),
                                 (resolved_limbs, mag, 0))
                if group == "YNyn":
                    self.assertEqual(written["itapch"], 0)
                else:
                    self.assertNotIn("itapch", written)
                self.assertNotIn("itapch", item["powerfactory_attributes"])
                self.assertEqual(written["rtox0_n"], 0.)
                p = item["parameters"]
                r1 = p["winding_losses_kw"] / (1000 * p["rated_power_mva"])
                x1 = math.sqrt((p["short_circuit_voltage_pct"] / 100) ** 2 - r1 ** 2)
                self.assertAlmostEqual(written["r0pu"], rr * r1, places=12)
                self.assertAlmostEqual(written["x0pu"], xr * x1, places=12)
                ground = {
                    "Dyn": dict(neutConfig=0, cgnd_l=0, re0tr_l=0., xe0tr_l=0.),
                    "YNd": dict(neutConfig=0, cgnd_h=0, re0tr_h=0., xe0tr_h=0.),
                    "YNyn": dict(neutConfig=0, cgnd_h=0, re0tr_h=0., xe0tr_h=0.,
                                 cgnd_l=0, re0tr_l=0., xe0tr_l=0.),
                }
                self.assertEqual(zero["element_attributes"], ground[group])
                hv, lv = (.9, .1) if group == "YNyn" else (.5, .5)
                self.assertEqual((written["itrdr0"], written["itrdl0"]), (hv, hv))
                self.assertEqual((retained["itrdr0_lv"], retained["itrdl0_lv"]), (lv, lv))

    def test_all_new_block_ratings_both_modes_and_band_edges(self):
        rows = (
            (20., 6.3, 11., 97.5, 15., .45), (25., 6.3, 11., 112.5, 17.5, .45),
            (31.5, 6.3, 11.5, 132.5, 21., .425), (50., 10.5, 14.4, 190., 32., .375),
            (63., 10.5, 14.5, 220., 38., .375), (80., 10.5, 15., 260., 45., .35),
            (100., 10.5, 15., 405., 50., .405), (160., 10.5, 15., 520., 80., .325),
            (250., 21., 16., 737.5, 125., .295), (300., 21., 17.5, 810., 150., .27),
            (400., 21., 18., 1000., 200., .25), (500., 21., 18., 1200., 250., .24),
            (600., 21., 18., 1440., 300., .24), (1000., 27., 18., 2000., 500., .2),
        )
        self.assertEqual(len(rows) * 8, 112)
        plan = DIgSILENTAgent._evemtbench_transformer_plan
        for row, hv, hz in itertools.product(rows, (110., 345.), (50., 60.)):
            sn, lv, uk, copper, iron, excitation = row
            with self.subTest(sn=sn, hv=hv, hz=hz):
                args = ("Block", sn, hz, "YNd", 11, "Type", 42)
                upper = {6.3: 40., 10.5: 200., 21.: 800., 27.: 1200.}[lv]
                kwargs = dict(generator_rated_power_mva=upper, high_voltage_kv=hv)
                base = plan(*args, **kwargs)
                self.assertNotIn("zero_sequence", base)
                p = base["parameters"]
                self.assertEqual(tuple(p[k] for k in ("low_voltage_kv", "short_circuit_voltage_pct",
                    "winding_losses_kw", "no_load_losses_kw", "no_load_current_pct")),
                    (lv, uk, copper, iron, excitation))
                if sn < 40:
                    rr, xr, limbs = 2., .925, 3
                elif sn <= 200:
                    rr, xr, limbs = (2.15, .925, 3) if hv == 110. else (1.9, .9, 3)
                else:
                    rr, xr, limbs = 1.05, 1., 5
                enabled = plan(*args, **kwargs, zero_sequence_model="block_ynd11_equivalent",
                               r0_r1_ratio=rr, x0_x1_ratio=xr)
                self.assertNotIn("itapch", base["powerfactory_attributes"])
                self.assertNotIn("itapch", enabled["powerfactory_attributes"])
                self.assertNotIn("itapch", enabled["zero_sequence"]["type_attributes"])
                self.assertEqual(base["parameters"], enabled["parameters"])
                self.assertEqual(enabled["zero_sequence"]["type_attributes"]["iLimb"], limbs)
                with self.assertRaises(RuntimeError):
                    plan(*args, **(kwargs | dict(generator_rated_power_mva=upper + .001)))
                lower = {6.3: 0., 10.5: 40., 21.: 200., 27.: 800.}[lv]
                with self.assertRaises(RuntimeError):
                    plan(*args, **(kwargs | dict(generator_rated_power_mva=lower)))
                plan(*args, **(kwargs | dict(generator_rated_power_mva=lower + .001)))

    def test_midpoint_mode_writes_the_values_of_the_earlier_modes(self):
        l_points = [(("20/0.4", .4, "Dyn", 5), {}, "dyn5_equivalent", 1.5, .975),
                    (("110/20", 20., "YNd", 11), dict(limb_count=3), "ynd11_equivalent", 2.15, .925),
                    (("110/20", 25., "YNd", 11), dict(limb_count=3), "ynd11_25_equivalent", 2.15, .925)]
        d_block = DIgSILENTAgent._load_evemtbench_database()["restricted_block_creation"]
        for d_rating, f_hv in itertools.product(d_block["ratings"], (110., 345.)):
            f_mva = float(d_rating["rated_power_mva"])
            t_ratios = ((2., .925) if f_mva < 40 else (1.05, 1.) if f_mva > 200
                        else (2.15, .925) if f_hv == 110. else (1.9, .9))
            l_points.append((("Block", f_mva, "YNd", 11), dict(generator_rated_power_mva=f_mva, high_voltage_kv=f_hv),
                             "block_ynd11_equivalent", *t_ratios))
        self.assertEqual(len(l_points), 39)
        for (t_point, d_options, s_mode, f_r0, f_x0), f_hz in itertools.product(l_points, (50., 60.)):
            with self.subTest(point=t_point, options=d_options, hz=f_hz):
                t_args = (*t_point[:2], f_hz, *t_point[2:], "Type", 42)
                d_new = DIgSILENTAgent._evemtbench_transformer_plan(
                    *t_args, zero_sequence_model="table10_midpoint", **d_options)
                d_old = DIgSILENTAgent._evemtbench_transformer_plan(
                    *t_args, zero_sequence_model=s_mode, r0_r1_ratio=f_r0, x0_x1_ratio=f_x0,
                    **{s: v for s, v in d_options.items() if s != "limb_count"})
                for s_part in ("parameters", "powerfactory_attributes"):
                    self.assertEqual(d_new[s_part], d_old[s_part])
                d_new, d_old = d_new["zero_sequence"], d_old["zero_sequence"]
                self.assertEqual(d_new["element_attributes"], d_old["element_attributes"])
                for s_part in ("type_attributes", "derived_type_attributes"):
                    if s_mode == "ynd11_equivalent":
                        # The oldest mode leaves the limb count, leakage split and magnetising settings unchecked.
                        self.assertEqual(d_new[s_part] | d_old[s_part], d_new[s_part])
                    else:
                        self.assertEqual(d_new[s_part], d_old[s_part])
                self.assertIn("FT-62" if t_point[0] == "Block" else "FT-60", d_new["limitations"][2])

    def test_rejections_before_connection_and_discovery(self):
        common = dict(zero_sequence_model="table10_midpoint", rated_power_mva=31.5, out_of_service=True, limb_count=3)
        cases = (
            (dict(r0_r1_ratio=2.15), "manual ratios"), (dict(x0_x1_ratio=.925), "manual ratios"),
            (dict(limb_count=None), "limb_count"),
            (dict(voltage_class="380/110", rated_power_mva=100., vector_group="YNyn", clock_number=0),
             "delta_sampling_branch"),
            (dict(clock_number=1), "advertised"),
            (dict(voltage_class="Block", rated_power_mva=50., generator_rated_power_mva=40.,
                  high_voltage_kv=110., limb_count=None, zero_sequence_model="unchanged"), "same generator voltage band"),
        )
        with patch.object(DIgSILENTAgent, "_get_application") as connect:
            for changes, text in cases:
                with self.subTest(changes=changes):
                    r = self.direct(**(common | changes))
                    self.assertFalse(r["success"], r)
                    self.assertIn(text, r["message"])
            connect.assert_not_called()
        catalogue = DIgSILENTAgent.list_evemtbench_components("transformer")
        self.assertEqual(catalogue["table10_midpoint_creation"]["model"], "table10_midpoint")
        block = catalogue["restricted_block_creation"]
        self.assertEqual(len(block["ratings"]), 18)
        self.assertEqual(block["rating_low_voltage_pairs"], [
            dict(rated_power_mva=sn, low_voltage_kv=lv)
            for sn, lv in (
                (20, 6.3), (25, 6.3), (31.5, 6.3), (40, 6.3), (50, 10.5), (63, 10.5),
                (80, 10.5), (100, 10.5), (160, 10.5), (200, 10.5), (250, 21), (300, 21),
                (400, 21), (500, 21), (600, 21), (800, 21), (1000, 27), (1200, 27),
            )
        ])

    def test_new_mode_write_and_readback_binds_confirmation(self):
        folder, grid, _, _, app = self.network(380., 110.)
        args = dict(voltage_class="380/110", rated_power_mva=100., vector_group="YNyn",
                    clock_number=0, zero_sequence_model="table10_midpoint", out_of_service=True,
                    limb_count=3, delta_sampling_branch=True)
        preview = self.call(app, **args)
        self.assertTrue(preview["success"], preview)
        token = preview["confirmation_required"]
        stale = self.call(app, **(args | dict(delta_sampling_branch=False, confirmation=token)))
        self.assertFalse(stale["success"], stale)
        self.assertEqual(self.transformer_types(folder), [])
        with patch.dict(fixtures.DEFAULTS, {
            "TypTr2": dict(fixtures.DEFAULTS["TypTr2"], zx0hl_n=100., rtox0_n=0., itapch=1),
        }):
            result = self.call(app, **args, confirmation=token)
        self.assertTrue(result["success"], result)
        typ = self.transformer_types(folder)[0]
        self.assertEqual(typ.GetAttribute("itapch"), 0)
        self.assertEqual(typ.GetAttribute("itrdr0"), .9)
        self.assertEqual(typ.GetAttribute("itrdl0"), .9)
        self.assertAlmostEqual(typ.GetAttribute("itrdr0_lv"), .1)
        self.assertAlmostEqual(typ.GetAttribute("itrdl0_lv"), .1)
        self.assertEqual(grid["ElmTr2"][0].GetAttribute("outserv"), 1)

    def legacy_snapshot(self):
        requests = []
        database = DIgSILENTAgent._load_evemtbench_database()
        clocks = {"Dyn": 5, "Yzn": 5, "YNd": 11, "YNyn": 0}
        for cls, catalogue in database["classes"].items():
            for rating in catalogue["ratings"]:
                for group, hz, seed in itertools.product(rating["vector_groups"], (50., 60.), (0, 42, 137)):
                    requests.append((catalogue["high_voltage_kv"], catalogue["low_voltage_kv"], dict(
                        voltage_class=cls, rated_power_mva=rating["rated_power_mva"], vector_group=group,
                        clock_number=clocks[group], nominal_frequency_hz=hz, seed=seed)))
        for sn, generator, lv in ((40., 30., 6.3), (200., 100., 10.5), (800., 500., 21.), (1200., 1000., 27.)):
            for hv, hz, enabled in itertools.product((110., 345.), (50., 60.), (False, True)):
                opts = dict(voltage_class="Block", rated_power_mva=sn, generator_rated_power_mva=generator,
                            high_voltage_kv=hv, nominal_frequency_hz=hz, out_of_service=True)
                if enabled:
                    rr, xr = ((2.15, .925) if hv == 110. else (1.9, .9)) if sn <= 200. else (1.05, 1.)
                    opts.update(zero_sequence_model="block_ynd11_equivalent", r0_r1_ratio=rr, x0_x1_ratio=xr)
                requests.append((hv, lv, opts))
        for hz in (50., 60.):
            for hv, lv, cls, sn, group, clock, mode, rr, xr in (
                (20., .4, "20/0.4", .4, "Dyn", 5, "dyn5_equivalent", 1.5, .975),
                (110., 20., "110/20", 20., "YNd", 11, "ynd11_equivalent", 2.15, .925),
                (110., 20., "110/20", 25., "YNd", 11, "ynd11_25_equivalent", 2.15, .925),
                *((380., 110., "380/110", 100., "YNyn", 0, "ynyn_author_equivalent", 1., xr)
                  for xr in (2.4, 7.5, 3.5, 55.)),
            ):
                requests.append((hv, lv, dict(voltage_class=cls, rated_power_mva=sn, vector_group=group,
                    clock_number=clock, nominal_frequency_hz=hz, zero_sequence_model=mode, r0_r1_ratio=rr,
                    x0_x1_ratio=xr, out_of_service=True)))
            for control in ("C3D1", "C3D4", "C5D1", "C5D4"):
                requests.append((380., 110., dict(voltage_class="380/110", rated_power_mva=100.,
                    vector_group="YNyn", clock_number=0, nominal_frequency_hz=hz, out_of_service=True,
                    zero_sequence_model="ynyn_physical_delta_equivalent", physical_delta_control=control)))
            for psi, factor in itertools.product((1.2, 1.25), (1, 2)):
                requests.append((110., 20., dict(nominal_frequency_hz=hz, out_of_service=True,
                    saturation_model="native_polynomial", saturation_psi0_pu=psi,
                    saturation_xmair_factor_of_uk=factor)))
        requests.append((110., 20., dict(saturation_model="native_polynomial", out_of_service=True)))
        for name, profile in database["powerfactory"]["restricted_yzn_creation"]["profiles"].items():
            requests.append((20., .4, dict(voltage_class="20/0.4", rated_power_mva=profile["sn"],
                nominal_frequency_hz=profile["frequency_hz"], vector_group="Yzn", clock_number=5, seed=0,
                out_of_service=True, zero_sequence_model="yzn_ft60", yzn_profile=name)))
        snapshots = []
        draws = []
        real_random = random.Random

        class RecordedRandom(real_random):
            def uniform(self, low, high):
                value = super().uniform(low, high)
                draws.append((low, high, value))
                return value

        with patch.object(random, "Random", RecordedRandom):
            for hv, lv, options in requests:
                _, _, _, _, app = self.network(hv, lv, frequency=options.get("nominal_frequency_hz", 60.))
                result = self.call(app, **options)
                self.assertTrue(result["success"], result)
                snapshots.append((result["item"], result["confirmation_required"]))
        payload = json.dumps((snapshots, draws), sort_keys=True).encode()
        return len(snapshots), len(draws), hashlib.sha256(payload).hexdigest()

    def test_existing_plans_and_tokens_match_reviewed_base(self):
        # Snapshot generated using the creator and catalogue at b67b69e.
        self.assertEqual(self.legacy_snapshot(), BASELINE)
