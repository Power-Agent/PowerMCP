"""Normalized, engine-agnostic comparison of power-flow results.

Engine adapters should convert native solver outputs into a :class:`ResultSnapshot`
before comparison. The comparator deliberately does not run solvers or infer unit
conversions: adapters must provide normalized values and matching stable element IDs.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from numbers import Real
from typing import Mapping


@dataclass(frozen=True)
class ResultSnapshot:
    """A normalized result set for one solved network case.

    `values` keys should identify both the element and quantity, for example
    `bus:BUS-1:vm_pu` or `branch:line:LINE-1:p_from_mw` (branch keys include
    the element class: `line`, `transformer` or `trafo3w`). Values must use the same
    units and sign conventions across engines.
    """

    engine: str
    case_id: str
    study_type: str
    base_mva: float
    converged: bool
    values: Mapping[str, float]
    topology_fingerprint: str | None = None


@dataclass(frozen=True)
class MetricTolerance:
    """Absolute-plus-relative tolerance for a normalized metric."""

    atol: float = 1e-6
    rtol: float = 1e-5

    def __post_init__(self) -> None:
        for name, value in (("atol", self.atol), ("rtol", self.rtol)):
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError(f"{name} must be a finite non-negative number")
            if not math.isfinite(float(value)) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative number")


@dataclass(frozen=True)
class MetricDifference:
    metric: str
    left_value: float
    right_value: float
    absolute_error: float
    allowed_error: float


@dataclass(frozen=True)
class ComparisonReport:
    left_engine: str
    right_engine: str
    compared: int
    differences: tuple[MetricDifference, ...]
    missing_from_left: tuple[str, ...]
    missing_from_right: tuple[str, ...]
    convergence_mismatch: bool
    both_converged: bool
    unused_tolerances: tuple[str, ...] = ()
    topology_mismatch: bool = False

    @property
    def passed(self) -> bool:
        return self.compared > 0 and not (
            self.differences
            or self.missing_from_left
            or self.missing_from_right
            or self.convergence_mismatch
            or not self.both_converged
            or self.unused_tolerances
            or self.topology_mismatch
        )


def _validate_snapshot(snapshot: ResultSnapshot, side: str) -> None:
    for name in ("engine", "case_id", "study_type"):
        value = getattr(snapshot, name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{side}.{name} must be a non-empty string")
    if isinstance(snapshot.base_mva, bool) or not isinstance(snapshot.base_mva, Real):
        raise TypeError(f"{side}.base_mva must be a finite positive number")
    if not math.isfinite(float(snapshot.base_mva)) or snapshot.base_mva <= 0:
        raise ValueError(f"{side}.base_mva must be a finite positive number")
    if not isinstance(snapshot.converged, bool):
        raise TypeError(f"{side}.converged must be a bool")
    if not isinstance(snapshot.values, Mapping):
        raise TypeError(f"{side}.values must be a mapping")
    if snapshot.topology_fingerprint is not None:
        if not isinstance(snapshot.topology_fingerprint, str):
            raise TypeError(f"{side}.topology_fingerprint must be a string or None")
        if not snapshot.topology_fingerprint.strip():
            raise ValueError(f"{side}.topology_fingerprint must be a non-empty string or None")
    for key, value in snapshot.values.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{side}.values contains an empty or non-string metric key")
        if isinstance(value, bool) or not isinstance(value, Real):
            raise TypeError(f"{side}.values[{key!r}] must be a real numeric value (bool is not allowed)")
        if not math.isfinite(float(value)):
            raise ValueError(f"{side}.values[{key!r}] must be finite")


def compare_snapshots(
    left: ResultSnapshot,
    right: ResultSnapshot,
    *,
    default_tolerance: MetricTolerance = MetricTolerance(),
    tolerances: Mapping[str, MetricTolerance] | None = None,
) -> ComparisonReport:
    """Compare two normalized results for the same case and study definition.

    Tolerances match exact metric keys first, then the quantity suffix after the
    final colon (for example, ``vm_pu``). For each common metric, a match
    requires ``error <= atol + rtol * max(abs(a), abs(b))``. Voltage-angle metrics
    in degrees use the shortest wrapped angular difference. Missing metrics,
    unused tolerance keys, topology-fingerprint availability/mismatch, and
    non-converged runs cannot produce a passing report. A comparison with no
    common metrics cannot pass. Legacy comparisons remain supported when both
    snapshots omit topology fingerprints.
    """
    _validate_snapshot(left, "left")
    _validate_snapshot(right, "right")
    if left.case_id != right.case_id:
        raise ValueError("cannot compare different case_id values")
    if left.study_type != right.study_type:
        raise ValueError("cannot compare different study_type values")
    if not math.isclose(left.base_mva, right.base_mva, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("cannot compare snapshots with different base_mva values")
    if not isinstance(default_tolerance, MetricTolerance):
        raise TypeError("default_tolerance must be a MetricTolerance")
    if tolerances is not None:
        if not isinstance(tolerances, Mapping):
            raise TypeError("tolerances must be a mapping of metric keys to MetricTolerance")
        for key, tolerance in tolerances.items():
            if not isinstance(key, str) or not key:
                raise ValueError("tolerance metric keys must be non-empty strings")
            if not isinstance(tolerance, MetricTolerance):
                raise TypeError(f"tolerances[{key!r}] must be a MetricTolerance")

    # A comparison is topology-verified only when both snapshots carry the
    # same fingerprint. Preserve legacy behaviour only when neither has one.
    topology_mismatch = (
        left.topology_fingerprint != right.topology_fingerprint
        if left.topology_fingerprint is not None or right.topology_fingerprint is not None
        else False
    )
    left_keys, right_keys = set(left.values), set(right.values)
    common = sorted(left_keys & right_keys)
    differences: list[MetricDifference] = []
    tolerance_map = tolerances or {}
    used_tolerances: set[str] = set()
    for metric in common:
        a, b = float(left.values[metric]), float(right.values[metric])
        suffix = metric.rsplit(":", 1)[-1]
        if metric in tolerance_map:
            tolerance = tolerance_map[metric]
            used_tolerances.add(metric)
        elif suffix in tolerance_map:
            tolerance = tolerance_map[suffix]
            used_tolerances.add(suffix)
        else:
            tolerance = default_tolerance
        absolute_error = abs(a - b)
        if suffix.lower() in {"va_deg", "va_degree", "angle_deg"}:
            absolute_error = abs((a - b + 180.0) % 360.0 - 180.0)
        allowed_error = tolerance.atol + tolerance.rtol * max(abs(a), abs(b))
        if absolute_error > allowed_error:
            differences.append(
                MetricDifference(metric, a, b, absolute_error, allowed_error)
            )

    return ComparisonReport(
        left_engine=left.engine,
        right_engine=right.engine,
        compared=len(common),
        differences=tuple(differences),
        missing_from_left=tuple(sorted(right_keys - left_keys)),
        missing_from_right=tuple(sorted(left_keys - right_keys)),
        convergence_mismatch=left.converged != right.converged,
        both_converged=left.converged and right.converged,
        unused_tolerances=tuple(sorted(set(tolerance_map) - used_tolerances)),
        topology_mismatch=topology_mismatch,
    )


def _canonical_topology_value(value: object) -> object:
    """Normalize a topology record value before JSON encoding.

    NumPy scalars (as read from pandapower/PyPSA tables) are unwrapped with
    ``.item()``; integral floats become ints so ``110.0`` and ``110`` hash alike.
    """
    if getattr(value, "ndim", None) == 0 and callable(getattr(value, "item", None)):
        value = value.item()
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        return {
            _canonical_topology_value(key): _canonical_topology_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_canonical_topology_value(item) for item in value]
    return value


def topology_fingerprint(
    *,
    buses: Mapping[str, Mapping[str, object]],
    branches: Mapping[str, Mapping[str, object]],
) -> str:
    """Hash canonical normalized bus and branch topology records.

    Supply stable IDs and connectivity/equipment metadata only, not operating
    point values. Callers are responsible for mapping both engines to the same
    canonical IDs and terminal conventions before generating fingerprints.

    Build records from topology identifiers and nominal ratings (bus IDs,
    terminal buses, element kind, ``vn_kv``, in-service flags), not from
    computed or unit-converted floats: floats are hashed exactly, so
    ``1.0000000000000002`` and ``1.0`` differ. Integral floats are hashed as
    ints (``110.0`` == ``110``) and NumPy scalars are unwrapped, so values read
    straight from engine tables are accepted.

    The hash is independent of mapping key order only. List order and branch
    end order are significant: ``{"from": "B1", "to": "B2"}`` differs from the
    reversed branch. Non-string record keys are stringified by JSON, so a key
    ``1`` collides with ``"1"``; use string keys.
    """
    if not isinstance(buses, Mapping) or not isinstance(branches, Mapping):
        raise TypeError("buses and branches must be mappings")
    for label, records in (("buses", buses), ("branches", branches)):
        for element_id, record in records.items():
            if not isinstance(element_id, str) or not element_id.strip():
                raise ValueError(f"{label} element IDs must be non-empty strings")
            if not isinstance(record, Mapping):
                raise TypeError(f"{label}[{element_id!r}] must be a mapping")
    try:
        encoded = json.dumps(
            _canonical_topology_value({"buses": buses, "branches": branches}),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("topology records must contain finite JSON-compatible values") from exc
    return hashlib.sha256(encoded).hexdigest()
