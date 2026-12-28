from __future__ import annotations

import math

import pytest

from powermcp.scenario_metrics import (
    scenario_risk_metrics, upper_tail_cvar, weighted_quantile,
)


def test_equal_weight_mean_quantile_and_cvar():
    values = {"normal": 1.0, "stressed": 2.0, "extreme": 10.0}
    result = scenario_risk_metrics(values, confidence=2 / 3)
    assert result["weighted_mean"] == pytest.approx(13 / 3)
    assert result["value_at_risk"] == 2.0
    assert result["upper_tail_cvar"] == pytest.approx(10.0)


def test_weighted_quantile_uses_left_continuous_inverse_cdf():
    values = {"a": 1, "b": 5, "c": 9}
    weights = {"a": 0.2, "b": 0.3, "c": 0.5}
    assert weighted_quantile(values, weights, 0.2) == 1
    assert weighted_quantile(values, weights, 0.21) == 5
    assert weighted_quantile(values, weights, 1.0) == 9


def test_cvar_fractionally_weights_boundary_scenario():
    values = {"low": 0.0, "middle": 10.0, "high": 100.0}
    weights = {"low": 0.7, "middle": 0.2, "high": 0.1}
    # Worst 15%: all of high (10%) and 5% of middle (5%).
    assert upper_tail_cvar(values, weights, 0.85) == pytest.approx(70.0)


def test_limit_exceedance_probability_is_weighted():
    result = scenario_risk_metrics(
        {"base": 90, "peak": 115, "outage": 130},
        weights={"base": 0.5, "peak": 0.3, "outage": 0.2},
        limit=100,
        exceedance="above",
    )
    assert result["exceedance_probability"] == pytest.approx(0.5)


def test_below_and_absolute_exceedance_modes():
    below = scenario_risk_metrics({"a": -5, "b": 2}, limit=0, exceedance="below")
    absolute = scenario_risk_metrics({"a": -5, "b": 2}, limit=3, exceedance="absolute")
    assert below["exceedance_probability"] == pytest.approx(0.5)
    assert absolute["exceedance_probability"] == pytest.approx(0.5)


@pytest.mark.parametrize("weights", [
    {"a": 1}, {"a": -1, "b": 1}, {"a": 0, "b": 0},
    {"a": float("nan"), "b": 1}, {"a": True, "b": 1},
])
def test_invalid_weights_are_rejected(weights):
    with pytest.raises((TypeError, ValueError)):
        scenario_risk_metrics({"a": 1, "b": 2}, weights=weights)


def test_invalid_values_and_confidence_are_rejected():
    with pytest.raises(ValueError):
        scenario_risk_metrics({})
    with pytest.raises((TypeError, ValueError)):
        scenario_risk_metrics({"a": float("inf")})
    with pytest.raises(ValueError):
        scenario_risk_metrics({"a": 1}, confidence=1.0)
    with pytest.raises(ValueError):
        weighted_quantile({"a": 1}, None, 1.1)


def test_zero_weight_scenarios_do_not_affect_risk_metrics():
    result = scenario_risk_metrics(
        {"base": 1, "zero_probability": 1e9},
        weights={"base": 1, "zero_probability": 0},
        confidence=0.5,
    )
    assert result["weighted_mean"] == 1
    assert result["value_at_risk"] == 1
    assert result["upper_tail_cvar"] == 1


def test_scenario_ids_must_be_unique_after_normalization():
    with pytest.raises(ValueError, match="unique"):
        scenario_risk_metrics({"base": 1, " base ": 2})


def test_zero_weight_scenarios_do_not_affect_extremes_or_zero_quantile():
    result = scenario_risk_metrics(
        {"base": 1, "zp": 1e9, "zn": -1e9},
        weights={"base": 1, "zp": 0, "zn": 0},
        confidence=0,
    )
    assert result["weighted_maximum"] == 1
    assert result["weighted_minimum"] == 1
    assert result["value_at_risk"] == 1
    assert result["upper_tail_cvar"] == 1


def test_public_functions_accept_whitespace_padded_ids():
    assert weighted_quantile({" a ": 1, "b": 2}, None, 0.5) == 1
    assert upper_tail_cvar({" a ": 1, "b": 2}, {"a": 1, " b": 1}, 0.5) == pytest.approx(2.0)


def test_weighted_quantile_tolerates_cumulative_rounding():
    # 0.7 + 0.1 < 0.8 in binary floating point; the 0.8 quantile is still b.
    values = {"a": 1, "b": 2, "c": 3}
    weights = {"a": 0.7, "b": 0.1, "c": 0.2}
    assert weighted_quantile(values, weights, 0.8) == 2
    assert upper_tail_cvar(values, weights, 0.8) == pytest.approx(3.0)


def test_duplicate_weight_ids_are_named_in_error():
    with pytest.raises(ValueError, match=r"duplicates=\['a'\]"):
        scenario_risk_metrics({"a": 1, "b": 2}, weights={"a": 1, " a": 1, "b": 1})
