from __future__ import annotations

import pytest

from powermcp.contingency_audit import audit_contingency_report


def secure(label: str) -> dict:
    return {
        "contingency": label,
        "converged": True,
        "classification": "secure",
        "violations": {
            "voltage_violations": [],
            "line_overloads": [],
            "transformer_overloads": [],
            "severity": {"unserved_load_mw": 0.0},
        },
    }


def make_report(results: list[dict], analysis_type: str = "N-1") -> dict:
    mapping = {
        "secure": "secure", "limit_violations": "limit_violations",
        "islanding": "islanding", "power_flow_nonconvergence": "nonconvergent",
        "analysis_error": "errors",
    }
    summary = {key: 0 for key in mapping.values()}
    for item in results:
        summary[mapping[item["classification"]]] += 1
    return {"status": "success", "analysis_type": analysis_type,
            "contingency_count": len(results), "summary": summary, "results": results}


def test_complete_n1_report_passes_and_reports_full_coverage():
    report = make_report([secure("line_0"), secure("line_1")])
    result = audit_contingency_report(["line_0", "line_1"], report, expected_analysis_type="N-1")
    assert result["status"] == "passed"
    assert result["complete"] is True
    assert result["coverage_fraction"] == 1.0


def test_missing_case_fails_even_when_result_count_is_self_consistent():
    report = make_report([secure("line_0")])
    result = audit_contingency_report(["line_0", "line_1"], report, expected_analysis_type="N-1")
    assert result["status"] == "failed"
    assert result["missing"] == ["line_1"]
    assert result["coverage_fraction"] == 0.5


def test_duplicate_and_unexpected_cases_are_reported():
    report = make_report([secure("line_0"), secure("line_0"), secure("line_99")])
    result = audit_contingency_report(["line_0"], report, expected_analysis_type="N-1")
    assert result["duplicates"] == ["line_0"]
    assert result["unexpected"] == ["line_99"]
    assert result["status"] == "failed"


def test_summary_mismatch_fails_even_with_complete_case_coverage():
    report = make_report([secure("line_0")])
    report["summary"]["secure"] = 0
    result = audit_contingency_report(["line_0"], report, expected_analysis_type="N-1")
    assert result["complete"] is True
    assert result["status"] == "failed"
    assert any("summary.secure mismatch" in error for error in result["errors"])


def test_declared_result_count_must_match_actual_results():
    report = make_report([secure("line_0")])
    report["contingency_count"] = 2
    result = audit_contingency_report(["line_0"], report, expected_analysis_type="N-1")
    assert result["status"] == "failed"
    assert any("contingency_count mismatch" in error for error in result["errors"])


def test_n2_labels_are_audited_without_implicit_reordering():
    labels = ["line_0+trafo_1", "line_1+line_2"]
    report = make_report([secure(x) for x in labels], "N-2")
    result = audit_contingency_report(labels, report, expected_analysis_type="N-2")
    assert result["status"] == "passed"


def test_limit_violation_classification_requires_an_explicit_violation():
    item = secure("line_0")
    item["classification"] = "limit_violations"
    result = audit_contingency_report(["line_0"], make_report([item]), expected_analysis_type="N-1")
    assert result["status"] == "failed"
    assert any("has no explicit violations" in error for error in result["errors"])


def test_secure_classification_cannot_hide_explicit_violations():
    item = secure("line_0")
    item["violations"]["line_overloads"] = [{"index": 3, "loading_percent": 110}]
    result = audit_contingency_report(["line_0"], make_report([item]), expected_analysis_type="N-1")
    assert result["status"] == "failed"


def test_invalid_inputs_are_rejected():
    with pytest.raises(ValueError, match="must not be empty"):
        audit_contingency_report([], make_report([]), expected_analysis_type="N-1")
    with pytest.raises(ValueError, match="duplicates"):
        audit_contingency_report(["line_0", "line_0"], make_report([]), expected_analysis_type="N-1")
    with pytest.raises(ValueError, match="N-1"):
        audit_contingency_report([], {}, expected_analysis_type="N-3")
