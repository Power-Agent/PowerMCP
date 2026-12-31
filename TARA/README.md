# TARA MCP Server

MCP server for PowerGEM TARA. Through TARA's Python package, pyPowerGEM, it opens, inspects, edits, solves and saves a case and screens contingencies on the case in memory. Through TARA's own engine, `tara.exe`, it runs full AC N-1 studies, then summarizes and queries TARA's CSV reports.

## Requirements

- Windows and a 64-bit Python 3.11 or later.
- PowerGEM's pyPowerGEM wheel, `pypowergem-<version>-py3-none-any.whl`, installed into the Python that runs PowerMCP. It is not on PyPI: it comes from PowerGEM, and it bundles `tara.exe` and `tara.dll`.
- A TARA license. pyPowerGEM checks it when the server first starts the engine.

`read_tara_report`, `summarize_batch_results` and a batch run with `dry_run=True` need none of these.

## Installation

Install both into the same Python:

```powershell
python -m pip install "powermcp[tara]"
python -m pip install pypowergem-<version>-py3-none-any.whl
powermcp doctor tara
```

`powermcp doctor` reports `ok` for TARA once pyPowerGEM is installed. The `get_tara_status` tool also checks the license.

## Configuration

Both keys are optional:

| Key | What it points to | When unset |
|---|---|---|
| `tara.exe` | `tara.exe`, for batch runs | `tara\tara.exe` in the installed pyPowerGEM package, then `tara.exe` on `PATH` |
| `tara.dll` | `tara.dll`, for pyPowerGEM | the one pyPowerGEM finds itself |

```powershell
powermcp config set tara.exe "C:\TARA\tara.exe"
powermcp config set tara.dll "C:\TARA\tara.dll"
```

The environment variables `POWERMCP_TARA_EXE` and `POWERMCP_TARA_DLL` override the config file. A configured path that is not a file is an error: the server never falls back to another `tara.exe`.

## Usage

`powermcp install` adds the server to your MCP clients as `powermcp_tara`. To start it by hand:

```powershell
powermcp run tara
```

From a clone without an install: `python TARA/tara_mcp.py`.

## Available Tools

| Tool | What it does |
|---|---|
| `get_tara_status` | Python, pyPowerGEM, the license check, the open case, loaded contingencies, and the `tara.exe` batch runs would use. Call it first. |
| `describe_tara_api` | The methods and attributes of the installed `taraAPI`, `ContingencyAPI` or `caseComparison`. |
| `open_case` | Open a case (`.raw`, or another format pyPowerGEM reads), replacing the open one. |
| `save_case` | Save the case in memory as RAW 33, 34 or 35, never over the file that was opened. |
| `apply_inch_file` | Apply a TARA INCH file to the case in memory. |
| `get_case_summary` | Counts, in-service generation and load, warnings, and bus voltages once solved. |
| `list_elements` | One page of buses, lines, transformers, generators, loads, shunts, areas or zones. |
| `get_element` | One element's attributes; a line's include its flows. |
| `get_warnings` | TARA's warning messages. |
| `solve_case` | Solve the AC power flow. |
| `check_violations` | Voltages outside a band and branches above a loading limit in the solved case (an MVA screen). |
| `set_generator` | Change a generator's P, Q or status. |
| `set_load` | Scale a load, set its constant-power P and Q, or switch it. |
| `set_switched_shunt` | Switch a switched shunt or set its initial susceptance. |
| `set_transformer` | Change a transformer's tap, phase angle or status. |
| `set_branch_status` | Open or close a line. |
| `load_contingencies` | Load a `.con` file, and optionally a `.sub` file, for the open case. |
| `list_contingencies` | One page of the loaded contingency names. |
| `run_contingencies` | Apply, solve, check and restore each loaded contingency on the case in memory. |
| `run_single_contingency` | The same for one contingency, with full violation lists. |
| `compare_cases` | pyPowerGEM's case comparison reports for two cases. |
| `run_batch_contingency_analysis` | A full AC N-1 with `tara.exe`: job folder, run, log check and summary. |
| `summarize_batch_results` | Summarize the reports and log of a TARA job folder. |
| `read_tara_report` | Filter, sort and page the rows of any TARA CSV report. |

