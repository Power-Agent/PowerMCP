# TARA MCP server: design

Date: 2026-12-03. Branch: `feat/tara-mcp`. Status: approved in chat, pending spec review.

## Goal

Add a PowerMCP server for PowerGEM TARA, built on TARA's Python package
(pyPowerGEM), in the same form as the other vendor servers (PSS/E, PSLF). An
agent can open a case, inspect and edit it, solve it, screen contingencies in
memory, and run a full N-1 through TARA's own engine (`tara.exe`), then read
TARA's reports.

## Sources

There is no public reference for the pyPowerGEM API; PowerGEM's pages confirm
only that the package exists. Method names come from code that has run
against TARA:

- A prototype TARA server (MCP SDK v1): 20 tools on
  `pyPowerGEM.pyTARA.taraAPI`, `pyPowerGEM.contingency.ContingencyAPI` and
  `pyPowerGEM.caseComparison`.
- Production code that calls
  `taraAPI().loadRawCase(caseFilePath=..., rawVer=...)` and `getSwingBus()`.
- Its requirements: pyPowerGEM ships as `pypowergem-2503.1-py3-none-any.whl`,
  which bundles `tara.exe` and `tara.dll`, installed into Python 3.9.
- A batch script that built a job folder and ran `tara.exe %read run.dir` on a
  licensed machine (TARA 2503.2), with its `tara.log` and CSV reports.
- A TARA report reader and its notes on report layout and violation rules.

None of that code is copied here, and none of it is changed.

## Scope

In: the pyPowerGEM API tools, batch N-1 through `tara.exe`, a reader for any
TARA CSV report, registration, packaging, docs and tests.

Out: the multi-stage study-package runner (A1/A2/B/C/D/F stages, N-1-1
redispatch), EnFuzion, and mitigation proposal tools.

## Files

```
TARA/
  README.md            install, configuration, tools, workflows, old-to-new tool names
  requirements.txt     mcp>=2,<3 plus a note on installing the pyPowerGEM wheel
  tara_mcp.py          MCP server: pyPowerGEM session and all tools
  tara_batch.py        job folder builder and tara.exe runner (stdlib only)
  tara_reports.py      TARA CSV report reader and violation summaries (stdlib only)
  tests/test_live_tara.py   skipped unless pyPowerGEM imports
tests/
  test_tara_server.py  tools against a fake pyPowerGEM
  test_tara_batch.py   job building, sizing, tara.exe lookup, runs with a fake exe
  test_tara_reports.py report parsing and summaries
  data/tara/           small RAW (v33, v35), CON and sanitized report fixtures
```

`tara_mcp.py` is launched as a script (`run_kind="script"`), so its directory is
on `sys.path` and it imports `tara_batch` and `tara_reports` as top-level
modules. It also inserts its own directory into `sys.path` when imported some
other way (tests, `spec_from_file_location`). It bootstraps `powermcp.sandbox`
from the repo root exactly as `PSSE/psse_mcp.py` does, so a clone runs without
an install. `tara_batch` and `tara_reports` import only the standard library:
`tara_mcp` resolves configuration and directories and passes plain values in.

## Runtime model

