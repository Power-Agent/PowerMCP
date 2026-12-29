# EvEMTBench research basis

The PowerFactory equipment-library work is informed by:

> Georg Kordowich, Jonathan Loebel, Julian Oelhaf, Andreas Maier, Siming
> Bayer, Christian Bergler, and Johann Jaeger. “A simulation based dataset of
> faults and events for machine learning in power systems.” arXiv:2608.19777,
> 2026.

- Paper: <https://arxiv.org/abs/2608.19777>
- Dataset: <https://data.fau.de/share/0e8d60feb7e65616c60aab78b93db77053275da53fd894bf5b75fc5e9ee7dfbf/>
- Component-data catalog: [evemtbench_component_catalog.md](evemtbench_component_catalog.md)

## Relevance to the library tool

The paper creates detailed element models from pre-generated libraries and
documents ranges for cables, overhead lines and conductors, transformers,
synchronous machines, excitation systems, inverter-based resources, grounding
systems, capacitors, and arc models.

The first executable database covers the five fixed-voltage two-winding
transformer classes in Tables 10-12. It uses a supplied seed for reproducible
uniform sampling and defaults to preview mode. The creator builds a new
`TypTr2` and connected `ElmTr2` without copying or requiring an existing
transformer type. Creation requires the exact phrase returned by the preview.

### Table 11 mapping

| Published quantity | Unit | PowerFactory `TypTr2` attribute |
|---|---:|---|
| Rated apparent power, S n | MVA | `strn` |
| High-side rated voltage | kV | `utrn_h` |
| Low-side rated voltage | kV | `utrn_l` |
| Short-circuit voltage, u k | % | `uktr` |
| Winding/copper losses, P k | kW | `pcutr` |
| No-load losses, P l | kW | `pfe` |
| No-load current, I l | % | `curmg` |

The paper uses both 50 Hz and 60 Hz systems and assumes the same transformer
parameter ranges for both. The creator therefore requires the caller to choose
50 or 60 Hz explicitly, writes it to `frnom`, and sets three-phase technology
with `nt2ph = 3`. It does not infer frequency from `ElmNet.frnom` because an
existing project can contain transformer types at a different frequency.

The implemented voltage classes are 20/0.4, 110/20, 110/11, 380/110, and
345/25 kV. Each rating is selected from the discrete Table 11 rows, then each
reported interval is sampled uniformly. Fixed values remain fixed.

The versioned database is
[`../data/evemtbench_transformers.json`](../data/evemtbench_transformers.json).
It also stores Tables 10 and 12 and records the PowerFactory mappings that are
still pending. In particular, Table 11 gives vector-group families but does not
select a clock number for every generated transformer, so the caller must
provide that engineering choice explicitly.

The unrestricted `Block` family remains catalog-only; the restricted midpoint
option below requires explicit generator rating and HV selection. Table 12 is
available through the native polynomial modes described below. The complete
paper saturation model remains unsupported. Table 10 is available through the
opt-in impedance equivalents below, and full core/limb mapping is not
implemented. The paper's ranges are a research basis,
not a claim that every sampled type is suitable for a specific study.

#### Restricted native polynomial saturation equivalent

`saturation_model="native_polynomial"` is opt-in. The default `"unchanged"`
preserves the previous linear EMT initialization and all existing sampling.
The mode requires 20 MVA, 110/20 kV YNd11, seed 42, `out_of_service=true`
and `zero_sequence_model="unchanged"`. Omitting both corner inputs preserves
the original 60 Hz point. With both inputs supplied, it accepts only the eight
combinations of 50/60 Hz, `saturation_psi0_pu` of 1.20 or 1.25 and
`saturation_xmair_factor_of_uk` of 1 or 2. A single input, an intermediate
value or either input with a different saturation mode is rejected before
connecting to PowerFactory. The corner plan sets `xmair = factor × uktr / 100`
from the resolved nameplate, in per unit, with `ksat=15`.

At the original 60 Hz point the mode sets `itrmt=2`, `itrldf=0`, `iLimb=3`, `iIntDelta=0`, `iHyster=0`,
`psi0=1.225`, `ksat=15`, `xmair=0.15`; sampled `pfe` and `curmg` are retained.
The native engine derives `xmlin` from the reactive no-load current, accounting
for iron losses. Do not pre-multiply `psi0` by `(ksat+1)/ksat`: the native model
performs its own transition-flux conversion. The fixed diagnostic zero-sequence
values are `r0pu=0`, `x0pu=0.03`, HV leakage fractions `itrdl0=itrdr0=0.9`
(LV 0.1), with solid internal HV grounding. These are not Table 10 samples.

