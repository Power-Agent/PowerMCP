from __future__ import annotations

import math

import pytest

from powermcp.telemetry_quality import screen_telemetry_series


def test_clean_signal_passes_without_modifying_values():
    time = [0, 1, 2, 3]
    values = [1.0, 1.01, 1.0, 0.99]
    before = list(values)
    result = screen_telemetry_series(time, values, unit="pu", valid_min=0.9, valid_max=1.1)
    assert result["status"] == "passed"
    assert result["data_completeness"] == 1.0
    assert values == before


def test_missing_and_non_numeric_samples_are_separately_flagged():
    result = screen_telemetry_series(
        [0, 1, 2, 3], [1.0, None, float("nan"), "bad"], unit="MW"
    )
    assert result["missing_indices"] == [1, 2]
    assert result["invalid_value_indices"] == [3]
    assert result["valid_sample_count"] == 1
    assert result["status"] == "flagged"


def test_gap_bounds_and_rate_violations_are_reported():
    result = screen_telemetry_series(
        [0, 1, 5], [1.0, 1.2, 2.0], unit="pu",
        valid_min=0.95, valid_max=1.1,
        max_gap_s=2, max_abs_rate_per_s=0.15,
    )
    assert len(result["gaps"]) == 1
    assert len(result["bound_violations"]) == 2
    assert result["rate_violations"] == [{
        "interval_index": 0, "rate_per_s": pytest.approx(0.2), "limit_per_s": 0.15,
    }]


def test_hampel_detector_flags_an_isolated_spike():
    values = [10, 10, 10, 100, 10, 10, 10]
    result = screen_telemetry_series(
        list(range(len(values))), values, unit="MW",
        hampel_window=3, hampel_min_neighbors=3, hampel_sigma=3.0,
    )
    assert [row["index"] for row in result["hampel_outliers"]] == [3]


def test_hampel_absolute_floor_handles_quantized_constant_signal():
    values = [1.0, 1.0, 1.0, 1.05, 1.0, 1.0, 1.0]
    result = screen_telemetry_series(
        list(range(len(values))), values, unit="pu",
        hampel_window=3, hampel_absolute_floor=0.01,
    )
    assert [row["index"] for row in result["hampel_outliers"]] == [3]


@pytest.mark.parametrize("time", [
    [0], [0, 0, 1], [0, float("nan"), 2], [0, 2, 1],
])
def test_invalid_time_axis_is_rejected(time):
    with pytest.raises(ValueError):
        screen_telemetry_series(time, [1] * len(time), unit="MW")


def test_invalid_lengths_and_metadata_are_rejected():
    with pytest.raises(ValueError, match="equal lengths"):
        screen_telemetry_series([0, 1], [1], unit="MW")
    with pytest.raises(ValueError, match="unit"):
        screen_telemetry_series([0, 1], [1, 2], unit=" ")
    with pytest.raises(ValueError):
        screen_telemetry_series([0, 1], [1, 2], unit="MW", valid_min=2, valid_max=1)


def test_missing_samples_break_rate_calculation_instead_of_bridging_them():
    result = screen_telemetry_series(
        [0, 1, 2], [0.0, None, 100.0], unit="MW", max_abs_rate_per_s=1.0
    )
    assert result["rate_violations"] == []


def test_non_finite_limits_and_bad_window_settings_are_rejected():
    with pytest.raises(ValueError):
        screen_telemetry_series([0, 1], [0, 0], unit="pu", max_gap_s=float("inf"))
    with pytest.raises(ValueError):
        screen_telemetry_series([0, 1], [0, 0], unit="pu", hampel_window=-1)