- pyPowerGEM is imported on first use by `_ensure_tara()`, never at import time.
  The server always starts. Without pyPowerGEM, tools that need the engine
  return an error naming the fix (install PowerGEM's wheel into this Python);
  `read_tara_report`, `summarize_batch_results` and a batch `dry_run` work with
  no TARA at all.
- `_ensure_tara()` imports `pyPowerGEM.pyTARA` and constructs `taraAPI()`,
  passing `dllFilePath` when the `dll` key is set. Construction runs the
  license check. A failure is reported and retried on the next call, not
  memoized. A configured `dll` or `exe` path that does not exist is an error;
  the server never skips it silently.
- One session per server process: the `taraAPI`, the loaded case path and RAW
  version, the `ContingencyAPI`, the result of the last solve, and whether the
  case has unsaved edits (set by the edit tools and `apply_inch_file`, cleared
  by `open_case` and `save_case`). Opening a case drops the previous case's
  contingencies.
- mcp 2 runs synchronous tools on a thread pool, and nothing says `tara.dll` is
  thread-safe or free of thread affinity. Every pyPowerGEM call therefore runs on
  one dedicated worker thread (`ThreadPoolExecutor(max_workers=1,
  thread_name_prefix="tara-engine")`), as PSCAD does for COM. A tool checks its
  arguments and paths on the calling thread, then hands the engine work to
  `_engine_call(fn, ...)`, which waits for the result and converts exceptions to
  error results.
- Batch runs do not use the engine thread. A separate lock allows one batch run
  at a time; a second call while one runs returns an error.
- Every tool returns a JSON-serializable dict with `status` set to `"success"`
  or `"error"` (with `message`), and never raises.
- Element objects are serialized by reading their public scalar attributes and
  lists of scalars (the prototype's `_serialize`).

### Version tolerance

The API surface may differ between pyPowerGEM releases, so:

- `open_case` calls `loadPowerFlowCase(caseFilePath=, version=)`, the
  prototype's call, passing `version` as given (`None` lets TARA detect it).
  When the API lacks that method, or it raises `TypeError`, a RAW file is
  loaded with `loadRawCase(caseFilePath=, rawVer=)`, the production code's call, with the
  version from the argument or the RAW header. If neither loader exists, the
  error lists the API's `load*` methods. A refusal that can be known up front
  (no loader, no RAW version for `loadRawCase`) comes before the open case is
  closed, so a refused `open_case` leaves the open case, edits and all, as it was;
the loader's signature is checked first (a signature that cannot be read is
tried). `version` must be 33, 34 or 35 or unset. A load that fails after the
close says the open case was closed and whether its unsaved edits are lost.
- `get_element` for a line calls `getLine(..., addFlows=True)` and retries
  without `addFlows` on `TypeError`; for lines and transformers it also tries the
  reversed bus order when the first lookup finds nothing.
- The contingency API is the `taraAPI`'s `ContingencyAPI` attribute when that
  is an instance rather than a class, else
  `pyPowerGEM.contingency.ContingencyAPI(tara=api)`.
- `compare_cases` constructs `CaseComparison(caseAFilePath=, caseBFilePath=,
  outputDirectory=)` and retries with `caseFilePath1=, caseFilePath2=` on
  `TypeError`.
- The phase-shift angle attribute is the first of `angle`, `phaseShift`,
  `shiftAngle`, `angleDegrees` that exists.
- When a needed method or attribute is missing, the error names the
  alternatives that exist, so the wrapper can be fixed against the installed
  release. `describe_tara_api` lists the API itself.

## Tools

Names follow PowerMCP style without a `tara_` prefix; clients already namespace
them (for example `powermcp_tara`). Paths are checked as described under Safety.
`rating_set` is `NORM`, `LTE` or `STE` (rate A, B, C) everywhere.

### Status

`get_tara_status()`: Python version and bitness; whether pyPowerGEM is
installed, its version and location; whether `taraAPI()` constructs (licensed);
the `tara.exe` that batch runs would use and where it was found; the loaded case
and RAW version; the number of loaded contingencies; `error` with the first
problem found. It constructs `taraAPI()` if pyPowerGEM is installed and no
session exists, so it doubles as the license check.

`describe_tara_api(target="taraAPI", name_filter=None)`: `target` is `taraAPI`,
`ContingencyAPI` or `caseComparison`, naming `pyPowerGEM.pyTARA.taraAPI`,
`pyPowerGEM.contingency.ContingencyAPI` or the `pyPowerGEM.caseComparison`
module. Returns its public methods, each with its signature and the first
paragraph of its docstring (up to 300 characters), plus public non-callable
names. `name_filter` is a case-insensitive substring. Needs pyPowerGEM, not a
license; does not construct `taraAPI`.

### Case files

`open_case(case_path, version=None)`: loads a `.raw` (or another format the
installed pyPowerGEM accepts) as described under Version tolerance. Returns the
loader used, counts of buses, branches, generators and loads, and the swing
buses (`number`, `name`, `area`). The file is never modified.

`save_case(out_path, raw_version=35)`: writes the in-memory case with
`saveRawCase(caseFilePath=, rawVerOut=)`. `raw_version` is 33, 34 or 35;
`out_path` must end in `.raw` and must not be the loaded source case.

`apply_inch_file(inch_path)`: `applyInchFile(inchFilePath=)`. The result says to
solve again.

### Inspect

`get_case_summary()`: counts, in-service generation MW and generator count,
in-service constant-power load MW, warning count, whether the last solve
converged, and bus voltage minimum, maximum and mean when the case has been
solved (shutdown buses, type 4, excluded).

`list_elements(element_type, bus_number=None, offset=0, limit=50)`:
`element_type` is one of `bus`, `line`, `transformer`, `generator`, `load`,
`switched_shunt`, `bus_shunt`, `area`, `zone`. `bus_number` keeps elements at
or connected to that bus; it is an error for `area` and `zone`. `limit` is
capped at 500. Returns the total match count and one page of serialized
elements.

`get_element(element_type, bus_number=None, element_id="1", from_bus=None,
to_bus=None, ckt="1")`: one element with all attributes (lines include flows).
`bus` and `switched_shunt` take `bus_number`; `generator`, `load` and
`bus_shunt` take `bus_number` and `element_id`; `line` and `transformer` take
`from_bus`, `to_bus` and `ckt`. Areas and zones are listed, not fetched.

`get_warnings(limit=50)`: TARA's warning messages from loading and solving,
with the total count.

### Solve

`solve_case()`: `solveCase()`, then `converged` from `isACSolutionConverged` and
`iterations`. A diverged solve says to revert the last edit or open the case
again. An API without `isACSolutionConverged` is an error, not a divergence.

Numeric arguments (`p_mw`, `q_mvar`, `scale`, `b_init`, `tap`, `angle_deg`,
`v_lo`, `v_hi`, `loading_limit`) must be finite numbers; a `scale` whose
reciprocal is not finite is refused too.

`check_violations(v_lo=0.95, v_hi=1.05, loading_limit=100.0, rating_set="NORM",
max_rows=50)`: the prototype's check on the solved state; `0.5 <= v_lo < v_hi
<= 1.5` per unit, as in batch runs (so are `run_contingencies` and
`run_single_contingency`). Voltage: bus
`voltageMagnitude` outside `[v_lo, v_hi]` (type-4 buses skipped). Thermal: the
larger end MVA flow of in-service lines and transformers as a percentage of the
selected rating, reported above `loading_limit`; unrated branches skipped.
Returns counts and the worst rows (up to `max_rows`). The result notes that this
is an MVA screen; TARA's batch reports, which rate lines on current, are the
reference. The screen also counts what it could not check (`buses_checked`,
`buses_skipped` for buses with no voltage, `branches_checked`, `branches_skipped`
by `unrated` and `no_flow`, `missing_methods` for a loop method the API lacks)
and adds a `caveats` line for each; when no bus had a voltage and no branch had
a flow and a rating, it is an error, not a clean result. `run_single_contingency`
returns the same counts per contingency and `run_contingencies` their totals.
`get_case_summary` adds a caveat when it leaves out `voltage_pu` because no bus
had a voltage.

### Edit

Each edit tool reads the element, records the tracked attributes, applies the
change, calls `updateCase(element)`, and returns `previous` and `new` values.
Calling the tool again with the `previous` values undoes the change; a load
`scale` is undone with its reciprocal. Each result also carries `undo`: the
tool and the arguments that do this. `status` is 0 or 1. Solve again
afterwards.

- `set_generator(bus_number, gen_id="1", p_mw=None, q_mvar=None, status=None)`:
  `pGen`, `qGen`, `status`.
- `set_load(bus_number, load_id="1", scale=None, p_mw=None, q_mvar=None,
  status=None)`: `scale` (positive) multiplies all six P/Q components and cannot
  be combined with `p_mw`/`q_mvar`, which set the constant-power components.
- `set_switched_shunt(bus_number, status=None, b_init=None)`: `status`,
  `bInitial` (Mvar at 1.0 pu).
- `set_transformer(from_bus, to_bus, ckt="1", tap=None, angle_deg=None,
  status=None)`: `tap`, the phase-shift angle attribute, `status`.
- `set_branch_status(from_bus, to_bus, ckt="1", status=1)`: a line's `status`.

At least one value to change is required.

### Contingencies on the loaded case

`load_contingencies(con_path, sub_path=None)`: `loadContingencyFile(cont_fp=,
sub_fp=)`. Returns the count and the first 20 names.

`list_contingencies(offset=0, limit=50, name_filter=None)`: one page of names
with the total.

`run_contingencies(v_lo=0.95, v_hi=1.05, loading_limit=100.0,
rating_set="NORM", contingency_names=None, max_contingencies=None,
max_results=100)`: for each selected contingency, apply it, solve, check as
`check_violations` does, and restore the case; restore runs even when the solve
fails or raises. Returns counts (run, converged, diverged, errors, with
violations, skipped over the cap, names not found) and up to `max_results`
entries for contingencies that diverged, errored or have violations, worst
first; clean contingencies are only counted. The docstring points full N-1 work
on large cases at `run_batch_contingency_analysis`. As in batch runs, no
matching name in `contingency_names` is an error that lists some loaded names,
and `max_contingencies` keeps the first N in file order. A name that appears in
several blocks runs once (the lookup is by name, so it is the first block) and
the result carries a caveat; `load_contingencies` lists these as
`duplicate_names`, together with names that differ only by case or blanks (a
`contingency_names` filter reaches only the first of those, and says so). A restore failure part-way says how many had run.

`run_single_contingency(contingency_name, v_lo=0.95, v_hi=1.05,
loading_limit=100.0, rating_set="NORM", max_rows=50)`: the same for one named
contingency, with full violation lists up to `max_rows`. It is the quick
re-check after an edit.

### Compare

`compare_cases(case_a_path, case_b_path, output_dir)`: builds pyPowerGEM's
`CaseComparison` for the two files (see Version tolerance), calls
`compareCases()`, then `writeAllComparisonReports(caseDiffObj=)` with the
result. `output_dir` is created if needed. Returns the report files the call
added to `output_dir`. It needs a licensed `taraAPI`, like `open_case`.
`CaseComparison` may load both files through the same `tara.dll` and replace
the case in memory, so the tool refuses while the open case has unsaved edits
(before it creates `output_dir`), and afterwards it closes the open case and says
to open it again, also when the comparison fails.

### Batch N-1

`run_batch_contingency_analysis(case_path, con_path, output_dir=None,
v_lo=0.95, v_hi=1.05, loading_cutoff=100.0, rating_set="NORM", min_kv=100.0,
contingency_names=None, max_contingencies=None, timeout_s=1800, dry_run=False,
top=10)`:

1. Checks inputs: `0.5 <= v_lo < v_hi <= 1.5` per unit (so `v_hi=105` is
   refused), `50 <= loading_cutoff <= 200`,
   `min_kv >= 0`, `60 <= timeout_s <= 86400`, `1 <= top <= 100`. `v_lo`,
   `v_hi`, `loading_cutoff` and `min_kv` must be finite numbers. The case must
   be a PSS/E RAW whose header gives version 33, 34 or 35; a case with no bus
   records is an error. The output folder must exist, and the job's longest
   path (root, folder name with `_999`, longest file path) must stay within
   Windows' 259 characters, else the build stops before writing anything.
2. Builds the job folder `<output_dir>/<stem>_<YYYYmmdd_HHMMSS>`, where
   `<stem>` is the sanitized case stem (suffix `_2`, `_3`, ... if it exists). Without `output_dir` the root is
   `~/.powermcp/runs/tara`. Both are created through `ensure_checked_directory`.
   Contents are described under Job folder.
3. With `dry_run`, returns the manifest and the command line without running.
   A configured `tara.exe` that is not a file does not fail a dry run; the
   result adds `tara_exe_problem` with the reason.
4. Finds `tara.exe` (see below). If there is none, returns an error that keeps
   the built folder and gives the command to run on a licensed machine, followed
   by `summarize_batch_results`.
5. Runs `tara.exe %read run.dir` with the job folder as working directory,
   stdin from `DEVNULL` (the server's stdin is the MCP stream),
   stdout and stderr to `tara.log`, `CREATE_NO_WINDOW` on Windows, and the
   timeout. A timeout kills the process and everything it started
   (`taskkill /T` on Windows; elsewhere the process runs in its own session and
   its process group is killed), and is reported; `stopped: false` says the
   process may still be running.
6. Checks `tara.log` and summarizes the reports (see Reports). Writes `job.json`
   with the manifest, run details and summary. The run is an error when it
   timed out, the log shows a problem, or the log never shows TARA finished
   (whatever the exit code); the error keeps the summary and the log tail.
   When `ConList` has a different number of rows than the job selected, the
   summary gets a caveat with both numbers (also in `summarize_batch_results`
   when `job.json` is present).

Returns `job_dir`, the manifest (sizes, monitored kV levels, areas, contingency
counts, name map), run details (command, return code, seconds, log problems,
whether the log shows TARA finished, last 15 log lines when there are problems),
and the summary.

`summarize_batch_results(job_dir, top=10)`: reads `job.json` when present for
the case stem and name map; otherwise it takes the stem from
`Results/ConThermal_<stem>.csv` (or `CaseSum_<stem>.csv`), so folders written
by `run_tara_testcase.py` also work. A `job.json` (read with or without a BOM)
whose stem is not a plain name, or whose name map is not text to text, is an
error. Returns the same summary plus log problems if `tara.log` exists.

`read_tara_report(report_path, where=None, columns=None, sort_by=None,
descending=True, offset=0, limit=50)`: any TARA `.csv` report, including
study-package outputs. Returns the banner fields, the parsed file name (family,
case, element-out contingency, stage), columns, total and matched row counts,
and one page of rows. `where` maps column names to values that must all match
(equal as numbers when both are numbers, else a case-insensitive substring); `columns` limits the returned columns; column names match
case-insensitively. `sort_by` sorts numbers by value, then text
case-insensitively, then empty cells; `descending` reverses the order within
the numbers and within the text. `limit`
is capped at 500. A `CaseSum` report returns its key/value pairs and swing-bus
table instead of rows.

#### Finding tara.exe

In order: the `tara.exe` config key (`POWERMCP_TARA_EXE` or
`[tara].exe` in `~/.powermcp/config.toml`); `tara/tara.exe` inside the installed
pyPowerGEM package, found with `importlib.util.find_spec` without importing it;
`tara.exe` on `PATH`. A configured path has quotes and blanks stripped, `~`
expanded and is made absolute; a blank value counts as not configured. One that
is not a file (or is a folder) is an error and does not fall through to the
next source. The executable is never a tool
argument.

#### Job folder

The layout and commands follow the licensed `run_tara_testcase.py` run:

```
<job>/
  Cases/<stem>.raw           copy of the case
  ConFiles/<con stem>.con    selected contingencies
  SubFiles/ALL.sub           SUBSYSTEM 'ALL' with every area that has a bus
  MonFiles/ALL.mon           monitored branches, ties and voltage bands
  MonFiles/ALL.exc           comment only (read alldef needs a fourth file)
  TARA_Files/prog_opt.dir    program options and allocation sizes
  TARA_Files/lfopt_accont.dir   post-contingency adjustments
  TARA_Files/rpt_manager.dir    report columns and loading cutoff
  Results/                   TARA writes its CSV reports here
  run.dir                    the TARA script
  tara.log, job.json         written by the run
```

- `<stem>` and `<con stem>` are the source file stems with every character
  outside `[A-Za-z0-9_.-]` replaced by `_`, so nothing from a file name reaches
  `run.dir` unquoted. A Windows device name gets a trailing `_` (CON, PRN,
  AUX, NUL, COM0-COM9, LPT0-LPT9, in any case, also before a dot), so
  `nul.raw` becomes `Cases/nul_.raw`. A stem is cut to 60 characters (it
  appears twice in the longest report path).
- CON: a block runs from a `CONTINGENCY` line to `END`. Its name is the label
  in single or double quotes (it ends at the last quote that only blanks or a
  `/` comment follow, so `'O'BRIEN TIE'` keeps its apostrophe and a comment's
  apostrophe stays out), or else the text before a `/`. An unterminated block
  gets an `END`. Only blocks are copied: the manifest counts the lines outside
  blocks that are not blank, comments (`/`, `COM`) or `END`, so dropped
  automatic specifications such as `SINGLE BRANCH IN SUBSYSTEM` show up.
  `SET` and `INCLUDE` lines are dropped too, and blocks that depend on them
  may fail in TARA.
  `contingency_names` keeps those names, matched ignoring case against a
  block's name or the name written to the job (the one TARA's reports show)
  (an error if none match; unmatched names are returned), then
  `max_contingencies` keeps the first N. Apostrophes and commas inside names
  become `_` (an apostrophe would end TARA's quoted label; TARA writes report
  fields without quotes, so a comma would shift the columns). Renamed and
  double-quoted labels are rewritten in single quotes; other labels stay as
  written. A rename that makes two different contingencies share a name
  (ignoring case) is an error, found before anything is written; names that
  already repeat in the file are left alone. The file is read as UTF-8 (a
  leading byte-order mark is dropped first), else cp1252, else latin-1; lines
  end at CR LF, CR or LF only and are classified ignoring whitespace at their
  ends. It is written back in that same encoding with CRLF line ends, so
  every byte of event lines survives; a name the encoding cannot hold is an
  error.
  `name_map` lists only renamed contingencies, new name to original.
