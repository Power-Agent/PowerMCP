"""Tests for engine-independent active-power balance reconciliation."""
import math

import pytest

from powermcp.power_balance import active_power_balance


def test_balanced_case_accounts_for_imports_exports_storage_and_losses():
    report = active_power_balance(
        generation_mw={"G1": 80.0},
        load_mw={"L1": 90.0},
        imports_mw={"tie-1": 20.0},
        exports_mw={"tie-2": 10.0},
        storage_charge_mw={"B1": 2.0},
        storage_discharge_mw={"B2": 5.0},
        losses_mw=3.0,
    )

    assert report["supply_mw"] == pytest.approx(105.0)
    assert report["demand_mw"] == pytest.approx(105.0)
    assert report["residual_mw"] == pytest.approx(0.0)
    assert report["balanced"] is True
    assert report["components"]["storage_charge_mw"] == pytest.approx(2.0)


def test_residual_sign_and_absolute_tolerance_are_explicit():
    excess = active_power_balance(
        generation_mw={"G1": 101.0},
        load_mw={"L1": 100.0},
        tolerance_mw=1.0,
    )
    shortfall = active_power_balance(
        generation_mw={"G1": 99.0},
        load_mw={"L1": 100.0},
        tolerance_mw=0.5,
    )

    assert excess["residual_mw"] == pytest.approx(1.0)
    assert excess["balanced"] is True
    assert shortfall["residual_mw"] == pytest.approx(-1.0)
    assert shortfall["balanced"] is False


def test_empty_boundary_is_zero_and_balanced():
    report = active_power_balance()
    assert report["supply_mw"] == 0.0
    assert report["demand_mw"] == 0.0
    assert report["balanced"] is True


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf, -math.inf])
def test_negative_or_nonfinite_component_values_are_rejected(bad):
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(generation_mw={"G1": bad})


@pytest.mark.parametrize("bad", [True, "12.0", None])
def test_non_numeric_component_values_are_rejected(bad):
    with pytest.raises(TypeError, match="real numeric"):
        active_power_balance(load_mw={"L1": bad})


@pytest.mark.parametrize("bad", [-0.1, math.nan, math.inf])
def test_invalid_losses_and_tolerances_are_rejected(bad):
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(losses_mw=bad)
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(tolerance_mw=bad)


def test_component_mapping_and_identifiers_are_validated():
    with pytest.raises(TypeError, match="must be a mapping"):
        active_power_balance(generation_mw=[("G1", 10.0)])
    with pytest.raises(ValueError, match="non-empty strings"):
        active_power_balance(load_mw={" ": 10.0})


def test_aggregation_overflow_is_rejected():
    with pytest.raises(ValueError, match="finite numeric range"):
        active_power_balance(generation_mw={"G1": 1e308, "G2": 1e308})


def test_cross_category_aggregation_overflow_is_rejected():
    with pytest.raises(ValueError, match="aggregated power balance"):
        active_power_balance(
            generation_mw={"G1": 1e308},
            imports_mw={"tie-1": 1e308},
        )


def test_negative_noise_within_tolerance_is_clamped_to_zero():
    report = active_power_balance(
        generation_mw={"G1": 30.0, "G2": -1e-12},
        load_mw={"L1": 30.0},
        losses_mw=-1.78e-15,
    )

    assert report["components"]["losses_mw"] == 0.0
    assert report["components"]["generation_mw"] == 30.0
    assert report["balanced"] is True


def test_negative_values_beyond_tolerance_are_still_rejected():
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(losses_mw=-1e-3, tolerance_mw=1e-6)
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(load_mw={"L1": -1e-3}, tolerance_mw=1e-6)
    with pytest.raises(ValueError, match="finite and non-negative"):
        active_power_balance(losses_mw=-1e-15, tolerance_mw=0.0)

