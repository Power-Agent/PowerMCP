"""find_components / validate_component_parameters / set_component_parameters.

The fake codecs below mirror the behaviour of mhi.pscad.form codecs (same
class names, same encode/decode/range semantics) so the suite runs without
mhi-pscad installed.
"""
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from pscad_mcp.tools.project_tools import (
    find_components,
    set_component_parameters,
    validate_component_parameters,
)


class IntCodec:
    def __init__(self, minimum=-2**31, maximum=2**31 - 1):
        self._range = range(minimum, maximum + 1)

    def range(self):
        return self._range

    def encode(self, value):
        if isinstance(value, str):
            value = int(value)
        if value in self._range:
            return str(value)
        raise ValueError("Out of range")


class RealCodec:
    def __init__(self, minimum=-1e308, maximum=1e308, units=None):
        self._min, self._max, self._units = minimum, maximum, units

    def range(self):
        return self._min, self._max

    def decode(self, value):
        try:
            return float(value.split("[")[0])
        except ValueError:
            return value

    def encode(self, value):  # like mhi: out-of-range errors are swallowed
        return str(value)


class MapCodec:
    def __init__(self, mapping):
        self._mapping = mapping

    def range(self):
        return frozenset(self._mapping)

    def encode(self, value):
        if value in self._mapping:
            return self._mapping[value]
        if str(value) in self._mapping.values():
            return str(value)
        raise ValueError(str(value))


class DefaultCodec:
    def range(self):
        return object

    def encode(self, value):
        return str(value)


def component_with(coding):
    component = MagicMock()
    component._param_codec.return_value._coding = coding
    return component


class ComponentParameterTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.pscad = MagicMock()
        self.project = MagicMock()
        self.pscad.project.return_value = self.project
        patcher = patch("pscad_mcp.tools.project_tools.pscad_manager")
        self.addCleanup(patcher.stop)
        patcher.start().pscad = self.pscad
        self.coding = {
            "Mode": IntCodec(),
            "Enable": IntCodec(0, 1),
            "Vmax": RealCodec(0.5, 1.5, "pu"),
            "Display": MapCodec({"NO": "0", "YES": "1"}),
            "Label": DefaultCodec(),
        }
        self.component = component_with(self.coding)
        self.project.component.return_value = self.component

    # --- find_components -------------------------------------------------

    async def test_find_passes_definition_positionally_and_qualifies_bare_names(self):
        found = MagicMock(iid=42, defn_name="Case:Block")
        found.parameters.return_value = {"Name": "B1"}
        self.project.find_all.return_value = [found]

        result = await find_components("Case", definition="Block")

        self.project.find_all.assert_called_once_with("Case:Block")
        self.assertEqual(result, [{"id": 42, "name": "B1", "definition": "Case:Block"}])

    async def test_find_does_not_qualify_builtins_or_their_aliases(self):
        pscad_types = types.ModuleType("mhi.pscad.types")
        pscad_types.BUILTIN_COMPONENTS = frozenset({"Bus", "Divider", "WireOrthogonal"})
        pscad_types.BUILTIN_COMPONENT_ALIAS = {"Wire": "WireOrthogonal"}
        modules = {"mhi": types.ModuleType("mhi"),
                   "mhi.pscad": types.ModuleType("mhi.pscad"),
                   "mhi.pscad.types": pscad_types}
        self.project.find_all.return_value = []
        with patch.dict(sys.modules, modules):
            for definition, expected in (("Divider", "Divider"), ("Wire", "Wire"),
                                         ("Bus", "Bus"), ("Block", "Case:Block")):
                with self.subTest(definition=definition):
                    self.project.find_all.reset_mock()
                    await find_components("Case", definition=definition)
                    self.project.find_all.assert_called_once_with(expected)

    async def test_find_uses_fallback_builtins_without_mhi_pscad(self):
        self.project.find_all.return_value = []
        with patch.dict(sys.modules, {"mhi.pscad.types": None}):  # import fails
            await find_components("Case", definition="Bus")
        self.project.find_all.assert_called_once_with("Bus")

    async def test_find_by_definition_and_name(self):
        self.project.find_all.return_value = []
        await find_components("Case", definition="master:pgb", name="Qref")
        self.project.find_all.assert_called_once_with("master:pgb", "Qref")

    async def test_find_by_name_only(self):
        self.project.find_all.return_value = []
        await find_components("Case", name="Ghost")
        self.project.find_all.assert_called_once_with(None, "Ghost")

    async def test_find_without_criteria_returns_error_without_calling_pscad(self):
        result = await find_components("Case")
        self.assertIn("error", result[0])
        self.project.find_all.assert_not_called()

    # --- validate_component_parameters ----------------------------------

    async def validate(self, **params):
        return await validate_component_parameters("Case", 7, params)

    async def test_integer_values(self):
        cases = {1: True, "2": True, 1e9: True, 0.5: False, 1e10: False, "abc": False}
        for value, expected in cases.items():
            with self.subTest(value=value):
                result = (await self.validate(Mode=value))["Mode"]
                self.assertIs(result["valid"], expected, result)
        self.assertFalse((await self.validate(Enable=2))["Enable"]["valid"])

    async def test_real_values_are_compared_with_the_range(self):
        self.assertTrue((await self.validate(Vmax=1.05))["Vmax"]["valid"])
        self.assertTrue((await self.validate(Vmax="1.1 [pu]"))["Vmax"]["valid"])
        out_of_range = (await self.validate(Vmax=2.0))["Vmax"]
        self.assertFalse(out_of_range["valid"])
        self.assertIn("outside", out_of_range["reason"])
        self.assertFalse((await self.validate(Vmax="xx"))["Vmax"]["valid"])
        self.assertFalse((await self.validate(Vmax=float("nan")))["Vmax"]["valid"])

    async def test_choice_values(self):
        self.assertTrue((await self.validate(Display="YES"))["Display"]["valid"])
        self.assertTrue((await self.validate(Display=1))["Display"]["valid"])
        self.assertFalse((await self.validate(Display=7))["Display"]["valid"])

    async def test_unknown_parameter_and_unconstrained_parameter(self):
        result = await self.validate(Missing=1, Label="anything")
        self.assertFalse(result["Missing"]["valid"])
        self.assertTrue(result["Label"]["valid"])

    async def test_falls_back_to_component_range_without_form_codec(self):
        component = MagicMock()
        component._param_codec.side_effect = AttributeError
        component.range.return_value = (0.0, 200.0)
        self.project.component.return_value = component
        self.assertTrue((await self.validate(KV=138.0))["KV"]["valid"])
        self.assertFalse((await self.validate(KV=300.0))["KV"]["valid"])

    # --- set_component_parameters ---------------------------------------

    async def test_set_refuses_invalid_values_and_changes_nothing(self):
        result = await set_component_parameters("Case", 7, {"Mode": 0.5, "Vmax": 1.0})
        self.assertFalse(result["updated"])
        self.assertEqual(list(result["invalid"]), ["Mode"])
        self.component.parameters.assert_not_called()

    async def test_set_valid_values(self):
        result = await set_component_parameters("Case", 7, {"Mode": 1})
        self.assertTrue(result["updated"])
        self.component.parameters.assert_called_once_with(parameters={"Mode": 1})

    async def test_set_force_skips_validation(self):
        result = await set_component_parameters("Case", 7, {"Mode": 0.5}, force=True)
        self.assertTrue(result["updated"])
        self.component.parameters.assert_called_once_with(parameters={"Mode": 0.5})


if __name__ == "__main__":
    unittest.main()