- RAW scan: the file is streamed once, read as latin-1, and the scan stops
  after the switched shunt data. Fields are separated by a comma (with
  optional blanks around it) or by blanks; names are in single or double
  quotes, and `/` outside quotes starts a comment. A leading byte-order mark,
  `@!` lines, blank lines and comment-only lines are skipped. The case
  identification line is the first line that is not blank; its third field is
  the version (33, 34 or 35). The next two lines are titles. A system-wide
  data section (v34 and v35, often empty) is skipped through its `0` record
  when the first record after the titles does not start with an integer or,
  in v34 and v35, is a bare `0`; a file without one is read from its first
  record. A section ends at a record's first line when its first token is an
  unquoted `0`; in the DC and FACTS sections (two-terminal DC, VSC DC,
  multi-terminal DC, FACTS) also at a record named `''` or `'0'`. In the
  impedance correction section the `0` must stand alone, because v34 and v35
  table points may start with 0. Continuation lines of transformer and DC
  records are checked only for `Q`. The data ends at a line whose first token
  is an unquoted `Q` (leading blanks are allowed). When an end line says
  `END OF <X> DATA` and X names a different section than the one being read,
  the scan fails: TARA reads sections by position, so a missing or misplaced
  section would be misread. Bus records give the bus count, the areas
  (field 5, blank is 1) and the base kV levels of buses not of type 4
  (field 4, blank is 1). A blank kV, a kV of 0 or less, or a non-finite kV or
  type gives no level; a non-finite area is not an area. Record counts come
  from the version's section order (33: bus,
  load, fixed shunt, generator, branch, transformer, ...; 34 and 35 add
  switching devices after branches). Transformer records are 4 lines, or 5
  when the third bus is given and is not 0 (a bus number or an extended bus
  name), and count as 1 or 3 branches; two-terminal
  DC and VSC DC records are 3 lines.