FT-40 and FT-41 cover isolated lossless/lossy no-load native-characteristic
checks at this point, using 0.8/1.6 pu source setpoints and 50/25 microsecond
steps. FT-41 estimates the loss-branch voltage from flux derivatives; it is not
an independently measured voltage or full time-trajectory reference. Integrated
creator creation/readback passed in FT-42 without a calculation on the created
transformer; its record contains compiled pasted responses, not a saved raw
client capture. No RMS saturation, inrush, remanence,
hysteresis, other core models or full sampled-domain validation is claimed. This is not the paper's complete piecewise characteristic or a
Table 12 sampler. `unmapped_source_tables` continues to include 10 and 12;
`partial_table_12_mapping` discloses the bounded native option separately.

[FT-61](../evidence/FT-61_table12_emt_corners/provenance.json) extends the
native characteristic check on copied types to the Table 12 interval
endpoints on the same transformer. It covers `psi0` of 1.20 and 1.25 pu,
`xmair` of 1 and 2 times uk, `ksat=15`, 50 and 60 Hz, and lossless and lossy
no-load branches. All 32 lab EMT runs passed the unchanged FT-41 reference
and tolerances, with saturation exercised in every 1.6 pu run. Only the eight
lossy corners are exposed by the creator. FT-63 passed all eight out-of-service creator readbacks with zero calculations.
A later lab readback matched the FT-61 source type, including its zero-sequence split, so the lossy FT-61 EMT results apply to the creator's type data at these eight corners. The creator's own types have not been run in EMT. The FT-61 result remains
limited to the native no-load characteristic on this transformer.

#### Restricted Table 10 YNd11 equivalent

`zero_sequence_model="ynd11_equivalent"` supports only 20 MVA, 110/20 kV,
50 or 60 Hz, YNd11, with explicit `r0_r1_ratio` and `x0_x1_ratio`. The allowed
intervals [1.5, 2.8] and [0.85, 1.0] come from the three-limb numerical rule;
no physical limb count or core geometry is configured. Default `unchanged`
does not enable zero-sequence or grounding assignments.

| Quantity | Mapping |
|---|---|
| R0/R1 | `r0pu = r1pu * r0_r1_ratio` |
| X0/X1 | `x0pu = x1pu * x0_x1_ratio` |
| Resistive zero-sequence voltage | derived `ur0tr = 100 * r0pu` |
| Zero-sequence voltage magnitude | derived `uk0tr = 100 * hypot(r0pu, x0pu)` |
| New element HV grounding | `cgnd_h=0`, `re0tr_h=0`, `xe0tr_h=0`, `neutConfig=0` |

Grounding means connected HV star point with zero internal neutral impedance,
without an external neutral conductor. The impedance ratios must not be
applied directly to `uktr`; resistance and reactance are scaled separately.
The positive-sequence sampling stream and attributes are unchanged.

[FT-30](../evidence/FT-30_transformer_zero_sequence_ynd_lab_pc.txt) records
Lab PC numerical writes and isolated Complete Method earth-fault sensitivity,
three-phase controls and delta terminal I0 blocking. Absolute fault-current
accuracy, physical core/limb and magnetizing models, other winding cases,
saturation and RMS/EMT remain unvalidated.
[FT-31](../evidence/FT-31_integrated_transformer_zero_sequence_creation_lab_pc.txt)
records successful unified-tool creation and readback of the dedicated type and
out-of-service transformer on the Lab PC. No calculation was run on that
integrated transformer; the fault-response checks used the separate FT-30 network.
[FT-32](../evidence/FT-32_transformer_earth_fault_reference_lab_pc.txt) adds
an independent sequence-network current reference for an unloaded, lossless
temporary YNd11 equivalent, with complete JSON and a reproducible script.
All four comparisons and the source-only control passed, with restoration and
cleanup confirmed. This does not certify absolute fault currents for the original
lossy type or integrated transformer, or validate core/limb, magnetizing,
saturation or RMS/EMT models. FT-32 itself did not widen supported configurations.
[FT-33](../evidence/FT-33_ynd11_two_frequency_reference_lab_pc.txt) repeats the
lossless reference at 60 and 50 Hz: all eight fault scenarios and both source-only
controls passed, with retained grid/type frequencies, restoration and cleanup.
The cases keep per-unit impedance inputs fixed at each nominal frequency; this
is not a physical frequency sweep of one transformer. The opt-in creator now
accepts 50 Hz at the same rating, voltage class and vector group; integrated
50 Hz creation/readback passed on the Lab PC, recorded in
[FT-34](../evidence/FT-34_integrated_50hz_transformer_creation_lab_pc.txt).
The new transformer remained out of service; type frequency, impedance ratios,
grounding and bus connections were retained, with no calculation run.
Catalog discovery
reports the supported set as `partial_table_10_mapping.nominal_frequencies_hz`.
`unmapped_source_tables` still includes 10 and 12 because they are not fully
mapped; `partial_table_10_mapping` exposes the restricted capability separately.

### Tables 3 and 7 overhead-line mapping

