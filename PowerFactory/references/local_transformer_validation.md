# Local SP4 transformer validation: FT-60

This status supplements the historical FT-40–FT-59 records; it does not rewrite
their verdicts or promote creator support. Native runs occurred on 7 December
2026, using the imported test project on PowerFactory 2026 SP4. The PE resources
identify file version `26.0.6.0`, product version `26.0.6.26035`, and embedded
Python 3.14.10. Qualification is scoped to the recorded inputs and inventory,
not every hidden native attribute or calculation-result cache.

## Accepted bounded observations

| Stage | Native coverage | Boundary |
|---|---|---|
| Imported baseline | Complete recorded inventory/state, getters only | No calculation or model write |
| SP4 assessment | Six fixed profiles, 240 commands | Original native verdict remains failed; separate offline scoped assessment passes |
| Linear Yzn | 12 mappings, 448 commands | Unloaded lossless Yzn5, declared ratios/sensitivities |
| Lossy Yzn | 12 profiles, 400 commands | Correlated low/mid/high loss samples with midpoint leakage/ratios |
| Yzn corners | 32 profiles, 960 commands | Eight selected endpoint rows per rating/frequency, not the full Cartesian space |
| Loaded Yzn | 32 profiles, 192 load flows, 128 regulation checks | Balanced constant PQ, both supply directions, 0/0.25/0.75 pu at 0.95 lagging PF |

Yzn coverage is restricted to 160/250 kVA, 20/0.4 kV, Yzn5, 50/60 Hz and the
declared source-bound controls. The corner design covers every varying factor
pair and the copper-loss/R0-ratio/X0-ratio cube. The 160 kVA short-circuit voltage
is fixed at 4%; the 250 kVA corner test includes 4% and 6%. This does not certify
all higher-order interactions or continuous parameter/operating ranges.

Independent nodal/phase-domain arithmetic reproduces fault magnitudes, no-load
and loaded T-circuit results, terminal power signs, losses and voltage regulation.
It uses declared source voltage and impedances, not fitted measured values.
Temporary HV/MV/LV bus-error controls in the final lossy/corner/loaded runs are
0.0001 kVA; model-equation tolerance remains 0.1%, read-only. Acceptance remains
unchanged: voltage 1e-5 relative/absolute pu, current 0.005 relative/1e-7 kA
absolute, power 0.005 relative/2e-6 MW/Mvar absolute; fault/increment criteria
remain those of their frozen plans.

## Failures and corrections remain separate

- The SP4 native run retains `success=false` and `validation_passed=false`.
  A corrected offline assessor accepts only three exact GUI tab-group identity
  differences. The initial failed assessor report is retained too.
- Table 12 passed six mapping checks, but the EMT licence rejected `ComInc`.
  Zero EMT runs completed. No table-response or RMS substitute is claimed.
- Native type-name truncation left one unused default type. The original
  misleading `cleanup_ok=true`/empty remaining list stays unchanged; inventory
  proves the leftover. Separate exact-target cleanup and stricter later
  accounting are documented, not backdated into the failure.
- A no-load LV-current residual failed the original tolerance. A five-solve
  diagnostic reproduced failure at original solver settings and passed with
  tighter bus-only settings; no acceptance widening or physical fitting occurred.
- The first loaded attempt stopped without calculations on native `DEF` load
  input mode. The explicit `PQ` correction was verified only on owned temporary
  loads, while out of service, with write/commit/readback and native-error checks.
- The next attempt passed 79 measured rows but stopped on checkpoint `WinError 5`.
  Its failed JSON, matching ZIP and non-final `.tmp` checkpoint remain distinct.
  The fresh 192-solve run did not resume or splice those measurements.
- Four transient checkpoint denials recovered in the fresh run. The writer has
  six attempts and 3.85 seconds maximum backoff per checkpoint; persistent locks
  stop calculations and invoke restoration/cleanup. An exclusive forensic final
  JSON on permanent output failure is always a failure, never a successful bypass.

Only the three exact Case 1 Graphics Board `SetTabgroup` identities are scoped
exceptions. Surviving recorded objects, non-GUI state, commands, active context
and physical-grid set remain strict. False full-state flags remain false.

## Provenance and capture limits

See [FT-60 provenance](../evidence/FT-60_local/provenance.json). Complete sanitized
JSON values are retained in compact UTF-8/LF form. Repeated runtime inspection
text is deduplicated by original SHA-256, with per-run manifests mapping every
supplied entry and recorded runtime hash to its archive. Original raw hashes and
sanitized archive hashes are separate. Inspection scripts are not executable or
byte-identical configured scripts. Original private artifacts were not edited.

Both incomplete-operation-scenario warnings remain in the supplied captures where
present. These are contributor-pasted/exported captures, not immutable unfiltered
native logs. Some attempts have no separate console file; the 79-command failure
capture omits its final paths/summary. Missing lines are not reconstructed.
Report strings mentioning recycled terminals are retained, not used as independent
evidence of live bus ownership. Historical FT-40–FT-59 gaps remain in force.

## Scope of the original FT-60 diagnostic record