- `ALL.mon`: `MONITOR BRANCHES IN SUBSYSTEM ALL KVRANGE <min_kv> <top>` and
  `MONITOR TIES FROM SUBSYSTEM ALL KVRANGE <min_kv> <top>`, where `<top>` is the
  larger of 999 and the highest base kV plus 1, then one `MONITOR VOLTAGE RANGE
  SUBSYSTEM ALL KV <kv> <v_lo> <v_hi> <v_lo> <v_hi>` per base kV at or above
  `min_kv`. No such kV level is an error.
- `prog_opt.dir`: the licensed run's options, with `monBranRatingBase 1`,
  `monBranRatingCont` 1, 2 or 3 from `rating_set`, base solve adjustments
  `[PAR, AIC, TAP, SWSH, DCTAP] = [1, 0, 1, 2, 1]`, and allocation sizes.
- Allocation sizes: each is the larger of the NPCC preset the licensed run used
  and 1.25 times the count, rounded up: `maxBuses` 20000 (buses), `maxBranches`
  50000 (branches plus switching devices plus transformer branches),
  `maxLoads` 20000, `maxShunts` 5000 (fixed plus switched shunts),
  `maxTransfor` 15000 (transformers), `maxGenerators` 10000,
  `numContMaxAlloc` 8000 (contingencies), `maxEvPerCont` 100 (most events in
  one contingency), `numEventsAlloc` 35000 (all events).
