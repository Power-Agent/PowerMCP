# PowerFactory MCP supporting evidence

Current local follow-up: [FT-60 SP4/Yzn status](../references/local_transformer_validation.md)
and [complete sanitized provenance/results](FT-60_local/provenance.json).
The original SP4 failure, separate scoped assessment, EMT licence stop, type-name
truncation, exact cleanup, no-load solver diagnostic, loaded input-mode and
checkpoint failures remain distinct. Bounded lossless/lossy/corner fault checks
and a fresh 192-solve balanced loaded Yzn run passed; no creator/default changes
or full Table 10/Table 12/continuous-range claims follow. Historical sections
below describe their original evidence stage and are not rewritten as later passes.

Byte-identical files are stored once, and JSON and TXT records of 256 KiB or more are
stored as `.gz`. Failed and stopped runs are kept in full, except that FT-66 keeps every
tenth sample of its failed EMT launch. A provenance entry with
`stored_at` names the stored file, while its `path` and hashes still describe the
archived, decompressed file. To read a record, run `python -m gzip -d <file>.gz` and
delete the decompressed copy before committing. Commit `166a99a` of PR #162 is the last
one with every file under its own path. The manifest hashes pinned in the FT-60 batches
describe the tree at each run's recorded base commit, so later `stored_at` entries do
not change them.

Latest follow-up records:

- [FT-70](FT-70_midpoint_creation_in_service/provenance.json) validates creation in service with `table10_midpoint` for 12 transformers that the earlier modes also cover. These are Dyn5 with 0.4 MVA, YNd11 with 20 and 25 MVA and three limbs, and six YNd11 Block transformers of 20 to 1000 MVA. On SP4 all 12 passed the checks of FT-69 with the same test script and limits, including a planted error. Switching on in parallel to another transformer, faults and EMT are outside scope.

- [FT-69](FT-69_creation_in_service/provenance.json) validates creation in service with `table10_midpoint` and `table10_sampled` for 12 sampled transformers. On SP4 all 12 passed readback and load flow, and they give the same fields, grid objects and load flow as transformers that were created out of service and then switched on. After a planted error right after switching on, the creator removed everything it had made. Each transformer was the only connection between a supply and a load. Switching on in parallel to another transformer, faults and EMT are outside scope.

- [FT-68](FT-68_saturation_load_fault/provenance.json) validates saturation under load and during a cleared earth fault for four sampled transformers, each with `table12_polynomial` and `table12_author_table`. All eight EMT runs passed on SP1. The magnetising current follows the selected curve, and the flux, currents and busbar voltage agree with a separate time-domain calculation within 0.71 % of the peak. The core reaches 1.27 to 1.41 pu flux after the clearing. The runs cover a resistive load of 0.8 pu and one phase-to-earth fault at the high-voltage busbar. Other faults, fault instants and loads, remanence, hysteresis, RMS saturation and the response of a real core are outside scope.

- [FT-67](FT-67_table12_author_table/provenance.json) validates the saturation table of the author script (`table12_author_table`) with eight sampled transformers. On SP4 all eight passed out-of-service creation and readback. On SP1 all 28 EMT runs without load passed at 1.0 pu, 1.15 pu and 1.6 pu and during energisation. The no-load current at 1.0 pu agrees with Table 11 within 0.04 %. The pilot showed that the smoothing factor of 10 % rounds each corner over 5 % of the shorter neighbouring segment on each side, and the main launch confirmed this on six other types. Both scoring versions are archived. Saturation under load or during faults, remanence, hysteresis, RMS saturation and the response of a real core are outside scope.

- [FT-66](FT-66_table16_neutral_grounding/provenance.json) validates the neutral grounding of Table 16. On SP4, 48 cases created by the tool passed readback, two load flows and a single-line-to-earth fault each. They cover solid, resistive and resonant grounding at 20 and 110 kV and the star point resistance at 110 and 345 kV, all at the ends of the Table 16 ranges and at 50 and 60 Hz. On SP1, eight EMT earth faults of the 20 and 110 kV groundings passed. The first EMT launch failed four of its eight runs, because the test runner did not consider the voltage dependency of the test load. The runner was corrected and all eight runs were repeated with unchanged limits. The archive holds the full records of the second launch and every tenth sample of the first. EMT with a star point resistance, arc faults, coil saturation and fault clearing are outside scope.

- [FT-65](FT-65_table10_12_extension/provenance.json) validates YNd5, Yzn5, seeded Table 10 to 12 values and native EMT saturation at selected ratings and seeds. On SP4, 56 transformers passed readback, a loaded load flow, a voltage angle check and two loaded faults each, and eight saturation types passed readback. On SP1, all 24 no-load EMT runs of these eight types passed at 0.8 pu, at 1.6 pu and during energisation. The first scoring version passed five of the six pilot runs, because it assumed phase flux for Dyn5. PowerFactory reports flux per limb of the delta winding. The corrected version passed all 24 runs with unchanged pass marks, and the two later Dyn5 runs tested the correction independently. Both versions are archived. Saturation under load or during faults, remanence, hysteresis, RMS saturation and physical core response are outside scope.

- [FT-64](FT-64_table10_midpoint_coverage/provenance.json) validates the Table 10 midpoint modes for the main classes and the 14 additional Block ratings at 50 and 60 Hz. Three launches passed all 224 out-of-service readbacks, 224 loaded load flows and 336 loaded faults, and every fault rejected its wrong-impedance control. A [separate rescore](FT-64_table10_midpoint_coverage/ft64_independent_rescore.py) of the raw currents agrees within 1.1e-7. The currents agree with the 0.9/0.1 YNyn0 leakage split and reject an equal split in all 112 cases, but they do not single out 0.9/0.1. Readback establishes the configured split. Under the tested conditions, the zero-R0 alternative is rejected in 94 of the other 224 faults and in none of the YNyn0 faults. Readback confirms R0 in every fixture. The start script failed on its closing message after launch 3 had written its result. Physical core and limb response, native internal delta, saturation, RMS and EMT are outside scope.

