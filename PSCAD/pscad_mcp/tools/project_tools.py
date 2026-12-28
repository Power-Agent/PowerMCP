import asyncio
import glob
import math
import os
import time
import warnings
from typing import List, Dict, Any, Optional
from mcp.server.mcpserver import Context, MCPServer as FastMCP
from pscad_mcp.core.connection_manager import pscad_manager
from pscad_mcp.core.executor import robust_executor
from pscad_mcp.utils.sandbox import checked_path, checked_read_tree

async def load_projects(filenames: List[str]) -> str:
    """Load projects or workspace into PSCAD."""
    pscad = pscad_manager.pscad
    abs_paths = [
        os.path.abspath(checked_path(filename, purpose="filenames"))
        for filename in filenames
    ]
    # Parsing a large .pscx (the MMC case is ~1.1 MB) can exceed the default
    # 30 s watchdog, so give loading a generous timeout.
    await robust_executor.run_safe(pscad.load, *abs_paths, _timeout=120)
    return f"Loaded: {', '.join(abs_paths)}"

async def list_projects() -> List[Dict[str, str]]:
    """List all projects in the workspace."""
    pscad = pscad_manager.pscad
    return await robust_executor.run_safe(pscad.projects)

def _monotonic() -> float:
    # Indirection so tests can drive the run loop with a fake clock without
    # patching time.monotonic for the event loop itself.
    return time.monotonic()


_START_ATTEMPTS = 5
_START_CONFIRM_SECONDS = 3.0
_START_POLL_SECONDS = 0.1


def _read_output(project: Any) -> Any:
    try:
        return project.output()
    except Exception:
        return None


def _output_was_reset(before: Any, after: Any) -> bool:
    """Whether the output pane was cleared, as PSCAD does when a run starts.

    Text merely appended to the pane is the previous run still reporting,
    not evidence that the new start request was accepted.
    """
    if after is None or after == before:
        return False
    if isinstance(before, str) and isinstance(after, str):
        return not after.startswith(before)
    return True


async def _start_and_confirm(project: Any) -> tuple:
    """Call Project.start() and confirm PSCAD acted on it; retry if not.

    PSCAD 5.0.2 silently ignores a start request that arrives within about
    3 s of the previous run finishing: run_status and the output pane do not
    change. An accepted start shows up in well under a second, as a 'Build'
    (or 'Run') status or as the project output pane being cleared. Returns
    ``(attempt, evidence)``: the 1-based attempt PSCAD accepted and what showed
    it ('Build', 'Run' or 'output'), or ``(0, None)`` if every attempt was
    ignored.
    """
    for attempt in range(1, _START_ATTEMPTS + 1):
        before = await robust_executor.run_safe(_read_output, project)
        await robust_executor.run_safe(project.start)
        deadline = _monotonic() + _START_CONFIRM_SECONDS
        while _monotonic() < deadline:
            raw = await robust_executor.run_safe(project.run_status)
            status = raw[0] if isinstance(raw, (tuple, list)) and raw else None
            if status in ("Build", "Run"):
                return attempt, status
            if before is not None:
                after = await robust_executor.run_safe(_read_output, project)
                if _output_was_reset(before, after):
                    return attempt, "output"
            await asyncio.sleep(_START_POLL_SECONDS)
    return 0, None


async def run_project(project_name: str) -> Dict[str, Any]:
    """Start a (build &) simulation for a given project, without blocking.

    Uses the non-blocking ``Project.start()`` (focuses the project, then fires
    the run) so this call returns as soon as PSCAD has acknowledged the start
    (normally under a second; a start PSCAD ignores is retried, up to about
    15 s in total) rather than holding the single PSCAD worker for the entire
    build+run. Poll ``get_run_status``
    to follow progress: it transitions ``building`` -> ``running`` ->
    ``idle_or_finished``. Between ``building`` and ``running`` PSCAD normally
    reports ``idle_or_finished`` for a few seconds while it prepares the
    compiler environment, so keep polling until ``running`` appears. A short run can
    also finish between polls, so idle without a ``running`` sample does not
    prove the build failed: compare ``get_build_messages`` with a snapshot taken
    before this call (messages carry no run id) and check for a fresh output
    file. Use ``get_project_output`` for runtime messages. To wait in one call
    with these checks built in, use ``run_project_to_completion`` instead.
    """
    pscad = pscad_manager.pscad
    if not await robust_executor.run_safe(pscad.licensed):
        return {"started": False, "error": "PSCAD is not licensed."}

    project = await robust_executor.run_safe(pscad.project, project_name)
    attempt, _ = await _start_and_confirm(project)
    if not attempt:
        return {
            "started": False,
            "project": project_name,
            "error": (
                f"PSCAD did not act on the start request ({_START_ATTEMPTS} attempts). "
                "Check get_run_status and get_project_output."
            ),
        }
    return {
        "started": True,
        "project": project_name,
        "start_attempts": attempt,
        "note": (
            "Build+run started. Poll get_run_status. 'idle_or_finished' right "
            "after 'building' is normal for a few seconds before 'running'. A "
            "short run can also finish between polls: compare get_build_messages "
            "with a pre-run snapshot and check for a fresh output file before "
            "concluding. run_project_to_completion does these checks for you."
        ),
    }


