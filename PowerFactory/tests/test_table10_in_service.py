"""Offline checks of transformers that the Table 10 modes create in service."""

import itertools
import unittest
from unittest.mock import patch

from Agent_DIgSILENT import DIgSILENTAgent
import test_transformer_type_library as fixtures
import test_transformer_yzn_creator as yzn_fixtures


T_SATURATION = ("unchanged", "table12_polynomial", "table12_author_table")
D_BLOCK = dict(voltage_class="Block", rated_power_mva=50., vector_group="YNd", generator_rated_power_mva=100.,
               high_voltage_kv=345.)
# HV and LV busbar in kV and the request of one transformer.
T_CONNECTIONS = (
    (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.25, vector_group="Dyn", clock_number=5)),
    (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.25, vector_group="Yzn", clock_number=5)),
    (110., 20., dict(voltage_class="110/20", rated_power_mva=40., vector_group="YNd", clock_number=5, limb_count=3)),
    (110., 20., dict(voltage_class="110/20", rated_power_mva=40., vector_group="YNd", clock_number=11, limb_count=5,
                     star_point_resistance_ohm=.5)),
    (345., 10.5, D_BLOCK | dict(clock_number=5)),
    # Transformers that earlier modes also cover.
    (20., .4, dict(voltage_class="20/0.4", rated_power_mva=.4, vector_group="Dyn", clock_number=5)),
    (110., 20., dict(voltage_class="110/20", rated_power_mva=20., vector_group="YNd", clock_number=11, limb_count=3)),
    (110., 20., dict(voltage_class="110/20", rated_power_mva=25., vector_group="YNd", clock_number=11, limb_count=3)),
    (345., 10.5, D_BLOCK | dict(clock_number=11)),
    (380., 110., dict(voltage_class="380/110", rated_power_mva=100., vector_group="YNyn", clock_number=0,
                      limb_count=5, delta_sampling_branch=False)),
)
D_REQUEST = dict(rated_power_mva=40., clock_number=5, limb_count=3, zero_sequence_model="table10_sampled")