The second executable database is
[`../data/evemtbench_overhead_lines.json`](../data/evemtbench_overhead_lines.json).
It preserves the 5th, 50th and 95th percentile electrical parameters reported
for generated 20, 110 and 345 kV overhead lines. These are exposed as the
discrete `p05`, `p50` and `p95` profiles; they are not treated as endpoints of
a continuous sampling range. Table 3 supplies the accepted line-length range.

| Published quantity | Source unit | PowerFactory `TypLne` attribute |
|---|---:|---|
| Nominal voltage | kV | `uline` |
| Positive-sequence resistance, R1 | ohm/km | `rline` |
| Positive-sequence reactance, X1 | ohm/km | `xline` |
| Positive-sequence capacitance, C1 | nF/km | `cline` after conversion to uF/km |
| Zero-sequence resistance, R0 | ohm/km | `rline0` |
| Zero-sequence reactance, X0 | ohm/km | `xline0` |
| Zero-sequence capacitance, C0 | nF/km | `cline0` after conversion to uF/km |

The paper's percentile table does not associate each electrical profile with a
specific conductor current rating, so the caller must provide `rated_current_ka`
as an explicit engineering choice; it is stored as `sline`. The caller also
selects 50 or 60 Hz for `frnom`. The creator builds a three-phase sequence-
equivalent `TypLne` and connected `ElmLne` without an existing template.

This is intentionally not a geometric ULM recreation. The Table 7-9
tower/conductor geometry remains catalog-only.

### Tables 3 and 6 underground-cable mapping

The third executable equipment database is
[`../data/evemtbench_underground_cables.json`](../data/evemtbench_underground_cables.json).
It exposes the published 5th, 50th and 95th percentile 20 kV cable sequence
parameters as discrete profiles and uses Table 3's cable-length range.

| Published quantity | Source unit | PowerFactory `TypLne` attribute |
|---|---:|---|
| Nominal voltage | kV | `uline` |
| Positive-sequence resistance, R1 | ohm/km | `rline` |
| Positive-sequence reactance, X1 | ohm/km | `xline` |
| Positive-sequence capacitance, C1 | nF/km | `cline` after conversion to uF/km |
| Zero-sequence resistance, R0 | ohm/km | `rline0` |
| Zero-sequence reactance, X0 | ohm/km | `xline0` |
| Zero-sequence capacitance, C0 | nF/km | `cline0` after conversion to uF/km |

Table 6 does not publish cable ampacity, so the caller supplies
`rated_current_ka` as an engineering input for `sline` and selects 50 or 60 Hz
for `frnom`. The creator uses a sequence-equivalent `TypLne` and `ElmLne`.
Construction and installation values remain catalog metadata; the tool does
not claim to recreate the paper's geometric ULM model.

### Table 4 external-grid mapping

The fourth executable database is
[`../data/evemtbench_external_grids.json`](../data/evemtbench_external_grids.json).
It preserves the paper's complete 110 kV and combined 380/345 kV intervals and
uses a supplied seed for reproducible uniform sampling.

| Published quantity | Unit | PowerFactory `ElmXnet` attribute |
|---|---:|---|
| Short-circuit power, S''k | MVA | `snss` |
| Positive-sequence R/X | - | `rntxn` |
| X0/X1 | - | `x0tx1` |
| Zero-sequence R0/X0 | - | `r0tx0` |
| Voltage setpoint | pu | `usetp` |
| Initial phase angle | degrees | `phiini` |

The creator sets `bustp="SL"` and attaches the new `ElmXnet` to one existing
110, 345, or 380 kV bus. These field mappings were validated by live
PowerFactory 2026 SP1 readback; SP4 validation remains pending.

### Table 5 load mapping

The fifth executable database is
[`../data/evemtbench_loads.json`](../data/evemtbench_loads.json). It preserves
the paper's 20, 110, and 345 kV load-power ranges and the six ZIP coefficient
ranges and normalization constraints.

| Published quantity | Unit | PowerFactory `ElmLod` attribute |
|---|---:|---|
| Active power, P | MW | `plini` |
| Reactive power, Q | MVAr | `qlini` |

At 20 kV, the creator samples apparent power and an angle spanning 0.95
capacitive to 0.8 inductive, then converts them to P and Q. Positive Q denotes
inductive demand and negative Q denotes capacitive demand. Constant-power
creation remains the default. Opt-in `load_model="zip"` requires a new
`type_name` and creates a dedicated `TypLod` for load flow.

| ZIP quantity | `TypLod` attribute | Exponent attribute/value |
|---|---|---|
| kP,P / kQ,P | `aP` / `aQ` | `kpu0` / `kqu0` = 0 |
| kP,I / kQ,I | `bP` / `bQ` | `kpu1` / `kqu1` = 1 |
| kP,Z / kQ,Z | derived `cP` / `cQ` | `kpu` / `kqu` = 2 |

