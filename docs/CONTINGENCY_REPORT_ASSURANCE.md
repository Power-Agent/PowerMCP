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

N-2 labels are compared as unordered pairs, so `line_0+trafo_1` matches
`trafo_1+line_0`; missing and unexpected entries are reported with the
original labels. A label whose shape does not match the analysis type (no
`+` under N-2, or a `+` under N-1) is rejected in the expected list and
reported as an error in the results.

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

`coverage_fraction` counts every expected contingency reported exactly once,
including results classified as `analysis_error` or
`power_flow_nonconvergence`. `evaluated_fraction` is the share of expected
contingencies whose single result is a consistent `secure`,
`limit_violations` or `islanding` outcome, i.e. was actually evaluated. A
report in which every case errored or failed to converge can still pass with
`coverage_fraction == 1.0` but has `evaluated_fraction == 0.0`; check both.

The auditor is solver-independent and accepts report mappings, so other
engines can use the same result contract without importing pandapower.
