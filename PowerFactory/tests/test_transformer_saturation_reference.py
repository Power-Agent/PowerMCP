import math
import unittest
from unittest.mock import MagicMock, patch

import importlib.util
from pathlib import Path
_spec = importlib.util.spec_from_file_location("ft40_probe_tests", Path(__file__).resolve().parents[1] / "evidence/scripts/lab_transformer_emt_saturation_check.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)


class ReferenceTest(unittest.TestCase):
    def test_discovery_only_is_default(self):
        self.assertTrue(probe.DISCOVERY_ONLY)

    def test_initialization_precedes_channel_discovery_and_registers_all(self):
        app, ldf, inc, tr, result = [MagicMock() for _ in range(5)]
        order = []
        ldf.Execute.side_effect = lambda: order.append("loadflow") or 0
        inc.Execute.side_effect = lambda: order.append("emt_initialization") or 0
        result.AddVariable.return_value = 0
        channels = ["c:" + symbol + phase for phase in "abc" for symbol in ("psim_", "im_")]
        def find(obj, records):
            self.assertEqual(order, ["loadflow", "emt_initialization"])
            return channels
        report = {}
        isolation = MagicMock()
        with patch.object(probe, "find_channels", side_effect=find):
            found = probe.initialize_and_discover(app, ldf, inc, tr, result, isolation, report)
        self.assertEqual(found, channels)
        self.assertTrue(report["channel_discovery_passed"])
        self.assertEqual(result.AddVariable.call_count, 6)
        self.assertEqual(isolation.call_count, 2)

    def test_failed_initialization_never_checks_or_registers_channels(self):
        app, ldf, inc, tr, result = [MagicMock() for _ in range(5)]
        ldf.Execute.return_value = 0
        inc.Execute.return_value = 1
        report = {}
        with patch.object(probe, "find_channels") as find:
            with self.assertRaisesRegex(RuntimeError, "returned 1"):
                probe.initialize_and_discover(app, ldf, inc, tr, result, lambda: None, report)
        find.assert_not_called()
        result.AddVariable.assert_not_called()
        self.assertFalse(report["initialization"]["emt_completed"])

    def test_missing_channels_collects_every_phase_before_stopping(self):
        obj = MagicMock()
        obj.GetAttributeUnit.return_value = None
        obj.GetAttributeDescription.return_value = None
        obj.GetAttributeType.return_value = -1
        records = []
        with self.assertRaisesRegex(RuntimeError, "psim_a.*im_c"):
            probe.find_channels(obj, records)
        self.assertEqual(len(records), 6)
        self.assertTrue(all(len(r["attempts"]) == 4 for r in records))

    def test_linear_has_no_peak_or_sqrt2_rescaling(self):
        self.assertAlmostEqual(probe.reference_current(1.2, 240., .15, 1.225, 15, 0), .005)

    def test_polynomial_is_odd_and_zero_at_origin(self):
        args = (240., .15, 1.225, 15, 2)
        self.assertEqual(probe.reference_current(0., *args), 0.)
        for value in (.2, 1.2, 1.4, 2.):
            self.assertAlmostEqual(probe.reference_current(value, *args), -probe.reference_current(-value, *args))

    def test_knee_value_and_slope_match_documented_join(self):
        xm, xa, p0, k = 240., .15, 1.225, 15
        knee = (k + 1) / k * p0
        # At the join, (Psi/Psi_internal)^k=(Xm/Xair-1)/(k+1).
        expected = knee / xm * (1 + (xm / xa - 1) / (k + 1))
        self.assertAlmostEqual(probe.reference_current(knee, xm, xa, p0, k, 2), expected)
        step = 1e-8
        left = (expected - probe.reference_current(knee - step, xm, xa, p0, k, 2)) / step
        right = (probe.reference_current(knee + step, xm, xa, p0, k, 2) - expected) / step
        self.assertAlmostEqual(left, 1 / xa, places=5)
        self.assertAlmostEqual(right, 1 / xa, places=5)

    def test_air_core_continuation_is_linear(self):
        a = probe.reference_current(2., 240., .15, 1.225, 15, 2)
        b = probe.reference_current(3., 240., .15, 1.225, 15, 2)
        self.assertAlmostEqual(b - a, 1 / .15)

    def test_invalid_reference_inputs_rejected(self):
        for args in ((math.nan, 240., .15, 1.225, 15, 2), (1., 0., .15, 1.225, 15, 2),
                     (1., 240., 250., 1.225, 15, 2), (1., 240., .15, 1.225, 15, 1)):
            with self.assertRaises(ValueError):
                probe.reference_current(*args)

    def trace(self, bad=False):
        rows = []
        for i in range(2001):
            t = i * .00005
            row = [t]
            for phase in range(3):
                flux = math.sin(2 * math.pi * 60 * t + phase * 2 * math.pi / 3)
                row.extend([flux, 0. if bad else flux / 240.])
            rows.append(row)
        return rows

    def test_linear_control_and_bad_current_discrimination(self):
        retained = dict(xmlin=240., xmair=.15, psi0=1.225, ksat=15,
                        strn=20., frnom=60., utrn_h=110., utrn_l=20., tr2cn_h="YN", tr2cn_l="D",
                        nt2ag=11, iLimb=3, iIntDelta=0, iHyster=0, pfe=0., itrmt=0)
        good = probe.analyze(self.trace(), retained, 0)
        self.assertTrue(good["reference_passed"])
        self.assertFalse(good["saturation_exercised"])
        self.assertFalse(probe.analyze(self.trace(bad=True), retained, 0)["reference_passed"])

    def test_truncated_trace_is_not_a_pass(self):
        with self.assertRaises(RuntimeError):
            probe.analyze(self.trace()[:100], dict(), 0)

    def test_missing_result_variable_stops_and_releases(self):
        result = MagicMock()
        result.Load.return_value = 0
        result.Release.return_value = 0
        result.FindColumn.return_value = -1
        with self.assertRaisesRegex(RuntimeError, "absent"):
            probe.read_trace(result, MagicMock(), ["c:psim_a"])
        result.Release.assert_called_once()

    def test_channel_unit_or_description_mismatch_rejected(self):
        obj = MagicMock()
        obj.GetAttributeUnit.return_value = "kA"
        obj.GetAttributeDescription.return_value = "Magnetising current"
        obj.GetAttributeType.return_value = 2
        attempts = []
        with self.assertRaisesRegex(RuntimeError, "No verified"):
            probe.find_channels(obj, attempts)
        self.assertIsNone(attempts[0]["chosen"])

    def test_wrong_project_stops_before_creating(self):
        app = MagicMock()
        app.GetActiveProject.return_value.GetFullName.return_value = "wrong"
        result = probe.run(app)
        self.assertFalse(result["success"])
        app.GetProjectFolder.assert_not_called()
        self.assertFalse(result["calculations_run"])


if __name__ == "__main__":
    unittest.main()
