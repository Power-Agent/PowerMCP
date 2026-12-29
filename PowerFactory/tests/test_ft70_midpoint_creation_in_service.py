"""Verify the FT-70 archive with the checks of FT-69, which used the same runner."""

import unittest

import test_ft69_creation_in_service as o_ft69

# Rating in MVA and high voltage in kV of the transformers that an earlier mode also covers.
T_MAIN = ((.4, 20.), (20., 110.), (25., 110.))
T_BLOCK = ((20., 110.), (25., 345.), (100., 110.), (160., 345.), (600., 110.), (1000., 345.))


class FT70MidpointCreationInServiceTest(o_ft69.FT69CreationInServiceTest):
    FOLDER = "FT-70_midpoint_creation_in_service"
    TESTED_COMMIT = "594d958c824ee221261ba39a7144f7ddac41a6b3"
    MATRIX_SHA256 = "faf41025553c8509e4dcd65dbd81c7e3736910f7fc9a2c70f108a23dd170be68"
    I_LINKED = 3
    I_DEFAULT_CASE, I_PLANTED_CASE = 7, 10
    SET_GROUPS = {("Dyn", 5), ("YNd", 11)}
    L_MODES, L_SATURATION = [12, 0], [12, 0, 0]

    def test_cases_are_transformers_of_the_earlier_modes(self):
        l_cases = [(d["parameters"]["rated_power_mva"], d["parameters"]["high_voltage_kv"],
                    d["parameters"]["nominal_frequency_hz"]) for d in self.plan["rows"]]
        self.assertEqual(l_cases[:6], [(*t, f_hz) for t in T_MAIN for f_hz in (50., 60.)])
        self.assertEqual([t[:2] for t in l_cases[6:]], list(T_BLOCK))
        l_block = [d["options"]["voltage_class"] == "Block" for d in self.plan["rows"]]
        self.assertEqual(l_block, [False] * 6 + [True] * 6)
        self.assertEqual({d["type_readback"]["iLimb"] for d in self.plan["rows"][:6]}, {3})


if __name__ == "__main__":
    unittest.main()
