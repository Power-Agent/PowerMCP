"""Engine-independent, physics-grounded metrics for transient-stability studies.

The functions consume explicitly selected physical channels and never infer
channel meaning, convert units, or impose universal stability limits. Inputs
must be sampled on a common, strictly increasing time vector. Rotor angles
must be continuous (unwrapped) and expressed in electrical degrees.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from numbers import Real
from typing import Any


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must contain real numeric values")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must contain only finite values")
    return result


def _nonnegative(value: Any, name: str) -> float:
    result = _finite(value, name)
    if result < 0:
        raise ValueError(f"{name} must be non-negative")
    return result


def _series(
    time_s: Sequence[Real], values: Sequence[Real], name: str
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    if isinstance(time_s, (str, bytes)) or isinstance(values, (str, bytes)):
        raise TypeError("time_s and values must be numeric sequences")
    try:
        times = tuple(_finite(item, "time_s") for item in time_s)
        samples = tuple(_finite(item, name) for item in values)
    except TypeError:
        raise
    if len(times) < 2:
        raise ValueError("time_s must contain at least two samples")
    if len(samples) != len(times):
        raise ValueError(
            f"{name} has {len(samples)} samples; expected {len(times)} to match time_s"
        )
    if any(right <= left for left, right in zip(times, times[1:])):
        raise ValueError("time_s must be strictly increasing")
    return times, samples


def _event_index(times: tuple[float, ...], event_time_s: Real) -> int:
    event = _finite(event_time_s, "event_time_s")
    if event < times[0] or event > times[-1]:
        raise ValueError("event_time_s must lie within the sampled time interval")
    for index, timestamp in enumerate(times):
        if timestamp >= event:
            return index
    raise ValueError("event_time_s has no samples at or after the event")


def _settling_result(
    times: tuple[float, ...],
    values: tuple[float, ...],
    start_index: int,
    lower: float,
    upper: float,
    required_duration_s: float,
) -> dict[str, Any]:
    last_outside = max(
        (
            index for index in range(start_index, len(values))
            if values[index] < lower or values[index] > upper
        ),
        default=start_index - 1,
    )
    candidate = max(start_index, last_outside + 1)
    settled = (
        candidate < len(times)
        and times[-1] - times[candidate] >= required_duration_s
    )
    return {
        "settled": settled,
        "settling_time_s": times[candidate] if settled else None,
        "settling_band": [lower, upper],
        "settling_duration_s": required_duration_s,
    }


def frequency_response_metrics(
    time_s: Sequence[Real],
    frequency_hz: Sequence[Real],
    *,
    nominal_hz: Real,
    event_time_s: Real,
    settling_band_hz: Real,
    settling_duration_s: Real = 0.0,
) -> dict[str, Any]:
    """Calculate post-event frequency nadir, zenith, RoCoF and settling.

    RoCoF is the largest absolute adjacent-sample slope whose right endpoint
    is at or after the event. It is a sampled estimate, not a filtered
    protection-grade RoCoF measurement. Settling is measured against the
    caller-specified band around nominal frequency.
    """
    times, values = _series(time_s, frequency_hz, "frequency_hz")
    nominal = _finite(nominal_hz, "nominal_hz")
    if nominal <= 0:
        raise ValueError("nominal_hz must be positive")
    band = _nonnegative(settling_band_hz, "settling_band_hz")
    duration = _nonnegative(settling_duration_s, "settling_duration_s")
    start = _event_index(times, event_time_s)

    post = values[start:]
    post_times = times[start:]
    min_offset = min(range(len(post)), key=post.__getitem__)
    max_offset = max(range(len(post)), key=post.__getitem__)

    slopes = []
    event = _finite(event_time_s, "event_time_s")
    for index in range(1, len(times)):
        left_time, right_time = times[index - 1], times[index]
        if right_time <= event:
            continue
        if left_time < event < right_time:
            fraction = (event - left_time) / (right_time - left_time)
            value_at_event = values[index - 1] + fraction * (
                values[index] - values[index - 1]
            )
            slope = (values[index] - value_at_event) / (right_time - event)
        else:
            slope = (values[index] - values[index - 1]) / (
                right_time - left_time
            )
        slopes.append(abs(slope))
    max_rocof = max(slopes, default=0.0)
    settle = _settling_result(
        times, values, start, nominal - band, nominal + band, duration
    )
    return {
        "metric": "frequency_response",
        "unit": "Hz",
        "nominal_frequency_hz": nominal,
        "frequency_nadir_hz": post[min_offset],
        "frequency_nadir_time_s": post_times[min_offset],
        "frequency_zenith_hz": post[max_offset],
        "frequency_zenith_time_s": post_times[max_offset],
        "maximum_absolute_rocof_hz_per_s": max_rocof,
        **settle,
        "samples_after_event": len(post),
    }


def voltage_recovery_metrics(
    time_s: Sequence[Real],
    voltage_pu: Sequence[Real],
    *,
    event_time_s: Real,
    lower_limit_pu: Real,
    upper_limit_pu: Real,
    recovery_duration_s: Real = 0.0,
) -> dict[str, Any]:
    """Measure post-event voltage extrema and sustained return to caller limits."""
    times, values = _series(time_s, voltage_pu, "voltage_pu")
    lower = _finite(lower_limit_pu, "lower_limit_pu")
    upper = _finite(upper_limit_pu, "upper_limit_pu")
    if lower >= upper:
        raise ValueError("lower_limit_pu must be less than upper_limit_pu")
    duration = _nonnegative(recovery_duration_s, "recovery_duration_s")
    start = _event_index(times, event_time_s)

    post = values[start:]
    post_times = times[start:]
    min_offset = min(range(len(post)), key=post.__getitem__)
    max_offset = max(range(len(post)), key=post.__getitem__)
    recovery = _settling_result(times, values, start, lower, upper, duration)
    return {
        "metric": "voltage_recovery",
        "unit": "pu",
        "minimum_voltage_pu": post[min_offset],
        "minimum_voltage_time_s": post_times[min_offset],
        "maximum_voltage_pu": post[max_offset],
        "maximum_voltage_time_s": post_times[max_offset],
        "recovered_within_limits": recovery["settled"],
        "recovery_time_s": recovery["settling_time_s"],
        "recovery_band_pu": recovery["settling_band"],
        "recovery_duration_s": duration,
        "samples_after_event": len(post),
    }


def rotor_angle_separation_metrics(
    time_s: Sequence[Real],
    rotor_angles_deg: Mapping[str, Sequence[Real]],
    *,
    event_time_s: Real,
) -> dict[str, Any]:
    """Calculate maximum pairwise rotor-angle spread across supplied machines.

    Angle trajectories must be continuous/unwrapped and use the same reference
    frame and electrical-degree convention. The function does not unwrap,
    re-reference, or infer machine equivalence.
    """
    if not isinstance(rotor_angles_deg, Mapping) or len(rotor_angles_deg) < 2:
        raise ValueError("rotor_angles_deg must contain at least two machine channels")
    times = tuple(_finite(item, "time_s") for item in time_s)
    if len(times) < 2:
        raise ValueError("time_s must contain at least two samples")
    if any(right <= left for left, right in zip(times, times[1:])):
        raise ValueError("time_s must be strictly increasing")
    start = _event_index(times, event_time_s)

    normalized: dict[str, tuple[float, ...]] = {}
    for machine, raw_values in rotor_angles_deg.items():
        if not isinstance(machine, str) or not machine.strip():
            raise ValueError("machine identifiers must be non-empty strings")
        if machine in normalized:
            raise ValueError(f"duplicate machine identifier: {machine!r}")
        try:
            samples = tuple(_finite(item, f"rotor angle for {machine!r}") for item in raw_values)
        except TypeError:
            raise
        if len(samples) != len(times):
            raise ValueError(
                f"rotor angle channel {machine!r} has {len(samples)} samples; "
                f"expected {len(times)} to match time_s"
            )
        normalized[machine] = samples

    machine_ids = sorted(normalized)
    maximum = -1.0
    maximum_index = start
    maximum_pair: tuple[str, str] | None = None
    for index in range(start, len(times)):
        low_machine = min(machine_ids, key=lambda key: normalized[key][index])
        high_machine = max(machine_ids, key=lambda key: normalized[key][index])
        spread = normalized[high_machine][index] - normalized[low_machine][index]
        if spread > maximum:
            maximum = spread
            maximum_index = index
            maximum_pair = (low_machine, high_machine)

    return {
        "metric": "rotor_angle_separation",
        "unit": "electrical_deg",
        "maximum_separation_deg": maximum,
        "maximum_separation_time_s": times[maximum_index],
        "minimum_angle_machine": maximum_pair[0] if maximum_pair else None,
        "maximum_angle_machine": maximum_pair[1] if maximum_pair else None,
        "machine_count": len(normalized),
        "samples_after_event": len(times) - start,
        "angle_convention": "continuous_unwrapped_electrical_degrees",
    }
