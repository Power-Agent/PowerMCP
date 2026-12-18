REMAINING TRANSFORMER WORK - PREPARATION PACK, NOT A SUPPORT ENABLEMENT

Do not run any PowerFactory diagnostic from this pack while FT-57 is running.
No calculation, original equipment change, commit or push is performed here.
All new response claims remain unsupported until separately reviewed Lab evidence.
Use the local standalone directory; never copy this pack over the running bundle.

WHAT IS PREPARED
1. Exact FT-57 seed, reference/nodal tests and hash-pinned dependencies.
2. Source-faithful characteristic evaluator, source-table audit and independent
   sinusoidal RMS quadrature. Preserves the author's recipe and the discrepancy
   between scalar samples and an RMS integral; it does not fit them to agree.
3. Temporary type-only Yzn and saturation-array mapping diagnostic. Full retained
   values/metadata, complete JSON/runtime ZIP, original recorded fields/inventory
   comparison, type-reference-aware cleanup. NO calculation or grid activation.
4. Two FT-57-gated low/high-loss endpoint fault-batch materializers. Each retains
   the 26 profiles, 1,008 explicit commands, independent references and unchanged
   acceptance. All endpoint materialization/patch contexts and both complete
   fake native workflows are tested offline. No successful FT-57 gate is invented.
5. A conservative status-only repository patch and dependency/unsupported matrix.
6. prepare_evidence.py: exact result/ZIP/runtime hash reconciliation, fresh review
   archive, identifier redaction, original vs archived hashes and an archive
   integrity regression test. It never approves privacy or changes support.

RUN ORDER
A. Finish FT-57. Preserve final JSON, scripts ZIP, entire console output, warnings
   and any capture gaps. Inspect success AND validation_passed AND cleanup/state
   flags. If any gate fails, STOP endpoint runs and send the artifacts for review.
B. Extract this pack to a new local directory (see the companion PowerShell).
   Ordinary PowerShell (NOT ComPython):
     $python = 'C:\Users\<user>\AppData\Local\PowerMCP\Venv\Scripts\python.exe'
     Set-Location '<the directory printed by the extractor>'
     & $python -B -m unittest test_remaining_work -v
     if ($LASTEXITCODE -ne 0) { throw 'Preparation tests failed. Do not run Lab stages.' }
     & $python -B audit_source_characteristics.py
   The test suite also exercises each endpoint fake workflow. The audit never
   imports/executes the author generator or contacts PowerFactory.
   Optional offline Block selector boundary audit (not sizing/response evidence):
     & $python -B audit_block_boundaries.py
C. After FT-57 finishes, save work, stop only powerFactoryUnified, restart
   interactive PowerFactory, manually activate the existing test / Case 1.
   ComPython 'MCP Remaining Transformer Mapping', External Script, Interface 2:
     <extracted pack>\lab_remaining_mapping_check.py
   Run once. It creates/deletes only fresh temporary types; no network, case or
   equipment activation. Send its JSON, matching scripts ZIP and complete console.
   A mapping success is NOT electrical-response validation or creator approval.
D. If FT-57 validation passed, materialize the LOW-loss endpoint in ordinary
   PowerShell, replacing only the final FT-57 JSON full path (not a partial JSON):
     & $python -B prepare_fault_endpoint.py --ft57 '<FINAL FT-57 JSON FULL PATH>' --endpoint low --target "$env:LOCALAPPDATA\PowerMCP\LabRuns\LossyFaultEndpoints_LOW"
     if ($LASTEXITCODE -ne 0) { throw 'Prerequisite rejected. Do not bypass.' }
   Change into the printed target. Run:
     & $python -B -m unittest test_lab_lossy_fault_response_check -v
     if ($LASTEXITCODE -ne 0) { throw 'Endpoint tests failed.' }
   Follow target\LAB_STEPS.txt. The External Script is the target's
   lab_lossy_fault_response_check.py. Restart interactive PowerFactory first.
   Do not point ComPython at the midpoint seed folder or a test_*.py file.
   Each endpoint may take substantially longer than 30 minutes. Watch checkpoint
   counts and do not start a second run while it advances. No tolerance changes.
E. Review LOW results before HIGH. If LOW validation/cleanup failed, stop and send
   artifacts. Otherwise repeat D with --endpoint high and a fresh target
   "$env:LOCALAPPDATA\PowerMCP\LabRuns\LossyFaultEndpoints_HIGH".
   Capture separate full JSON/scripts ZIP/console for each run. Never overwrite.

The immutable successful FT-56 prerequisite/configured helper files travel with
this pack. Do not change project strings, source code, solver controls or tables
to bypass a gate. Local raw prerequisites can contain Lab-specific paths; this is
a PRIVATE Lab handoff, not a sanitized public evidence archive. Public evidence
must be redacted with provenance hashes reconciled after the real results arrive.

WHAT IS NOT YET RUN-READY (INTENTIONAL GATES, NOT IMPLEMENTED SUPPORT)
* Yzn independent electrical mapping: type readback cannot identify zigzag winding
  connection equations or its zero-sequence magnetic network. Need documented
  native winding equations and the mapping results; no star/delta hypothesis pass.
* Full source-table RMS/EMT response: source sets itrmt=3, satcur/satflux,
  iInterPol=1, smoothfac=10. Native meanings and response channels must be verified
  from mapping/reference before a table response test can be frozen. Fixed native
  polynomial FT-40/41 support is not paper Table 12 table equivalence.
* Remanence/hysteresis/inrush: need native initial flux, switch event, winding/core
  state and independent circuit/time-domain reference. No unverified event enum or
  initial-state attribute is written. Do not infer this from steady-state curves.
* Physical core/limb behavior: changing iLimb and matching sequence currents is
  only an equivalent-circuit observation, not physical core validation.
* Loaded/unbalanced combined saturation/fault behavior and clock-angle phasors:
  require separately frozen references and units/phase conventions. Magnitude-only
  midpoint/endpoint tests do not certify them.
* General Block sizing/sampling: needs additional source rating/voltage pairs and
  boundary/cross-sample response tests. Author selector boundary analysis is
  separate from unrestricted sizing or thermal capability.
* Creator opt-ins/evidence commits: patch only the exact configurations actually
  accepted after Lab review; keep unchanged defaults. Real result hashes, warning
  disclosures and public privacy scans cannot be finalized before data exists.

NEXT REVIEW HANDOFF
Send FT-57 final artifacts and mapping artifacts first. Endpoint batches are
prepared so no new code is needed IF their prerequisite passes. Failed references
are retained and unsupported, not fitted. The next table/Yzn response bundle must
be frozen after the mapping review. This pack does not finish all physics coverage.

For EACH actual result, prepare an OFFLINE review archive (ordinary PowerShell):
  & $python -B prepare_evidence.py --result '<JSON>' --scripts '<MATCHING ZIP>' --console '<CAPTURED CONSOLE>' --target '<NEW REVIEW FOLDER>'
  if ($LASTEXITCODE -ne 0) { throw 'Evidence gate failed. Preserve originals.' }
  & $python -B '<NEW REVIEW FOLDER>\test_archive_integrity.py'
Do not post the review archive publicly until manually scanned. The tool preserves
failures, marks publication_ready=false and does not claim console completeness.
Add the actual warning/capture-gap disclosures before creating an evidence patch.
No creator commit is generated where no newly validated creator change exists.