Numbers must be finite: `nan` and `inf` are refused. Voltage limits (`v_lo`, `v_hi`) are per unit, with 0.5 <= `v_lo` < `v_hi` <= 1.5, in the screens and in batch runs.

The screens (`check_violations`, `run_single_contingency`, `run_contingencies`) report what they could not check:

- `buses_skipped`: buses with no voltage;
- `branches_skipped`: branches skipped as `no_flow` or `unrated`;
- `missing_methods`: pyPowerGEM loop methods that are missing.

In `run_contingencies` the two counts are summed over the screened contingencies. Each of these comes with a caveat. A screen that could check no bus and no branch is an error, not a clean result.

Every edit returns `previous`, `new` and `undo`. Calling `undo["tool"]` with `undo["arguments"]` puts the old values back (for a load `scale`, the reciprocal scale). Solve again after any edit.

`read_tara_report` takes these arguments:

- `where` maps column names to the values a row must match. A numeric value matches the cell as a number; a text value matches as a case-insensitive substring. Column names match case-insensitively.
- `columns` limits the returned columns. It is one column name or a list of them.
- `sort_by` and `descending` sort numbers by value, then text case-insensitively, then empty cells; `descending` reverses the order within the numbers and within the text.
- `table` picks the table of a report that has more than one (a blank line starts another table). It defaults to 0.
- `offset` and `limit` page through the rows, and `limit` is capped at 500.

The result has the banner fields, the parsed file name, the columns, the total and matched row counts and the page of rows. A page that would be too large is cut short to a size budget; `next_offset` is where to resume. Anything to know about the data is listed under `caveats`.

## Workflows

**Inspect, edit and solve.** Call `get_tara_status`, `open_case`, `solve_case`, `get_case_summary` and `check_violations`. Change the case with an edit tool, then `solve_case` and `check_violations` again. If the solve diverges, call the edit's `undo`. `save_case` writes the result to another file, replacing that file if it exists; it never writes over the case that was opened.

**Screen contingencies in memory.** After `open_case` and `solve_case`, call `load_contingencies`, then `run_contingencies`: all of them, or the ones named in `contingency_names`, up to `max_contingencies`. The results list the contingencies that diverged, failed or caused violations, worst first. After an edit, re-check one with `run_single_contingency`. The case is restored after every contingency; solve it again before `check_violations`. Each contingency is a round trip through Python, so this suits tens or hundreds of contingencies; use the batch run for a full N-1 on a large case. Contingencies are looked up by name: when two blocks share a name, `load_contingencies` lists it under `duplicate_names`, and only the first block of that name is screened. Names in `contingency_names` that match nothing are listed under `names_not_found`; when none of them match, the call is an error.

**Batch N-1 and its reports.** `run_batch_contingency_analysis(case_path, con_path)` writes a job folder, by default under `~/.powermcp/runs/tara`. It runs `tara.exe %read run.dir` in that folder, checks `tara.log`, and summarizes TARA's reports: the base case, thermal and voltage violations (worst first), contingencies that did not converge, and warnings. The run is an error when it timed out, when the log shows a problem, or when the log never reaches TARA's `Finished` line; the error still carries the summary, the log tail and the job folder. After a timeout, `stopped: false` means `tara.exe` may still be running. When TARA's `ConList` report lists a different number of contingencies than were selected, the summary says so under `caveats`. `read_tara_report` then pages through any report, for example `Results/ConThermal_<case>.csv` filtered on one contingency.

On a machine without TARA, pass `dry_run=True`: the job folder is written and the result gives the command. If a configured `tara.exe` is missing, the dry run still succeeds and says so under `tara_exe_problem`. Copy the folder to a licensed machine, run `tara.exe %read run.dir` inside it, copy it back, and call `summarize_batch_results` on it. `summarize_batch_results` also reads job folders written by other tools, as long as the reports are named `Results/<Report>_<case>.csv`. When a report row has more cells than its header, the summary skips it, counts it under `skipped_rows` and adds a caveat.

