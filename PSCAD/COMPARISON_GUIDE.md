**Running a PSCAD simulation with Python or MCP**

**Direct Python automation**

In a Python script using `mhi.pscad`, `Project.run()` blocks until the build
and run return. The script can then read the project's output messages.

**PSCAD MCP tools**

1. Connect to PSCAD with `get_local_pscad` and load the case with
   `load_projects`. Use the project name returned by `list_projects` for
   subsequent calls.
2. For a compile-only preflight, call `build_project`. It blocks the PSCAD
   worker with the executor watchdog disabled. It reports build errors and
   warnings when the build returns.
3. Start the build and simulation with `run_project`. When it reports
   `started: true`, poll `get_run_status` to follow the `building` and
   `running` states. An initial `idle_or_finished` can precede startup, so
   keep polling for activity or check for fresh diagnostics or output from
   the current run if it finishes between polls. Use `get_build_messages`
   for compiler diagnostics and `get_project_output` for runtime messages.
4. To wait for completion in one tool call, use `run_project_to_completion`
   in place of starting and polling separately. It reports MCP progress and
   returns a status such as `completed`, `build_failed`, `not_completed`,
   or `timeout`. On a timeout, PSCAD may continue running. Check
   `get_run_status` before retrying.

**Timeouts and results**

The executor watchdog limits how long the server waits for ordinary PSCAD
calls. A timed-out call can still occupy the single PSCAD worker. The run tools
use the non-blocking `Project.start()` so the worker can handle status and
diagnostics calls while PSCAD builds and simulates.

Once the simulation produces a `.psout` file, pass its path to
`read_output_file` for channel metadata and summary statistics. Use
`read_output_channels` for downsampled time series from selected channels.
