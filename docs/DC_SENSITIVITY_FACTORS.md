# DC power-transfer and line-outage distribution factors

`powermcp.dc_sensitivity` provides an explicit lossless DC sensitivity model
for network screening.

## PTDF

`compute_dc_ptdf` accepts bus identifiers, in-service branch data, a slack bus,
and a system MVA base. Each branch provides its oriented terminal buses,
positive per-unit series reactance, and optional positive off-nominal tap ratio.

Each PTDF column describes a unit injection at one non-slack bus balanced by
withdrawal at the slack bus. The sign follows the declared from-bus to to-bus
branch orientation. The slack-bus column is zero.

## LODF

`compute_dc_lodf` derives line-outage distribution factors from the PTDF
matrix. The outaged line's own factor is -1. If the compensation denominator
is near zero, the outage is reported as islanding and its off-diagonal factors
are returned as null rather than an unstable large number.

## Example

```python
from powermcp.dc_sensitivity import compute_dc_lodf, compute_dc_ptdf

ptdf = compute_dc_ptdf(
    bus_ids=[1, 2, 3],
    branches=[
        {"branch_id": "L12", "from_bus": 1, "to_bus": 2, "x_pu": 0.10},
        {"branch_id": "L23", "from_bus": 2, "to_bus": 3, "x_pu": 0.15},
        {"branch_id": "L13", "from_bus": 1, "to_bus": 3, "x_pu": 0.20},
    ],
    slack_bus=1,
    base_mva=100.0,
)
lodf = compute_dc_lodf(ptdf)
```

## Assumptions and limits

This is a linearized, lossless active-power approximation. It excludes AC
losses, reactive power, voltage-magnitude effects, generator reactive limits,
nonlinear controls, and phase-shifter base-flow offsets. It requires one
connected network and positive passive branch reactances. The results are
screening sensitivities, not a replacement for AC power-flow contingency
analysis or protection validation.