- [FT-63](FT-63_saturation_creator_corners/provenance.json) covers the eight lossy FT-61 corners at 50 and 60 Hz. FT-63 passed all eight out-of-service creator readbacks with zero calculations. All 320 frozen fields matched within tolerance, the full inventory matched and cleanup passed. The v1 package was rejected before launch due to a runner error. A later lab readback matched the FT-61 source type, including its zero-sequence split, so the lossy FT-61 EMT results apply to the creator's type data at these eight corners. The creator's own types have not been run in EMT.

- [FT-62](FT-62_block_zero_sequence/provenance.json) validates the Table 10 midpoint opt-in on 16 Block YNd11 configurations at 50 and 60 Hz. All 16 readbacks and 32 loaded HV faults passed, and all 32 rejected the old-default control. Post-run analysis favours direct terminal Z0. Only readback confirms the leakage split, and eight LLG cases distinguish nonzero R0 at fixed readback X0. The evidence covers a linear impedance equivalent and the tested fault conditions. Physical core and limb response, RMS and EMT are outside scope.

- [FT-61](FT-61_table12_emt_corners/provenance.json): lab-PC Table 12 domain-corner EMT check of the native polynomial saturation on the FT-40/FT-41 transformer (20 MVA 110/20 kV YNd11, three-limb). The frozen matrix covers psi0 1.20/1.25 pu, XM,air 1x/2x uk, ksat 15, 50/60 Hz, lossless and lossy, each at 0.8 and 1.6 pu with 50 us steps. All 32 EMT runs passed the unchanged FT-41 characteristic check, and all 16 runs at 1.6 pu exercised saturation on every phase. The worst lossy loss-branch error was 0.81 of its allowance at 1.6 pu. A first launch stopped before any type write on an over-long temporary type name and is retained as a failed record. [Offline reproduction test](../tests/test_transformer_table12_corner_evidence.py). This is characteristic consistency on one transformer, with the FT-40 flux projection carried to 50 Hz as a hypothesis. It does not add creator support, other transformers or vector groups, inrush, remanence, hysteresis, loaded operation or the complete paper characteristic.

- [FT-42](FT-42_integrated_saturation_creation_lab_pc.txt): unified restricted native saturation creation and independent readback, with [compiled JSON](FT-42_integrated_saturation_creation_lab_pc.json), sanitized [pasted preview](FT-42_preview_pasted_response.txt)/[creation](FT-42_creation_pasted_response.txt) and [provenance](FT-42_provenance.json). Transformer/buses retained out of service; no calculation on the created transformer; original preview-text defect and capture gaps disclosed.

- [FT-41](FT-41_transformer_saturation_emt_lossy_lab_pc.txt): isolated lossy YNd11 EMT saturation diagnostic with [complete traces](FT-41_transformer_saturation_emt_lossy_lab_pc.json.gz), [provenance](FT-41_provenance.json) and [script](scripts/lab_transformer_emt_lossy_saturation_check.py). Sampled no-load inputs retained; eight response/loss-current checks passed; inferred branch voltage, single-point scope; FT-42 separately records integrated creation/readback without simulation.

- [FT-40](FT-40_transformer_saturation_emt_lab_pc.txt): isolated lossless three-limb 60 Hz YNd11 EMT saturation diagnostic, with [original Lab traces](FT-40_transformer_saturation_emt_lab_pc.json.gz), [channel discovery](FT-40_emt_channel_discovery_lab_pc.json), [corrected offline reproduction](FT-40_corrected_reference_reproduction.json) and [provenance](FT-40_provenance.json). Original raw comparison retained; projected-flux reference bounded to the observed configuration. Updated script not yet rerun live; no creator/default changes or full paper/inrush validation.

