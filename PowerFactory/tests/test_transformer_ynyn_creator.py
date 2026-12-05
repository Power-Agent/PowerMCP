"""Bounded author-assignment YNyn mode; fake-engine creation, FT-52 bounded native readback archived."""
import math
import unittest
from unittest.mock import patch

import Agent_DIgSILENT as agent_module
import test_transformer_type_library as fixtures
import test_transformer_saturation_creator as saturation_fixtures


class YnynCreatorTest(unittest.TestCase):
    network = fixtures.EvEMTBenchTransformerTest.network
    call = fixtures.EvEMTBenchTransformerTest.call
    transformer_types = staticmethod(fixtures.EvEMTBenchTransformerTest.transformer_types)

    def setUp(self):
        saturation_fixtures.SaturationCreatorTest.setUp(self)
        p = patch.dict(fixtures.DEFAULTS, {
            'TypTr2': dict(fixtures.DEFAULTS['TypTr2'], zx0hl_n=100., rtox0_n=0., itapch=1),
            'ElmTr2': dict(fixtures.DEFAULTS['ElmTr2'], cgnd_l=1, re0tr_l=0., xe0tr_l=0.)})
        p.start()
        self.addCleanup(p.stop)

    def options(self, ratio=7.5, hz=50., **changes):
        return dict(dict(voltage_class='380/110', rated_power_mva=100., nominal_frequency_hz=hz,
            vector_group='YNyn', clock_number=0, seed=42, out_of_service=True,
            zero_sequence_model='ynyn_author_equivalent', r0_r1_ratio=1., x0_x1_ratio=ratio), **changes)

    def test_four_rows_both_frequencies_preview_create_readback(self):
        for ratio, limb, branch, mag in ((7.5, 3, False, 6.5), (2.4, 3, True, 1.7), (55., 5, False, 55.), (3.5, 5, True, 1.7)):
            for hz in (50., 60.):
                folder, grid, hv, lv, app = self.network(380., 110.)
                grid.SetAttribute('frnom', hz)
                preview = self.call(app, **self.options(ratio, hz))
                self.assertTrue(preview['success'], preview)
                self.assertFalse(preview['applied'])
                self.assertEqual(self.transformer_types(folder), [])
                zero = preview['item']['zero_sequence']
                self.assertEqual((zero['limb_selector'], zero['source_delta_sampling_branch'], zero['physical_internal_delta']), (limb, branch, False))
                self.assertEqual(zero['zx0hl_n'], mag)
                self.assertIn('FT-52', zero['validation'])
                result = self.call(app, confirmation=preview['confirmation_required'], **self.options(ratio, hz))
                self.assertTrue(result['success'], result)
                typ = self.transformer_types(folder)[0]
                for field, value in dict(zero['type_attributes'], **zero['derived_type_attributes']).items():
                    self.assertAlmostEqual(typ.GetAttribute(field), value)
                self.assertEqual((typ.GetAttribute('pfe'), typ.GetAttribute('curmg')), (0., 0.))
                self.assertAlmostEqual(typ.GetAttribute('r0pu'), .00405)
                self.assertAlmostEqual(typ.GetAttribute('x0pu'), ratio*math.sqrt(.15**2-.00405**2))
                tr = grid['ElmTr2'][0]
                self.assertEqual(tr.GetAttribute('outserv'), 1)
                for field, value in zero['element_attributes'].items():
                    self.assertEqual(tr.GetAttribute(field), value)

    def test_unchanged_plan_and_discovery_defaults(self):
        agent = agent_module.DIgSILENTAgent
        args = ('380/110', 100., 50., 'YNyn', 0, 'Type', 42)
        default = agent._evemtbench_transformer_plan(*args)
        self.assertEqual(default, agent._evemtbench_transformer_plan(*args, zero_sequence_model='unchanged'))
        self.assertNotIn('zero_sequence', default)
        self.assertGreater(default['parameters']['no_load_losses_kw'], 0.)
        listing = agent.list_evemtbench_components('transformer')
        self.assertEqual(listing['creation_parameters']['zero_sequence_model']['default'], 'unchanged')
        scope = listing['restricted_ynyn_author_creation']
        self.assertEqual(len(scope['midpoint_rows']), 4)
        self.assertFalse(scope['physical_internal_delta'])
        self.assertIn('FT-52', scope['validation'])

    def test_invalid_requests_rejected_before_connection(self):
        args = self.options()
        args.update(transformer_name='T', type_name='Type', high_voltage_bus_name='HV', low_voltage_bus_name='LV')
        changes = [dict(seed=43), dict(out_of_service=False), dict(rated_power_mva=160.), dict(vector_group='YNd'),
            dict(clock_number=11), dict(nominal_frequency_hz=55), dict(r0_r1_ratio=True), dict(r0_r1_ratio=1.01),
            dict(x0_x1_ratio=5.), dict(x0_x1_ratio=None), dict(x0_x1_ratio=float('nan')),
            dict(x0_x1_ratio=float('inf')), dict(x0_x1_ratio=True), dict(saturation_model='native_polynomial'),
            dict(voltage_class='Block'), dict(high_voltage_kv=380.)]
        with patch.object(agent_module.DIgSILENTAgent, '_get_application') as connect:
            for change in changes:
                result = agent_module.DIgSILENTAgent.create_evemtbench_transformer(**dict(args, **change))
                self.assertFalse(result['success'], (change, result))
            connect.assert_not_called()

    def test_unexpected_native_defaults_fail_without_overriding(self):
        for field, value in (('itrdr0', .5), ('itrdl0', .5), ('iIntDelta', 1)):
            defaults = dict(fixtures.DEFAULTS['TypTr2'], **{field: value})
            folder, grid, hv, lv, app = self.network(380., 110.)
            grid.SetAttribute('frnom', 50.)
            preview = self.call(app, **self.options())
            with patch.dict(fixtures.DEFAULTS, {'TypTr2': defaults}):
                result = self.call(app, confirmation=preview['confirmation_required'], **self.options())
            self.assertFalse(result['success'])
            self.assertTrue(result['rolled_back'], result)
            self.assertEqual(self.transformer_types(folder), [])

    def test_grounding_failure_rolls_back_only_owned_objects(self):
        folder, grid, hv, lv, app = self.network(380., 110.)
        grid.SetAttribute('frnom', 50.)
        grid.reject_attribute = 'cgnd_l'
        preview = self.call(app, **self.options())
        result = self.call(app, confirmation=preview['confirmation_required'], **self.options())
        self.assertFalse(result['success'])
        self.assertTrue(result['rolled_back'], result)
        self.assertEqual(self.transformer_types(folder), [])
        self.assertEqual(grid['ElmTr2'], [])
        self.assertEqual(hv['StaCubic'], [])
        self.assertEqual(lv['StaCubic'], [])

    def test_confirmation_does_not_authorize_another_row(self):
        folder, grid, hv, lv, app = self.network(380., 110.)
        grid.SetAttribute('frnom', 50.)
        preview = self.call(app, **self.options())
        result = self.call(app, confirmation=preview['confirmation_required'], **self.options(2.4))
        self.assertFalse(result['success'])
        self.assertEqual(self.transformer_types(folder), [])
