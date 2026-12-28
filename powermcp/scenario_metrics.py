"""Weighted scenario metrics for uncertainty-aware power-system studies."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field} must be a real number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _scenario_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("scenario IDs must be non-empty strings")
    return value.strip()


def _normalized_weights(values: Mapping[str, Any], weights: Mapping[str, Any] | None) -> dict[str, float]:
    if not isinstance(values, Mapping) or not values:
        raise ValueError("values must be a non-empty scenario-to-value mapping")
    clean = {_scenario_id(key): _finite(value, f"values[{key!r}]") for key, value in values.items()}
    if len(clean) != len(values):
        raise ValueError("scenario IDs must be unique after whitespace normalization")
    if weights is None:
        equal = 1.0 / len(clean)
        return {key: equal for key in clean}
    if not isinstance(weights, Mapping):
        raise TypeError("weights must be a scenario-to-weight mapping")
    normalized_keys: dict[str, Any] = {}
    duplicates: set[str] = set()
    for key, value in weights.items():
        scenario = _scenario_id(key)
        if scenario in normalized_keys:
            duplicates.add(scenario)
        normalized_keys[scenario] = value
    if duplicates:
        raise ValueError(
            f"weight scenario IDs must be unique after whitespace normalization (duplicates={sorted(duplicates)})"
        )
    if set(normalized_keys) != set(clean):
        missing = sorted(set(clean) - set(normalized_keys))
        extra = sorted(set(normalized_keys) - set(clean))
        raise ValueError(f"weights must match scenario IDs (missing={missing}, extra={extra})")
    raw = {key: _finite(weight, f"weights[{key!r}]") for key, weight in normalized_keys.items()}
    if any(weight < 0 for weight in raw.values()):
        raise ValueError("scenario weights must be non-negative")
    total = math.fsum(raw.values())
    if not math.isfinite(total) or total <= 0:
        raise ValueError("scenario weights must have a finite positive sum")
    return {key: weight / total for key, weight in raw.items()}


def _weighted_rows(values: Mapping[str, Any], normalized: Mapping[str, float]) -> list[tuple[float, float, str]]:
    """Return (value, weight, ID) rows for scenarios with positive weight."""
    rows = []
    for key, value in values.items():
        scenario = _scenario_id(key)
        weight = normalized[scenario]
        if weight > 0:
            rows.append((_finite(value, f"values[{key!r}]"), weight, scenario))
    return rows


def weighted_quantile(values: Mapping[str, Any], weights: Mapping[str, Any] | None, quantile: float) -> float:
    """Return the left-continuous weighted empirical quantile (inverse CDF).

    Zero-weight scenarios carry no probability mass and are ignored.
    """
    q = _finite(quantile, "quantile")
    if not 0 <= q <= 1:
        raise ValueError("quantile must lie in [0, 1]")
    normalized = _normalized_weights(values, weights)
    ordered = sorted(_weighted_rows(values, normalized), key=lambda row: (row[0], row[2]))
    if q == 0:
        return ordered[0][0]
    # Tolerate floating-point rounding in the cumulative sum, e.g. 0.7 + 0.1 < 0.8.
    target = q - 1e-12 * max(1.0, q)
    cumulative = 0.0
    for value, weight, _ in ordered:
        cumulative = math.fsum((cumulative, weight))
        if cumulative >= target:
            return value
    return ordered[-1][0]


def upper_tail_cvar(values: Mapping[str, Any], weights: Mapping[str, Any] | None, confidence: float) -> float:
    """Return empirical upper-tail CVaR, fractionally weighting the VaR atom.

    For confidence q, CVaR is the weighted average of the worst (1-q)
    probability mass. Fractional probability at the boundary avoids bias when
    a scenario has weight larger than the remaining tail mass.
    """
    q = _finite(confidence, "confidence")
    if not 0 <= q < 1:
        raise ValueError("confidence must lie in [0, 1)")
    normalized = _normalized_weights(values, weights)
    ordered = sorted(_weighted_rows(values, normalized), key=lambda row: (-row[0], row[2]))
    remaining = 1.0 - q
    weighted_sum: list[float] = []
    for value, weight, _ in ordered:
        take = min(weight, remaining)
        if take > 0:
            weighted_sum.append(value * take)
            remaining -= take
        if remaining <= 1e-15:
            break
    if remaining > 1e-12:
        raise ArithmeticError("unable to allocate upper-tail probability mass")
    result = math.fsum(weighted_sum) / (1.0 - q)
    if not math.isfinite(result):
        raise ValueError("CVaR calculation overflowed")
    return result


def scenario_risk_metrics(
    values: Mapping[str, Any],
    *,
    weights: Mapping[str, Any] | None = None,
    confidence: float = 0.95,
    limit: float | None = None,
    exceedance: str = "above",
) -> dict[str, Any]:
    """Summarize a scalar study metric across weighted operating scenarios.

    exceedance is above, below, or absolute when a limit is supplied. The
    output describes scenario risk; it does not prescribe planning criteria or
    imply that scenario probabilities are objectively calibrated.

    value_at_risk and upper_tail_cvar always measure the upper tail of the
    values, independent of exceedance. Zero-weight scenarios do not affect the
    weighted minimum, maximum, quantile or CVaR.
    """
    normalized_values = {
        _scenario_id(key): _finite(value, f"values[{key!r}]")
        for key, value in values.items()
    } if isinstance(values, Mapping) else {}
    if not normalized_values:
        raise ValueError("values must be a non-empty mapping")
    if len(normalized_values) != len(values):
        raise ValueError("scenario IDs must be unique after whitespace normalization")
    normalized = _normalized_weights(normalized_values, weights)
    q = _finite(confidence, "confidence")
    if not 0 <= q < 1:
        raise ValueError("confidence must lie in [0, 1)")
    ordered = sorted(
        ((key, value) for key, value in normalized_values.items() if normalized[key] > 0),
        key=lambda row: (row[1], row[0]),
    )
    mean = math.fsum(normalized[key] * value for key, value in normalized_values.items())
    if not math.isfinite(mean):
        raise ValueError("weighted mean calculation overflowed")
    result: dict[str, Any] = {
        "scenario_count": len(normalized_values),
        "weighted_mean": mean,
        "weighted_minimum": ordered[0][1],
        "weighted_maximum": ordered[-1][1],
        "quantile": q,
        "value_at_risk": weighted_quantile(normalized_values, normalized, q),
        "upper_tail_cvar": upper_tail_cvar(normalized_values, normalized, q),
        "normalized_weights": dict(sorted(normalized.items())),
    }
    if limit is not None:
        threshold = _finite(limit, "limit")
        if exceedance not in {"above", "below", "absolute"}:
            raise ValueError("exceedance must be above, below, or absolute")
        if exceedance == "above":
            probability = math.fsum(normalized[k] for k, v in normalized_values.items() if v > threshold)
        elif exceedance == "below":
            probability = math.fsum(normalized[k] for k, v in normalized_values.items() if v < threshold)
        else:
            probability = math.fsum(normalized[k] for k, v in normalized_values.items() if abs(v) > abs(threshold))
        result.update({"limit": threshold, "exceedance": exceedance, "exceedance_probability": probability})
    return result