## Tool names in the prototype server

The first TARA server prefixed every tool with `tara_`. The names here:

| Prototype | This server |
|---|---|
| `tara_status` | `get_tara_status` |
| `tara_load_case` | `open_case` |
| `tara_save_case` | `save_case` |
| `tara_apply_inch` | `apply_inch_file` |
| `tara_case_summary` | `get_case_summary` |
| `tara_list_elements` | `list_elements` |
| `tara_get_element` | `get_element` |
| `tara_get_warnings` | `get_warnings` |
| `tara_solve` | `solve_case` |
| `tara_check_violations` | `check_violations` |
| `tara_set_generator` | `set_generator` |
| `tara_set_load` | `set_load` |
| `tara_set_switched_shunt` | `set_switched_shunt` |
| `tara_set_transformer` | `set_transformer` |
| `tara_set_branch_status` | `set_branch_status` |
| `tara_load_contingencies` | `load_contingencies` |
| `tara_list_contingencies` | `list_contingencies` |
| `tara_run_contingencies` | `run_contingencies` |
| `tara_run_single_contingency` | `run_single_contingency` |
| `tara_compare_cases` | `compare_cases` |

New in this server: `describe_tara_api`, `run_batch_contingency_analysis`, `summarize_batch_results` and `read_tara_report`.

## Limits

- pyPowerGEM has no public API reference. The method names come from code that ran against TARA 2503, not from a check against every release. When a method is missing, the error lists the names that exist, and `describe_tara_api` lists the installed API.
- `check_violations` and the contingency screens compare MVA flows with MVA ratings. TARA's batch reports rate lines on current and are the reference.
- One batch runs at a time, and a batch call blocks until `tara.exe` finishes or `timeout_s` passes.
- The batch job files reproduce one licensed TARA 2503.2 run; other versions may need other options. The `tara.log` check flags unknown commands (`WarnID-180-`).
- `run.dir` names its files by relative path. That form has not yet run on a licensed machine; the live test covers it.
- pyPowerGEM has run under Python 3.9, and PowerMCP needs 3.11 or later. The wheel installs on both, but the pairing is untested until the live test runs.
- An INCH file changes the case in memory: review it before `apply_inch_file`.
- `open_case` takes a RAW `version` of 33, 34 or 35. It checks that a loader accepts the case's arguments before it closes the open case. If the load still fails after that, the error says the old case was closed and its unsaved edits are lost.
- The batch run copies only the `CONTINGENCY ... END` blocks of a `.con` file. Lines outside blocks, such as automatic `SINGLE BRANCH` specifications, and `SET` and `INCLUDE` lines are not copied. The manifest counts the dropped lines, and a block that depends on a `SET` or `INCLUDE` may fail in TARA.
- In a batch run, apostrophes and commas in contingency names become `_`: an apostrophe would end TARA's quoted label, and TARA writes report fields without quotes, so a comma would shift the columns. A rename that makes two contingencies share a name is an error. `contingency_names` match a name as written in the file or as renamed, and `name_map` in the result maps renamed names back.
- A batch run's file names come from the case and `.con` stems with every character outside letters, digits, `_`, `.` and `-` replaced by `_`. A Windows device name such as `nul` gets a trailing `_`. The option values `v_lo`, `v_hi`, `loading_cutoff` and `min_kv` must be finite numbers, and a case with no bus records is an error.
- `compare_cases` closes the open case, because pyPowerGEM's comparison may replace it in memory, and it refuses while that case has unsaved edits. It closes the case even when the comparison fails, and the error says so.

## Tests

The `tests/test_tara_*.py` files at the repo root run without TARA. On a licensed machine, the live tests open, solve and screen a real case:

```powershell
$env:TARA_TEST_CASE = "C:\cases\study.raw"
$env:TARA_TEST_CON = "C:\cases\study.con"
python -m pytest TARA/tests/test_live_tara.py -v
```