- [FT-39](FT-39_round_rotor_creator_retest_lab_pc.txt): corrected unified round-rotor creation/readback retest, with [compiled JSON and three decoded saved responses](FT-39_round_rotor_creator_retest_lab_pc.json). Twelve time-constant comparisons passed; inline capture gaps disclosed; no simulation.
- [FT-38](FT-38_zip_rms_e2e_lab_pc.txt): real unified MCP preview/confirmation through RMS simulation of the actual two created loads, with [complete result](FT-38_zip_rms_e2e_lab_pc.json), [capture](FT-38_zip_rms_e2e_capture_lab_pc.json), [final state](FT-38_zip_rms_e2e_state_lab_pc.json) and [staged script](scripts/lab_zip_rms_e2e_check.py). Inductive/capacitive settled response passed; restoration and cleanup confirmed.
- [FT-37](FT-37_zip_rms_multiseed_lab_pc.txt): six sampled ZIP cases covering both Q signs plus six constant-power controls, with [complete JSON](FT-37_zip_rms_multiseed_lab_pc.json.gz) and [standalone script](scripts/lab_zip_rms_multiseed_check.py). Settled balanced 20 kV / 50 Hz response only; not public creator integration.
- [FT-36](FT-36_integrated_rms_zip_creation_lab_pc.txt): successful `zip_rms` creation/readback, with [supplied compiled JSON capture](FT-36_integrated_rms_zip_creation_lab_pc.json); new load retained out of service, without simulation.
- [FT-35](FT-35_zip_rms_diagnostic_lab_pc.txt): isolated 50 Hz RMS comparison, with [complete traces/JSON](FT-35_zip_rms_diagnostic_lab_pc.json.gz) and [standalone script](scripts/lab_zip_rms_diagnostic.py). Creator settings behaved as constant impedance; the explicit nonlinear diagnostic matched ZIP.
- [FT-34](FT-34_integrated_50hz_transformer_creation_lab_pc.txt): integrated 50 Hz creation/readback, with [compiled JSON extracts](FT-34_integrated_50hz_transformer_creation_lab_pc.json); new transformer retained out of service, no calculation.
- [FT-33](FT-33_ynd11_two_frequency_reference_lab_pc.txt): 50/60 Hz lossless YNd11 reference checks, with [complete JSON](FT-33_ynd11_two_frequency_reference_lab_pc.json) and [standalone script](scripts/lab_transformer_two_frequency_reference_check.py).
- [FT-32](FT-32_transformer_earth_fault_reference_lab_pc.txt): independent lossless YNd11 current reference, with [complete JSON](FT-32_transformer_earth_fault_reference_lab_pc.json) and [standalone script](scripts/lab_transformer_earth_fault_reference_check.py).
- [FT-31](FT-31_integrated_transformer_zero_sequence_creation_lab_pc.txt): successful unified-tool YNd11 zero-sequence creation and readback, with the transformer out of service.
- [FT-30](FT-30_transformer_zero_sequence_ynd_lab_pc.txt): YNd11 type writes and isolated earth-fault sensitivity/zero-sequence blocking checks on the Lab PC.
- [FT-29](FT-29_integrated_zip_load_creation_lab_pc.txt): successful integrated unified-tool ZIP creation and retained-value checks, with the load out of service.
- [FT-28](FT-28_load_zip_mapping_lab_pc.txt): ZIP attribute writes and isolated balanced load-flow voltage response, supplied from the Lab PC.
- [FT-27](FT-27_unified_evemtbench_catalog_mcp.txt): unified MCP tool exposure and filtered overhead-line listing with creation-parameter discovery.
- [FT-25](FT-25_bootstrap_confirmation_binding_sp1.txt): bootstrap stale-token rejection after the create/reuse plan changed.
- [FT-26](FT-26_pdf_diagram_restoration_sp1.txt): restoration of the previously active single-line diagram after successful PDF export.

These are compiled contributor-supplied records, with the validation limits stated in each file.

These files support the [function test report](POWERFACTORY_MCP_FUNCTION_TEST_REPORT.md).
The [contribution report](POWERFACTORY_MCP_CONTRIBUTION_REPORT.md) records the implementation scope.

- **Verbatim transcript:** copied from a complete captured MCP client transcript supplied during verification.
- **Verbatim extract:** an unchanged operation-and-response excerpt from a complete captured transcript.
- **Compiled evidence record:** assembled from raw responses supplied individually during verification; it is evidence, but not represented as a continuous terminal capture.
- **Captured automated transcript:** standard output from an actual automated run; only absolute machine-local executable and repository paths are replaced with documented placeholders.

PowerFactory account identifiers are replaced with `<user>` in committed records.

| ID | File | Classification |
|---|---|---|
| UT-01 | `UT-01_automated_tests.txt` | Captured automated transcript |
| UT-02 | `UT-02_pr95_review_tests.txt` | Compiled evidence record with captured output extracts |
| UT-03 | `UT-03_contingency_inspection_followup_tests.txt` | Compiled evidence record with captured output extracts |
| FT-01 | `FT-01_active_context.txt` | Verbatim extract |
| FT-02 | `FT-02_parameter_inspection.txt` | Verbatim extract |
| FT-03 | `FT-03_component_discovery.txt` | Verbatim extract |
| FT-04 | `FT-04_study_case_discovery.txt` | Verbatim extract |
| FT-05 | `FT-05_component_creation.txt` | Compiled evidence record |
| FT-06 | `FT-06_generator_verification.txt` | Verbatim extract |
| FT-07 | `FT-07_transformer_verification.txt` | Verbatim extract |
| FT-08 | `FT-08_component_deletion.txt` | Compiled evidence record |
| FT-09 | `FT-09_cleanup_calculations.txt` | Verbatim transcript |
| FT-10 | `FT-10_graphical_synchronization.txt` | Compiled evidence record |
| FT-11 | `FT-11_circuit_breaker_lifecycle.txt` | Compiled evidence record |
| FT-12 | `FT-12_contingency_recording_lifecycle.txt` | Compiled evidence record |
| FT-13 | `FT-13_contingency_inspection_sp1.txt` | Compiled evidence record |
| FT-14 | `FT-14_contingency_inspection_sp4.txt` | Compiled evidence record |
| FT-15 | `FT-15_active_grid_pdf_export_sp1.txt` | Compiled evidence record |
| FT-16 | `FT-16_evemtbench_transformer_creation_sp1.txt` | Compiled evidence record |
| FT-17 | `FT-17_evemtbench_overhead_line_creation_sp1.txt` | Compiled evidence record |
| FT-18 | `FT-18_greenfield_grid_bootstrap_sp1.txt` | Compiled evidence record |
| FT-19 | `FT-19_greenfield_bootstrap_transformer_sp1.txt` | Compiled evidence record |
| FT-20 | `FT-20_evemtbench_external_grid_creation_sp1.txt` | Compiled evidence record |
| FT-21 | `FT-21_evemtbench_load_creation_sp1.txt` | Compiled evidence record |
| FT-22 | `FT-22_evemtbench_underground_cable_creation_sp1.txt` | Compiled evidence record |
| FT-23 | `FT-23_evemtbench_synchronous_machine_creation_sp1.txt` | Compiled evidence record |
| FT-24 | `FT-24_unified_evemtbench_component_creation_sp1.txt` | Compiled evidence record |
| FT-28 | `FT-28_load_zip_mapping_lab_pc.txt` | Compiled evidence record; rounded summaries of user-supplied results |
| FT-29 | `FT-29_integrated_zip_load_creation_lab_pc.txt` | Compiled evidence record containing a user-supplied creation response |
| FT-30 | `FT-30_transformer_zero_sequence_ynd_lab_pc.txt` | Compiled evidence record; rounded summary of user-supplied Lab PC results |
| FT-31 | `FT-31_integrated_transformer_zero_sequence_creation_lab_pc.txt` | Compiled evidence record containing user-supplied creation and readback extracts |
| FT-32 | `FT-32_transformer_earth_fault_reference_lab_pc.txt` | Compiled evidence record with complete account-sanitized JSON and reproducible script |
| FT-33 | `FT-33_ynd11_two_frequency_reference_lab_pc.txt` | Compiled evidence record with complete account-sanitized two-frequency JSON and script |
| FT-34 | `FT-34_integrated_50hz_transformer_creation_lab_pc.txt` | Compiled record with creation/readback JSON extracts from supplied client transcript |
| FT-35 | `FT-35_zip_rms_diagnostic_lab_pc.txt` | Compiled record with complete account-sanitized RMS JSON and standalone script |
| FT-36 | `FT-36_integrated_rms_zip_creation_lab_pc.txt` | Compiled contributor capture; saved-output payloads and manually transcribed responses distinguished in the record |
| FT-37 | `FT-37_zip_rms_multiseed_lab_pc.txt` | Contributor-supplied complete account-sanitized JSON, standalone script and offline trace-reproduction checks |
| FT-38 | `FT-38_zip_rms_e2e_lab_pc.txt` | Complete account-sanitized successful E2E result/capture/state; corrected staged script and prompt; preceding failures disclosed separately |
| FT-39 | `FT-39_round_rotor_creator_retest_lab_pc.txt` | Compiled contributor capture with three complete decoded/sanitized saved tool outputs; other inline responses not archived |

