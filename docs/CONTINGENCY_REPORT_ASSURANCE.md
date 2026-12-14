# Contingency report assurance

`powermcp.contingency_audit.audit_contingency_report` is an independent
post-run auditor for N-1 and N-2 reports. It does not execute power flow and
does not replace the existing pandapower security assessment.

## Why this is separate from security classification

A report can show every *reported* contingency as secure while omitting one or
more required outages. A summary can also disagree with its detailed results.
These are reporting-integrity failures even when individual power-flow results
are numerically valid.

The auditor checks that every expected contingency is reported exactly once,
no unexpected label appears, the top-level count matches the results list,
classification totals match the summary, convergence flags agree with
classifications, and secure/violating classifications agree with their
explicit violation lists. Islanding outcomes must include finite,
non-negative unserved load.

## Example

Build the expected labels from the independently selected in-service element
universe and outage combinations. Do not build expectations from the result
list, because that hides missing cases.

```python
from powermcp.contingency_audit import audit_contingency_report

report = run_n2_security_assessment(net, max_contingencies=5000)
audit = audit_contingency_report(
    expected_labels, report, expected_analysis_type="N-2"
)
if audit["status"] != "passed":
    raise RuntimeError(f"Contingency report is incomplete: {audit['errors']}")
```

## Interpretation

`status == "passed"` means the report is internally consistent and complete
relative to the supplied expected-label universe. It does **not** mean the
network is secure. Inspect original contingency classifications and detailed
violations to determine grid security. `coverage_fraction` is a coverage
measure, not a security score.

The auditor is solver-independent and accepts report mappings, so other
engines can use the same result contract without importing pandapower.
