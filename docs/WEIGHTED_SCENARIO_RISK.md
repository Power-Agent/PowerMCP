# Weighted scenario-risk metrics

`powermcp.scenario_metrics` provides solver-independent aggregation for
contingency, renewable, load-growth, and operating-condition studies.

It calculates weighted means, empirical weighted quantiles, upper-tail
conditional value at risk (CVaR), and weighted probability of crossing a
caller-defined limit. CVaR takes fractional probability mass from the
boundary scenario, so a high-weight scenario is not incorrectly included in
full when only part of its weight belongs to the tail.

## Example

```python
from powermcp.scenario_metrics import scenario_risk_metrics

risk = scenario_risk_metrics(
    {"base": 98.0, "high_load": 104.0, "n_minus_1": 112.0},
    weights={"base": 0.5, "high_load": 0.3, "n_minus_1": 0.2},
    confidence=0.90,
    limit=100.0,
    exceedance="above",
)
```

## Interpretation

Weights are normalized and must be non-negative with positive total mass.
Scenario IDs must match exactly between values and weights. The weighted
quantile is the left-continuous inverse empirical CDF. Upper-tail CVaR is the
average of the worst (1-confidence) probability mass. Both always measure the
upper tail of the values, regardless of the `exceedance` mode, so negate the
values to study a lower tail. Zero-weight scenarios do not affect the weighted
minimum, maximum, quantile or CVaR.

The module does not invent scenario probabilities or set universal grid
limits. The caller is responsible for selecting defensible scenarios,
calibrating their weights, and choosing the physical meaning and units of the
metric being aggregated.