UT-01 was refreshed on 19 September 2026 against PR #77 commit `2aeb38b`. The FT records retain their original dates and document separate live PowerFactory verification.

UT-02 and FT-12 were added for PR #95 on 7 October 2026. The contributor
reported the tested changes as committed in `04c1cbb`; the records disclose
that no independent byte-for-byte revision comparison was performed.
UT-02 retains the automated-run warning and distinguishes local tests from CI.
FT-12 records removal/repeat/restoration and the expected class-selection
removal rejection, without executing a calculation. Older records are unchanged.

UT-03 and FT-13 record the follow-up contingency inspection fixes developed on
top of PR #95. UT-03 covers the final automated suites. FT-13 records the live
PowerFactory 2026 SP1 bounded result read and explicitly distinguishes it from
the original SP4 reproduction. The restricted SP4 test machine consumes only
GitHub `main`, so post-fix SP4 validation remains pending until after merge.

FT-14 closes that validation gap after PR #95 was merged. It records positive
EvtShc discovery and a bounded, filtered read of the existing AC contingency
result on PowerFactory 2026 SP4. The result read completed without a timeout,
and the MCP server remained responsive afterward.

FT-15 records the live PowerFactory 2026 SP1 active-grid PDF export. It covers
diagram-name discovery, successful export, and filesystem verification of the
non-empty PDF. Visual inspection of the exported page is not claimed.

FT-16 records the live PowerFactory 2026 SP1 creation and readback of a new
EvEMTBench-backed two-winding transformer type and connected transformer. The
type was created without an existing transformer template, and its sampled
electrical values were recovered from the project library after creation.

FT-17 records the live PowerFactory 2026 SP1 creation and readback of a new
EvEMTBench-backed overhead-line sequence type and connected line. It covers the
preview confirmation boundary, unit conversion, retained sequence parameters,
type assignment, bus connections, length, and out-of-service state.

FT-18 records the live PowerFactory 2026 SP1 activation and readback of the
greenfield bootstrap grid and its two initial buses. It covers the preview and
confirmation boundary, immediate calculation-relevant discovery, retained
frequency and bus attributes, and idempotent reuse after activation.

FT-19 records the live PowerFactory 2026 SP1 integration from that activated
greenfield grid to a newly created EvEMTBench-backed transformer type and
connected transformer. It covers 50 Hz propagation, retained electrical
values, type assignment, both bus connections, and safe out-of-service state.

FT-20 records the live PowerFactory 2026 SP1 creation and readback of an
EvEMTBench Table 4 external-grid equivalent. It covers catalog filtering,
deterministic preview, explicit confirmation, retained short-circuit and
sequence-ratio values, terminal connection, and safe out-of-service state.

FT-21 records the live PowerFactory 2026 SP1 creation and readback of an
EvEMTBench Table 5 balanced load. It covers catalog filtering, deterministic
preview, explicit confirmation, retained active and reactive power, terminal
connection, and safe out-of-service state.

FT-22 records the live PowerFactory 2026 SP1 creation and readback of an
EvEMTBench Table 6 underground-cable sequence equivalent. It covers catalog
filtering, capacitance-unit conversion, explicit confirmation, retained
positive- and zero-sequence values, length, both terminal connections, and
safe out-of-service state.