async def _snapshot_project_outputs(project: Any) -> Optional[Dict[str, tuple]]:
    """Snapshot output files before a run; None means the folder was unavailable."""
    try:
        folder = await robust_executor.run_safe(lambda: project.temp_folder)
        if not isinstance(folder, (str, os.PathLike)) or not folder:
            return None
        # Before the first build the output folder (<project>.ifNN) does not
        # exist yet: that is "no previous output", not "unavailable". Treating
        # it as unavailable disabled fresh-output detection for exactly the
        # first run of a freshly loaded project. checked_read_tree() rejects a
        # missing path, so check containment with checked_path() first.
        candidate = checked_path(os.fspath(folder), purpose="PSCAD output tree")
        if not os.path.lexists(candidate):
            return {}
        folder = checked_read_tree(os.fspath(folder), purpose="PSCAD output tree")
        if not os.path.isdir(folder):
            return None
        snapshot = {}
        for pattern in ("*.psout", "*.out"):
            for path in glob.glob(os.path.join(glob.escape(folder), pattern)):
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                snapshot[os.path.abspath(path)] = (stat.st_mtime_ns, stat.st_size)
        return snapshot
    except Exception:
        # Output location support varies by PSCAD installation and is only
        # needed to confirm a run that begins and ends between status polls.
        return None


# File mtimes come from a coarser clock than time.time_ns() (kernel ticks on
# Linux, 2 s on FAT), so output written right after start can be stamped
# slightly before it. The baseline comparison already proves the file changed
# during this call; the mtime check only rejects files with old timestamps.
_OUTPUT_MTIME_SLACK_NS = 2_000_000_000


async def _project_output_changed(
    project: Any,
    baseline: Optional[Dict[str, tuple]],
    run_started_ns: int,
) -> bool:
    """Return whether this run produced a non-empty, freshly modified output."""
    if baseline is None:
        return False
    current = await _snapshot_project_outputs(project)
    if current is None:
        return False
    return any(
        metadata[1] > 0
        and metadata[0] >= run_started_ns - _OUTPUT_MTIME_SLACK_NS
        and (path not in baseline or baseline[path] != metadata)
        for path, metadata in current.items()
    )

