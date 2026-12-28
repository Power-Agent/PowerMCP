# Telemetry time-series quality screening

`powermcp.telemetry_quality.screen_telemetry_series` screens measurement
series before they are passed into state estimation, power flow initialization,
dynamic simulation, or cross-engine comparison.

It flags missing/non-finite samples, invalid values, long sampling gaps,
engineering-bound violations, adjacent-sample rate violations, and optional
Hampel outliers based on the median and median absolute deviation (MAD).

## Example

```python
from powermcp.telemetry_quality import screen_telemetry_series

quality = screen_telemetry_series(
    time_s,
    bus_voltage_pu,
    unit="pu",
    valid_min=0.90,
    valid_max=1.10,
    max_gap_s=0.1,
    max_abs_rate_per_s=0.5,
    hampel_window=5,
)
```

## Important behavior

The function never interpolates, clips, removes, or replaces a sample.
Missing values interrupt adjacent-sample rate calculations; it does not
compute a misleading rate across a missing interval. The Hampel detector is
optional and reports indices plus the local median, MAD, and threshold.
`hampel_window` counts samples on each side of a point, not seconds, so with
irregular sampling or gaps the neighbourhood can span very different
durations.

Gap and rate checks use a small relative tolerance (1e-9), so an interval or
ramp exactly at its limit is not flagged because of floating-point rounding.
Inputs may be lists, tuples, numpy arrays or pandas Series; numpy NaN/inf
samples are reported as missing, like Python float NaN/inf.

Engineering bounds and rate thresholds must be supplied by the caller for
the relevant signal and sampling regime. Passing this screening is not a
guarantee that a measurement is physically correct or free from coordinated
bad data.
