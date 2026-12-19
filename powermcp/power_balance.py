"""Engine-independent active-power balance reconciliation.

All quantities are non-negative MW magnitudes. Generation, imports and storage
discharge are supply terms; load, exports, storage charge and network losses
are demand terms. The caller defines the system boundary and supplies values
from solved results. This module does not run a solver, infer signs, estimate
losses, or perform reactive-power accounting.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Real
from typing import Any


def _component_total(values: Mapping[str, Real] | None, name: str) -> float:
    if values is None:
        return 0.0
    if not isinstance(values, Mapping):
        raise TypeError(f"{name} must be a mapping of component IDs to MW values")

    samples: list[float] = []
    for component_id, raw in values.items():
        if not isinstance(component_id, str) or not component_id.strip():
            raise ValueError(f"{name} component IDs must be non-empty strings")
        if isinstance(raw, bool) or not isinstance(raw, Real):
            raise TypeError(f"{name}[{component_id!r}] must be a real numeric MW value")
        value = float(raw)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name}[{component_id!r}] must be finite and non-negative")
        samples.append(value)

    try:
        total = math.fsum(samples)
    except OverflowError as exc:
        raise ValueError(f"{name} total is outside the finite numeric range") from exc
    if not math.isfinite(total):
        raise ValueError(f"{name} total is outside the finite numeric range")
    return total


def _nonnegative_scalar(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a real numeric MW value")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return result


def active_power_balance(
    *,
    generation_mw: Mapping[str, Real] | None = None,
    load_mw: Mapping[str, Real] | None = None,
    imports_mw: Mapping[str, Real] | None = None,
    exports_mw: Mapping[str, Real] | None = None,
    storage_charge_mw: Mapping[str, Real] | None = None,
    storage_discharge_mw: Mapping[str, Real] | None = None,
    losses_mw: Real = 0.0,
    tolerance_mw: Real = 1e-6,
) -> dict[str, Any]:
    """Reconcile active-power supply and demand at a caller-defined boundary.

    The signed residual is supply_mw - demand_mw. A positive residual
    indicates excess accounted supply; a negative residual indicates a
    shortfall. balanced is true when its absolute value is no greater than
    the explicit absolute tolerance. Component mappings use stable caller-
    supplied IDs and non-negative MW magnitudes.
    """
    totals = {
        "generation_mw": _component_total(generation_mw, "generation_mw"),
        "load_mw": _component_total(load_mw, "load_mw"),
        "imports_mw": _component_total(imports_mw, "imports_mw"),
        "exports_mw": _component_total(exports_mw, "exports_mw"),
        "storage_charge_mw": _component_total(storage_charge_mw, "storage_charge_mw"),
        "storage_discharge_mw": _component_total(storage_discharge_mw, "storage_discharge_mw"),
        "losses_mw": _nonnegative_scalar(losses_mw, "losses_mw"),
    }
    tolerance = _nonnegative_scalar(tolerance_mw, "tolerance_mw")

    try:
        supply = math.fsum((
            totals["generation_mw"],
            totals["imports_mw"],
            totals["storage_discharge_mw"],
        ))
        demand = math.fsum((
            totals["load_mw"],
            totals["exports_mw"],
            totals["storage_charge_mw"],
            totals["losses_mw"],
        ))
    except OverflowError as exc:
        raise ValueError("aggregated power balance is outside the finite numeric range") from exc
    residual = supply - demand
    if not all(math.isfinite(value) for value in (supply, demand, residual)):
        raise ValueError("aggregated power balance is outside the finite numeric range")

    return {
        "metric": "active_power_balance",
        "unit": "MW",
        "supply_mw": supply,
        "demand_mw": demand,
        "residual_mw": residual,
        "absolute_residual_mw": abs(residual),
        "tolerance_mw": tolerance,
        "balanced": abs(residual) <= tolerance,
        "components": totals,
        "sign_convention": "supply_positive_and_demand_positive_magnitudes",
        "scope": "caller_defined_system_boundary",
    }