- `lfopt_accont.dir`: post-contingency adjustments `[0, 0, 1, 2, 1]` (taps and
  shunts adjust, phase shifters and area interchange do not).
- `rpt_manager.dir`: the licensed run's report columns and
  `opt cont LoadingCutoff <loading_cutoff>`.
- `run.dir`: run the options, `read psse <version> ".\Cases\<stem>.raw" 0 0`,
  `solve fdec 0 0`, `read alldef` with the four files, save the case summary and
  warning list, run the adjustment and report options, `cont accont` saving
  `acbranch <loading_cutoff>`, `acvolt`, `NotConvLog` and `accontbusm`, save the
  contingency list, `stop`. Reports go to `Results\<Family>_<stem>.csv`.

#### Log checks

`tara.log` lines containing these are reported as problems: `Unable to
validate license` (license), `Error opening input file` (input file), `Error
opening file` (file open), `There is no load flow case in memory.` (case not
loaded), `Fast Dec LF didn't converge` (base case did not converge), `Dynamic
memory allocation failed` and `Memory allocation error` (out of memory),
`Terminal error` (terminal error), `Crashed!!` (crash), `ignored due to
already reported data errors` (command skipped), `WarnID-180-` (unknown
command). One line gives one problem, the first pattern in this order that it
matches. Lines are split at line feeds, so line numbers match `grep -n`. The
registry warning seen on non-elevated runs is ignored. An empty or missing log
is a problem. `finished` is true when the log contains `PowerGEM Log Utility.
Finished`.

