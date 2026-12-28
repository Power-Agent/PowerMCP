"""Quality screening for SCADA/PMU-like time-series before power-system studies.

This module flags questionable samples and intervals without silently
interpolating, clipping, or replacing measurements. It is solver-independent.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence, Set
from statistics import median
from typing import Any

# Relative tolerance so a gap or ramp exactly at its limit is not flagged
# because of floating-point rounding (e.g. 1/30 s PMU spacing).
_REL_TOL = 1e-9


def _scalar(value: Any) -> Any:
    """Unwrap numpy scalars (np.float32, np.int64, ...) to Python values."""
    if type(value).__module__ == "numpy" and getattr(value, "ndim", None) == 0 and hasattr(value, "item"):
        return value.item()
    return value


def _as_list(value: Any, name: str) -> list[Any]:
    """Accept ordered sequences, numpy arrays and pandas Series without importing them."""
    if isinstance(value, (str, bytes, bytearray, Set, Mapping)):
        raise TypeError(f"{name} must be a sequence")
    if getattr(value, "ndim", 1) != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, Iterable) or not hasattr(value, "__len__"):
        raise TypeError(f"{name} must be a sequence")
    return [_scalar(item) for item in value]


def _limit(value: Any, name: str, *, positive: bool = False) -> float | None:
    value = _scalar(value)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number")
    result = float(value)
    if not math.isfinite(result) or (positive and result <= 0):
        raise ValueError(f"{name} must be finite" + (" and positive" if positive else ""))
    return result


def _numeric(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def screen_telemetry_series(
    time_s: Sequence[Any],
    values: Sequence[Any],
    *,
    unit: str,
    valid_min: float | None = None,
    valid_max: float | None = None,
    max_gap_s: float | None = None,
    max_abs_rate_per_s: float | None = None,
    hampel_window: int = 0,
    hampel_sigma: float = 3.5,
    hampel_min_neighbors: int = 3,
    hampel_absolute_floor: float = 0.0,
) -> dict[str, Any]:
    """Flag missing data, gaps, bounds/rate violations and local outliers.

    Hampel detection uses neighboring finite samples and median absolute
    deviation (MAD). It is disabled when hampel_window is zero. A positive
    absolute floor makes the detector usable for quantized signals with MAD=0.

    This function reports findings only; it never edits or fills input data.
    """
    time_s = _as_list(time_s, "time_s")
    values = _as_list(values, "values")
    if len(time_s) != len(values) or len(time_s) < 2:
        raise ValueError("time_s and values must have equal lengths of at least two")
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError("unit must be a non-empty string")
    lower = _limit(valid_min, "valid_min")
    upper = _limit(valid_max, "valid_max")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("valid_min must not exceed valid_max")
    gap_limit = _limit(max_gap_s, "max_gap_s", positive=True)
    rate_limit = _limit(max_abs_rate_per_s, "max_abs_rate_per_s", positive=True)
    sigma = _limit(hampel_sigma, "hampel_sigma", positive=True)
    floor = _limit(hampel_absolute_floor, "hampel_absolute_floor")
    if floor is None or floor < 0:
        raise ValueError("hampel_absolute_floor must be finite and non-negative")
    if isinstance(hampel_window, bool) or not isinstance(hampel_window, int) or hampel_window < 0:
        raise ValueError("hampel_window must be a non-negative integer")
    if isinstance(hampel_min_neighbors, bool) or not isinstance(hampel_min_neighbors, int) or hampel_min_neighbors < 1:
        raise ValueError("hampel_min_neighbors must be a positive integer")

    times: list[float] = []
    for index, value in enumerate(time_s):
        number = _numeric(value)
        if number is None:
            raise ValueError(f"time_s[{index}] must be a finite real number")
        times.append(number)
    if any(right <= left for left, right in zip(times, times[1:])):
        raise ValueError("time_s must be strictly increasing")

    samples: list[float | None] = []
    missing_indices: list[int] = []
    invalid_value_indices: list[int] = []
    for index, value in enumerate(values):
        number = _numeric(value)
        samples.append(number)
        # Python ints are always finite; one too large for float is invalid.
        if value is None or (isinstance(value, float) and not math.isfinite(value)):
            missing_indices.append(index)
        elif number is None:
            invalid_value_indices.append(index)

    gaps = [
        {"interval_index": index, "start_s": times[index],
         "end_s": times[index + 1], "gap_s": times[index + 1] - times[index]}
        for index in range(len(times) - 1)
        if gap_limit is not None and times[index + 1] - times[index] > gap_limit * (1 + _REL_TOL)
    ]
    bounds = []
    for index, value in enumerate(samples):
        if value is None:
            continue
        if lower is not None and value < lower:
            bounds.append({"index": index, "value": value, "bound": lower, "kind": "below_minimum"})
        elif upper is not None and value > upper:
            bounds.append({"index": index, "value": value, "bound": upper, "kind": "above_maximum"})

    rate_violations = []
    if rate_limit is not None:
        # A long sampling gap invalidates an adjacent-sample rate estimate;
        # report the gap separately instead of treating its endpoints as
        # continuously observed measurements.
        gap_intervals = {item["interval_index"] for item in gaps}
        for index in range(len(samples) - 1):
            left, right = samples[index], samples[index + 1]
            if index in gap_intervals or left is None or right is None:
                continue
            rate = abs(right - left) / (times[index + 1] - times[index])
            if rate > rate_limit * (1 + _REL_TOL):
                rate_violations.append({
                    "interval_index": index,
                    "rate_per_s": rate,
                    "limit_per_s": rate_limit,
                })

    outliers = []
    if hampel_window:
        for index, value in enumerate(samples):
            if value is None:
                continue
            neighbors = [
                samples[j]
                for j in range(max(0, index - hampel_window), min(len(samples), index + hampel_window + 1))
                if j != index and samples[j] is not None
            ]
            if len(neighbors) < hampel_min_neighbors:
                continue
            center = median(neighbors)
            mad = median([abs(sample - center) for sample in neighbors])
            robust_sigma = 1.4826 * mad
            threshold = max(float(sigma) * robust_sigma, floor)
            deviation = abs(value - center)
            if deviation > threshold:
                outliers.append({
                    "index": index,
                    "value": value,
                    "neighbor_median": center,
                    "median_absolute_deviation": mad,
                    "deviation": deviation,
                    "threshold": threshold,
                })

    findings = bool(missing_indices or invalid_value_indices or gaps or bounds or rate_violations or outliers)
    valid_count = sum(value is not None for value in samples)
    return {
        "status": "flagged" if findings else "passed",
        "unit": unit.strip(),
        "sample_count": len(samples),
        "valid_sample_count": valid_count,
        "missing_indices": missing_indices,
        "invalid_value_indices": invalid_value_indices,
        "gaps": gaps,
        "bound_violations": bounds,
        "rate_violations": rate_violations,
        "hampel_outliers": outliers,
        "data_completeness": valid_count / len(samples),
    }
