# Running a PSCAD simulation with Python or MCP

## Direct Python automation

In a Python script using `mhi.pscad`, `Project.run()` blocks until the build
and run return. The script can then read the project's output messages.

## PSCAD MCP tools

1. Connect to PSCAD with `get_local_pscad` and load the case with
   `load_projects`. Use the project name returned by `list_projects` for
   subsequent calls.
2. For a compile-only preflight, call `build_project`. It blocks the PSCAD
   worker with the executor watchdog disabled. It reports build errors and
   warnings when the build returns.
3. To wait for completion in one tool call, use `run_project_to_completion`.
   It reports MCP progress and returns one of these statuses:
   - `completed`: PSCAD was seen running, or a fresh output file confirms a
     short run that finished between polls.
   - `build_failed`: new build errors appeared during this attempt.
   - `not_completed`: PSCAD stayed idle for `post_build_grace_seconds`
     (default 120) after starting, with no new build errors and no fresh
     output, so completion could not be confirmed. A few seconds of idle
     between Build and Run are normal (PSCAD prepares the compiler
     environment) and do not end the wait.
   - `timeout`: the wait ended. PSCAD is not cancelled and may still be
     running, so check `get_run_status` before retrying.
   - `already_running`: a build or run was already in progress, for example
     after a timeout. It is not restarted.
   - `failed`: build diagnostics could not be read after PSCAD went idle.
   - `not_started`: PSCAD is not licensed, or it did not act on the start
     request. PSCAD ignores a start that arrives within about 3 s of the
     previous run ending, so the tool repeats an ignored start up to five
     times before reporting this.
4. To start and poll separately, first call `get_build_messages` and note
   the existing errors. These messages carry no timestamp or run id, so this
   snapshot is how you tell new diagnostics from earlier ones. Then start the
   build and simulation with `run_project`, which confirms that PSCAD acted
   on the start and repeats it if not. When it reports `started: true`,
   poll `get_run_status` to follow the `building` and `running` states.
   `idle_or_finished` right after `building` is normal for a few seconds
   before `running`, so keep polling for activity. A short run can also
   finish between polls. In that case, compare
   `get_build_messages` with your snapshot and check for a new output file
   before deciding whether it failed. Use `get_build_messages` for compiler
   diagnostics and `get_project_output` for runtime messages.

## Timeouts and results

The executor watchdog limits how long the server waits for ordinary PSCAD
calls. A timed-out call can still occupy the single PSCAD worker. The run tools
use the non-blocking `Project.start()` so the worker can handle status and
diagnostics calls while PSCAD builds and simulates.

After a run, `read_output_file` returns channel metadata and summary
statistics. `list_output_channels` lists the channels, and
`read_output_channels` returns downsampled time series for the channel `path`
or `name` values you select. Each tool accepts a loaded project's name, which
resolves to the newest `.psout` file, or a direct path to a `.psout` file.
