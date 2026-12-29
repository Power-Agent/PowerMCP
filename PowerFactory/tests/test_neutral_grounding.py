"""Offline checks of the Table 16 neutral grounding and the transformer star point resistance."""

import cmath
import hashlib
import itertools
import json
import math
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
import test_table10_table12_extension as extension
import test_transformer_type_library as fixtures


PLAN = DIgSILENTAgent._evemtbench_grounding_plan
# Table 16 typed by hand from arXiv 2608.19777, in ohm, A and percent.
D_TABLE16 = {
    20.0: {"solid": (0.1, 2.0), "resistive": (5.77, 9.62), "tuning": (-10.0, 10.0), "share": (2.0, 3.0)},
    110.0: {"solid": (0.1, 2.0), "resistive": (6.35, 31.75), "tuning": (-10.0, 10.0), "share": (2.0, 3.0)},
}
# Defaults read on PowerFactory 2026 SP4 in stage 0.
D_NATIVE = {
    "ElmTerm": {"uknom": 6.0, "outserv": 0, "phtech": 0},
    "ElmNec": {"bus1": None, "bus1n": None, "Unom": 1.0, "Curn": 0.1, "iintgnd": 0, "cgnd": 0,
               "R0": 0.0, "X0": 0.0, "outserv": 0},
    "ElmVac": {"bus1": None, "Unom": 1.0, "nphase": 3, "usetp": 1.0, "itype": 0, "R1": 0.0, "X1": 0.0,
               "outserv": 0},
}
# Previews of the Table 10 modes, created with the creator and catalogue at 0ee0b65. FT-68 changed only one
# limitation text of the polynomial, so the hash was renewed.
T_TABLE10_BASELINE = (632, "0e3feed3ece480ba83cb33d85aec0cdc53c8f2eb2f5b06b3d1d8350fa45a93ab")


class NativeObject(fixtures.FakeObject):
    """
    Stand-in with the ElmNec rules seen in stage 0.

    Notes:
        - iintgnd=2 opens the internal star point, and the neutral terminal needs iintgnd=2.
        - o_hook (callable or None): Set on the grid, called before each creation and write.
    """

    def GetParent(self):
        return self.parent

    def hook(self, s_action, *t_details):
        o_hook = self.root().__dict__.get("o_hook")
        return o_hook(self, s_action, *t_details) if o_hook else None

    def CreateObject(self, class_name, name):
        if self.hook("create", class_name, name) == "refuse":
            return None
        o_item = NativeObject(self, class_name, name[:40])
        self[class_name].append(o_item)
        return o_item

    def SetAttribute(self, name, value):
        if name not in self.attributes and self.class_name in D_NATIVE:
            raise AttributeError(name)
        if self.hook("write", name, value) == "ignore":
            return
        if self.class_name == "ElmNec" and name == "bus1n" and self.attributes["iintgnd"] != 2:
            return
        super().SetAttribute(name, value)
        if self.class_name == "ElmNec" and name == "iintgnd" and value == 2:
            self.attributes["cgnd"] = 1


class NativeApplication(fixtures.FakeApplication):
    def GetCalcRelevantObjects(self, query):
        if query == "*.ElmNet":
            return [self.grid]
        return self.grid.GetContents(query, 1)


def tree(o_root):
    """
    Describe every object below one root for before and after comparisons.

    Inputs:
        - o_root (NativeObject): Root object.

    Outputs:
        - dict: Full name to attributes, with object references as full names.
    """
    d_tree = {}
    for o_item in [o_root, *(o_child for l_items in o_root.objects.values() for o_child in l_items)]:
        d_tree[o_item.GetFullName()] = {
            s_name: value.GetFullName() if hasattr(value, "GetFullName") else value
            for s_name, value in o_item.attributes.items()
        }
        if o_item is not o_root:
            d_tree.update(tree(o_item))
    return d_tree


