"""DC power-transfer and line-outage distribution factors.

The model is a transparent lossless DC approximation. Inputs use per-unit
series reactance and tap ratio; bus injections and reported sensitivities are
dimensionless MW/MW factors. This is not an AC power-flow or protection study.
"""
from __future__ import annotations

import math
import numbers
from collections.abc import Mapping, Sequence
from typing import Any


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"{field} must be a real number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _id(value: Any, field: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a valid bus/branch identifier")
    result = str(value).strip()
    if not result:
        raise ValueError(f"{field} must be non-empty")
    return result


def _components(bus_ids: list[str], branches: list[dict[str, Any]]) -> list[list[str]]:
    parent = {bus: bus for bus in bus_ids}

    def find(bus: str) -> str:
        while parent[bus] != bus:
            parent[bus] = parent[parent[bus]]
            bus = parent[bus]
        return bus

    for branch in branches:
        left = find(branch["from_bus"])
        right = find(branch["to_bus"])
        if left != right:
            parent[right] = left
    groups: dict[str, list[str]] = {}
    for bus in bus_ids:
        groups.setdefault(find(bus), []).append(bus)
    return sorted((sorted(group) for group in groups.values()), key=lambda group: group[0])


def compute_dc_ptdf(
    bus_ids: Sequence[Any],
    branches: Sequence[Mapping[str, Any]],
    *,
    slack_bus: Any,
    base_mva: float = 100.0,
) -> dict[str, Any]:
    """Compute branch PTDFs for injections at each non-slack bus balanced at slack.

    Each branch mapping requires branch_id, from_bus, to_bus, and x_pu.
    Optional tap_ratio defaults to 1.0 and in_service defaults to True.
    In-service passive branch reactances and tap ratios must be positive.

    Branches use the standard DC model (as in MATPOWER makeBdc): effective
    susceptance b = 1 / (x_pu * tap_ratio) enters the susceptance matrix
    symmetrically and branch flow is b * (theta_from - theta_to).

    base_mva is validated and echoed in the result only; the factors are
    dimensionless MW/MW ratios and do not depend on it.

    Phase-shifting transformer offsets affect base-case flows but not the
    linear derivative represented by PTDF. They are intentionally excluded
    from this sensitivity-only API.
    """
    try:
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("compute_dc_ptdf requires numpy") from exc

    buses = [_id(bus, "bus ID") for bus in bus_ids]
    if not buses or len(set(buses)) != len(buses):
        raise ValueError("bus_ids must be non-empty and unique after string normalization")
    slack = _id(slack_bus, "slack_bus")
    if slack not in buses:
        raise ValueError("slack_bus must appear in bus_ids")
    base = _finite(base_mva, "base_mva")
    if base <= 0:
        raise ValueError("base_mva must be positive")
    if not isinstance(branches, Sequence) or not branches:
        raise ValueError("branches must be a non-empty sequence")

    normalized: list[dict[str, Any]] = []
    branch_ids: set[str] = set()
    bus_set = set(buses)
    for position, raw in enumerate(branches):
        if not isinstance(raw, Mapping):
            raise TypeError(f"branches[{position}] must be a mapping")
        label = _id(raw.get("branch_id"), f"branches[{position}].branch_id")
        source = _id(raw.get("from_bus"), f"branches[{position}].from_bus")
        target = _id(raw.get("to_bus"), f"branches[{position}].to_bus")
        if label in branch_ids:
            raise ValueError(f"duplicate branch_id: {label}")
        branch_ids.add(label)
        if source not in bus_set or target not in bus_set:
            raise ValueError(f"branch {label!r} references an unknown bus")
        if source == target:
            raise ValueError(f"branch {label!r} cannot connect a bus to itself")
        status = raw.get("in_service", True)
        if not isinstance(status, bool):
            raise TypeError(f"branch {label!r} in_service must be boolean")
        if not status:
            continue
        x = _finite(raw.get("x_pu"), f"branch {label!r} x_pu")
        tap = _finite(raw.get("tap_ratio", 1.0), f"branch {label!r} tap_ratio")
        if x <= 0 or tap <= 0:
            raise ValueError(f"branch {label!r} requires positive x_pu and tap_ratio")
        normalized.append({
            "branch_id": label, "from_bus": source, "to_bus": target,
            "x_pu": x, "tap_ratio": tap,
        })
    if not normalized:
        raise ValueError("at least one in-service branch is required")

    islands = _components(buses, normalized)
    if len(islands) != 1:
        raise ValueError(
            "DC PTDF requires a single connected network; islands="
            + repr([group for group in islands if slack not in group])
        )

    index = {bus: position for position, bus in enumerate(buses)}
    n_bus = len(buses)
    bbus = np.zeros((n_bus, n_bus), dtype=float)
    for branch in normalized:
        i = index[branch["from_bus"]]
        j = index[branch["to_bus"]]
        susceptance = 1.0 / (branch["x_pu"] * branch["tap_ratio"])
        bbus[i, i] += susceptance
        bbus[i, j] -= susceptance
        bbus[j, i] -= susceptance
        bbus[j, j] += susceptance

    non_slack = [bus for bus in buses if bus != slack]
    reduced = bbus[np.ix_([index[bus] for bus in non_slack], [index[bus] for bus in non_slack])]
    injections = np.eye(len(non_slack), dtype=float)
    try:
        angles = np.linalg.solve(reduced, injections)
    except np.linalg.LinAlgError as exc:
        raise ValueError("reduced DC susceptance matrix is singular; check topology and branch data") from exc
    if not np.isfinite(angles).all():
        raise ValueError("DC angle solution contains non-finite values")

    ptdf: dict[str, dict[str, float]] = {}
    endpoints: dict[str, dict[str, str]] = {}
    for branch in normalized:
        i = index[branch["from_bus"]]
        j = index[branch["to_bus"]]
        susceptance = 1.0 / (branch["x_pu"] * branch["tap_ratio"])
        row = np.zeros(n_bus, dtype=float)
        row[i] = susceptance
        row[j] = -susceptance
        reduced_row = row[[index[bus] for bus in non_slack]]
        factors = reduced_row @ angles
        mapped = {bus: 0.0 for bus in buses}
        for bus, factor in zip(non_slack, factors):
            value = float(factor)
            if not math.isfinite(value):
                raise ValueError(f"PTDF overflow for branch {branch['branch_id']!r}")
            mapped[bus] = value
        ptdf[branch["branch_id"]] = mapped
        endpoints[branch["branch_id"]] = {
            "from_bus": branch["from_bus"],
            "to_bus": branch["to_bus"],
        }
    return {
        "model": "lossless_dc",
        "base_mva": base,
        "slack_bus": slack,
        "bus_order": buses,
        "branch_order": [item["branch_id"] for item in normalized],
        "branch_endpoints": endpoints,
        "ptdf": ptdf,
        "notes": [
            "Injection at a bus is balanced by withdrawal at the slack bus.",
            "PTDFs are dimensionless MW/MW factors in the declared branch orientation.",
            "AC losses, reactive power, voltage magnitude limits and phase-shifter base-flow offsets are not represented.",
        ],
    }