### Reports

`tara_reports` reads a report as: line 1 title, line 2 `Created - <time>. TARA
Ver <version>. LFCase-<case>. Rev-<rev>`, line 3 the header, then rows; a blank
line starts another table. Cells are stripped, trailing empty cells dropped,
duplicate column names suffixed `_2`, `_3`, and a `Message` cell that contains
commas is rejoined. Files decode as UTF-8 (with BOM) or cp1252. File names parse
as `<Family>_<case>[_EO_<ctg>][_<Stage>].csv`.

Summary of a job (`<Family>_<stem>.csv` reports):

- Base case: from `CaseSum`, `converged` when `ConvStatus` is `Solved`, plus
  iterations, largest mismatch and element counts. If it did not converge, the
  first caveat says contingency results are not meaningful.
- Thermal: a violation is a `ConThermal` row whose `Final AC %Loading` is above
  100. Rows at or above the cutoff but not above 100 are counted as reported,
  not as violations. Rows whose contingency is `Base Case` are counted as
  base-case conditions. Returns rows reported, violations, contingencies and
  facilities with violations, and the worst `top` rows (facility, buses,
  circuit, contingency, rating, base and contingency flow, loading).
- Voltage: a violation is a `ConVoltage` row with a `Vmag Violation` flag
  (`Low`, `WLow`, `High`, `WHigh`). Buses are counted once per side. Distance
  outside the band uses the row's own `Min Volt Limit` / `Max Volt Limit`.
  Contingency voltages below 0.75 pu are counted as deep. Returns rows reported,
  low and high bus counts, deep buses, contingencies with violations, and the
  worst `top` rows.
