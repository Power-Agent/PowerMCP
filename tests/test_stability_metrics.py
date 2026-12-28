"""Tests for engine-independent physics-based transient metrics."""
import math

import pytest

from powermcp.stability_metrics import (
    frequency_response_metrics,
    rotor_angle_separation_metrics,
    voltage_recovery_metrics,
)


def test_frequency_metrics_report_nadir_zenith_rocof_and_settling():
    result = frequency_response_metrics(
        [0.0, 0.1, 0.2, 0.4, 0.8, 1.2],
        [50.0, 49.8, 49.2, 49.7, 49.95, 50.0],
        nominal_hz=50.0,
        event_time_s=0.1,
        settling_band_hz=0.1,
        settling_duration_s=0.3,
    )
    assert result["frequency_nadir_hz"] == pytest.approx(49.2)
    assert result["frequency_nadir_time_s"] == pytest.approx(0.2)
    assert result["frequency_zenith_hz"] == pytest.approx(50.0)
    assert result["maximum_absolute_rocof_hz_per_s"] == pytest.approx(6.0)
    assert result["settled"] is True
    assert result["settling_time_s"] == pytest.approx(0.8)



def test_rocof_excludes_pre_event_slope():
    result = frequency_response_metrics(
        [0.0, 1.0, 2.0],
        [40.0, 50.0, 49.0],
        nominal_hz=50.0,
        event_time_s=1.0,
        settling_band_hz=0.1,
    )
    assert result["maximum_absolute_rocof_hz_per_s"] == pytest.approx(1.0)


def test_frequency_metrics_reject_settling_claim_without_enough_tail():
    result = frequency_response_metrics(
        [0, 1, 2], [50, 49, 50], nominal_hz=50,
        event_time_s=0, settling_band_hz=0.05, settling_duration_s=1.1,
    )
    assert result["settled"] is False
    assert result["settling_time_s"] is None


def test_frequency_metrics_ignore_pre_event_nadir():
    result = frequency_response_metrics(
        [0, 1, 2, 3], [45, 50, 49.5, 50], nominal_hz=50,
        event_time_s=1, settling_band_hz=0.1,
    )
    assert result["frequency_nadir_hz"] == pytest.approx(49.5)


def test_voltage_recovery_requires_sustained_in_band_tail():
    result = voltage_recovery_metrics(
        [0, 0.1, 0.2, 0.4, 0.8, 1.2],
        [1.0, 0.7, 0.82, 0.96, 1.01, 1.0],
        event_time_s=0.1,
        lower_limit_pu=0.9,
        upper_limit_pu=1.1,
        recovery_duration_s=0.3,
    )
    assert result["minimum_voltage_pu"] == pytest.approx(0.7)
    assert result["minimum_voltage_time_s"] == pytest.approx(0.1)
    assert result["recovered_within_limits"] is True
    assert result["recovery_time_s"] == pytest.approx(0.4)


def test_voltage_recovery_does_not_call_short_tail_recovered():
    result = voltage_recovery_metrics(
        [0, 1, 2], [1.0, 0.8, 1.0], event_time_s=0,
        lower_limit_pu=0.9, upper_limit_pu=1.1, recovery_duration_s=1.1,
    )
    assert result["recovered_within_limits"] is False
    assert result["recovery_time_s"] is None


def test_rotor_angle_separation_reports_worst_pair_and_time():
    result = rotor_angle_separation_metrics(
        [0, 1, 2, 3],
        {
            "G1": [0, 10, 20, 25],
            "G2": [0, 5, 30, 20],
            "G3": [0, -5, 0, 5],
        },
        event_time_s=1,
    )
    assert result["maximum_separation_deg"] == pytest.approx(30.0)
    assert result["maximum_separation_time_s"] == pytest.approx(2.0)
    assert result["minimum_angle_machine"] == "G3"
    assert result["maximum_angle_machine"] == "G2"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"nominal_hz": 0}, "nominal_hz must be positive"),
        ({"settling_band_hz": -0.1}, "settling_band_hz must be non-negative"),
    ],
)
def test_frequency_metrics_reject_invalid_limits(kwargs, message):
    options = {
        "nominal_hz": 50.0,
        "event_time_s": 0.0,
        "settling_band_hz": 0.1,
    }
    options.update(kwargs)
    with pytest.raises(ValueError, match=message):
        frequency_response_metrics([0, 1], [50, 49], **options)