FT-23 records the live PowerFactory 2026 SP1 creation and readback of an
EvEMTBench Table 13 round-rotor synchronous-machine type and connected
machine. It covers corrected time-constant conversion, retained electrical
and operating-point values, and serialization of a live PowerFactory type
reference as a plain full-name string on the dedicated PowerFactory thread.

FT-24 records the live PowerFactory 2026 SP1 creation and readback of a
round-rotor synchronous machine through the unified EvEMTBench component
creator. It covers nested-parameter routing, preview and confirmation,
persisted type and machine values, and server health after the operation.

FT-28 records user-supplied Lab PC ZIP load-type write/readback and isolated
balanced load-flow voltage-response checks. Negative coefficients and derived
terms were retained; all seven calculation points passed, with restoration
and cleanup confirmed. That record does not cover integrated creator execution.
See [FT-28](FT-28_load_zip_mapping_lab_pc.txt).

FT-29 records subsequent successful unified-tool creation and retained-value
checks for a dedicated ZIP type and out-of-service load. No calculation was
run on that load; the voltage-response test remains the separate FT-28 test.
FT-29 itself does not establish RMS or EMT ZIP behavior.

FT-35 subsequently distinguishes current creator settings from an explicitly
configured nonlinear RMS ZIP diagnostic. It validates settled response for one
coefficient set at 20 kV / 50 Hz with positive P/Q and zero time constants;
it does not validate the unchanged creator settings as RMS ZIP. The new
`zip_rms` mode's subsequent creation/readback passed in FT-36, without simulation
of the new load. Transient recovery,
frequency response and EMT remain unvalidated. FT-37 separately extends settled
response to six sampled cases, including capacitive Q. FT-28/FT-29 retain their
original load-flow-only scope.

FT-36 confirms retained sampled coefficients, RMS settings, operating point,
new type/bus assignment and out-of-service state in a grid already at 50 Hz.
The sampled Q is capacitive, but FT-36 does not validate its RMS response.
The supplied file preserves catalog/preview/creation/type-readback payloads
from saved output; other context/load/grid responses were transcribed by the
Lab assistant. Its classification is compiled evidence, not a continuous raw
capture. A corrected local evidence checker passed after initial field-location
errors; those checker errors were not a PowerFactory creation failure.

FT-37 records twelve isolated runs: sampled ZIP seeds 0, 1, 2 (inductive Q)
and 4, 7, 15 (capacitive Q), each paired with a constant-power control using the
same nominal P/Q. All settled comparisons passed; all 6036 samples are archived.
Each run restored context, checked its source type unchanged and cleaned up
without survivors. The offline test reproduces all twelve analyses with tight
roundoff tolerance and rejects a changed capacitive trace. This uses pure
creator plans on temporary copied types, not the public creation workflow or
the retained FT-36 load. Six seeds do not validate the full sampled domain;
transient recovery, nonzero time constants and other operating modes remain
outside scope. No creator restriction or default changes.

FT-38 separately joins real unified-tool preview/confirmation and actual-object
RMS response for seeds 0 (inductive) and 4 (capacitive). Both 503-sample runs
passed; the created types stayed unchanged. The already-active case guard
skipped redundant activation for both runs, while exact grid/scenario isolation
remained checked. Restoration and cleanup passed without survivors. The original
capture byte hash was verified before account sanitization; the archived hash
field is historical, not a hash of the sanitized file. Full result/capture/state
are included, along with the staged script, FT-37 helper and creation prompt.
Earlier activation, misplaced-token and capture-checker failures are disclosed
in the record and are not passing evidence. Only two seeds and settled balanced
50 Hz / 20 kV response are covered; no full-domain/transient/EMT claims or
creator default/restriction changes follow.

FT-31 records subsequent successful unified-tool creation of a dedicated YNd11
type and out-of-service transformer with the restricted zero-sequence equivalent.
Type impedance, derived values, type assignment and HV grounding were read back.
No calculation was run on this integrated transformer; fault-response evidence
remains the separate FT-30 test. Core/limb, magnetizing, saturation, absolute
fault-current accuracy and RMS/EMT validation remain outside FT-30/FT-31.

FT-32 separately records independent analytical agreement for an unloaded,
lossless temporary YNd11 equivalent. All four transformer comparisons and the
source-only control passed; restoration and cleanup were confirmed. This does
not certify absolute currents for the original lossy type or integrated
transformer, and does not widen the creator's supported configurations.

FT-33 extends the separate lossless reference checks to 50 Hz, retaining 60 Hz
as a regression control. Both source-only controls and all eight fault scenarios
passed; original context restoration, source-type checks and cleanup passed
after each frequency. This does not certify original lossy-type or integrated
transformer currents. FT-33 retains its historical pending-integration status.

FT-34 records subsequent successful 50 Hz unified-creator execution and retained
type, impedance, grounding and connection checks. The grid stayed at its existing
50 Hz and the new transformer remained out of service. Initial absolute-path
read queries failed; name-and-class queries then returned the intended objects.
No calculation, cleanup or failure-path rollback is claimed by this successful
creation. The complete preview is not archived in the supplied JSON extracts.

FT-43: `FT-43_zero_sequence_mapping_lab_pc.json` records ten temporary-type
round trips at 50/60 Hz, with type/context preservation and complete cleanup.
YNyn probes compare native inputs only, not accepted physical/paper mappings.