- Non-converged: names from `ConNonConv` (up to 50) and the count. A caveat says
  these have no results.
- Contingencies: rows in `ConList`.
- Warnings: totals by `SeverLvl` and up to 10 messages of level 2 or higher.
- Report paths, and the caveat that reports list only rows above the cutoffs.

Contingency names are returned as TARA wrote them (it truncates long names, for
example `L_000001OD~1`) and mapped back through `name_map` when present.

## Safety

- Every path argument is rebound from `checked_path(...)` in the tool body;
  reads use the default, writes `for_write=True`. Directories that may not exist
  (`output_dir`) go through `ensure_checked_directory`, and the sandbox AST
  guard accepts that helper as a check. The TARA tools are added to the guard's
  table.
- Paths written into `run.dir` are relative and built from sanitized stems.
- `tara.exe` comes from configuration, the pyPowerGEM wheel or `PATH`, never
  from a tool argument.
- `save_case` refuses the source case and anything but `.raw`.
- `apply_inch_file` applies the file as TARA reads it; the README says INCH
  files change the case and should be reviewed before use.

## Registration and packaging

- `powermcp/registry.py`: `Tool("tara", "TARA", "closed-source",
  windows_only=True, extra="tara", server_dir="TARA", run_kind="script",
  entry_rel="tara_mcp.py", probe=None, config_keys=(exe, dll))`, both keys
  optional files, after `pslf`. `notes` explains the wheel and that report tools
  work without it.
- `probe=None` keeps `powermcp run tara` from refusing to start with a wrong
  install hint; the server explains a missing wheel itself.