class NeutralGroundingTest(unittest.TestCase):
    def setUp(self):
        o_patch = patch.dict(fixtures.DEFAULTS, D_NATIVE)
        o_patch.start()
        self.addCleanup(o_patch.stop)

    def network(self, f_voltage_kv=20.0, f_hz=50.0):
        o_grid = NativeObject(None, "ElmNet", "Grid")
        o_grid.SetAttribute("frnom", f_hz)
        o_bus = o_grid.CreateObject("ElmTerm", "Main Bus")
        o_bus.SetAttribute("uknom", f_voltage_kv)
        return o_grid, o_bus, NativeApplication(None, o_grid)

    def call(self, o_app, **d_options):
        d_request = dict(voltage_kv=20.0, grounding_type="resonant", grounding_name="Earthing", bus_name="Main Bus",
                         seed=3, open_digsilent=False)
        d_request.update(d_options)
        if d_request["grounding_type"] == "resonant":
            d_request.setdefault("capacitive_earth_current_a", 60.0)
        with patch.object(DIgSILENTAgent, "_get_application", return_value=o_app):
            return DIgSILENTAgent.create_evemtbench_grounding(**d_request)

    def transformer(self, o_grid, o_bus, s_name="Transformer", s_low="YN", **d_attributes):
        """Add one connected ElmTr2 whose low-voltage side is at the busbar."""
        o_type = NativeObject(o_grid, "TypTr2", s_name + " Type")
        o_type.attributes.update(tr2cn_h="D", tr2cn_l=s_low)
        o_high = o_grid.CreateObject("ElmTerm", s_name + " HV")
        o_high.SetAttribute("uknom", 345.0)
        o_transformer = o_grid.CreateObject("ElmTr2", s_name)
        o_transformer.attributes.update(dict(
            typ_id=o_type, bushv=o_high.CreateObject("StaCubic", "HV"), buslv=o_bus.CreateObject("StaCubic", s_name),
            cgnd_h=0, cgnd_l=0, neutConfig=0), **d_attributes)
        return o_transformer

    # ---------------------------------------------------------------- Catalogue and plan

    def test_catalogue_matches_table_16(self):
        d_listing = DIgSILENTAgent.list_evemtbench_components("grounding")
        self.assertTrue(d_listing["success"], d_listing)
        d_classes = {d_class["voltage_class"]: d_class for d_class in d_listing["results"]}
        self.assertEqual(set(d_classes), {"20", "110", "345"})
        for f_kv, d_expected in D_TABLE16.items():
            d_class = d_classes[f"{f_kv:g}"]
            self.assertEqual(d_class["grounding_types"], ["solid", "resistive", "resonant"])
            for s_expected, s_name in (("solid", "solid_resistance_ohm"), ("resistive", "resistive_resistance_ohm"),
                                       ("tuning", "coil_tuning_a"), ("share", "resistive_share_pct")):
                self.assertEqual((d_class[s_name]["min"], d_class[s_name]["max"]), d_expected[s_expected])
        self.assertEqual(d_classes["345"]["grounding_types"], ["solid"])
        self.assertEqual(d_classes["345"]["solid_resistance_ohm"], {"min": 0.1, "max": 2.0})
        self.assertTrue(d_listing["creation_parameters"]["out_of_service"]["default"])
        self.assertIn("FT-66", d_listing["powerfactory"]["status"])
        d_110 = DIgSILENTAgent.list_evemtbench_components("grounding", {"voltage_kv": 110})
        self.assertEqual(d_110["returned_count"], 1)
        for value in (10, True, "x"):
            self.assertFalse(DIgSILENTAgent.list_evemtbench_components("grounding", {"voltage_kv": value})["success"])

    def test_seeded_values_fill_the_intervals(self):
        for f_kv, d_ranges in D_TABLE16.items():
            for s_type, l_checks in (
                ("solid", [("grounding_resistance_ohm", "solid")]),
                ("resistive", [("grounding_resistance_ohm", "resistive")]),
                ("resonant", [("coil_tuning_a", "tuning"), ("resistive_share_pct", "share")]),
            ):
                f_ice_a = 50.0 if s_type == "resonant" else None
                l_items = [PLAN(f_kv, s_type, "E", i_seed, f_ice_a)[1]["parameters"] for i_seed in range(400)]
                self.assertEqual(l_items[7], PLAN(f_kv, s_type, "E", 7, f_ice_a)[1]["parameters"])
                for s_name, s_range in l_checks:
                    f_low, f_high = d_ranges[s_range]
                    l_values = [d_item[s_name] for d_item in l_items]
                    self.assertTrue(f_low <= min(l_values) and max(l_values) <= f_high)
                    self.assertGreater(max(l_values) - min(l_values), 0.95 * (f_high - f_low))

    def test_resonant_elements_draw_the_planned_neutral_current(self):
        # The full neutral voltage must give the coil current I_CE + tuning and share * coil current in phase.
        for f_kv, f_tuning_a, f_share_pct, f_ice_a in itertools.product(
                (20.0, 110.0), (-10.0, 10.0), (2.0, 3.0), (10.5, 60.0, 400.0)):
            _, d_item = PLAN(f_kv, "resonant", "E", 0, f_ice_a, None, f_tuning_a, f_share_pct)
            c_current_a = sum(
                1000 * f_kv / math.sqrt(3) / complex(d_part["attributes"]["R1"], d_part["attributes"]["X1"])
                for d_part in d_item["powerfactory_elements"] if d_part["class_name"] == "ElmVac"
            )
            f_expected_a = f_ice_a + f_tuning_a
            self.assertAlmostEqual(-c_current_a.imag, f_expected_a, places=8)
            self.assertAlmostEqual(c_current_a.real, f_expected_a * f_share_pct / 100, places=8)
            self.assertLess(cmath.phase(c_current_a), 0)

    def test_solid_and_resistive_have_no_coil(self):
        for f_kv, s_type in itertools.product((20.0, 110.0), ("solid", "resistive")):
            for f_ohm in D_TABLE16[f_kv][s_type]:
                _, d_item = PLAN(f_kv, s_type, "E", 0, None, f_ohm)
                l_branches = [d for d in d_item["powerfactory_elements"] if d["class_name"] == "ElmVac"]
                self.assertEqual([d["attributes"] for d in l_branches], [{"R1": f_ohm, "X1": 0.0}])

    def test_rejections_before_connection(self):
        t_cases = (
            dict(voltage_kv=345.0), dict(voltage_kv=10.0), dict(voltage_kv=True), dict(voltage_kv="20"),
            dict(voltage_kv=float("nan")), dict(grounding_type="isolated"), dict(grounding_type=""),
            dict(grounding_name=""), dict(grounding_name="E" * 32), dict(bus_name=""), dict(seed=1.5),
            dict(seed=True), dict(out_of_service=1), dict(open_digsilent="yes"),
            dict(capacitive_earth_current_a=None), dict(capacitive_earth_current_a=-1.0),
            dict(capacitive_earth_current_a=float("inf")), dict(capacitive_earth_current_a=True),
            dict(coil_tuning_a=1.0), dict(resistive_share_pct=2.5),
            dict(coil_tuning_a=10.1, resistive_share_pct=2.5), dict(coil_tuning_a=1.0, resistive_share_pct=1.9),
            dict(coil_tuning_a=float("nan"), resistive_share_pct=2.5), dict(grounding_resistance_ohm=1.0),
            # The author script raises these sums to 0.1 A without a note. The tool refuses them.
            dict(capacitive_earth_current_a=10.0, coil_tuning_a=-10.0, resistive_share_pct=2.5),
            dict(capacitive_earth_current_a=4.0, coil_tuning_a=-9.0, resistive_share_pct=2.5),
            dict(grounding_type="solid", grounding_resistance_ohm=0.09),
            dict(grounding_type="solid", grounding_resistance_ohm=2.01),
            dict(grounding_type="solid", capacitive_earth_current_a=60.0),
            dict(grounding_type="solid", coil_tuning_a=1.0, resistive_share_pct=2.5),
            dict(grounding_type="resistive", grounding_resistance_ohm=5.76),
            dict(grounding_type="resistive", grounding_resistance_ohm=10.0),
            dict(grounding_type="resistive", grounding_resistance_ohm=True),
        )
        d_base = dict(voltage_kv=20.0, grounding_type="resonant", grounding_name="E", bus_name="Main Bus")
        with patch.object(DIgSILENTAgent, "_get_application") as o_connect:
            for d_case in t_cases:
                with self.subTest(case=d_case):
                    d_request = {**d_base, **d_case}
                    if d_request["grounding_type"] == "resonant":
                        d_request.setdefault("capacitive_earth_current_a", 60.0)
                    d_result = DIgSILENTAgent.create_evemtbench_component("grounding", d_request)
                    self.assertFalse(d_result["success"], d_result)
                    self.assertFalse(d_result["applied"])
            o_connect.assert_not_called()
        for f_ice_a in (10.0, 4.0):
            with self.assertRaisesRegex(RuntimeError, "must be above zero"):
                PLAN(20.0, "resonant", "E", 0, f_ice_a, None, -10.0, 2.5)
        self.assertIn("star_point_resistance_ohm", DIgSILENTAgent.create_evemtbench_component(
            "grounding", {**d_base, "voltage_kv": 345.0, "grounding_type": "solid"})["message"])

    # ---------------------------------------------------------------- Creation

    def test_preview_creates_nothing_and_confirmation_builds_the_author_model(self):
        for f_kv, s_type, b_out in itertools.product((20.0, 110.0), ("solid", "resistive", "resonant"), (True, False)):
            with self.subTest(voltage=f_kv, grounding=s_type, out_of_service=b_out):
                o_grid, o_bus, o_app = self.network(f_kv)
                self.transformer(o_grid, o_bus)
                d_before = tree(o_grid)
                d_request = dict(voltage_kv=f_kv, grounding_type=s_type, out_of_service=b_out)
                d_preview = self.call(o_app, **d_request)
                self.assertTrue(d_preview["success"], d_preview)
                self.assertFalse(d_preview["applied"])
                self.assertEqual(tree(o_grid), d_before)

                def out_of_service_while_connecting(o_item, s_action, *t_details):
                    if s_action == "write" and t_details[0] in ("bus1", "bus1n"):
                        self.assertEqual(o_item.GetAttribute("outserv"), 1)

                o_grid.o_hook = out_of_service_while_connecting
                d_result = self.call(o_app, confirmation=d_preview["confirmation_required"], **d_request)
                self.assertTrue(d_result["applied"], d_result)
                # Every object that was there before is unchanged.
                d_after = tree(o_grid)
                self.assertEqual({s_name: d_after[s_name] for s_name in d_before}, d_before)

                o_nec, = o_grid["ElmNec"]
                o_neutral, = [o for o in o_grid["ElmTerm"] if o.GetAttribute("loc_name") == "Earthing Neutral"]
                self.assertEqual([o_neutral.GetAttribute(s) for s in ("phtech", "uknom")], [8, f_kv])
                self.assertEqual([o_nec.GetAttribute(s) for s in ("iintgnd", "cgnd", "Unom", "Curn", "outserv")],
                                 [2, 1, f_kv, 1.0, int(b_out)])
                self.assertIs(o_nec.GetAttribute("bus1").GetParent(), o_bus)
                self.assertIs(o_nec.GetAttribute("bus1n").GetParent(), o_neutral)
                d_parameters = d_preview["item"]["parameters"]
                d_expected = {"Earthing Resistor": (d_parameters.get(
                    "grounding_resistance_ohm", d_parameters.get("parallel_resistance_ohm")), 0.0)}
                if s_type == "resonant":
                    d_expected["Earthing Coil"] = (0.0, d_parameters["coil_reactance_ohm"])
                self.assertEqual({o.GetAttribute("loc_name"): (o.GetAttribute("R1"), o.GetAttribute("X1"))
                                  for o in o_grid["ElmVac"]}, d_expected)
                for o_branch in o_grid["ElmVac"]:
                    self.assertEqual([o_branch.GetAttribute(s) for s in ("nphase", "usetp", "itype", "Unom", "outserv")],
                                     [1, 0.0, 0, f_kv, int(b_out)])
                    self.assertIs(o_branch.GetAttribute("bus1").GetParent(), o_neutral)
                self.assertEqual(len(d_result["created_elements"]), 4 if s_type == "resonant" else 3)
                self.assertEqual("into service together" in d_result["message"], b_out)

    def test_longest_name_keeps_all_names_apart(self):
        o_grid, _, o_app = self.network()
        d_request = dict(grounding_name="E" * 31)
        d_result = self.call(o_app, confirmation=self.call(o_app, **d_request)["confirmation_required"], **d_request)
        self.assertTrue(d_result["applied"], d_result)
        l_names = [o.GetAttribute("loc_name") for s in ("ElmTerm", "ElmVac", "ElmNec") for o in o_grid[s]]
        self.assertEqual(len(set(l_names)), 5)

    def test_failure_at_every_step_leaves_no_trace(self):
        l_steps = []

        def record(o_item, s_action, *t_details):
            l_steps.append((o_item.class_name, o_item.attributes["loc_name"], s_action, t_details[0], t_details[1]))

        o_grid, _, o_app = self.network()
        s_token = self.call(o_app)["confirmation_required"]
        o_grid.o_hook = record
        self.assertTrue(self.call(o_app, confirmation=s_token)["applied"])
        self.assertGreater(len(l_steps), 40)
        i_failures = 0
        for i_step, t_step in enumerate(l_steps):
            with self.subTest(step=t_step[:4]):
                o_grid, o_bus, o_app = self.network()
                self.transformer(o_grid, o_bus, cgnd_l=1)
                d_before = tree(o_grid)
                s_token = self.call(o_app)["confirmation_required"]
                i_counter = iter(range(10 ** 6))

                def fail(o_item, s_action, *t_details):
                    if next(i_counter) == i_step:
                        return "refuse" if s_action == "create" else "ignore"

                o_grid.o_hook = fail
                d_result = self.call(o_app, confirmation=s_token)
                o_grid.o_hook = None
                if d_result["success"]:
                    # Only a write of the value that is already there may be lost without an error.
                    self.assertIn(t_step[3], ("X1", "R1", "outserv"))
                    continue
                i_failures += 1
                self.assertTrue(d_result["rolled_back"], d_result)
                self.assertEqual(d_result["remaining_objects"], [])
                self.assertEqual(tree(o_grid), d_before)
        self.assertGreater(i_failures, 35)

    def test_wrong_native_state_is_refused(self):
        for s_class, s_name, value in (("ElmNec", "cgnd", 0), ("ElmNec", "R0", 5.0), ("ElmVac", "itype", 2)):
            with self.subTest(attribute=s_name):
                o_grid, _, o_app = self.network()
                s_token = self.call(o_app)["confirmation_required"]
                d_before = tree(o_grid)

                def disturb(o_item, s_action, *t_details):
                    if s_action == "write" and t_details[0] == "outserv" and o_item.class_name == s_class:
                        o_item.attributes[s_name] = value

                o_grid.o_hook = disturb
                if s_name == "cgnd":
                    # The internal star point must be reset after iintgnd was written.
                    o_grid.o_hook = lambda o_item, s_action, *t: (
                        o_item.attributes.update(cgnd=0) if s_action == "write" and t[0] == "bus1n" else None)
                d_result = self.call(o_app, confirmation=s_token)
                self.assertFalse(d_result["success"], d_result)
                self.assertTrue(d_result["rolled_back"], d_result)
                self.assertEqual(tree(o_grid), d_before)

    def test_survivors_are_reported(self):
        o_grid, _, o_app = self.network()
        s_token = self.call(o_app)["confirmation_required"]

        def stuck(o_item, s_action, *t_details):
            if o_item.class_name == "ElmVac":
                o_item.delete_fails = True
            if s_action == "create" and t_details[0] == "ElmNec":
                return "refuse"

        o_grid.o_hook = stuck
        d_result = self.call(o_app, confirmation=s_token)
        self.assertFalse(d_result["success"])
        self.assertFalse(d_result["rolled_back"])
        self.assertEqual(d_result["remaining_objects"], ["Earthing Resistor.ElmVac", "Earthing Coil.ElmVac"])

    def test_network_mismatches_create_nothing(self):
        def rename(o_grid, o_bus):
            o_grid.CreateObject("ElmVac", "Earthing Coil")

        for s_text, o_change in (
            ("expected 20 kV", lambda o_grid, o_bus: o_bus.SetAttribute("uknom", 110.0)),
            ("three phases", lambda o_grid, o_bus: o_bus.SetAttribute("phtech", 8)),
            ("50 or 60 Hz", lambda o_grid, o_bus: o_grid.SetAttribute("frnom", 16.7)),
            ("already exists", rename),
            ("Cubicle already exists", lambda o_grid, o_bus: o_bus.CreateObject("StaCubic", "Earthing Cubicle 1")),
        ):
            with self.subTest(problem=s_text):
                o_grid, o_bus, o_app = self.network()
                s_token = self.call(o_app)["confirmation_required"]
                o_change(o_grid, o_bus)
                d_before = tree(o_grid)
                for s_confirmation in ("", s_token):
                    d_result = self.call(o_app, confirmation=s_confirmation)
                    self.assertFalse(d_result["success"])
                    self.assertIn(s_text, d_result["message"])
                self.assertEqual(tree(o_grid), d_before)

    def test_confirmation_binds_request_and_network(self):
        o_grid, o_bus, o_app = self.network()
        o_other = o_grid.CreateObject("ElmTerm", "Other Bus")
        o_other.SetAttribute("uknom", 20.0)
        s_token = self.call(o_app)["confirmation_required"]
        self.assertRegex(s_token, r"^CREATE resonant GROUNDING Earthing AT Main Bus 20kV seed=3 grid=<active> "
                                  r"out_of_service=1 plan=[0-9a-f]{64}$")
        for d_change in (dict(seed=4), dict(grounding_type="resistive"), dict(grounding_name="Other"),
                         dict(bus_name="Other Bus"), dict(capacitive_earth_current_a=61.0), dict(out_of_service=False),
                         dict(coil_tuning_a=1.0, resistive_share_pct=2.5)):
            with self.subTest(change=d_change):
                self.assertIn("exactly match", self.call(o_app, confirmation=s_token, **d_change)["message"])
        o_grid.SetAttribute("frnom", 60.0)
        self.assertIn("exactly match", self.call(o_app, confirmation=s_token)["message"])
        o_grid.SetAttribute("frnom", 50.0)
        self.transformer(o_grid, o_bus)
        self.assertIn("exactly match", self.call(o_app, confirmation=s_token)["message"])
        self.assertEqual(o_grid["ElmNec"], [])

    def test_other_star_points_are_listed_and_never_changed(self):
        o_grid, o_bus, o_app = self.network()
        self.transformer(o_grid, o_bus, "Earthed")
        self.transformer(o_grid, o_bus, "Earthed out", outserv=1)
        self.transformer(o_grid, o_bus, "Isolated", cgnd_l=1)
        self.transformer(o_grid, o_bus, "Delta", s_low="D")
        self.transformer(o_grid, o_bus, "External neutral", cgnd_l=1, neutConfig=1)
        self.transformer(o_grid, o_bus, "No type", typ_id=None)
        o_far = o_grid.CreateObject("ElmTerm", "Far Bus")
        o_far.SetAttribute("uknom", 110.0)
        self.transformer(o_grid, o_far, "Other level")
        o_machine = o_grid.CreateObject("ElmSym", "Machine")
        o_machine.attributes["bus1"] = o_bus.CreateObject("StaCubic", "Machine")
        o_grid.CreateObject("ElmSym", "Unconnected")
        d_before = tree(o_grid)
        d_result = self.call(o_app)
        self.assertEqual([(d["element"].split("\\")[-1], d["side"], d["out_of_service"])
                          for d in d_result["other_earthed_star_points"]],
                         [("Earthed out.ElmTr2", "low_voltage", True), ("Earthed.ElmTr2", "low_voltage", False)])
        self.assertEqual([d["element"].split("\\")[-1] for d in d_result["star_points_not_read"]],
                         ["External neutral.ElmTr2", "Machine.ElmSym", "No type.ElmTr2"])
        self.assertEqual(len(d_result["warnings"]), 2)
        self.assertIn("bypass the resonant grounding", d_result["warnings"][0])
        self.assertEqual(tree(o_grid), d_before)
        d_solid = self.call(o_app, grounding_type="solid")
        self.assertEqual(d_solid["warnings"], [])
        self.assertEqual(d_solid["other_earthed_star_points"], d_result["other_earthed_star_points"])
        # A second grounding on the same level sees the first one.
        o_grid, _, o_app = self.network()
        self.assertTrue(self.call(o_app, confirmation=self.call(o_app)["confirmation_required"])["applied"])
        d_second = self.call(o_app, grounding_name="Second")
        self.assertEqual([d["side"] for d in d_second["other_earthed_star_points"]], ["star_point"])