Each triplet sums to one. Negative coefficients are retained, not clamped.
Sampling is sequential uniform within feasible Z and conditional I intervals;
the power term is the residual. Power samples use the existing seeded stream;
ZIP coefficients use a separate stream. The old `catalog_only` JSON grouping
is retained for compatibility, but coefficients are available via opt-in ZIP.

Lab PC checks confirmed native Python writes, derived coefficients, and
load-flow response at 0.90-1.10 pu, including voltage-dependency-disabled
controls. See [FT-28](../evidence/FT-28_load_zip_mapping_lab_pc.txt).
Load flow must enable voltage dependency; the creator does not change `ComLdf`.
Integrated unified-tool creation and retained-value verification passed on
the Lab PC with the new load out of service; see
[FT-29](../evidence/FT-29_integrated_zip_load_creation_lab_pc.txt).
The voltage sweep used a separate diagnostic network, not the integrated load.
`zip` does not configure RMS behavior. In the isolated
[FT-35](../evidence/FT-35_zip_rms_diagnostic_lab_pc.txt) test, its copied type
behaved as constant impedance during the RMS dip, not the ZIP polynomial.

#### Explicit opt-in RMS ZIP configuration

`load_model="zip_rms"` requires a new `type_name`, a 20 kV bus and a destination
grid already at 50 Hz. It reuses the existing seeded power and ZIP coefficient
streams and explicitly adds `loddy=100`, `i_nln=1`, and zero
`t1`, `tpf`, `tqf`, `tpu`, `tqu`, `kpf`, `kqf` on the new type.
These settings are diagnostic choices, not Table 5 dynamic parameters.
The default remains `constant_power`; `zip` retains its load-flow-only behavior.
No existing type, grid frequency, load-flow or RMS command is changed.

FT-35 records three isolated runs with complete JSON and a standalone script.
The explicit nonlinear copy matched settled ZIP P/Q before, during and after
the voltage dip; the constant-power control also passed. Each case restored
context and cleaned up. This is evidence for one coefficient set with positive
P/Q, not validation of all sampled mixtures or capacitive-Q RMS response.
Transient recovery, nonzero time constants, frequency response, other voltages
or frequencies, unbalanced RMS and EMT remain unvalidated. Integrated
`zip_rms` creation/readback passed in
[FT-36](../evidence/FT-36_integrated_rms_zip_creation_lab_pc.txt), retaining the
new load out of service with its sampled capacitive Q and all explicit type
settings. The grid stayed at 50 Hz and no simulation was run on that load.
This does not validate its capacitive-Q RMS response. No claim is made that
this changes the paper's model or validates the original integrated load.

[FT-37](../evidence/FT-37_zip_rms_multiseed_lab_pc.txt) separately validates six
sampled ZIP cases (inductive seeds 0/1/2, capacitive seeds 4/7/15), each with a
matched constant-power control, at 20 kV / 50 Hz. All twelve settled-response
checks passed with complete traces, restoration and cleanup. Pure creator plans
are applied to temporary copies; this does not simulate the retained FT-36 load
or exercise public creation. Feeder impedance is scaled per sampled P0 as an
engineering diagnostic choice. Six seeds do not validate every mixture, recovery
dynamics, nonzero time constants, other voltages/frequencies, unbalanced RMS or
EMT. Defaults and supported-mode restrictions remain unchanged.

[FT-38](../evidence/FT-38_zip_rms_e2e_lab_pc.txt) closes the tested integration
gap for seeds 0 and 4: actual unified MCP preview/confirmation created new ZIP
RMS loads/types, followed by isolated interactive simulation of those exact
objects. Both inductive and capacitive cases matched settled ZIP response;
1006 complete samples, capture and final state are archived. Original context
restoration and cleanup passed. The corrected already-active-case guard is
regression tested; required activation failures and isolation checks remain.
This does not simulate the older FT-36 load, exercise the server's separate
RMS command, or validate the full sampled domain or transient dynamics.
Defaults, supported voltages/frequencies and zero-time-constant scope stay fixed.

### Table 13 synchronous-machine mapping

The seventh executable database is
[`../data/evemtbench_synchronous_machines.json`](../data/evemtbench_synchronous_machines.json).
The round-rotor creator maps the published type data to `TypSym` attributes
`sgn`, `ugn`, `cosn`, `rstr`, `xl`, `xd`, `xq`, `xds`, `xqs`, `xdss`, `xqss`,
`tds0`, `tqs0`, `tdss0`, `tqss0`, `x0sy`, `r0sy`, `x2sy`, `r2sy`, `tag`, `isat`,
`sg10`, `sg12`, `q_max`, and `q_min`. PowerFactory rotor mode `iturbo=1` is
used for round-rotor types. The connected `ElmSym` uses `typ_id`, `bus1`,
`pgini`, `qgini`, and `outserv`.