FT-44: `FT-44_zero_sequence_fault_reference_lab_pc.json` records sixteen
isolated Dyn5/25 MVA YNd11 lossless fault-control scenarios at 50/60 Hz,
independent current agreement, neutral resistance, delta I0 blocking and
restoration/cleanup. Existing monitored type snapshots match. No integrated
creator, lossy absolute-current, core/limb, YNyn/internal-delta or block claim.
Complete supplied JSON and diagnostic scripts are sanitized; per-record
provenance distinguishes original attachment hashes, recorded runtime hashes
and archived-script hashes. Historical result labels and status strings remain
unchanged. FT-44's runner also needs the FT-43 mapping script beside it.

FT-45: `FT-45_integrated_broader_zero_sequence_creation_lab_pc.json` compiles
four pasted previews, creation summaries, element readbacks and subsequent
individual type/final-state readbacks for Dyn5/25 MVA YNd11 at 50/60 Hz.
Objects and buses remain out of service. Full creation responses were named
but not attached; exact creation arguments and independent type fields
it0mt/itrdr/itrdl are missing. See the accompanying notes, sanitized source
transcripts and provenance. No calculation, cleanup/rollback or sampled
lossy-response claim; historical previews/tokens/status are preserved.

FT-46: complete `FT-46_block_voltage_mapping_lab_pc.json` records sixteen
temporary native block-nameplate copies at four LV bands, two explicit HV
choices and 50/60 Hz. Existing monitored types, inventory and context unchanged;
cleanup complete, no calculations. The earlier failed context preflight is
preserved separately with zero rows and no baseline captured. Archived helper
uses a distinct filename to preserve historical diagnostics; provenance
distinguishes supplied/runtime/archive hashes and documents that adaptation.
No integrated creator, sizing, core/limb, Table 10, saturation or electrical
response validation is claimed.

FT-47: `FT-47_block_creator_readback_lab_pc.json` compiles sixteen complete
creation response offloads and final native aggregate readbacks (16 types,
16 elements, 12 buses), grid frequencies, subsequent source queries and
exporter-materialized active project/case payloads. Selected sanitized complete
offloads are in `FT-47_raw/`; provenance retains supplied ZIP/original-entry
hashes separately from LF-normalized archive hashes. Historical preview and
individual readback envelopes, exact creation arguments and complete
pre-creation baselines are unavailable. Subsequent source queries are not
before-state evidence; no physical-grid selection, sizing, calculation,
cleanup/rollback or electrical response is inferred. Unrelated/truncated ZIP
offloads and session context are excluded from repository publication.

FT-48: the complete initial failed YNyn mapping capture and two corrected
successful captures are retained separately. The successful captures each cover
eight passive-T engineering probes (internal delta off/on, limb selector 3/5,
50/60 Hz). With internal delta off, primary zero-sequence distribution fields
are checked; alternative measurement/distribution fields can remain stale and
are explicitly not validated. With internal delta on, the six terminal-test
inputs and recovered passive branches are checked. The initial failure is not
reclassified as a pass. Exact historical mapping-run scripts were not supplied.

FT-49: the complete supplied isolated YNyn fault-reference capture contains
eight successful runs, 64 transformer rows and 64 source-only controls. Both
fault orientations, finite source zero-sequence impedance, and separate HV/LV
neutral-resistance controls are reproduced offline in physical ohms. All four
scripts from the supplied ZIP match the recorded runtime SHA-256 values;
sanitized copies are under `scripts/FT-49/`. Original/runtime hashes remain
distinct from UTF-8/LF-normalized archive hashes. All runs report restoration,
cleanup and unchanged existing types/type inventories, with no remaining objects.
This is supplied historical evidence, not an independent PowerFactory rerun.

Neither record enables YNyn/internal-delta creation or changes defaults. These
100 MVA, 380/110 kV engineering-equivalent checks do not resolve paper Table 10
parameter interpretation or validate physical core/limb response, Yzn, arbitrary
ratings/vector groups, lossy sampled YNyn response, saturation or RMS/EMT.
Unvalidated configurations remain unsupported. No Lab rerun is required to
archive or run the offline regression tests.

FT-50: `FT-50_ynyn_author_mapping_lab_pc.json` retains all 24 successful
fresh-type source-assignment checks at 100 MVA, 380/110 kV, 50/60 Hz:
both author sampling branches, 3/5 selectors and correlated low/mid/high
ratio controls. The pinned author code applies Table 10 ratios directly to
r0pu/x0pu and independently sets zx0hl_n with rtox0_n=0. Its delta sampling
label does not set native iIntDelta. The reference source is archived as inert
.py.txt data under `scripts/FT-51/`; never execute its destructive generator.

FT-51: `FT-51_ynyn_author_fault_reference_lab_pc.json` retains 24 successful
isolated runs, 192 transformer fault rows, 192 source-only controls and 1152
load-flow/short-circuit command executions. Offline tests reproduce all 768
current comparisons in physical ohms, both fault orientations, source-Z0
and HV/LV neutral-resistance sensitivities. Original/restored contexts and
existing type before/after snapshots match; all cleanup inventories are empty.

The complete supplied combined console is preserved, including the preceding
author-mapping run, 25 operation-scenario-incomplete warnings and the reused
ComPython label "MCP ZIP Voltage Responce Check". This is not a warning-free
run or proof of a complete operation scenario. Provenance separates supplied
capture hashes, recorded runtime hashes, reconstructed configured-script hash
matches and UTF-8/LF-normalized archive hashes. Exact Lab script files were
not separately supplied for these runs.

These records resolve source-assignment interpretation, not full dataset
reproduction or physical internal-delta behavior. The diagnostic keeps
iIntDelta=0, disables the no-load branch (pfe=curmg=0), retains winding
resistance and uses a fixed positive-nameplate midpoint. No creator/default
changes; physical core/limb, full sampled lossy response, arbitrary ratings,
Yzn, saturation and RMS/EMT configurations remain unvalidated and unsupported.
No PowerFactory rerun is needed for evidence archiving or offline tests.