class StarPointResistanceTest(unittest.TestCase):
    network = extension.Table10Table12ExtensionTest.network
    call = extension.Table10Table12ExtensionTest.call
    direct = extension.Table10Table12ExtensionTest.direct
    transformer_types = staticmethod(extension.Table10Table12ExtensionTest.transformer_types)
    setUp = extension.Table10Table12ExtensionTest.setUp

    @staticmethod
    def options(t_point, d_options, f_hz, **d_changes):
        s_class, f_mva, s_group, i_clock = t_point
        return dict(d_options, voltage_class=s_class, rated_power_mva=f_mva, vector_group=s_group,
                    clock_number=i_clock, nominal_frequency_hz=f_hz, seed=7, out_of_service=True,
                    zero_sequence_model="table10_sampled", **d_changes)

    @staticmethod
    def voltages(t_point, d_options):
        """Return the HV and LV bus voltage in kV of one configuration."""
        if t_point[0] != "Block":
            return tuple(float(s_kv) for s_kv in t_point[0].split("/"))
        return d_options["high_voltage_kv"], next(
            f_lv for f_generator, _, f_lv in extension.T_BLOCK_BANDS
            if f_generator == d_options["generator_rated_power_mva"])

    def table10_snapshot(self):
        """Hash every preview of the Table 10 modes without the new option."""
        l_previews = []
        for t_row, f_hz, s_saturation in itertools.product(
                extension.configurations(), (50., 60.), ("unchanged", "table12_polynomial")):
            t_point, d_options = t_row[:2]
            *_, o_app = self.network(*self.voltages(t_point, d_options), frequency=f_hz)
            d_result = self.call(o_app, **self.options(t_point, d_options, f_hz, saturation_model=s_saturation))
            self.assertTrue(d_result["success"], d_result)
            l_previews.append((d_result["item"], d_result["confirmation_required"]))
        return len(l_previews), hashlib.sha256(json.dumps(l_previews, sort_keys=True).encode()).hexdigest()

    def test_existing_table10_plans_and_tokens_are_unchanged(self):
        self.assertEqual(self.table10_snapshot(), T_TABLE10_BASELINE)

    def test_option_changes_one_field_of_the_star_point(self):
        i_supported = 0
        for t_row, f_ohm in itertools.product(extension.configurations(), (0.1, 2.0)):
            t_point, d_options = t_row[:2]
            d_options = dict(d_options, zero_sequence_model="table10_sampled")
            if t_point[0] == "20/0.4":
                with self.assertRaisesRegex(RuntimeError, "110 or 345 kV YN"):
                    extension.plan(t_point, star_point_resistance_ohm=f_ohm, **d_options)
                continue
            i_supported += 1
            d_base = extension.plan(t_point, **d_options)
            d_item = extension.plan(t_point, star_point_resistance_ohm=f_ohm, **d_options)
            s_field = "re0tr_l" if t_point[0] == "380/110" else "re0tr_h"
            f_kv = {"380/110": 110., "345/25": 345.}.get(t_point[0], d_options.get("high_voltage_kv", 110.))
            d_star = d_item["zero_sequence"].pop("star_point_resistance")
            self.assertEqual((d_star["resistance_ohm"], d_star["nominal_voltage_kv"], d_star["powerfactory_attribute"]),
                             (f_ohm, f_kv, s_field))
            self.assertIn("FT-66", d_item["zero_sequence"]["limitations"].pop())
            self.assertEqual(d_item["zero_sequence"]["element_attributes"].pop(s_field), f_ohm)
            self.assertEqual(d_base["zero_sequence"]["element_attributes"].pop(s_field), 0.0)
            self.assertEqual(d_item, d_base)
        self.assertEqual(i_supported, 2 * (len(extension.configurations()) - 8))

    def test_write_readback_and_token(self):
        for t_point, d_options, s_field in (
            (("110/20", 20., "YNd", 11), dict(limb_count=3), "re0tr_h"),
            (("110/11", 20., "YNd", 5), dict(limb_count=5), "re0tr_h"),
            (("380/110", 100., "YNyn", 0), dict(limb_count=3, delta_sampling_branch=False), "re0tr_l"),
            (("345/25", 100., "YNd", 11), dict(saturation_model="table12_polynomial"), "re0tr_h"),
            (("Block", 40., "YNd", 11), dict(generator_rated_power_mva=40., high_voltage_kv=345.), "re0tr_h"),
        ):
            with self.subTest(point=t_point):
                _, o_grid, _, _, o_app = self.network(*self.voltages(t_point, d_options), frequency=50.)
                d_request = self.options(t_point, d_options, 50.)
                s_plain = self.call(o_app, **d_request)["confirmation_required"]
                d_request["star_point_resistance_ohm"] = 1.25
                s_token = self.call(o_app, **d_request)["confirmation_required"]
                self.assertNotEqual(s_token, s_plain)
                self.assertFalse(self.call(o_app, confirmation=s_plain, **d_request)["success"])
                self.assertFalse(self.call(o_app, confirmation=s_token,
                                           **dict(d_request, star_point_resistance_ohm=1.26))["success"])
                d_result = self.call(o_app, confirmation=s_token, **d_request)
                self.assertTrue(d_result["applied"], d_result)
                o_transformer, = o_grid["ElmTr2"]
                self.assertEqual(o_transformer.GetAttribute(s_field), 1.25)
                self.assertEqual(o_transformer.GetAttribute("cgnd" + s_field[-2:]), 0)
                self.assertEqual(o_transformer.GetAttribute("xe0tr" + s_field[-2:]), 0.0)
                self.assertEqual(d_result["retained_element_attributes"][s_field], 1.25)

    def test_lost_resistance_rolls_back(self):
        t_point, d_options = ("110/20", 20., "YNd", 11), dict(limb_count=3)
        o_folder, o_grid, o_high, o_low, o_app = self.network(110., 20., frequency=50.)
        d_request = self.options(t_point, d_options, 50., star_point_resistance_ohm=1.25)
        s_token = self.call(o_app, **d_request)["confirmation_required"]
        o_grid.reject_attribute = "re0tr_h"
        d_result = self.call(o_app, confirmation=s_token, **d_request)
        self.assertFalse(d_result["success"])
        self.assertTrue(d_result["rolled_back"], d_result)
        self.assertEqual((o_grid["ElmTr2"], self.transformer_types(o_folder), o_high["StaCubic"], o_low["StaCubic"]),
                         ([], [], [], []))

    def test_rejections_before_connection(self):
        d_valid = self.options(("110/20", 20., "YNd", 11), dict(limb_count=3), 50., star_point_resistance_ohm=1.)
        with patch.object(DIgSILENTAgent, "_get_application") as o_connect:
            for value in (0.0, 0.09, 2.01, -1.0, True, "1", float("nan"), float("inf")):
                with self.subTest(value=value):
                    d_result = self.direct(**dict(d_valid, star_point_resistance_ohm=value))
                    self.assertIn("star_point_resistance_ohm must be a number in [0.1, 2]", d_result["message"])
            for d_change in (dict(zero_sequence_model="unchanged", limb_count=None),
                             dict(zero_sequence_model="ynd11_equivalent", limb_count=None, r0_r1_ratio=2.15,
                                  x0_x1_ratio=.925)):
                with self.subTest(change=d_change):
                    d_result = self.direct(**dict(d_valid, **d_change))
                    self.assertIn("star_point_resistance_ohm requires table10_midpoint", d_result["message"])
            o_connect.assert_not_called()

    def test_discovery_names_the_option(self):
        d_listing = DIgSILENTAgent.list_evemtbench_components("transformer")
        self.assertEqual(d_listing["star_point_resistance"]["option"], "star_point_resistance_ohm")
        self.assertIn("FT-66", d_listing["star_point_resistance"]["validation"])
        self.assertEqual(d_listing["creation_parameters"]["star_point_resistance_ohm"],
                         {"type": "number", "required": False, "nullable": True, "default": None})


if __name__ == "__main__":
    unittest.main()