def compute_dc_lodf(
    ptdf_result: Mapping[str, Any],
    *,
    islanding_tolerance: float = 1e-9,
) -> dict[str, Any]:
    """Derive LODFs for outages represented in the PTDF result.

    Outages whose compensation denominator is within islanding_tolerance are
    flagged as islanding/singular; their off-diagonal LODFs are returned as
    None rather than an unbounded numerical value.
    """
    if not isinstance(ptdf_result, Mapping):
        raise TypeError("ptdf_result must be a mapping")
    tolerance = _finite(islanding_tolerance, "islanding_tolerance")
    if tolerance <= 0:
        raise ValueError("islanding_tolerance must be positive")
    ptdf = ptdf_result.get("ptdf")
    endpoints = ptdf_result.get("branch_endpoints")
    order = ptdf_result.get("branch_order")
    if not isinstance(ptdf, Mapping) or not isinstance(endpoints, Mapping) or not isinstance(order, Sequence):
        raise ValueError("ptdf_result is missing ptdf, branch_endpoints, or branch_order")
    lodf: dict[str, dict[str, float | None]] = {}
    islanding: list[str] = []
    for outage in order:
        if outage not in ptdf or outage not in endpoints:
            raise ValueError(f"PTDF result lacks branch {outage!r}")
        edge = endpoints[outage]
        source, target = edge.get("from_bus"), edge.get("to_bus")
        if source not in ptdf[outage] or target not in ptdf[outage]:
            raise ValueError(f"branch {outage!r} endpoints are not in its PTDF bus map")
        self_transfer = float(ptdf[outage][source]) - float(ptdf[outage][target])
        denominator = 1.0 - self_transfer
        if abs(denominator) <= tolerance:
            islanding.append(outage)
            lodf[outage] = {
                monitored: (-1.0 if monitored == outage else None)
                for monitored in order
            }
            continue
        factors: dict[str, float | None] = {}
        for monitored in order:
            if monitored == outage:
                factors[monitored] = -1.0
                continue
            if monitored not in ptdf:
                raise ValueError(f"PTDF result lacks monitored branch {monitored!r}")
            numerator = float(ptdf[monitored][source]) - float(ptdf[monitored][target])
            factor = numerator / denominator
            if not math.isfinite(factor):
                raise ValueError(f"LODF overflow for outage {outage!r}, monitored {monitored!r}")
            factors[monitored] = factor
        lodf[outage] = factors
    return {
        "model": "lossless_dc",
        "islanding_tolerance": tolerance,
        "lodf": lodf,
        "islanding_outages": islanding,
    }