Table 13 publishes short-circuit time constants. PowerFactory derives those
from writable open-circuit inputs, so the creator converts them to `tds0`,
`tqs0`, `tdss0`, and `tqss0`, then verifies the derived `tds`, `tqs`, `tdss`,
and `tqss` values. These relationships and the rotor mode were established
through live PowerFactory 2026 SP1 inspection. The corrected unified creator's
fresh creation/readback retest passed in [FT-39](../evidence/FT-39_round_rotor_creator_retest_lab_pc.txt)
for one 100 MVA / 10.5 kV round-rotor machine, seed 42, connected out of service
to an existing out-of-service bus on a 50 Hz grid. All four open-circuit inputs,
four derived values against the preview, and four reactance-ratio comparisons
passed. This is compiled evidence with three complete saved tool responses and
explicit inline-capture gaps; no load flow or dynamic simulation was run. It is
not general sampled-domain, operating-point or dynamic-response validation.
Salient-pole creation is intentionally unavailable because
Table 13 leaves `x'q` and `T'q` undefined; inventing them would make a generated
type appear more completely paper-backed than it is.

### Table 16 neutral-grounding mapping

| Published quantity | Unit | PowerFactory attribute |
|---|---:|---|
| Solid or resistive grounding resistance | ohm | `R1` of the resistor `ElmVac` |
| Arc-suppression coil, Equation 6 | ohm | `X1` of the coil `ElmVac` |
| Resistive share of the coil current | % | `R1` of the resistor `ElmVac`, `X1` of the coil divided by the share |
| Solid resistance of a 110 or 345 kV transformer star point | ohm | `re0tr_h` or `re0tr_l` of the `ElmTr2` |

The coil reactance is `X = 1000 * Vn / (sqrt(3) * (I_CE + I_tuning))` in ohm,
with `Vn` in kV and the currents in A. The author script sums the PowerFactory
line value `Ice` over all lines in service. The creator asks for `I_CE`
instead, because one project can hold several voltage levels or separate
networks. The author script raises a sum below 0.1 A to 0.1 A. The creator
refuses a sum of zero or less.

The elements follow the author script at commit
`c8e08dd112ab57e5ca9c2b923c666f8b0062a7ad`. An `ElmNec` with `iintgnd=2` leads
the star point of the busbar to a separate neutral terminal with `phtech=8`. The
resistor and the coil are `ElmVac` elements with one phase and zero voltage.
With `iintgnd=2`, PowerFactory sets `cgnd=1` itself, so the internal star point
does not bypass them. The author script isolates all transformer star points
for resistive and resonant grounding. The creator leaves them as they are and
lists them in the preview.

