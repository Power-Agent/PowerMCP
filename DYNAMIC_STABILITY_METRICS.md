# Physics-based transient-stability metrics

This module provides engine-independent calculations over explicitly selected
simulation channels. It is intended as a metric layer that can be called by
engine adapters after their native result files have been extracted.

## Scope and assumptions

- All channels supplied to one calculation share the same strictly increasing
  time vector.
- The caller identifies the physical meaning and units of each channel.
- No unit conversion, signal-name inference, filtering, resampling, or angle
  unwrapping is performed.
- The disturbance time must lie inside the sampled interval.
- Frequency settling is assessed against a caller-specified band around the
  nominal frequency.
- Voltage recovery is assessed against caller-specified lower and upper limits.
- Rotor-angle inputs must be continuous/unwrapped electrical-degree trajectories
  expressed in a common reference frame.

These are descriptive metrics. The module does not impose a universal
transient-stability pass/fail rule, infer protection settings, or claim that
different simulation engines are equivalent.

## Metrics

### Frequency response

`frequency_response_metrics` reports post-event frequency nadir and zenith,
their timestamps, the maximum absolute adjacent-sample frequency slope
(RoCoF estimate), and sustained settling into the caller's nominal-frequency
band. RoCoF is an unfiltered sampled estimate and should not be interpreted as
a protection-grade measurement.

### Voltage recovery

`voltage_recovery_metrics` reports post-event voltage extrema and the first
sample after which the complete remaining trajectory stays inside the supplied
voltage band for at least the requested recovery duration.

### Rotor-angle separation

`rotor_angle_separation_metrics` reports the maximum instantaneous spread
between the supplied machine rotor angles, the time of that spread, and the
two machines defining the extreme pair. Inputs must already be unwrapped and
share a common angle reference; the routine deliberately does not infer or
repair incompatible angle conventions.

## Example

```python
from powermcp.stability_metrics import frequency_response_metrics

metrics = frequency_response_metrics(
    time_s=[0.0, 0.1, 0.2, 0.4, 0.8, 1.2],
    frequency_hz=[50.0, 49.8, 49.2, 49.7, 49.95, 50.0],
    nominal_hz=50.0,
    event_time_s=0.1,
    settling_band_hz=0.1,
    settling_duration_s=0.3,
)
```

## Validation

The unit tests use synthetic trajectories with known extrema, slopes, settling
boundaries and rotor-angle spreads. They do not substitute for benchmark-system
simulation, engine adapter validation, or comparison with independently
verified reference studies.