async def run_project_to_completion(
    project_name: str,
    ctx: Context,
    timeout_seconds: float = 1800.0,
    post_build_grace_seconds: float = 120.0,
) -> Dict[str, Any]:
    """Run a PSCAD project to a terminal state and stream bounded progress.

    The start request is confirmed (and repeated if PSCAD ignored it) before
    waiting. Idle after Build is not a terminal result by itself: PSCAD
    prepares the compiler environment for a few seconds before EMTDC starts,
    so without new build errors or fresh output the run is awaited for up to
    ``post_build_grace_seconds``. A short run can also complete between polls,
    so build diagnostics are compared with a pre-run snapshot and the output
    folder is checked for a fresh file before choosing the result. A timeout
    never cancels PSCAD.
    """
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("timeout_seconds must be a finite number greater than zero.")
    if (
        isinstance(post_build_grace_seconds, bool)
        or not isinstance(post_build_grace_seconds, (int, float))
        or not math.isfinite(post_build_grace_seconds)
        or post_build_grace_seconds < 0
    ):
        raise ValueError("post_build_grace_seconds must be a finite number >= 0.")

    pscad = pscad_manager.pscad
    if not await robust_executor.run_safe(pscad.licensed):
        return {
            "status": "not_started",
            "project": project_name,
            "message": "PSCAD is not licensed.",
        }

    # Do not accidentally attach this request to a run left behind by an
    # earlier request that timed out.
    initial_status = await get_run_status(project_name)
    if initial_status["state"] in {"building", "running"}:
        return {
            "status": "already_running",
            "project": project_name,
            "state": initial_status["state"],
            "message": "A PSCAD build or simulation is already in progress; it was not restarted.",
        }

    # Snapshot diagnostics before start so an old build's errors are not
    # attributed to this run. If diagnostics are unavailable, continue safely
    # but do not treat an unobserved run as confirmed completion.
    baseline_errors = []
    baseline_available = True
    try:
        baseline_errors = list((await get_build_messages(project_name)).get("errors", []))
    except Exception:
        baseline_available = False

    project = await robust_executor.run_safe(pscad.project, project_name)
    baseline_outputs = await _snapshot_project_outputs(project)
    run_started_ns = time.time_ns()
    start_attempt, start_evidence = await _start_and_confirm(project)
    # The timeout covers the wait after PSCAD accepted the start, as before
    # start confirmation existed (confirmation itself is bounded, ~15 s).
    started_at = _monotonic()

    async def report(progress: float, message: str) -> None:
        bounded_progress = max(0.0, min(100.0, float(progress)))
        await ctx.report_progress(bounded_progress, total=100, message=message)

    if not start_attempt:
        return {
            "status": "not_started",
            "project": project_name,
            "message": (
                f"PSCAD did not act on the start request ({_START_ATTEMPTS} attempts, "
                f"{_START_CONFIRM_SECONDS:g} s apart). Check get_run_status and get_project_output."
            ),
        }
    await report(
        0,
        f"Started build-and-run for '{project_name}' (accepted on attempt {start_attempt}); "
        "waiting for PSCAD status.",
    )

    # Poll quickly after every state transition. Long backoff intervals can
    # otherwise miss an entire short Run phase between two status samples.
    poll_delays = (1, 2, 3, 5, 8, 10)
    poll_index = 0
    # An accepted start always begins with a build (PSCAD rebuilds even when
    # nothing changed), so evidence of acceptance counts as having seen it.
    saw_building = start_evidence in ("Build", "output")
    saw_running = start_evidence == "Run"
    last_state = "unknown"
    previous_state = None
    last_progress = 0.0
    idle_since = None
    last_wait_report = None
    previous_output_snapshot = None

    while True:
        elapsed = _monotonic() - started_at
        if elapsed >= timeout_seconds:
            await report(
                last_progress,
                f"Timed out after {elapsed:.1f}s while PSCAD state was '{last_state}'. "
                "The simulation may still be running; inspect get_run_status before retrying.",
            )
            return {
                "status": "timeout",
                "project": project_name,
                "elapsed_seconds": round(elapsed, 2),
                "last_state": last_state,
                "message": "Wait timed out; the PSCAD process was not cancelled.",
            }

        status = await get_run_status(project_name)
        raw_state = status["state"]
        last_state = "idle" if raw_state == "idle_or_finished" else raw_state
        state_changed = last_state != previous_state
        if state_changed:
            poll_index = 0
        previous_state = last_state

        if last_state in ("building", "running"):
            idle_since = None
            previous_output_snapshot = None
        if last_state == "building":
            saw_building = True
            await report(last_progress, f"PSCAD is building '{project_name}'.")
        elif last_state == "running":
            saw_running = True
            run_progress = status.get("progress")
            if (
                isinstance(run_progress, (int, float))
                and not isinstance(run_progress, bool)
                and math.isfinite(run_progress)
            ):
                last_progress = max(0.0, min(100.0, float(run_progress)))
            await report(last_progress, f"PSCAD is running '{project_name}'.")
        else:
            if saw_running:
                await report(100, f"PSCAD finished running '{project_name}'.")
                return {
                    "status": "completed",
                    "project": project_name,
                    "elapsed_seconds": round(_monotonic() - started_at, 2),
                    "message": "PSCAD was observed running and has now returned to idle.",
                }

            try:
                messages = await get_build_messages(project_name)
            except Exception as exc:
                await report(
                    last_progress,
                    f"PSCAD returned to idle before a run was observed; diagnostics unavailable: {exc}",
                )
                return {
                    "status": "failed",
                    "project": project_name,
                    "saw_building": saw_building,
                    "message": f"Could not read build diagnostics after idle: {exc}",
                }

            errors = list(messages.get("errors", []))
            # Remove matching pre-run errors one-for-one; retain only errors
            # that appeared during this attempt.
            if baseline_available:
                remaining_baseline = list(baseline_errors)
                new_errors = []
                for error in errors:
                    try:
                        remaining_baseline.remove(error)
                    except ValueError:
                        new_errors.append(error)
                errors = new_errors

            warnings = messages.get("warnings", [])
            output_changed = (
                not errors
                and saw_building
                and baseline_available
                and await _project_output_changed(project, baseline_outputs, run_started_ns)
            )
            if output_changed:
                # Fresh output while PSCAD reports idle usually means a short
                # run finished between polls, but EMTDC can also have just
                # started writing before PSCAD reports 'Run'. Only accept it
                # once the output files stop changing between two idle polls.
                snapshot = await _snapshot_project_outputs(project)
                stable = snapshot is not None and snapshot == previous_output_snapshot
                previous_output_snapshot = snapshot
                if not stable:
                    remaining_seconds = timeout_seconds - (_monotonic() - started_at)
                    if remaining_seconds > 0:
                        await asyncio.sleep(min(0.5, remaining_seconds))
                    continue
            if not errors and not output_changed:
                # Idle with no new errors and no fresh output: normally the
                # gap between Build and Run (PSCAD 5.0.2 measured 2.5-3 s
                # while the compiler environment is set up), not a result.
                if idle_since is None:
                    idle_since = _monotonic()
                waited = _monotonic() - idle_since
                if waited < post_build_grace_seconds:
                    now = _monotonic()
                    if last_wait_report is None or now - last_wait_report >= 5:
                        await report(
                            last_progress,
                            f"PSCAD is idle after starting '{project_name}'; waiting for the "
                            f"simulation to begin ({waited:.0f}s of {post_build_grace_seconds:g}s).",
                        )
                        last_wait_report = now
                    remaining_seconds = timeout_seconds - (_monotonic() - started_at)
                    if remaining_seconds > 0:
                        await asyncio.sleep(min(0.5, remaining_seconds))
                    continue
            if errors:
                final_status = "build_failed"
                message = "PSCAD returned to idle before a run was observed; new build errors were found."
            elif output_changed:
                # A short Run phase may occur entirely between polls. A new
                # or modified output file is independent evidence that the
                # build-and-run produced results, rather than idle alone.
                final_status = "completed"
                message = (
                    "PSCAD entered Build and returned to idle without new build errors; "
                    "a project output file was created or updated during this run."
                )
            else:
                final_status = "not_completed"
                message = (
                    "PSCAD returned to idle before a simulation was observed. "
                    "Completion cannot be confirmed from status, build diagnostics, "
                    "and a fresh output file."
                )
            await report(100 if final_status == "completed" else last_progress, message)
            return {
                "status": final_status,
                "project": project_name,
                "saw_building": saw_building,
                "errors": errors,
                "warnings": warnings,
                "message": message,
            }

        remaining_seconds = timeout_seconds - (_monotonic() - started_at)
        if remaining_seconds <= 0:
            continue
        delay = 1 if state_changed else poll_delays[min(poll_index, len(poll_delays) - 1)]
        await asyncio.sleep(min(delay, remaining_seconds))
        if not state_changed:
            poll_index = min(poll_index + 1, len(poll_delays) - 1)