The original FT-60 diagnostic record predates the Yzn creator opt-in and its
integrated electrical-response checks. Existing
restricted YNyn/internal-delta and other creator defaults remain unchanged.
Unsupported coverage includes loaded faults, unbalanced operation, winding
phasors/clock angles, all parameter combinations/continuous sampling, extra
ratings/voltages/vector groups, full Table 12/RMS/EMT saturation, inrush,
remanence, hysteresis, physical core/limb behavior, tertiary/thermal sizing,
unrestricted Block sizing/sampling and other nonlinear combinations.

## Follow-up creator candidate

The FT-60 status and provenance above record the diagnostic runs. The follow-up
creator opt-in is `zero_sequence_model="yzn_ft60"`, with an exact `yzn_profile`
ID from `restricted_yzn_creation.profiles` in transformer discovery. The
allowlist contains the 12 lossless rows, 12 correlated lossy rows, and 32
selected corner rows. The loaded run covers the same 32 corner configurations.

Supply the profile's rating and grid frequency, class `20/0.4`, `Yzn`, clock 5,
`seed=0`, and `out_of_service=true`. The ID fixes the electrical parameters.
Preview returns a confirmation token bound to the profile, grid, terminals and
destination. Applying the token creates a fresh type and an out-of-service
transformer with solid LV neutral grounding.

On SP4, the approved native check created all 56 transformers out of service on
two new isolated test grids, one at each frequency. Independent native getters
verified the selected type fields and derived values, type and cubicle links,
neutral settings, tap position, and service state for every row. The original
overall verdict is false because the in-run inventory comparison failed. That
run did not retain the inventory snapshots behind its aggregate comparison.

A separate getter-only comparison with the archived FT-60 baseline matched
4,926 surviving entries, with zero changes in their recorded fields and zero
getter errors. It recorded one added and two removed Case 1 tab groups, two new
Summary Grid references, and the isolated creator equipment. This comparison
does not reconstruct the original inventory snapshots or change the original
verdict. The two test grids and their new transformers remain in the test
project. No previous simulation batch was rerun.

The creator report records zero native errors and three operation-scenario
warning entries after the check, including one present before creation. Capture
is limited to the warning and error categories in PowerFactory's Output Window.
See [creator evidence and capture scope](../evidence/FT-60_yzn_creator/provenance.json).
The out-of-service creator check measured no electrical response. Table 12 remains mapping-only
on this installation because EMT initialization is blocked by the licence.

## Local Yzn5 creator electrical-response batch

One PowerFactory 2026 SP4 launch evaluated the frozen matrix for the 56 existing
yzn_ft60 profiles at 160/250 kVA, 20/0.4 kV, and 50/60 Hz. Each new profile
fixture used the creator's preview and confirmation path. The matrix assigned
one HV-fed single-phase LV load-flow case and one HV-fed loaded LV ground-fault
case per profile. Four archived cases were skipped, leaving 55 new profile
fixtures, 108 new cases, and 161 commands, including 53 pre-fault load flows.

| New check | Passed | Largest recorded error against the frozen reference |
| --- | ---: | --- |
| Unbalanced LV phase-A load flow | 55 | 3.881e-6 pu complex voltage |
| Loaded LV single-line-to-ground fault | 53 | 5.041e-8 kA fault-current magnitude |

The phase-A load is constant PQ at 0.075 + j0.025 pu on the three-phase
nameplate base. The fault case uses a balanced delta constant-impedance load
at 0.375 + j0.1875 pu at nominal voltage, HV source strength of 10 times
nameplate MVA, and LV fault resistance of 0.02 pu. The predeclared references
use full type R0/X0 at the grounded zigzag port and a linear midpoint
magnetizing branch for lossy profiles. The retained delta-admittance reference
passed every new Complete-method fault case. The unbalanced check compares
terminal voltage and winding current phasors and derives neutral current from
the LV phase-current sum.

The original FT-60 aggregate creator inventory verdict and the original 160 kVA
unbalanced and loaded-fault verdicts remain false. Separate offline comparisons
reuse the 160 kVA measurements with full type R0/X0. The archived 250 kVA,
60 Hz lossless and lossy loaded-fault passes are the other two skipped cases.
The leakage-split diagnostic and the earlier failed setup attempts are
retained as separate records.

The 5,271 recorded inventory entries and original active study context matched
after every fixture was removed. The batch reported zero native errors and
preserved all 67 captured warning entries, including 12 present at launch.
Capture covers the PowerFactory Output Window warning and error categories.
Full private inventories and the workstation-specific launcher are represented
by hashes. The archive retains the executed portable runner and dependencies,
the reference source, frozen predictions, native result, and sanitized anchors.
See [batch provenance](../evidence/FT-60_yzn_local_batch/provenance.json).

These observations cover the fixed forward-feed, load and fault conditions
above. Other unbalance and fault conditions, reverse-feed integrated cases,
continuous parameter coverage, and time-domain behavior remain outside the
batch. The creator allowlist and defaults stay fixed. Table 12 remains
mapping-only because the local EMT licence blocked initialization.

## Local non-Yzn creator electrical-response batch