class Table10InServiceTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    direct = fixtures.EvEMTBenchTransformerTest.direct
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)
    setUp = yzn_fixtures.YznCreatorTest.setUp

    def create(self, f_hv, f_lv, d_request):
        """
        Preview and create one transformer in a new network and record all writes to the element.

        Inputs:
            - f_hv (float), f_lv (float): Nominal voltage of the busbars in kV.
            - d_request (dict): Request without the confirmation.

        Outputs:
            - tuple: Preview, result, type fields, element fields without objects and the list of element writes.
        """
        o_folder, d_grid, _, _, o_app = self.network(f_hv, f_lv)
        d_preview = self.call(o_app, **d_request)
        self.assertTrue(d_preview["success"], d_preview)
        self.assertEqual((self.transformer_types(o_folder), d_grid["ElmTr2"]), ([], []))
        l_writes = []
        original_set, original_commit = fixtures.FakeObject.SetAttribute, fixtures.FakeObject.WriteChangesToDb

        def record_set(o_self, s_name, value):
            """Note every field written to the transformer."""
            if o_self.class_name == "ElmTr2":
                l_writes.append((s_name, value))
            return original_set(o_self, s_name, value)

        def record_commit(o_self):
            """Note every commit of the transformer with its service state."""
            if o_self.class_name == "ElmTr2":
                l_writes.append(("commit", o_self.attributes["outserv"]))
            return original_commit(o_self)

        with patch.multiple(fixtures.FakeObject, SetAttribute=record_set, WriteChangesToDb=record_commit):
            d_result = self.call(o_app, **d_request, confirmation=d_preview["confirmation_required"])
        self.assertTrue(d_result["success"], d_result)
        (o_type,), (o_element,) = self.transformer_types(o_folder), d_grid["ElmTr2"]
        d_element = {s: v for s, v in o_element.attributes.items() if not isinstance(v, fixtures.FakeObject)}
        return d_preview, d_result, dict(o_type.attributes), d_element, l_writes

    def test_only_the_service_state_differs_for_every_connection(self):
        for (f_hv, f_lv, d_options), s_model, s_saturation in itertools.product(
                T_CONNECTIONS, ("table10_midpoint", "table10_sampled"), T_SATURATION):
            d_request = dict(d_options, zero_sequence_model=s_model, saturation_model=s_saturation, seed=42)
            with self.subTest(request=d_request):
                d_off_preview, d_off, d_off_type, d_off_element, l_off = self.create(
                    f_hv, f_lv, dict(d_request, out_of_service=True))
                d_preview, d_result, d_type, d_element, l_writes = self.create(
                    f_hv, f_lv, dict(d_request, out_of_service=False))
                self.assertEqual(d_type, d_off_type)
                self.assertEqual((d_element.pop("outserv"), d_off_element.pop("outserv")), (0, 1))
                self.assertEqual(d_element, d_off_element)
                self.assertEqual(d_result["retained_element_attributes"]["outserv"], 0)
                self.assertEqual(d_off["retained_element_attributes"]["outserv"], 1)
                # The element is complete and committed before the last write switches it on.
                self.assertEqual(l_writes[0], ("outserv", 1))
                self.assertEqual(l_writes[-3:], [("commit", 1), ("outserv", 0), ("commit", 0)])
                self.assertEqual([s for s, _ in l_writes[:-2]], [s for s, _ in l_off])
                self.assertNotIn(("outserv", 0), l_off)
                for d_reply in (d_preview, d_result):
                    self.assertIn("switched into service", d_reply["warnings"][0])
                    self.assertIn("FT-69 and FT-70", d_reply["warnings"][-1])
                    self.assertFalse(d_reply["target"]["out_of_service"])
                self.assertNotIn("warnings", d_off_preview)
                self.assertEqual(d_preview["item"], d_off_preview["item"])
                self.assertNotIn("Out-of-service creation only", str(d_preview["item"]))
                self.assertIn("out_of_service=0", d_preview["confirmation_required"])

    def test_default_is_in_service_and_the_token_binds_the_state(self):
        o_folder, d_grid, _, _, o_app = self.network()
        d_default, d_on, d_off = (self.call(o_app, **D_REQUEST, **d) for d in (
            {}, dict(out_of_service=False), dict(out_of_service=True)))
        s_on, s_off = d_on["confirmation_required"], d_off["confirmation_required"]
        self.assertEqual(d_default["confirmation_required"], s_on)
        for b_out_of_service, s_token in ((True, s_on), (False, s_off)):
            d_result = self.call(o_app, **D_REQUEST, out_of_service=b_out_of_service, confirmation=s_token)
            self.assertFalse(d_result["success"], d_result)
            self.assertIn("confirmation must exactly match", d_result["message"])
        self.assertEqual((self.transformer_types(o_folder), d_grid["ElmTr2"]), ([], []))

    def test_failed_switching_on_removes_everything(self):
        original_set, original_commit = fixtures.FakeObject.SetAttribute, fixtures.FakeObject.WriteChangesToDb

        def stay_off(o_self, s_name, value):
            """Ignore the write that switches the transformer on."""
            if (o_self.class_name, s_name, value) != ("ElmTr2", "outserv", 0):
                original_set(o_self, s_name, value)

        def refuse_commit(o_self):
            """Refuse the commit of a transformer in service."""
            original_commit(o_self)
            return int(o_self.class_name == "ElmTr2" and o_self.attributes["outserv"] == 0)

        def fall_back(o_self):
            """Take the transformer out of service again during its last commit."""
            if o_self.class_name == "ElmTr2":
                o_self.attributes["outserv"] = 1
            return original_commit(o_self)

        for s_label, d_patch, s_text in (("write ignored", dict(SetAttribute=stay_off), "service state"),
                                         ("commit refused", dict(WriteChangesToDb=refuse_commit), "switched on"),
                                         ("state lost", dict(WriteChangesToDb=fall_back), "after switching on")):
            with self.subTest(case=s_label):
                o_folder, d_grid, o_hv, o_lv, o_app = self.network()
                s_token = self.call(o_app, **D_REQUEST)["confirmation_required"]
                with patch.multiple(fixtures.FakeObject, **d_patch):
                    d_result = self.call(o_app, **D_REQUEST, confirmation=s_token)
                self.assertFalse(d_result["success"], d_result)
                self.assertIn(s_text, d_result["message"])
                self.assertTrue(d_result["rolled_back"], d_result)
                self.assertEqual((self.transformer_types(o_folder), d_grid["ElmTr2"]), ([], []))
                self.assertEqual((o_hv["StaCubic"], o_lv["StaCubic"]), ([], []))

    def test_diagnostic_modes_stay_out_of_service(self):
        d_ynd = dict(voltage_class="110/20", vector_group="YNd", clock_number=11, seed=42, nominal_frequency_hz=60.)
        with patch.object(DIgSILENTAgent, "_get_application") as o_connect:
            for d_request in (
                dict(d_ynd, rated_power_mva=20., saturation_model="native_polynomial"),
                dict(d_ynd, rated_power_mva=25., zero_sequence_model="ynd11_25_equivalent", r0_r1_ratio=2.15,
                     x0_x1_ratio=.925),
                dict(d_ynd, **(D_BLOCK | dict(rated_power_mva=200.))),
                dict(d_ynd, **(D_BLOCK | dict(rated_power_mva=200.)), zero_sequence_model="block_ynd11_equivalent",
                     r0_r1_ratio=1.9, x0_x1_ratio=.9),
            ):
                with self.subTest(request=d_request):
                    d_result = self.direct(**d_request, out_of_service=False)
                    self.assertFalse(d_result["success"], d_result)
                    self.assertIn("requires out_of_service=True", d_result["message"])
            o_connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
