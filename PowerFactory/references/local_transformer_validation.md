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

## Still unsupported

No Yzn creator/catalog opt-in is added. Native diagnostic coverage must not be
confused with integrated creator electrical-response validation. Existing
restricted YNyn/internal-delta and other creator defaults remain unchanged.
Unsupported coverage includes loaded faults, unbalanced operation, winding
phasors/clock angles, all parameter combinations/continuous sampling, extra
ratings/voltages/vector groups, full Table 12/RMS/EMT saturation, inrush,
remanence, hysteresis, physical core/limb behavior, tertiary/thermal sizing,
unrestricted Block sizing/sampling and other nonlinear combinations.