One PowerFactory 2026 SP4 launch evaluated a frozen matrix of 38 fresh
creator-built fixtures across the existing restricted non-Yzn creator paths at
50 and 60 Hz. Each fixture used the creator's preview and confirmation path,
ran one loaded AC load flow and, for the 22 restricted zero-sequence fixtures,
one grounded-side Complete-method single-line-to-ground fault. The batch ran
60 commands.

| Creator path | Fixtures | Faults | Passed |
| --- | ---: | ---: | ---: |
| Dyn5 0.4 MVA, 20/0.4 kV | 2 | 2 | 2 |
| YNd11 20 MVA, 110/20 kV | 2 | 2 | 2 |
| YNd11 25 MVA, 110/20 kV | 2 | 2 | 2 |
| YNyn author-equivalent, X0/X1 7.5, 2.4, 55, 3.5 | 8 | 8 | 8 |
| YNyn physical delta, C3D1, C3D4, C5D1, C5D4 | 8 | 8 | 8 |
| Block, 40/200/800/1200 MVA, 110 or 345 kV HV | 16 | 0 | 16 |

The largest recorded errors against the frozen references were 1.5e-9 pu for
voltage, 7.3e-8 relative for terminal P/Q, 1.3e-7 kA for fault current and
4.4e-8 kA for terminal zero-sequence current. Loading is a balanced delta
constant-impedance load at 0.375 + j0.1875 pu on the receiving side, with a
source of 10 times nameplate MVA and a fault resistance of 0.02 pu. YNd11 is
LV-fed with the fault on the HV side, and all other paths are HV-fed. The
independent references are linear T-networks built from the creator's frozen
inputs. In 20 of 22 faults only the reference that retains the delta load
admittance matched. In N06-50 and N06-60 (YNyn, X0/X1 = 55) both load
treatments fell within tolerance, so those two cases do not separate them.

The physical-delta references use the creator's declared FT-53 passive-T
controls. A pass shows that PowerFactory's loaded response matches that
equivalent circuit, not that it matches a physical transformer. Only
winding-terminal zero-sequence current is checked because internal delta current
has no qualified native channel. Block fixtures ran load flow only, and Block
ground faults remain unvalidated.

The full 5,272-entry recorded inventory and the original active study context
were identical before and after the batch, with zero native errors. The console
gained 38 entries of the existing incomplete-operation-scenario warning and no
new warning text. The pass/fail gate excludes only `SetTabgroup` objects
directly under the original study case's Graphics Board and records every
excluded entry. The excluded entries were the same before and after.

Two earlier attempts remain failed records. The first stopped before any
fixture on a leftover serializer call. The second passed N01-50 electrically,
then stopped when the strict inventory gate saw PowerFactory rebuild a Case 1
docked tab group. Its verdict stays false, and the later launch did not resume
or splice it. See [batch provenance](../evidence/FT-60_non_yzn_local_batch/provenance.json).

## Local unbalanced, LL, LLG and reverse-feed batch

A frozen matrix of 84 fresh creator-built fixtures covered the 38 non-Yzn
profiles above and four Yzn5 profiles (`Yzn5_0.16_50_mid`, `Yzn5_0.16_60_mid`,
`Yzn5_0.25_50_mid`, `Yzn5_0.25_60_mid`). Each profile was built once
forward-fed and once reverse-fed. Independent sequence-network references were
frozen before any native run. Before freezing, they reproduced the archived
forward SLG predictions and all 55 archived Yzn5 unbalanced phasor sets within
tolerance.

| Case | Forward | Reverse | Passed |
| --- | ---: | ---: | ---: |
| Loaded load flow | 42 | 42 | 84 |
| Single-phase constant-impedance unbalanced load flow | 22 | | 22 |
| Bolted LL fault | 42 | 42 | 84 |
| Bolted LLG fault | 26 | 16 | 42 |
| SLG fault, Rf 0.02 pu | | 16 | 16 |

The forward load flows repeat validated cases and serve only as the
Complete-method prefault. The unbalanced cases compare voltage and current
phasors on both terminals, which checks the Dyn5 and YNd11 phase shifts. Block
is limited to load flow and LL faults because its zero-sequence grounding has
no independent reference. The largest recorded errors were 1.6e-5 of tolerance
for faults and 1.1e-3 of tolerance for unbalanced phasors.

All 22 unbalanced cases matched a feed slack represented by its short-circuit
impedance in negative and zero sequence, and none matched an ideal slack. All
Complete-method faults matched only the reference that retains the prefault
delta load admittance. The exceptions are N06-50-R and N06-60-R (YNyn,
X0/X1 = 55, reverse SLG), where both load treatments fall within tolerance. For
`2psc` and `2pgf`, the fault-bus `m:Ikss` and `m:Ikss:A` read 0.0, and the
fault currents are in `m:Ikss:B` and `m:Ikss:C`. How `Rf` applies to
two-phase-to-earth faults remains unqualified, so LL and LLG faults are bolted.

The first launch stopped after 19 fixtures on the native error "The selected
licence appears to be temporarily unavailable." Its LL and LLG verdicts are
false because it scored the fault-bus `m:Ikss`. The second launch scored
`m:Ikss:B/C` and terminal I0 against the unchanged frozen predictions. That
channel was chosen after the first launch, and it skipped the 12 cases that
the first launch passed. The first launch is retained as a failed record and
was not spliced into the second.

