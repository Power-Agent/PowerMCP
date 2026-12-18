import math
import unittest

import importlib.util
from pathlib import Path
_spec = importlib.util.spec_from_file_location("ft41_synthetic", Path(__file__).resolve().parents[1] / "evidence/scripts/lab_transformer_emt_lossy_saturation_check.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)


def synthetic(mode=2, dt=50e-6, include_loss=True):
    retained = dict(strn=20., frnom=60., utrn_h=110., utrn_l=20., tr2cn_h="YN", tr2cn_l="D",
        nt2ag=11, iLimb=3, iIntDelta=0, iHyster=0, itrmt=mode, pfe=14.55,
        xmlin=240., xmair=.15, psi0=1.225, ksat=15)
    omega = 2*math.pi*60
    gm = retained["pfe"] / 20000
    rows = []
    for i in range(round(.1/dt) + 1):
        t = i*dt
        common = .002*math.sin(3*omega*t)
        row = [t]
        for j in range(3):
            angle = omega*t + j*2*math.pi/3
            core_flux = 1.6*math.sin(angle)
            raw_voltage = 1.6*math.cos(angle) + .006*math.cos(3*omega*t)
            nonlinear = probe.reference_current(core_flux, 240., .15, 1.225, 15, mode)
            row.extend([core_flux + common, nonlinear + (gm*raw_voltage if include_loss else 0)])
        rows.append(row)
    return rows, retained


class LossyTest(unittest.TestCase):
    def test_derivative_nonuniform_quadratic(self):
        trace = [[t, t*t] for t in (0., .2, .7)]
        self.assertAlmostEqual(probe.derivative(trace, 1, 1), .4)

    def test_linear_and_saturated_lossy_controls_at_both_steps(self):
        for mode in (0, 2):
            for step in (50e-6, 25e-6):
                with self.subTest(mode=mode, step=step):
                    trace, typ = synthetic(mode, step)
                    report = probe.analyze(trace, typ, mode)
                    self.assertTrue(report["reference_passed"])
                    self.assertEqual(report["saturation_exercised"], mode == 2)
                    self.assertEqual(len(report["reference_trace"][0]), 19)
                    self.assertTrue(all(p["loss_branch_passed"] for p in report["phases"]))

    def test_omitted_iron_loss_cannot_pass(self):
        trace, typ = synthetic(include_loss=False)
        report = probe.analyze(trace, typ, 2)
        self.assertFalse(report["reference_passed"])
        self.assertTrue(all(not p["loss_branch_passed"] for p in report["phases"]))

    def test_derivative_error_decreases_with_step_refinement(self):
        errors = []
        for step in (50e-6, 25e-6):
            trace, typ = synthetic(0, step)
            result = probe.analyze(trace, typ, 0)
            errors.append(max(p["loss_branch_max_abs_error_pu"] for p in result["phases"]))
        self.assertLess(errors[1], .3*errors[0])

    def test_lossless_or_other_configuration_rejected(self):
        trace, typ = synthetic()
        for changes in (dict(pfe=0), dict(frnom=50), dict(iLimb=5), dict(iIntDelta=1)):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                probe.analyze(trace, dict(typ, **changes), 2)

    def test_changed_total_current_fails(self):
        trace, typ = synthetic()
        for row in trace:
            row[2] += .1
        self.assertFalse(probe.analyze(trace, typ, 2)["reference_passed"])


if __name__ == "__main__":
    unittest.main()
