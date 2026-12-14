from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

_CLASSIFICATIONS = {"secure", "limit_violations", "islanding", "power_flow_nonconvergence", "analysis_error"}
_SUMMARY_KEYS = {"secure": "secure", "limit_violations": "limit_violations", "islanding": "islanding", "power_flow_nonconvergence": "nonconvergent", "analysis_error": "errors"}
_VIOLATION_LISTS = ("voltage_violations", "line_overloads", "transformer_overloads")


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _audit_outcome(item: Mapping[str, Any], position: int) -> list[str]:
    label = item.get("contingency", f"results[{position}]")
    classification = item.get("classification")
    if classification not in _CLASSIFICATIONS:
        return [f"{label}: unsupported or missing classification {classification!r}"]
    errors: list[str] = []
    should_converge = classification in {"secure", "limit_violations"}
    if item.get("converged") is not should_converge:
        errors.append(f"{label}: converged must be {should_converge} for {classification!r}")
    violations = item.get("violations")
    if classification in {"secure", "limit_violations"}:
        if not isinstance(violations, Mapping):
            errors.append(f"{label}: converged result must include a violations mapping")
        else:
            populated = any(isinstance(violations.get(k), Sequence) and not isinstance(violations.get(k), (str, bytes)) and len(violations[k]) for k in _VIOLATION_LISTS)
            if classification == "secure" and populated:
                errors.append(f"{label}: secure classification contains explicit limit violations")
            if classification == "limit_violations" and not populated:
                errors.append(f"{label}: limit_violations classification has no explicit violations")
    if classification == "islanding":
        islands = item.get("unsupplied_islands")
        if islands is not None and (not isinstance(islands, Sequence) or isinstance(islands, (str, bytes)) or not islands):
            errors.append(f"{label}: unsupplied_islands must be non-empty when supplied")
        severity = violations.get("severity") if isinstance(violations, Mapping) else None
        unserved = severity.get("unserved_load_mw") if isinstance(severity, Mapping) else None
        if isinstance(unserved, bool) or not isinstance(unserved, (int, float)) or not math.isfinite(float(unserved)) or unserved < 0:
            errors.append(f"{label}: islanding result must report finite non-negative unserved_load_mw")
    if classification == "analysis_error" and not isinstance(item.get("error"), str):
        errors.append(f"{label}: analysis_error must include an error string")
    return errors


def audit_contingency_report(expected_contingency_ids: Iterable[str], report: Mapping[str, Any], *, expected_analysis_type: str) -> dict[str, Any]:
    """Check exact coverage and internal consistency of an N-1/N-2 report.

    Expected labels must be constructed independently from the selected
    in-service candidate universe, e.g. ``line_4`` or ``line_4+trafo_1``.
    Passing means complete and internally consistent, not electrically secure.
    """
    if expected_analysis_type not in {"N-1", "N-2"}:
        raise ValueError("expected_analysis_type must be 'N-1' or 'N-2'")
    if not isinstance(report, Mapping):
        raise TypeError("report must be a mapping")
    expected = [_identifier(x, "expected contingency ID") for x in expected_contingency_ids]
    if not expected:
        raise ValueError("expected_contingency_ids must not be empty")
    exp_counts = Counter(expected)
    repeated_expected = sorted(x for x, n in exp_counts.items() if n > 1)
    if repeated_expected:
        raise ValueError(f"expected_contingency_ids contains duplicates: {repeated_expected}")
    errors: list[str] = []
    if report.get("status") != "success":
        errors.append("top-level report status is not 'success'")
    if report.get("analysis_type") != expected_analysis_type:
        errors.append(f"analysis_type mismatch: expected {expected_analysis_type!r}, got {report.get('analysis_type')!r}")
    results = report.get("results")
    if not isinstance(results, Sequence) or isinstance(results, (str, bytes)):
        raise TypeError("report.results must be a sequence")
    actual: list[str] = []
    observed = Counter()
    for pos, item in enumerate(results):
        if not isinstance(item, Mapping):
            errors.append(f"results[{pos}] must be a mapping")
            continue
        try:
            actual.append(_identifier(item.get("contingency"), f"results[{pos}].contingency"))
        except ValueError as exc:
            errors.append(str(exc))
        observed[item.get("classification")] += 1
        errors.extend(_audit_outcome(item, pos))
    act_counts = Counter(actual)
    duplicate_ids = sorted(x for x, n in act_counts.items() if n > 1)
    unexpected = sorted(set(act_counts) - set(exp_counts))
    missing = sorted(set(exp_counts) - set(act_counts))
    errors.extend(f"duplicate contingency result: {x}" for x in duplicate_ids)
    errors.extend(f"unexpected contingency result: {x}" for x in unexpected)
    errors.extend(f"missing contingency result: {x}" for x in missing)
    declared_count = _count(report.get("contingency_count"))
    if declared_count is None:
        errors.append("contingency_count must be a non-negative integer")
    elif declared_count != len(results):
        errors.append(f"contingency_count mismatch: declared {declared_count}, observed {len(results)}")
    summary = report.get("summary")
    summary_counts: dict[str, int | None] = {}
    if not isinstance(summary, Mapping):
        errors.append("summary must be a mapping")
    else:
        for classification, key in _SUMMARY_KEYS.items():
            value = _count(summary.get(key))
            summary_counts[key] = value
            if value is None:
                errors.append(f"summary.{key} must be a non-negative integer")
            elif value != observed[classification]:
                errors.append(f"summary.{key} mismatch: declared {value}, observed {observed[classification]}")
    exact = sum(act_counts.get(x, 0) == 1 for x in expected)
    return {
        "status": "passed" if not errors else "failed",
        "complete": not (missing or unexpected or duplicate_ids),
        "analysis_type": expected_analysis_type,
        "expected_count": len(expected),
        "reported_count": len(results),
        "matched_exactly_once": exact,
        "coverage_fraction": exact / len(expected),
        "missing": missing,
        "unexpected": unexpected,
        "duplicates": duplicate_ids,
        "classification_counts": {key: observed[classification] for classification, key in _SUMMARY_KEYS.items()},
        "summary_counts": summary_counts,
        "errors": errors,
    }