In the second launch, the gated 5,272-entry inventory and the original study
context matched after every fixture, with zero native errors. The full
inventory differs only by the excluded Case 1 docked tab group. The console
gained 84 entries of the existing incomplete-operation-scenario warning and no
new warning text. See [batch provenance](../evidence/FT-60_combined_local_batch/provenance.json).

## Local Block zero-sequence and fault-impedance batch

One launch ran 20 fresh creator-built fixtures, 40 cases and 60 commands, and
every case passed with zero native errors.

| Part | Fixtures | Cases | Passed |
| --- | ---: | --- | ---: |
| Block, LV-fed, faults on the earthed HV side | 16 | SLG at Rf 0.02 pu and bolted LLG | 32 |
| Fault-impedance convention at Rf 0.1 pu | 4 | LL and LLG | 8 |

This batch used the default `zero_sequence_model="unchanged"`. Each Block type kept the
PowerFactory fresh-type defaults. Every fixture read them back before any
calculation and matched the frozen basis: R0 = 0, X0 = 0.03 pu, a 0.9 HV
leakage share, `zx0hl_n = 100`, a connected HV star and zero neutral
impedance. All 32 Block faults matched only the reference that retains the
prefault delta load admittance, at worst 9.4e-6 of tolerance. X0 is about a
quarter of X1, which is atypical for a YNd unit transformer with a delta
winding. A pass therefore shows that PowerFactory responds correctly to these
defaults. It does not validate Block zero-sequence physics.

The fault-impedance cases used the Dyn5, YNd11, YNyn author-equivalent and
physical-delta profiles at 50 Hz. For `2psc`, PowerFactory applies the fault
impedance once between the faulted phases. For `2pgf`, it applies it in each
faulted phase with the junction bolted to earth. Each convention matched
uniquely in all four fixtures, and the rejected candidates missed by 13 to 256
times the tolerance. The convention is identified at one fault impedance on
four profiles.

The gated 5,272-entry inventory and the original study context matched after
every fixture. The full inventory differs only by the excluded Case 1 docked
tab group. The console gained 20 entries of the existing
incomplete-operation-scenario warning and no new warning text. See
[batch provenance](../evidence/FT-60_block_rf_local_batch/provenance.json).

## FT-62 Block zero-sequence creator

One PowerFactory 2026 SP4 launch on creator commit `9ef9e50` passed all 16
out-of-service readbacks and loaded prefault solves. All 16 HV SLG faults at
`Rf = 0.02 pu` and 16 bolted HV LLG faults passed. The same measurements
rejected the frozen old-default control in all 32 cases. Cleanup passed and
the full recorded project inventory matched before and after. No native errors
occurred. The existing incomplete operation-scenario warning occurred 16 more
times during the run, and the launcher produced one duplicate application
lookup warning during setup. [FT-62 evidence](../evidence/FT-62_block_zero_sequence/provenance.json)

### Post-run analysis

The approved FT-62 reference includes a shunt of `j100 × |Z0|` in parallel
with the LV leakage impedance. For the same recorded inputs and readings, the
largest relative current difference fell from `1.44e-3` to `9.04e-8` with
direct nominal `Z0 = R0 + jX0`, and to `4.99e-8` using readback values. On
the 16 FT-60 Block fixtures, the equivalent shunt comparison gave
`2.17e-5`, while the already-frozen direct model gave `4.72e-8`. Relative
differences use nonzero predicted currents. Predicted zero currents use the
absolute floor.

The tested currents agree with the terminal impedance model without a
leakage-split term. Only readback confirms the split. Holding readback X0
fixed and setting R0 to zero fails the current tolerance in eight 40 and
200 MVA LLG cases, with a maximum relative difference of 1.89%. Those LLG
cases distinguish nonzero R0 under the tested conditions. Readback confirms
R0 in every fixture. The frozen verdict still uses the 0.5% current tolerance
and the 1e-7 kA absolute floor. The result covers a linear impedance
equivalent. Physical core and limb response are outside the tested scope.

## FT-64 Table 10 midpoint coverage

Three PowerFactory 2026 SP4 launches on creator commit `3aa5c85` ran once each
on 23 December 2026. The matrices, tolerances and references were sealed first.

| Launch | Configurations | Readbacks | Load flows | SLG | LLG |
|---|---|---:|---:|---:|---:|
| 1 | Dyn5 and YNd11 main classes | 56 | 56 | 56 | 56 |
| 2 | YNyn0 380/110 kV, four limb and delta rows | 56 | 56 | 56 | 56 |
| 3 | 14 Block ratings, opt-in and unchanged mode | 112 | 112 | 56 | 56 |

All checks passed. SLG faults used `Rf = 0.02 pu` and LLG faults were bolted.
The unchanged Block mode was checked by readback and load flow only. Every
fault also rejected a wrong-impedance control, which doubles X0 for the main
classes and uses the native default of 3 % for Block.