async def build_project(project_name: str, clean: bool = True) -> Dict[str, Any]:
    """Build (compile) a project without running it, and report any messages.

    This is a blocking compile used as a pre-flight check: it surfaces compiler
    and link errors (for example a missing/misconfigured Fortran compiler)
    before committing to a long simulation. The watchdog is disabled for the
    build, so no other PSCAD call can run until it finishes.
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    builder = project.build if clean else project.build_modified
    await robust_executor.run_safe(builder, _timeout=0)
    messages = await robust_executor.run_safe(project.messages)
    errors, warnings = _split_messages(messages)
    return {
        "built": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }

async def get_run_status(project_name: str) -> Dict[str, Any]:
    """Get simulation progress and a derived high-level state.

    ``state`` is one of ``building`` (compiling), ``running`` (simulating, with
    ``progress`` 0-100), or ``idle_or_finished`` (not building or running --
    i.e. completed, not yet started, or failed).
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    status, progress = await robust_executor.run_safe(project.run_status)
    if status == "Build":
        state = "building"
    elif status == "Run":
        state = "running"
    else:
        state = "idle_or_finished"
    return {"state": state, "raw_status": status, "progress": progress}

async def get_build_messages(project_name: str) -> Dict[str, Any]:
    """Return the load/build messages for a project, split into errors/warnings."""
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    messages = await robust_executor.run_safe(project.messages)
    errors, warnings = _split_messages(messages)
    info_count = len(messages) - len(errors) - len(warnings)
    return {"errors": errors, "warnings": warnings, "info_count": info_count}