- `powermcp/doctor.py`: a TARA case in `_dep_status` that checks
  `find_spec("pyPowerGEM")` without importing it: green when installed, yellow
  with the wheel install hint when not.
- `pyproject.toml`: `tara = []` with a comment that pyPowerGEM comes from
  PowerGEM's wheel; `powermcp[tara]` in the `windows` and `all` groups;
  `"TARA" = "powermcp/_servers/TARA"` in the wheel force-include; `TARA` in the
  sdist include and `TARA/tests` in its exclude.
- No version bump; releases are separate.

## Docs

- `TARA/README.md`: requirements (64-bit Windows Python, PowerGEM's pyPowerGEM
  wheel, a TARA license), installation (`pip install
  pypowergem-<version>-py3-none-any.whl` into the Python that runs PowerMCP),
  the two optional keys, the tools,
  three workflows (inspect and edit; in-memory screening; batch N-1 and reading
  reports, including running a dry-run folder on another machine), the
  prototype-to-new tool name table, and limits (unverified method names,
  `describe_tara_api`, the MVA screen versus TARA's reports).
- `README.md`: TARA in the intro list, the supported-tools table, the
  closed-source configuration table and the `windows` extra comment.
- `llms-install.md`: the tool table, the configuration keys table, the
  Windows-only list and the vendor-software list.
- `powermcp/README.md`: TARA where vendor tools are listed.

## Testing

No TARA license on the development machine, so tests use fakes and fixtures;
CI runs them on Linux.

- `tests/test_tara_reports.py`: banner and header parsing, trailing commas,
  duplicate columns, a comma-containing `Message`, multi-table reports,
  `CaseSum`, file-name parsing, thermal and voltage rules, the job summary on the
  fixtures.
- `tests/test_tara_batch.py`: RAW scans of v33 and v35 fixtures, CON reading,
  filtering, renaming and unmatched names, allocation sizes, the contents of
  every generated file, stem sanitizing, `tara.exe` lookup order, log checks,
  a run through a fake `subprocess.run` that writes reports, and a timeout.
- `tests/test_tara_server.py`: every tool against a stateful fake pyPowerGEM:
  status when not installed, unlicensed and licensed; both loaders; edits and
  their undo values; contingency restore after a failed solve; path refusals;
  engine calls on the `tara-engine` thread; batch dry run, run, missing
  `tara.exe`, and a second concurrent run refused; `summarize_batch_results`,
  `read_tara_report`, `describe_tara_api`, and `compare_cases` refusing
  unsaved edits and closing the open case.
- Existing tests: TARA in `tests/test_sandbox.py` (`GUARDED`, and the accepted
  helpers), `tests/test_sdk_imports.py` (`SERVER_DIRS`),
  `tests/test_vendor_import.py` (import has no side effects, engine starts
  once), `tests/test_registry.py` (Windows-only, optional keys) and
  `tests/test_doctor.py` (the TARA dependency line). The entry-point smoke tests
  cover TARA through the registry without stubs.
- `TARA/tests/test_live_tara.py`: skipped unless pyPowerGEM imports and
  `TARA_TEST_CASE` names a RAW file (`TARA_TEST_CON` optional). Checks status,
  open, solve, summary, a contingency and a 20-contingency batch run. Run on a
  licensed machine.
- The suite runs in a fresh virtual environment with the repo installed
  editable, because the repo `.venv` (mcp 1.27) and the system Python (powermcp
  0.5.1 wheel, powerio 0.11.5) do not match the current requirements.

## Risks

- Method and attribute names are not verified against a pyPowerGEM release on
  this machine. Mitigation: fallbacks above, errors that list what exists,
  `describe_tara_api`, and the live test.
- The batch options reproduce one licensed run; other TARA versions may differ.
  `tara.log` checks surface script errors (`WarnID-180-`).
- Long batch runs block the tool call up to `timeout_s`; one run at a time.
- The licensed run passed the absolute path of `run.dir`. The relative form
  avoids spaces in paths (the default run folder is under the user's home)
  but has not run against TARA yet; the live test covers it.
- pyPowerGEM has run under Python 3.9 (the production code); PowerMCP needs 3.11 or later.
  The wheel is `py3-none-any`, so it installs, but the pairing is untested
  until the live test runs.
- `CaseComparison` internals are unknown; closing the open case after a
  comparison is a precaution.