### FT-52: restricted YNyn creator readback

Eight approved out-of-service 100 MVA 380/110 kV YNyn0 midpoint creations at 50/60 Hz passed independent recorded-field and inventory checks. See `FT-52_provenance.json` for hashes and capture limits. Complete supplied preview/creation offloads retain duplicate JSON documents, six filename swaps, and 72 wrong-class attribute errors. The copied grid transcript is not an immutable native audit log; one purported readback is a duplicate creation response. The archived reader is a reviewed template, not the exact configured runtime file. Historical runtime hashes and pending status strings remain unchanged. Two approved grids remain added; no activation restoration or successful-object cleanup is claimed. FT-51 scenario warnings remain disclosed. No integrated electrical response, physical internal delta, full sampled losses, core/limb behavior, other ratios/seeds/ratings, Yzn, or saturation/RMS/EMT combinations are validated. Defaults remain unchanged.

### FT-53: native physical internal-delta equivalent diagnostics

Eight temporary-copy mapping controls with `iIntDelta=1`, unequal branch R/X and two delta-branch impedance scales passed, followed by eight isolated fault-reference cases at 50/60 Hz using 3/5-limb selectors. Offline tests reproduce 64 transformer rows (256 current comparisons), 64 source controls and cleanup/preservation checks. See `FT-53_provenance.json` for complete captures and script-reconstruction limits. The full combined console retains the initial empty-MAPPING_FILE launcher failure and nine scenario warnings. Existing recorded equipment/context and inventories match before/after, not every native attribute; cached results may be invalidated. Exact configured Lab script files were not separately supplied: five dependency reconstructions match recorded hashes; the fault-launcher reconstruction does not and remains unreconciled. No creator/default change: physical internal-delta creator support, general Table 10/source-author equivalence, physical core/limb behavior, full sampled losses, tertiary ratings, Yzn and saturation/RMS/EMT remain unsupported.

### FT-54: restricted physical-delta fresh creator readback

Eight approved fresh-type `ynyn_physical_delta_equivalent` creations/readbacks passed for the four declared FT-53 controls at 50/60 Hz. Final independent verification checks 312 type fields, actual connections/cubicle owners/switch states, unchanged recorded existing fields and active physical-grid set, and exact additions of 8 types, 8 elements, 16 cubicles and 16 switches; no new buses/grids. Successful objects remain out of service. Complete supplied preview/creation offloads, client envelopes, manifests, client transcripts and baseline/verify JSONs are retained after sanitization; see `FT-54_provenance.json`. Earlier MCP readback gaps (nt2ag, uk0tr, ur0tr, actual bushv/buslv links) are filled by final verification, not retrospectively claimed in those queries. Client transcripts are not immutable native logs. Configured runtime files were not separately supplied; all three reader/helper/launcher reconstructions match recorded hashes. Historical FT-53 warnings/failure/launcher gap remain disclosed; rejected PSCAD requests and client read errors are retained. No calculations or cleanup of successful integration objects; no full-project/every-attribute preservation claim. Defaults unchanged. General Table 10/source-author equivalence, physical core behavior, other controls/ratings/seeds, sampled losses, tertiary ratings, Yzn and saturation/RMS/EMT or integrated electrical response remain unsupported.

### FT-55: combined Table 10 and linear Block diagnostics

306 declared mappings, 32 accepted isolated linear reference cases and two exploratory Yzn cases completed at 50/60 Hz: 194 transformer response rows, 168 source controls and 1,112 calculations. Exact configured runtime ZIP hashes reconcile; independent physical-ohm reference tests reproduce the traces. Complete console retains both incomplete-operation-scenario warnings. Recorded before/after fields and inventories match; temporary objects cleaned and context restored, not every native attribute/cache certified. Yzn hypothesis matches do not establish support. No creator/default change. See `FT-55_provenance.json` for source-policy differences, failed-attempt disclosures, sanitization and remaining unsupported configurations. Physical core effects, full losses/saturation, unrestricted Block sampling and untested combinations remain unsupported.

### FT-56: bounded balanced lossy load-flow response

The final isolated batch passed all 78 declared types and 624 rows (156 lossless controls and 468 lossy checks), with independent nodal reference reproduction and unchanged acceptance tolerances. Temporary HV/MV/LV bus-equation error limits were metadata-verified and tightened to 0.001 kVA; all 624 per-calculation guards passed. Existing production/default settings and creator support were not changed. Before/after recorded fields and inventories match; original context restored and owned temporary objects cleaned, not every native attribute/cache certified.

The initial three-calculation failure, eleven-calculation solver-accuracy diagnostic (including failed default-accuracy rows), zero-calculation MV discovery stop, interim checkpoint and final result are retained separately. The interim checkpoint is not a failure or final success. The final console retains both incomplete-operation-scenario warnings and all 624 calculation messages, but omits printed result paths and the final JSON summary; its temporary-case identity matches the final JSON. Do not reconstruct those missing lines or infer an immutable audit log. See `FT-56_provenance.json` for raw versus sanitized hashes, runtime reconciliation and capture limits.

Coverage is balanced fundamental-frequency load flow for the fixed 100 MVA YNyn author/physical-delta equivalents and declared Block profiles, matched low/mid/high no-load samples, midpoint leakage, both supply directions, no-load/0.25/0.75 pu MVA and 50/60 Hz. This is not integrated creator electrical-response certification or full sampling/core behavior. Yzn, lossy faults/grounding interactions, saturation/RMS/EMT combinations, inrush, remanence, hysteresis, physical core/limb behavior, tertiary ratings, phase-angle certification and unrestricted Block sizing/sampling remain unsupported. Historical warnings and failed attempts are not reclassified as passed. No PowerFactory rerun is needed to reproduce the archived arithmetic offline.