def _split_messages(messages: Any) -> tuple:
    """Split PSCAD build messages into (errors, warnings) lists of dicts."""
    errors, warnings = [], []
    for msg in messages or []:
        status = str(getattr(msg, "status", "")).lower()
        entry = {
            "text": getattr(msg, "text", str(msg)),
            "component": getattr(msg, "name", None),
            "status": getattr(msg, "status", None),
        }
        if "error" in status:
            errors.append(entry)
        elif "warn" in status:
            warnings.append(entry)
    return errors, warnings

# Used only when mhi.pscad.types cannot be imported (the test suite runs
# without mhi-pscad).
_FALLBACK_BUILTIN_DEFINITIONS = frozenset(("Bus", "TLine", "Cable", "GraphFrame", "Sticky"))


def _builtin_definitions() -> frozenset:
    """Names find_all() takes as built-in definitions, aliases included.

    These have no namespace, so they must not be qualified with a project.
    """
    try:
        from mhi.pscad.types import BUILTIN_COMPONENT_ALIAS, BUILTIN_COMPONENTS
    except ImportError:
        return _FALLBACK_BUILTIN_DEFINITIONS
    return frozenset(BUILTIN_COMPONENTS) | frozenset(BUILTIN_COMPONENT_ALIAS)


def _describe_component(component: Any) -> Dict[str, Any]:
    """Summarize a component as id / Name parameter / definition."""
    # mhi-pscad 3.x components expose ``iid`` and ``defn_name``; ``id`` and
    # ``definition`` are kept as fallbacks for other versions.
    cid = getattr(component, "iid", None)
    if cid is None:
        cid = getattr(component, "id", None)
    name = None
    try:
        params = component.parameters() or {}
        name = next((params[k] for k in ("Name", "name", "NAME") if params.get(k)), None)
    except Exception:
        pass
    definition = getattr(component, "defn_name", None) or getattr(component, "definition", None)
    return {"id": cid, "name": name, "definition": definition}


