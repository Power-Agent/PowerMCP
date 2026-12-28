# Time-domain stability response metrics

This module provides engine-independent calculations over explicitly selected
simulation channels. It is intended as a metric layer that can be called by
engine adapters after their native result files have been extracted.

## Scope and assumptions

- All channels supplied to one calculation share the same strictly increasing
  time vector.
- The caller identifies the physical meaning and units of each channel; frequency must be supplied in Hz, voltage in pu, and rotor angles in electrical degrees.
- Frequency values that look like per-unit data despite the Hz interface are rejected.
- Adjacent timestamps must be at least 1 ns apart; duplicate timestamps and smaller intervals are rejected.
- No unit conversion, signal-name inference, filtering, resampling, or angle
  unwrapping is performed.
- The disturbance time must lie inside the sampled interval.
- Frequency settling is assessed against a caller-specified band around the
  nominal frequency.
- Voltage recovery is assessed against caller-specified lower and upper limits.
- Rotor-angle inputs must be continuous/unwrapped electrical-degree trajectories
  expressed in a common reference frame. Spreads above 180 electrical degrees
  are rejected as ambiguous; wrapped or incompatible angle conventions must
  be corrected by the caller before calculation.

These are descriptive time-domain response metrics. The module does not impose a universal
transient-stability pass/fail rule, infer protection settings, or claim that
different simulation engines are equivalent.

## Metrics

### Frequency response

`frequency_response_metrics` reports post-event frequency nadir and zenith,
their timestamps, the maximum absolute adjacent-sample frequency slope
(RoCoF estimate), and sustained settling into the caller's nominal-frequency band for at least 1.0 s by default. The
settling result means return to the nominal-frequency band, not settling at
any arbitrary steady-state frequency. The caller may request a longer dwell
time. RoCoF uses only complete sample intervals beginning at or after the
event; an interval straddling the event is excluded. It is an unfiltered
sampled estimate, not a protection-grade measurement.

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

## Interpretation limits

The frequency metric evaluates settling only within a band around nominal
frequency. A primary-control response that settles away from nominal will not
be marked settled by this definition. The one-second default is a minimum
in-band dwell requirement, not a universal physical constant; choose a longer
value when the study requires it. The rotor-angle routine expects unwrapped
angles and rejects a spread above 180 degrees rather than attempting an
implicit circular interpretation. This avoids silently converting a wrapped
359-degree-looking spread into a misleading stability result.

The frequency input is named and reported in Hz, and a basic plausibility
check rejects per-unit-like values when nominal frequency is specified in Hz.
The caller remains responsible for confirming channel metadata and units;
numeric range checks cannot prove physical units in every system.

## Validation

The unit tests use synthetic trajectories with known extrema, slopes, settling
boundaries and rotor-angle spreads. They do not substitute for benchmark-system
simulation, engine adapter validation, or comparison with independently
verified reference studies.