The full inventory held 5,271 objects before and after each launch. The gate
excludes two tab groups of the Case 1 graphics board, and the remaining 5,269
objects and the study context matched after every fixture. In launch 1 one
excluded tab group was removed and another was added. The incomplete operation-scenario warning
occurred once per fixture. No native errors occurred during the launches. After
launch 3 had written its result, the start script failed on its closing message. [FT-64 evidence](../evidence/FT-64_table10_midpoint_coverage/provenance.json)

### Independent rescore

Separately written network equations use only the raw recorded values. The
largest relative differences are `2.8e-7` for the load flows and `1.03e-7` for
the fault currents.

Two single changes of the model show what the currents reject at the 0.5%
tolerance with the other inputs fixed. An equal leakage split fails in all 112
YNyn0 faults, while 0.9/0.1 passes in all of them. This does not single out
0.9/0.1, because every HV share from 0.8925 to 0.9075, tested in steps of
0.0005, also passes all 112 faults. For Dyn5, YNd11 and Block the currents do
not depend on the split. Native readback establishes the configured split in
every fixture. Under the tested conditions, the zero-R0 alternative is rejected
in 58 of 112 Dyn5 and YNd11 faults, in 36 of 112 Block faults and in no YNyn0
fault. Readback confirms R0 in every fixture. The result covers
linear impedance equivalents. Physical core and limb response are outside the
tested scope.

## FT-65 Table 10 to 12 extension

FT-65 ran on 28 December 2026 with creator commit `cd1c394`. The matrices,
tolerances and references were sealed first, and no archived configuration was
repeated.

| Launch | PowerFactory | Transformers | Checks |
|---|---|---:|---|
| Faults 1 | 2026 SP4 | 56 | Readback, load flow, voltage angle, SLG and LLG for each |
| Faults 2 | 2026 SP4 | 8 | Readback of the saturation fields |
| EMT pilot | 2026 SP1 | 6 types | 6 no-load EMT runs |
| EMT main | 2026 SP1 | 8 types | 18 no-load EMT runs |

### Load flows and faults

The 56 transformers cover YNd5 and Yzn5 at the Table 10 midpoints and two seeds
for each of the 16 Table 10 rows. The tolerances are those of FT-64. The voltage
angle is new, because YNd5 and YNd11 give the same current magnitudes.
All checks passed, and all 112 faults rejected a wrong zero-sequence impedance.

Separately written network equations use only the raw values. The largest
relative differences are `2.8e-7` for the load flows and `9.6e-8` for the fault
currents, and the largest angle difference is `3.2e-7` degrees.

The gated inventory and the study context matched after every transformer. Each
one gave the known warning on incomplete operation-scenario data, and there were
no errors. In launch 1 a graphics-board tab group was replaced, as in FT-64.

### Saturation in EMT

Eight sampled types cover Dyn5, Yzn5, YNd5 and YNyn0 with three and five limbs
each, YNd11 with five limbs and one YNd5 Block transformer. Each type ran at 0.8 pu, at 1.6 pu
and with energisation at 1.0 pu, without load. The runner wrote the creator's
field values in the creator's order, and the readback matched the fields of
launch 2. The creator itself did not run on the EMT computer.

The pass marks were a deviation of at most 1 % or 0.00001 pu between recorded
and calculated magnetising current, at least ten samples per phase above the knee at 1.6 pu, a
next-best core rule at least ten times worse at 1.6 pu, and at most 1 %
difference from a separate time-domain calculation. All 24 runs passed.

| Result | Value |
|---|---:|
| Largest error of the correct core rule | 0.0006 pu |
| Next-best rule at 1.6 pu and during energisation | at least 1,300 times worse |
| Largest difference from the time-domain calculation, relative to the peak | 0.42 % |

PowerFactory reported no errors. Its warnings concerned the operation-scenario
data and the balanced load flow that initialised the unbalanced simulation.

The runs at 0.8 pu check the iron losses and the linear part. The core is not
saturated there, and most of these runs do not separate the core rules.