### FT-57: bounded unloaded lossy fault-response validation

The isolated midpoint batch passed 26 fixed controls at 50/60 Hz: 504 load-flow and 504 Complete short-circuit executions, 168 source controls, 168 transformer fault pairs and 84 incremental-loss comparisons. Independent offline nodal tests reproduce 672 fault-current comparisons and 336 no-load gates with unchanged acceptance. Source-only 1.00/0.97 pu controls verify initialization behavior; source zero-sequence sensitivity and the declared fault-side neutral resistance are measured without fitting. All 1008 temporary solver accuracy guards passed. Defaults and creator support remain unchanged.

The supplied console preserves both incomplete-operation-scenario warnings, all calculation success messages, script start/finish and original-case restoration. It omits printed progress, final JSON/ZIP paths and the printed summary; do not reconstruct those lines or call the export an immutable/full audit log. Its recycled-terminal strings are disclosed, not treated as independent live-bus ownership evidence. Recorded native identities/context, inventories and selected existing command settings match before/after, with no remaining owned objects; this is not every-attribute/cache preservation. All 21 configured runtime hashes reconcile before sanitization, and every supplied ZIP entry is retained as inspection text. See `FT-57_provenance.json`.

Coverage is unloaded fixed midpoint author YNyn/passive physical-delta equivalents and bounded Block profiles, Complete-method current magnitudes only. Loss endpoints, arbitrary sampling/ratings/ratios, loaded or nonlinear combined faults, Yzn, physical core/limb behavior, saturation/RMS/EMT, inrush/remanence/hysteresis, tertiary ratings, phase-angle certification, unrestricted Block sizing and complete Table 12 remain unsupported beyond separately recorded bounded evidence. This does not promote creator support or reclassify historical failures/warnings. No PowerFactory rerun is needed for archive arithmetic reproduction.

### FT-58: source-table/Yzn mapping and corrected write sequencing

Both temporary-type runs completed 170 readbacks (8 Yzn and 162 source saturation-table cases), zero calculations and scoped cleanup/preservation. The initial result retains success=true/validation_passed=false despite 324 native conversion errors, two per table: mode was selected before the arrays were populated. Final valid arrays do not reclassify that attempt as error-free. Its complete supplied console retains the scenario warning and recycled-terminal strings. The sequenced correction populated/committed/read back both arrays in linear mode before selecting table mode, and passed all 5047 native error checks through cleanup with no new errors. Defaults and creator support remain unchanged.

All 73 runtime hashes match the supplied raw ZIP entries and prepared bundles before sanitization; every supplied entry, including embedded earlier attempts/manifests, is archived as inspection text. The sequenced console is a pasted progress/paths/summary excerpt only: native activation and script start/finish messages were not supplied, and absence of warnings in this excerpt is not proof of a warning-free full log. The earlier partial initial excerpt is not counted as a complete console. See `FT-58_provenance.json` for raw versus archived hashes, conversion errors and capture limits.

Independent arithmetic reproduces both sets of 15-point scalar tables and strict ordering, not licensed electrical response. Native satcur/satflux metadata says Current/Flux (peak), p.u.; this does not establish integrated RMS/Table 12/interpolation-response equivalence. validation_passed=false remains correct for both runs. Yzn electrical behavior, full table response, physical core effects, inrush/remanence/hysteresis, loaded nonlinear combinations, phasors and unrestricted sampling remain unsupported beyond separately recorded bounded evidence. No creator opt-in is added and no PowerFactory rerun is needed to reproduce archive arithmetic.

### FT-59: bounded LOW/HIGH unloaded lossy fault endpoints

Both isolated endpoint runs passed the 26 fixed profiles at 50/60 Hz with unchanged leakage and acceptance tolerances: each executed 504 load flows and 504 Complete short circuits, 168 source controls, 168 fault pairs and 84 incremental-loss checks. Independent offline nodal tests reproduce 1344 raw fault-current comparisons and 672 no-load gates across the two runs. LOW/HIGH use matched source-table minima/maxima of pfe/curmg, not arbitrary cross-sampling. FT-57 midpoint evidence remains separate. All 2016 solver guards passed; defaults and creator support remain unchanged.

The supplied report-style logs each contain 504 short-circuit reports, 26 progress messages and final paths/summary, but omit native load-flow, activation/restoration, scenario-warning and script start/finish message categories. Absence of warnings/errors in those exports does not establish a warning-free/error-free full console. Rounded report numbers are not used for acceptance. Scoped original recorded state/settings and inventories match within both runs and between endpoints, with no remaining owned objects; this is not every-attribute/cache preservation. All 47 runtime hashes reconcile before sanitization, and every supplied ZIP entry is retained as inspection text. See `FT-59_provenance.json` for gate-chain, raw/archive hash and capture-limit disclosures.

Only the selected unloaded linear Complete-method magnitude cases are validated. General ratings/ratios/seeds/cross-sampling, Yzn electrical behavior, full saturation/Table 12/RMS/EMT, loaded nonlinear combinations, physical core/winding behavior, inrush/remanence/hysteresis, tertiary sizing, phasors and unrestricted Block sizing remain unsupported beyond separately reviewed evidence. No creator promotion, history rewrite or engine rerun is performed; earlier failures/warnings/capture limits remain explicit.