def test_metrics_reject_event_outside_sampled_interval():
    with pytest.raises(ValueError, match="within the sampled time interval"):
        frequency_response_metrics(
            [0, 1], [50, 49], nominal_hz=50,
            event_time_s=2, settling_band_hz=0.1,
        )


def test_metrics_reject_nonfinite_and_boolean_samples():
    with pytest.raises(ValueError, match="finite"):
        frequency_response_metrics(
            [0, 1], [50, math.nan], nominal_hz=50,
            event_time_s=0, settling_band_hz=0.1,
        )
    with pytest.raises(TypeError, match="real numeric"):
        frequency_response_metrics(
            [0, 1], [50, True], nominal_hz=50,
            event_time_s=0, settling_band_hz=0.1,
        )


def test_rotor_angles_require_at_least_two_machines_and_matching_lengths():
    with pytest.raises(ValueError, match="at least two"):
        rotor_angle_separation_metrics([0, 1], {"G1": [0, 1]}, event_time_s=0)
    with pytest.raises(ValueError, match="expected 2 to match"):
        rotor_angle_separation_metrics(
            [0, 1], {"G1": [0, 1], "G2": [0]}, event_time_s=0
        )


def test_rotor_angles_reject_duplicate_machine_identifiers():
    # A custom Mapping can expose duplicate keys even though a dict cannot.
    class DuplicateKeys(dict):
        def items(self):
            return [("G1", [0, 1]), ("G1", [1, 2])]

        def __len__(self):
            return 2

    with pytest.raises(ValueError, match="duplicate machine"):
        rotor_angle_separation_metrics(
            [0, 1], DuplicateKeys(), event_time_s=0
        )



def test_undamped_oscillation_is_not_settled_by_default():
    times = [index / 100 for index in range(1001)]
    frequency = [50.0 + 0.5 * math.sin(2 * math.pi * time) for time in times]
    result = frequency_response_metrics(
        times, frequency, nominal_hz=50.0, event_time_s=0.0,
        settling_band_hz=0.036,
    )
    assert result["settled"] is False
    assert result["settling_duration_s"] == pytest.approx(1.0)


def test_rocof_excludes_interval_straddling_event():
    result = frequency_response_metrics(
        [0.0, 1.0, 2.0], [40.0, 50.0, 49.0],
        nominal_hz=50.0, event_time_s=0.999, settling_band_hz=0.1,
    )
    assert result["maximum_absolute_rocof_hz_per_s"] == pytest.approx(1.0)


def test_frequency_metrics_reject_per_unit_values_labelled_hz():
    with pytest.raises(ValueError, match="appears to be per-unit"):
        frequency_response_metrics(
            [0.0, 1.0], [1.0, 0.99], nominal_hz=50.0,
            event_time_s=0.0, settling_band_hz=0.01,
        )


def test_metrics_reject_near_duplicate_timestamps():
    with pytest.raises(ValueError, match="at least 1e-9"):
        frequency_response_metrics(
            [0.0, 1e-12, 1.0], [50.0, 49.9, 50.0],
            nominal_hz=50.0, event_time_s=0.0, settling_band_hz=0.1,
        )


def test_rotor_angles_reject_wrapped_ambiguous_spread():
    with pytest.raises(ValueError, match="exceeds 180"):
        rotor_angle_separation_metrics(
            [0.0, 1.0], {"G1": [179.0, 179.0], "G2": [-179.0, -179.0]},
            event_time_s=0.0,
        )


def test_rotor_angle_machine_ids_are_stripped_and_collisions_rejected():
    with pytest.raises(ValueError, match="after whitespace normalization"):
        rotor_angle_separation_metrics(
            [0.0, 1.0],
            {"G1": [0.0, 1.0], " G1 ": [1.0, 2.0]},
            event_time_s=0.0,
        )