The core rules and the time-domain calculation use the native PowerFactory
polynomial. FT-65 therefore confirms the PowerFactory curve and not Equation 4
of the paper, which is linear up to 1.11 pu flux. See
[the difference and its size](evemtbench.md#ynd5-yzn5-seeded-sampling-and-saturation).

### Correction after the pilot

The first scoring version passed five of the six pilot runs and failed Dyn5. It
assumed phase flux, while PowerFactory reports flux and current per limb of the
delta winding. The pilot data led to this correction, so the pilot run is no
independent proof. The two Dyn5 runs of the main launch are, with differences of
0.02 % and 0.03 % from the time-domain calculation.

The separate calculation also switched on half a time step too early during
energisation. This run had passed with 0.89 %, and the corrected value is 0.03 %.
The pass marks, the runner and the matrix did not change. Both scoring versions
are in the archive. To repeat the scoring, decompress a copy of the `emt`
folder and run `python stage3_score.py main results/main` in it.

Saturation under load or during faults, remanence, hysteresis, RMS saturation,
native internal delta and physical core response are outside the tested scope.
[FT-65 evidence](../evidence/FT-65_table10_12_extension/provenance.json)

## FT-66 Table 16 neutral grounding

FT-66 ran on 28 and 29 December 2026 with creator commit `ab1648a`. The matrices,
limits and references were sealed before each launch.

| Launch | PowerFactory | Runs | Result |
|---|---|---:|---|
| Load flow and earth faults | 2026 SP4 | 48 | 48 passed |
| EMT, first launch | 2026 SP1 | 8 | 4 passed, 4 failed |
| EMT, repeated launch | 2026 SP1 | 8 | 8 passed |

### Load flow and earth faults

The creator made all 48 cases out of service. The runner read them back, put them
into a small test network and deleted them after the calculation.

- 32 cases use the `grounding` tool at 20 and 110 kV, 50 and 60 Hz. Solid and
  resistive grounding use both ends of the Table 16 range. Resonant grounding uses
  the four corners of coil tuning and resistive share.
- 16 cases use `star_point_resistance_ohm` with 0.1 and 2 ohm at 50 and 60 Hz.
  They cover the 110 kV star points of 110/20, 110/11 and 380/110 kV and the 345 kV
  star point of a Block transformer.

One open-ended line supplies the capacitive earth fault current of 50 A at 50 Hz
and 60 A at 60 Hz. Its length stands for a whole network and is a test choice, not
a value of Table 16.

| Compared value | Largest relative difference | Limit |
|---|---:|---:|
| Fault current | 1.7e-6 | 0.5 % |
| Zero-sequence current of the grounding | 3.8e-8 | 0.5 % |
| R0 at the fault | 7.2e-5 | 0.5 % |
| X0 at the fault | 3.6e-6 | 0.5 % |
| Load flow | 7.8e-8 | 0.5 % |

R0 and X0 follow from the raw phase voltages and the fault current. All 96 controls
were rejected. One counts the neutral impedance once instead of three times, and the
other leaves out the resistance. The gated inventory of 5,275 objects and the study
context were unchanged. There were no new errors, and each case gave the known warning on
incomplete operation-scenario data.

### Earth faults in EMT

Each voltage and grounding type has one bolted single-line-to-earth fault at the
voltage maximum. The two resonant cases were repeated at the voltage zero, where
the coil carries a direct current of 56 and 98 A. The step is 10 microseconds and
each run ends after 0.12 s. The runner wrote the values of the creator in the same
order. The creator itself did not run on the EMT computer.

| Compared value, repeated launch | Largest difference | Limit |
|---|---:|---:|
| Waveforms from 1 ms after the fault, fault current from 20 ms | 0.45 % of the peak | 1 % |
| 50 or 60 Hz part of the last cycle | 0.03 % | 0.5 % |
| Healthy network before the fault | 0.0002 % of the peak | 0.1 % |

The reference is an exact solution of the network equations. A second solver, phase
by phase and step by step, agrees with the recorded waveforms within 0.33 %, except for the
fault current of the two resonant runs at the voltage maximum. It differs there by
0.6 and 1.3 %, which is mostly the integration error of that solver. The closest wrong
model, R and X in series, differs by 6.8 % of the peak.

### Correction after the first EMT launch

The four 20 kV runs passed. The four 110 kV runs exceeded the limit for the healthy
network with 0.16 to 0.22 %, and one of them also exceeded the limit for the fault
current with 2.8 %.

The runner had not set `iopt_pq` in the load flow. PowerFactory therefore gave the
test load its power at the actual voltage, while the reference expects it at the
nominal voltage. The 110 kV busbar is at 1.011 to 1.014 pu, so the load resistance was 2
to 3 % too high. With the load that PowerFactory used, the reference agrees with all eight
runs. The grounding elements are not involved.

The corrected runner sets `iopt_pq=1` and the error limits of the load flow, and reads them
back. The eight runs, the limits, the reference and the scoring did not change. All
eight runs were repeated, and only the repeated launch counts as the result. The
provenance holds the changed lines. To keep the repository small, the archive
holds every tenth sample of the first launch and the hash of its full record.

An earlier check without calculation on SP4 stopped at the first network, because the
study case held a second load-flow command. The corrected check created, read back
and deleted all eight networks.

To repeat the EMT scoring, decompress a copy of the `emt` folder and run
`python stage3_score.py lab_results/main_v3` in it. `diagnosis_load.py` repeats the
analysis of the first launch.

EMT with a star point resistance, fault clearing, arc faults, coil saturation,
automatic coil control and the PowerFactory report on compensated areas are outside the
tested scope. [FT-66 evidence](../evidence/FT-66_table16_neutral_grounding/provenance.json)

## FT-67 saturation table of the author script

FT-67 ran on 29 December 2026 with creator commit `cb04268`. It tests
`saturation_model="table12_author_table"` with the eight sampled types of the
FT-65 saturation runs. The matrices, limits and references were fixed before each launch.

| Launch | PowerFactory | Runs | Result |
|---|---|---:|---|
| Creation and readback | 2026 SP4 | 8 | 8 passed |
| EMT pilot, two types | 2026 SP1 | 6 | 6 passed |
| EMT main, eight types | 2026 SP1 | 22 | 22 passed |

The creator made all eight transformers out of service. All 15 points, the
interpolation, the smoothing factor and the other checked fields read back equal,
without a conversion error. The project was unchanged after each launch. In EMT the
runner wrote the same values in the same order. The creator itself did not run on the
EMT computer.

All EMT runs are without load. Each type ran at 1.0 pu, at 1.15 pu and with
energisation at 1.0 pu. The pilot also covers 1.6 pu and a smoothing factor of 0 %
for one Dyn5 and one YNd5 type.

| Compared value | Largest difference | Limit |
|---|---:|---:|
| Magnetising current against the table with rounded corners | 7.5 % of the limit | 1 % of the peak plus 0.00001 pu |
| No-load current at 1.0 pu against Table 11 | 0.04 % | 1 % |
| Waveform against a separate time-domain calculation | 0.41 % of the peak | 1 % |

The runs also show how PowerFactory reads the table.

- Current and flux are peak values. A factor of sqrt(2) in either one misses the
  limit by a factor of 21 or more.
- The last segment continues above the last point at 1.5 pu.
- The core rules of FT-65 also hold with the table.
- The native polynomial misses the limit by a factor of 41 or more at 1.0 pu, where
  the table keeps the no-load current of Table 11.

### Smoothing factor

The PowerFactory technical reference for the two-winding transformer does not
describe how `smoothfac` changes this table. In the recorded runs, a smoothing factor
of 10 % rounds each corner over 5 % of the shorter neighbouring segment on each side.
The slope changes along a sine from one segment to the next. At the corner at 1.11 pu
this raises the current by at most 0.003 pu for the Dyn5 type and 0.0008 pu for the
YNd5 type of the pilot. At 1.0 pu it has no effect, because the rounding starts at
1.1055 pu.

This rule came from the pilot data of these two types. The main launch then tested it
on the other six at 1.15 pu. It fits them at least 12 times better than a table without
smoothing or with twice the range. In this table the segment to the right of a corner
is never longer than the one to the left, so the runs do not separate "shorter" from
"right".

The first scoring version, fixed before the pilot, measured the smoothing without a
verdict and assumed twice the range. The second version, fixed before the main launch,
uses the rule above. It also compares the mean of two time steps, which removes the
ripple of the trapezoidal rule. Both versions are in the archive.

### Iron losses with three limbs

With three limbs, PowerFactory leaves the zero-sequence voltage out of the iron loss
current. The references of FT-65 and FT-67 include it. This was found after the main
launch, so the scoring was not changed. The difference is at most 0.00039 pu during
energisation and 0.000024 pu at 1.15 pu, which is below 0.08 % of the peak. No verdict
changes. The corrected rule agrees with the six saturated three-limb runs within
0.000004 pu.

To repeat the scoring, decompress a copy of the `emt` folder, add `emt_reference.py`
from the `emt` folder of FT-65 and run `python table_score.py main lab_results/main`.

Saturation under load or during faults, remanence, hysteresis, RMS saturation,
native internal delta and the response of a real core are outside the tested scope.
[FT-67 evidence](../evidence/FT-67_table12_author_table/provenance.json)

## FT-68 saturation under load and during an earth fault

FT-68 ran on 29 December 2026 with creator commit `b4d5d9d`. It tests
`table12_polynomial` and `table12_author_table` in a loaded network with an earth
fault that is cleared. The matrix, limits and reference were fixed before the launch.
All 8 EMT runs passed on PowerFactory 2026 SP1. The project was unchanged and there
were no error messages.

| Transformer | Flux that saturates the core | Peak flux | Peak magnetising current |
|---|---|---:|---:|
| Dyn5, 0.16 MVA, 20/0.4 kV, 50 Hz | Per limb of the delta winding | 1.31 pu | 1.31 pu |
| YNd5, 20 MVA, 110/20 kV, 50 Hz, three limbs | Without zero sequence | 1.41 pu | 1.00 pu |
| YNyn0, 100 MVA, 380/110 kV, 60 Hz, three limbs | Without zero sequence | 1.27 pu | 0.16 pu |
| YNyn0, 500 MVA, 380/110 kV, 50 Hz, five limbs | With zero sequence | 1.29 pu | 0.25 pu |

Each type ran once with each curve. A stiff supply feeds the transformer through a
line with X1 of 0.1 pu, and the low-voltage side has a resistive load of 0.8 pu.
Phase A has an earth fault without resistance at the high-voltage busbar. It starts
at the voltage zero after one cycle, and the clearing command follows three cycles
later. The core saturates after the clearing, because the flux keeps an offset when
the voltage returns.

| Compared value | Largest difference | Limit |
|---|---:|---:|
| Magnetising current against the selected curve | 80 % of the limit | 1 % of the peak plus 0.00001 pu |
| Magnetising current over time | 0.68 % of the peak | 1 % |
| Flux | 0.15 % of the peak | 1 % |
| Fault current | 0.02 % of the peak | 1 % |
| Busbar voltage before, during and after the fault | 0.71 % of the peak | 1 % |
| Line current before, during and after the fault | 0.57 % of the peak | 1 % |

Except for the first row, the comparison uses a separate time-domain calculation
without PowerFactory. A second solver with a variable time step agrees with it within
0.0007 pu, but uses the same curve and start values.

- The other curve misses the limit by a factor of 12 or more in every run, and a wrong
  core rule by 98 or more.
- With `i_clearShc=0`, the fault current ends at its next zero after the clearing
  command, within 1 µs of the calculated time.
- Of 13 planted errors in the calculation, 12 are found in every run they apply to. A
  missing iron loss is found in only four of the eight runs. FT-67 tests it without load.

The value of 80 % comes from the scoring. After an event PowerFactory shifts its time
steps, and the scoring interpolates them to the original steps, which cuts the corner
of the table at 1.11 pu. On the recorded steps the largest curve error is 5.6 % of
the limit. This was found after the launch, so the scoring was not changed.

With the polynomial, the line current differs more before the fault. If the reference
starts with the magnetising current of a linear core, this difference falls by a factor
of 6 or more in all four runs. The voltage difference of the type with five limbs rises,
so the start value explains the difference only in part.

To repeat the scoring, decompress a copy of the `emt` folder, add `emt_reference.py`
from FT-65 and `table_reference.py` from FT-67, both from their `emt` folders, and run
`python load_fault_score.py lab_results/main`.

The runner wrote the values and the order of the creator. The creator itself did not
run on the EMT computer, and the low-voltage side was not recorded. Other faults, fault
instants and loads, remanence, hysteresis, RMS saturation, native internal delta and
the response of a real core are outside the tested scope.
[FT-68 evidence](../evidence/FT-68_saturation_load_fault/provenance.json)

## FT-69 creation in service

FT-69 ran on 29 December 2026 with creator commit `5c1d154`. It tests
`out_of_service=False`, the default, with `table10_midpoint` and `table10_sampled`.
The matrix and limits were fixed before the launch. All 12 cases passed on
PowerFactory 2026 SP4. The project was unchanged and there were no error messages.

The cases cover Dyn5, Yzn5, YNd5, YNd11, YNyn0 and Block at 50 and 60 Hz. Five use
`table10_midpoint` and seven use `table10_sampled`. Four have no saturation, four use
`table12_polynomial` and four use `table12_author_table`. Two have a star point
resistance, and one leaves `out_of_service` out.

Each case builds a network with a supply on one side and a load on the other, both in
service. It does this twice. First the creator makes the transformer in service. Then it
makes the same transformer out of service and the test script switches it on.

| Check | Largest difference | Limit |
|---|---:|---:|
| Fields of transformer and type against the prediction, relative | 0.0000003 | 0.000001 |
| Voltage against the prediction | 0.000000003 pu | 0.00001 pu |
| Voltage angle against the prediction | 0.0000003 degrees | 0.01 degrees |
| Active and reactive power against the prediction | 0.00003 % | 0.5 % |
| Fields and grid objects of both ways | none | equal |
| Voltage of both ways | none | 0.000001 pu |
| Power of both ways, relative to the rating | none | 0.000001 |
| Voltage angle of both ways | none | 0.00001 degrees |

The prediction uses the reference of FT-65 and not the creator.

Before case 5 the test script raised an error right after the creator had switched the
transformer on. The creator removed the transformer, its cubicles and its type, and the
project was the same as before.

In every case the transformer is the only connection between supply and load. Switching
on in parallel to another transformer was not tested. The balanced load flow does not
depend on the zero-sequence fields or the star point resistance, so FT-69 only reads
them back. FT-64 to FT-66 test them with faults. FT-69 has no EMT run.
[FT-69 evidence](../evidence/FT-69_creation_in_service/provenance.json)

## FT-70 creation in service for transformers of the earlier modes

FT-70 ran on 29 December 2026 with creator commit `594d958`. Since this commit
`table10_midpoint` also covers the transformers of `dyn5_equivalent`,
`ynd11_equivalent`, `ynd11_25_equivalent` and `block_ynd11_equivalent`. FT-70 creates
12 of them in service with the test script and limits of FT-69. All 12 cases passed on
PowerFactory 2026 SP4. The project was unchanged and there were no error messages.

Six cases are the 0.4 MVA Dyn5 and the 20 and 25 MVA YNd11 transformers with three
limbs, each at 50 and 60 Hz. The other six are YNd11 Block transformers of 20 to
1000 MVA. They cover every rating band of Table 10 at 110 and 345 kV. One case leaves
`out_of_service` out.

| Check | Largest difference | Limit |
|---|---:|---:|
| Fields of transformer and type against the prediction, relative | 0.00000014 | 0.000001 |
| Voltage against the prediction | 0.0000000015 pu | 0.00001 pu |
| Voltage angle against the prediction | 0.00000015 degrees | 0.01 degrees |
| Active and reactive power against the prediction | 0.00001 % | 0.5 % |
| Fields, grid objects and load flow of both ways | none | see FT-69 |

Before case 10 the test script raised an error right after the creator had switched the
transformer on. The creator removed everything it had made, and the project was the
same as before.

The transformer is again the only connection between supply and load. FT-70 has no
faults and no EMT run. FT-60, FT-62 and FT-64 passed faults with the same impedances
through the earlier modes.
[FT-70 evidence](../evidence/FT-70_midpoint_creation_in_service/provenance.json)