The database is
[`../data/evemtbench_grounding.json`](../data/evemtbench_grounding.json).
FT-66 validates the grounding and the transformer star point resistance in load
flow and earth faults, and the grounding also in EMT, at the ends of the Table 16
ranges. Coil saturation, automatic coil control and arc faults are outside scope. See
[FT-66 validation](local_transformer_validation.md#ft-66-table-16-neutral-grounding).

## Additional restricted Table 10 equivalents

Two additional opt-ins retain the existing Table 11 sampling without adding
random draws or changing defaults:

| `zero_sequence_model` | Configuration | Required R0/R1 | Required X0/X1 | Solid star point |
|---|---|---|---|---|
| `dyn5_equivalent` | 0.4 MVA, 20/0.4 kV Dyn5 | 1.5 | 0.975 | LV |
| `ynd11_25_equivalent` | 25 MVA, 110/20 kV YNd11 | 2.15 | 0.925 | HV |

Both require seed 42, 50 or 60 Hz and `out_of_service=True`. Ratios must be
explicit and exactly the listed midpoints. Other seeds/ratios/configurations
and saturation combinations are rejected before engine connection. The older
20 MVA `ynd11_equivalent` mode and its intervals are unchanged.

New types explicitly select linear RMS/EMT magnetization, no hysteresis or
internal delta, a three-limb selector, 0.5/0.5 zero-sequence leakage split and
magnetizing ratio 100 with R/X=0. These are retained diagnostic settings, not
physical core-response validation. R0 and X0 scale the sampled positive-sequence
impedances separately; sampled iron losses/no-load current remain untouched.

FT-43 records ten type round trips. FT-44 records sixteen isolated fault-control
scenarios for the two configurations at midpoint nameplate data and 50/60 Hz,
with independent sequence-network currents, neutral resistance and delta I0
blocking. Those controls used zero iron losses/no-load current, unlike creator
sampling: they do not certify the lossy sampled type's absolute currents.
FT-45 records successful creation/readback for all four mode/frequency pairs
as compiled contributor-pasted evidence. Complete native creation responses
were referenced but not attached; exact creation arguments and individual
readback fields `it0mt`, `itrdr`, `itrdl` are not archived. Other supplied type
fields match the preview, and element paths/type assignments, solid star
grounding, bus service states and captured source baselines were checked.
No calculation, success-case cleanup or failure-path rollback is claimed.

YNyn source-assignment interpretation is resolved by the pinned author code
and FT-50/51. Its restricted fixed diagnostic creator is documented in
[YNyn limits](ynyn_restricted_creation.md); FT-52 verifies eight out-of-service creations/readbacks, not integrated electrical response.

The separate restricted `ynyn_physical_delta_equivalent` mode requires explicit
`physical_delta_control=C3D1/C3D4/C5D1/C5D4`, not Table 10 ratio inputs.
FT-53 covers copied-type/isolated faults. FT-54 verifies eight fresh integrated
creations/readbacks only, without integrated electrical-response validation. See [limits](physical_delta_restricted_creation.md).
FT-43/48/49 engineering probes are not reclassified as author mappings. Yzn and physical
internal delta are available only through their restricted opt-ins, `yzn_ft60` and
`ynyn_physical_delta_equivalent`. Additional Table 10 coverage, lossy Yzn5 and saturation for all
classes are documented below. Physical core behaviour remains outside scope.
Every restricted opt-in except the older `ynd11_equivalent` requires a grid at the
planned frequency. All of them except the two Table 10 modes, `table10_midpoint` and
`table10_sampled`, also require out-of-service creation.
Updated plans require fresh preview/confirmation tokens; do not reuse old ones.

## Table 10 midpoint coverage

`zero_sequence_model="table10_midpoint"` is a seed-42 opt-in at 50/60 Hz. It
retains the sampled Table 11 nameplate, including iron losses and no-load current, and resolves both zero-sequence ratios
from the chosen Table 10 row. Manual ratios are rejected. The
[extension below](#ynd5-yzn5-seeded-sampling-and-saturation) adds YNd5, Yzn5
and saturation to this mode. It also covers the transformers of the earlier modes
`dyn5_equivalent`, `ynd11_equivalent`, `ynd11_25_equivalent` and
`block_ynd11_equivalent` with the same impedances. FT-60, FT-62 and FT-64 passed load
flows and faults with these impedances through the earlier modes, which stay available.
FT-70 creates 12 of these transformers in service with `table10_midpoint`.

Set `limb_count` to 3 or 5 for 110/20, 110/11 and 380/110 kV. The
345/25 kV limb count is selected by transformer rating. Dyn5 requires
no limb input. For 380/110 kV YNyn0 also supply a Boolean
`delta_sampling_branch`. It selects the source ratio row and the native
internal delta remains disabled. This includes a new lossy 100 MVA
choice alongside the original lossless diagnostic.

The creator explicitly writes the native HV resistance and reactance
leakage shares and verifies both LV complements. The split is 0.5/0.5
for Dyn5 and YNd11, and 0.9/0.1 for YNyn0. The four YNyn0 shunt
multipliers 1.7, 6.5, 1.7 and 55 are midpoint controls from the author
script's ranges, recorded in [FT-50](../evidence/FT-50_provenance.json)
and used in [FT-51](../evidence/FT-51_provenance.json). Neither these
multipliers nor the clock numbers come from Tables 10 or 11.
The pinned author script assigns Dyn5 and YNyn0 and chooses YNd5 or
YNd11. FT-64 covers YNd11 only, and FT-65 covers YNd5.

FT-64 passed all 112 readbacks, 112 loaded load flows and 224 loaded faults
of this mode at 50 and 60 Hz. The YNyn0 currents agree with the 0.9/0.1 split
and reject an equal split, but they do not single out 0.9/0.1. Native readback
establishes the configured split for all three groups.
Native internal delta, physical core and limb response, saturation, RMS and
EMT are outside this scope. See the
[FT-64 validation](local_transformer_validation.md#ft-64-table-10-midpoint-coverage).

## YNd5, Yzn5, seeded sampling and saturation

FT-65 validates selected ratings and seeds of every option in this section.
It passed 56 readbacks, load flows and voltage angles and 112 loaded faults
without saturation, and 24 EMT runs with saturation at no load. Other ratings
and seeds rest on the offline tests of the resolved values and writes.
FT-68 tests four of the saturated types under load and during one cleared earth fault.
Other faults have not been tested. See the
[FT-65 validation](local_transformer_validation.md#ft-65-table-10-to-12-extension)
and the [FT-68 validation](local_transformer_validation.md#ft-68-saturation-under-load-and-during-an-earth-fault).

| Request | Options |
|---|---|
| YNd5 for 110/20, 110/11 and 345/25 kV and Block | `clock_number=5` with `table10_midpoint` or `table10_sampled` |
| Yzn5 at 0.16 and 0.25 MVA with iron losses | `vector_group="Yzn"`, `clock_number=5` with either Table 10 mode |
| Seeded values inside Tables 10 and 11 | `zero_sequence_model="table10_sampled"` with any integer seed |
| Saturation for every class | `saturation_model="table12_polynomial"` with either Table 10 mode |
| Saturation table of the author script | `saturation_model="table12_author_table"` with either Table 10 mode |

All requests need a 50 or 60 Hz grid at the planned frequency. `limb_count` and
`delta_sampling_branch` follow the midpoint rules above. Block takes no limb input.

The transformer is built out of service and read back. With `out_of_service=False`,
the default, the creator then switches it on as the last step and deletes everything
if this fails. Switching on changes the load flow and the fault currents of the
network, and the creator does not check the phase shift, the loading or the star point
earthing against it. The preview lists these points as `warnings`. Use
`out_of_service=True` to switch the transformer on yourself.
FT-69 and FT-70 test creation in service for 24 transformers, but not in parallel to
another transformer. See the [FT-69 validation](local_transformer_validation.md#ft-69-creation-in-service)
and the [FT-70 validation](local_transformer_validation.md#ft-70-creation-in-service-for-transformers-of-the-earlier-modes).

`table10_sampled` draws R0/R1 and X0/X1 uniformly from the applicable Table 10
row. For Block it also draws the nameplate from the Table 11 intervals, while
`table10_midpoint` keeps the fixed Block midpoints. For YNyn0 and Yzn5 it draws
the magnetising ratio `zx0hl_n` from the ranges of the pinned author script,
which are 1 to 2.4 with a delta winding, 3 to 10 for three limbs and 10 to 100
for five limbs. The tables do not list these ranges. Dyn5 and YNd keep
`zx0hl_n=100`. Yzn5 uses the FT-60 grounding, with an isolated HV star point
and a solidly grounded LV zigzag, and a 0.9/0.1 leakage split.

`table12_polynomial` writes `itrmt=2`, `ksat=15`, `psi0` and
`xmair = factor * uktr / 100`. Omit `saturation_psi0_pu` and
`saturation_xmair_factor_of_uk` to draw both from Table 12, or supply both
inside [1.20, 1.25] and [1, 2]. The limb count and the zero-sequence values
come from the Table 10 mode, and the creator reads them again after the
saturation write. PowerFactory derives the linear magnetising reactance from
the sampled no-load current and iron losses. RMS saturation, remanence and
hysteresis are not configured.

The paper describes its saturation model as mostly in line with PowerFactory.
Above 1.11 pu flux, its Equation 4 and the native polynomial are the same. Up to
1.11 pu the paper is linear, while the native polynomial already bends. In the
FT-65 records of four five-limb types, the reactive magnetising current at
1.0 pu flux is 2.3 to 3.35 times the linear value. The native formula gives 1.4
to 8.6 times over the limits of Tables 11 and 12. The EMT no-load current at
rated voltage is therefore higher than the Table 11 value. The author script
stores the curve as a table of peak values that includes the linear part.

`table12_author_table` writes that table with `itrmt=3`. It has 15 points of
peak current (`satcur`) and peak flux (`satflux`), at 0 and 1.11 pu flux and at
13 values from 1.2 to 1.5 pu. The first two points follow the linear reactance,
the others the polynomial. As in the author script, `iInterPol=1` selects
piecewise linear interpolation and `smoothfac` is 10 %. One seed gives the same
`psi0` and `xmair` as `table12_polynomial`. The creator commits the complete
table while the type is still linear and changes the mode afterwards, because
FT-58 got conversion errors in the other order.

A straight line connects 1.11 and 1.2 pu flux, where Equation 4 uses the
polynomial. In FT-67 the no-load current at rated voltage agrees with Table 11
within 0.04 % for eight sampled types. `smoothfac` rounds each corner over 5 % of
the shorter neighbouring segment on each side, and the last segment continues
above 1.5 pu. The type keeps the PowerFactory defaults in the fields `psi0`, `ksat`
and `xmair`, which the table mode does not use. The preview lists the values behind
the table as `curve_parameters`. See
[FT-67 validation](local_transformer_validation.md#ft-67-saturation-table-of-the-author-script).

`limb_count` also decides which flux saturates the polynomial and the table in EMT.

| Transformer | Flux that drives the saturation current |
|---|---|
| HV star winding, three limbs (YNd, YNyn0 and Yzn5) | Phase flux without its zero-sequence part |
| HV star winding, five limbs (YNd and YNyn0) | Phase flux with its zero-sequence part |
| HV delta winding (Dyn5) | Flux per limb of the delta winding |

For Dyn5, PowerFactory reports `s:psim` and `s:im` per limb of the delta
winding, for example `(psi_a - psi_b)/sqrt(3)`, and not per phase. The rules
follow the PowerFactory 2026 technical reference for the two-winding
transformer, sections 6.2.2 and 6.3. FT-65 confirmed them in EMT for the
polynomial and FT-67 for the table. In FT-68 they also hold for both curves under load
and during one cleared earth fault. They describe the PowerFactory model and not
measurements of a real core.

One seed feeds three separate random streams for the nameplate, Table 10 and
Table 12. Enabling a Table 10 mode or saturation therefore does not change the
sampled nameplate of a main class. The streams do not reproduce the author
script's own random sequence. Discovery lists the options as
`table10_table12_extension`.

## Restricted block voltage selection

`voltage_class="Block"` requires separate `rated_power_mva` (transformer),
`generator_rated_power_mva` and `high_voltage_kv` inputs. No rating is inferred
from an existing generator, transformer or bus. Generator MVA selects LV with
inclusive upper bounds 40/200/800/1200 -> 6.3/10.5/21/27 kV; non-positive,
non-finite, boolean or >1200 inputs are rejected. HV must explicitly be 110 or
345 kV; this is a bounded engineering choice, not automatic project inference.

All 18 published Block ratings are available at either explicit HV level.
The generator rating must be in the same LV band as the transformer rating.
This is a creator restriction. The paper gives generator voltage bands and
does not impose this pairing rule. A larger transformer in the next band is
also rejected. YNd11,
seed 42, 50/60 Hz, `out_of_service=True` and unchanged saturation are required,
except in the [Table 10 modes](#ynd5-yzn5-seeded-sampling-and-saturation).
Block-only inputs are rejected for other classes. Both bus voltages and grid
frequency must match the resolved plan.

Table 11 midpoint nameplates are fixed, not sampled; no new random draws or
existing-class/default changes. Linear RMS/EMT magnetization, no hysteresis
and no internal delta are explicit. The default `zero_sequence_model="unchanged"`
leaves native grounding and zero-sequence settings in place. FT-46 covers
sixteen copied native type/nameplate round trips.
FT-47 adds sixteen complete creation response offloads and final aggregate
type/element/bus readbacks; all planned type fields, assignments/endpoints and
out-of-service states were checked. Historical preview envelopes, exact
creation arguments, immediate individual readback envelopes and complete
pre-creation baselines are unavailable. Subsequent source reads are not
before-state evidence; exporter-materialized project/case payloads are
distinguished from original offloads. Selected-active-grid flag was unavailable
and no physical-grid selection is inferred. FT-46 and FT-47 claim no
calculation, sizing, response, cleanup or rollback validation. FT-62 and FT-64
cover the later calculations described below. Block sampling, YNd5 and
saturation are available through the Table 10 modes, and FT-65 covers selected
ratings of them.
Other ratings and voltages, physical core behaviour and RMS/EMT response
remain unsupported. Obtain a fresh preview and approval before confirmation.
The generator rating is confirmation-bound even within the same voltage band.

`zero_sequence_model="block_ynd11_equivalent"` accepts the following explicit
midpoint ratios for all 18 ratings at both HV levels and frequencies.

| Transformer MVA | HV kV | Limb selector | `r0_r1_ratio` | `x0_x1_ratio` |
|---|---|---:|---:|---:|
| 20 to 31.5 | 110, 345 | 3 | 2.00 | 0.925 |
| 40 to 200 | 110 | 3 | 2.15 | 0.925 |
| 40 to 200 | 345 | 3 | 1.90 | 0.90 |
| 250 to 1200 | 110, 345 | 5 | 1.05 | 1.00 |

The mode applies the ratios to the fixed Table 11 winding resistance and
leakage reactance in per unit on the transformer rating. Use
`R1 = Pcu[kW] / (1000 × Sn[MVA])` and `X1 = sqrt((uk[%]/100)^2 - R1^2)`.
Solid HV star grounding, zero neutral impedance, equal leakage splits,
`zx0hl_n=100` and `rtox0_n=0` are PowerFactory engineering settings for this
linear impedance equivalent. FT-62 passed 16 native readbacks, 16 loaded
prefault solves and 32 HV faults. The same readings rejected the old-default
control in all 32 faults. FT-64 added the other 14 ratings with 56 readbacks,
56 loaded prefault solves and 112 HV faults, and passed 56 more readbacks and
load flows in the unchanged mode. Readback confirms the leakage split. The evidence
covers the terminal impedance equivalent and the tested fault conditions.
Physical core and limb response are outside this scope. See the
[FT-62 validation and post-run analysis](local_transformer_validation.md#ft-62-block-zero-sequence-creator)
and the [FT-64 validation](local_transformer_validation.md#ft-64-table-10-midpoint-coverage).

The legacy five-class list is unchanged. Discovery exposes the additional
bounded option separately as `restricted_block_creation`, including fixed
nameplates and the bounded FT-46, FT-47, FT-62 and FT-64 validation status. Historical tokens/status
remain in evidence; future creation requires fresh preview/approval tokens.

## Affiliation

PowerFactory development and validation contributions by Aswin Krishna Poyil
are carried out at the **Institute of Electrical Energy Systems,
Friedrich-Alexander-Universität Erlangen-Nürnberg (FAU)** under the
supervision of Tobias Lorz and Timon Conrad, whose support provided the
opportunity to pursue this work independently.