async def find_components(
    project_name: str,
    definition: Optional[str] = None,
    name: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Find components in a project by definition and/or Name parameter.

    ``definition`` is a definition name such as ``"master:source3"`` or
    ``"<project>:<definition>"``; a bare name without a colon is qualified
    with ``project_name``, unless it is a PSCAD built-in such as ``"Bus"``,
    ``"Divider"`` or ``"Wire"``. ``name`` matches the component's Name parameter.
    Give at least one of the two. Returns ``id`` (use it with
    get/set/validate_component_parameters), ``name`` and ``definition``.
    """
    if not definition and not name:
        return [{"error": "Give a definition (e.g. 'master:source3' or "
                          "'<project>:<definition>') or a component name."}]
    if definition and ":" not in definition and definition not in _builtin_definitions():
        definition = f"{project_name}:{definition}"
    # Project.find_all() takes the definition and name *positionally*
    # (find_all([[definition,] name,] layer=..., **params)); keyword arguments
    # are treated as parameter filters, which made every call fail.
    if definition:
        args = (definition, name) if name else (definition,)
    else:
        args = (None, name)
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    components = await robust_executor.run_safe(project.find_all, *args)
    return await robust_executor.run_safe(
        lambda: [_describe_component(c) for c in components or []]
    )

async def get_component_parameters(project_name: str, component_id: int) -> Dict[str, Any]:
    """Get all parameter values for a specific component by its ID."""
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    component = await robust_executor.run_safe(project.component, component_id)
    params = await robust_executor.run_safe(component.parameters)
    return params if params else {}

def _range_repr(rng: Any) -> Any:
    if isinstance(rng, range):
        text = f"integers {rng.start}..{rng.stop - rng.step}"
        return text + (f" step {rng.step}" if rng.step != 1 else "")
    if isinstance(rng, (set, frozenset)):
        return sorted(rng, key=str)
    if rng is None:
        return None
    return str(rng)


def _codec_kind(codec: Any) -> str:
    # Identify mhi.pscad.form codecs by class name so this module does not
    # need mhi-pscad at import time (the test suite runs without it).
    names = {cls.__name__ for cls in type(codec).__mro__}
    for kind in ("RealCodec", "ComplexCodec", "IntSetCodec", "IntCodec", "DefaultCodec"):
        if kind in names:
            return kind
    return type(codec).__name__


def _as_integer(value: Any) -> Any:
    """Return an int for integral numbers, or raise ValueError."""
    number = float(value)
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError(f"{value!r} is not an integer")
    return int(number)


def _check_value(codec: Any, value: Any) -> Dict[str, Any]:
    """Check one value against the PSCAD form codec of its parameter.

    Integer, integer-set, boolean, choice and text codecs raise ValueError
    from ``encode()`` for illegal values, so ``encode()`` is the check.
    ``RealCodec.encode()``/``ComplexCodec.encode()`` swallow their own
    out-of-range error, so real and complex values are compared with the
    codec's ``range()`` explicitly, after ``decode()`` has applied the
    parameter's units.
    """
    kind = _codec_kind(codec)
    try:
        rng = codec.range()
    except Exception:
        rng = None
    info: Dict[str, Any] = {"codec": kind, "range": _range_repr(rng)}
    if (isinstance(value, str) and getattr(codec, "_variable", False)
            and value.strip().isidentifier()):
        return {**info, "valid": True,
                "note": "variable/signal reference; numeric range not checked"}

    if kind in ("RealCodec", "ComplexCodec"):
        try:
            lo, hi = rng
            parsed = codec.decode(value.strip()) if isinstance(value, str) else value
            if isinstance(parsed, str):
                raise ValueError(f"cannot read {value!r} as a number")
            if kind == "ComplexCodec":
                number = complex(parsed)
                ok = lo <= number.real <= hi and lo <= number.imag <= hi
            else:
                number = float(parsed)
                ok = math.isfinite(number) and lo <= number <= hi
        except Exception as exc:
            return {**info, "valid": False, "reason": f"not a valid number: {exc}"}
        result = {**info, "valid": bool(ok)}
        units = getattr(codec, "_units", None)
        if units:
            result["units"] = units
        if not ok:
            result["reason"] = f"{value!r} is outside [{lo}, {hi}]"
        return result

    if kind in ("IntCodec", "IntSetCodec") and not isinstance(value, (str, bool)):
        # ``float in range(...)`` iterates the whole range, so convert first.
        try:
            value = _as_integer(value)
        except (TypeError, ValueError) as exc:
            return {**info, "valid": False, "reason": str(exc)}

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            encoded = codec.encode(value)
    except Exception as exc:
        return {**info, "valid": False, "reason": str(exc) or type(exc).__name__}
    result = {**info, "valid": True, "encoded": encoded}
    if kind == "DefaultCodec":
        result["note"] = "no form definition for this parameter; any value is accepted"
    return result


def _check_against_range(component: Any, name: str, value: Any) -> Dict[str, Any]:
    """Fallback when the form codec is unavailable: use Component.range()."""
    try:
        rng = component.range(name)
    except Exception as exc:
        message = str(exc)
        if "no such parameter" in message.lower():
            return {"valid": False, "reason": message}
        return {"valid": True, "range": None, "note": f"not checked: {message}"}
    info: Dict[str, Any] = {"range": _range_repr(rng), "note": "checked with Component.range() only"}
    try:
        if isinstance(rng, range):
            ok = _as_integer(value) in rng
        elif isinstance(rng, (set, frozenset)):
            ok = value in rng or str(value) in {str(v) for v in rng}
        elif (isinstance(rng, tuple) and len(rng) == 2
              and all(isinstance(v, bool) for v in rng)):
            ok = value in (True, False, 0, 1) or str(value).lower() in ("true", "false", "0", "1")
        elif (isinstance(rng, tuple) and len(rng) == 2
              and all(isinstance(v, (int, float)) for v in rng)):
            number = float(value)
            ok = math.isfinite(number) and rng[0] <= number <= rng[1]
        elif isinstance(rng, tuple):
            ok = value in rng
        else:
            return {**info, "valid": True, "note": "no range constraint"}
    except (TypeError, ValueError) as exc:
        return {**info, "valid": False, "reason": str(exc)}
    result = {**info, "valid": bool(ok)}
    if not ok:
        result["reason"] = f"{value!r} is not within {info['range']}"
    return result


def _validate_on_component(component: Any, parameters: Dict[str, Any]) -> Dict[str, Any]:
    # The per-parameter codecs live in mhi.pscad's form codec
    # (Component._param_codec()._coding); there is no public accessor.
    # Fall back to the public Component.range() if that changes.
    try:
        coding = component._param_codec()._coding
    except Exception:
        coding = None
    results: Dict[str, Any] = {}
    for name, value in parameters.items():
        if not isinstance(coding, dict):
            results[name] = _check_against_range(component, name, value)
        elif name not in coding:
            results[name] = {"valid": False, "reason": "no such parameter on this component"}
        else:
            results[name] = _check_value(coding[name], value)
    return results


async def set_component_parameters(
    project_name: str,
    component_id: int,
    parameters: Dict[str, Any],
    force: bool = False,
) -> Dict[str, Any]:
    """Set parameter values for a specific component.

    Every value is first checked as in validate_component_parameters; if any
    is invalid, nothing is changed and the report is returned. ``force=True``
    skips the check. Changes apply to the loaded project; the file on disk is
    not saved.
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    component = await robust_executor.run_safe(project.component, component_id)
    if not force:
        report = await robust_executor.run_safe(_validate_on_component, component, parameters)
        invalid = {k: v for k, v in report.items() if not v.get("valid")}
        if invalid:
            return {
                "updated": False,
                "component_id": component_id,
                "invalid": invalid,
                "message": "No parameter was changed. Fix the invalid values or pass force=True.",
            }
    await robust_executor.run_safe(component.parameters, parameters=parameters)
    return {
        "updated": True,
        "component_id": component_id,
        "parameters": list(parameters),
        "message": "Parameters updated in the loaded project (not saved to disk).",
    }

async def validate_component_parameters(project_name: str, component_id: int, parameters: Dict[str, Any]) -> Dict[str, Any]:
    """Check proposed values against each parameter's legal range or choices.

    Returns, per parameter, ``valid``, the codec type, the legal ``range``
    (or choices) and a ``reason`` when invalid. Nothing is changed.
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    component = await robust_executor.run_safe(project.component, component_id)
    return await robust_executor.run_safe(_validate_on_component, component, parameters)

async def get_project_settings(project_name: str) -> Dict[str, Any]:
    """Get all settings (run parameters) for a project.

    Includes keys such as ``time_step``, ``time_duration``, ``sample_step``,
    ``PlotType`` ("NONE"/"OUT"/"PSOUT"), ``StartType``, ``SnapType`` and
    ``MrunType``.
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    settings = await robust_executor.run_safe(project.parameters)
    return settings if settings else {}

async def set_project_settings(project_name: str, settings: Dict[str, Any]) -> str:
    """Update project settings (run parameters).

    For example ``{"PlotType": "PSOUT"}`` to write a consolidated .psout output
    file, or ``{"time_duration": 5.0}`` to change the run length.
    """
    pscad = pscad_manager.pscad
    project = await robust_executor.run_safe(pscad.project, project_name)
    await robust_executor.run_safe(project.parameters, **settings)
    return f"Settings updated for project '{project_name}'."

def register_project_tools(mcp: FastMCP):
    """Register tools for managing projects and components."""
    mcp.tool()(load_projects)
    mcp.tool()(list_projects)
    mcp.tool()(run_project)
    mcp.tool()(run_project_to_completion)
    mcp.tool()(build_project)
    mcp.tool()(get_run_status)
    mcp.tool()(get_build_messages)
    mcp.tool()(find_components)
    mcp.tool()(get_component_parameters)
    mcp.tool()(set_component_parameters)
    mcp.tool()(validate_component_parameters)
    mcp.tool()(get_project_settings)
    mcp.tool()(set_project_settings)
