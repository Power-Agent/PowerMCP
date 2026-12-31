"""Configuration-domain MCP tools (compile, clear)."""

import hashlib
from pathlib import Path
from typing import Any, Dict

from mcp.server.mcpserver import MCPServer as FastMCP
from py_dss_toolkit import dss_tools

from core import state
import core.engine as engine
from powermcp.sandbox import (
    PathNotAllowed,
    allowed_roots,
    checked_path,
    checked_read_tree,
)
from utils.responses import _err, _ok


def _compiled_circuit_details() -> Dict[str, Any]:
    """Return engine-level counts and reject empty/partially compiled circuits."""
    dss = engine.ensure_engine()
    circuit = dss.circuit
    num_buses = int(circuit.num_buses)
    num_elements = int(circuit.num_ckt_elements)
    readiness = dss_tools.configuration.circuit_readiness()

    if num_buses <= 0 or num_elements <= 0 or readiness.get("ready") is False:
        raise RuntimeError(
            "OpenDSS did not produce a usable circuit after compilation "
            f"(buses={num_buses}, elements={num_elements}, "
            f"readiness={readiness.get('code', 'unknown')}: "
            f"{readiness.get('message', '')}). Check Redirect/Compile paths "
            "and OpenDSS error output; the model was not accepted."
        )
    return {
        "circuit_readiness": readiness,
        "num_buses": num_buses,
        "num_elements": num_elements,
    }


def _reset_failed_compile() -> None:
    """Discard a partial DSS model so it cannot be mistaken for a loaded case."""
    state.circuit_loaded = False
    state.solution_available = False
    state.last_compiled_dss_file = None
    state.input_digests = None
    try:
        engine.ensure_engine().text("ClearAll")
    except Exception:
        # Preserve the original compile/validation failure for the caller.
        pass


def _input_digests(master: Path, watch_files: list[str]) -> dict[str, bytes]:
    """Hash only caller-declared inputs, resolving relative names beside the master."""
    digests = {}
    for name in [str(master), *watch_files]:
        path = master.parent / name
        source = Path(checked_path(str(path), purpose="DSS input"))
        if not source.is_file():
            raise ValueError(f"Expected a regular DSS input file: {path}")
        with source.open("rb") as stream:
            digests[str(path)] = hashlib.file_digest(stream, "sha256").digest()
    return digests


def compile_opendss_file(
    dss_file: str, force_recompile: bool = False, watch_files: list[str] | None = None
) -> Dict[str, Any]:
    """Compile and verify a master DSS file (ClearAll + Compile).

    By default the same master path reuses the in-memory circuit even if
    files change on disk. Use force_recompile=True after editing inputs.
    Alternatively, supply watch_files=["line.dss", ...] to recompile on
    changes to the master or listed files (relative to its directory).
    List all Redirect, Compile and data dependencies you want checked.
    Recompilation discards in-memory edits and the previous solution.

    A successful Compile command is not sufficient: OpenDSS can report a missing
    Redirect file while leaving a partial circuit. The tool verifies that the
    resulting circuit has buses and circuit elements before marking it loaded.
    """
    try:
        dss_file = checked_path(dss_file, purpose="dss_file")
        # A DSS model may Redirect/Compile sibling files. Preflight the whole
        # project tree when containment is enabled; preserve the historical
        # single-file behavior when the operator has not configured roots.
        if allowed_roots():
            checked_read_tree(str(Path(dss_file).parent), purpose="DSS input tree")
    except PathNotAllowed as exc:
        if state.watched_inputs is not None and str(Path(dss_file).absolute()) == state.watched_inputs[0]:
            _reset_failed_compile()
        return _err(str(exc))

    resolved = str(Path(dss_file).resolve())
    same_master = state.circuit_loaded and resolved == state.last_compiled_dss_file
    if watch_files is None and state.watched_inputs is not None:
        master, inputs = state.watched_inputs
        if master == resolved:
            watch_files = list(inputs)

    digests = None
    if watch_files is not None:
        try:
            digests = _input_digests(Path(resolved), watch_files)
        except (PathNotAllowed, OSError, ValueError) as exc:
            if same_master or (state.watched_inputs and state.watched_inputs[0] == resolved):
                state.watched_inputs = (resolved, tuple(watch_files))
                _reset_failed_compile()
            return _err(str(exc))

    policy = "watched_files" if digests is not None else "path_only"
    if same_master and not force_recompile and digests == state.input_digests:
        try:
            details = _compiled_circuit_details()
        except Exception as exc:
            _reset_failed_compile()
            return _err(str(exc))
        note = (
            "Only the master and declared inputs were checked."
            if digests is not None
            else "The circuit was reused by path. Files on disk were not checked."
        )
        return _ok(
            {
                "dss_file": dss_file,
                "resolved_dss_file": resolved,
                "skipped": True,
                "already_compiled": True,
                "reuse_policy": policy,
                "reuse_note": f"{note} Use force_recompile=true after editing unchecked inputs.",
                **details,
                "circuit_loaded": True,
                "solution_available": state.solution_available,
            }
        )

    state.watched_inputs = (resolved, tuple(watch_files)) if watch_files is not None else None
    try:
        dss_tools.configuration.compile_dss(dss_file)
        details = _compiled_circuit_details()
        if watch_files is not None and digests != _input_digests(Path(resolved), watch_files):
            raise RuntimeError("DSS inputs changed during compilation. Retry with stable inputs.")
        state.circuit_loaded = True
        state.solution_available = False
        state.last_compiled_dss_file = resolved
        state.input_digests = digests
        return _ok(
            {
                "dss_file": dss_file,
                "resolved_dss_file": resolved,
                "skipped": False,
                "reuse_policy": policy,
                **details,
                "circuit_loaded": True,
                "solution_available": False,
            }
        )
    except Exception as exc:
        _reset_failed_compile()
        return _err(str(exc))


def clear_all_opendss_memory() -> Dict[str, Any]:
    """Clear OpenDSS engine memory (ClearAll); resets circuit_loaded, solution_available, and last compiled path."""
    try:
        engine.ensure_engine().text("ClearAll")
        state.circuit_loaded = False
        state.solution_available = False
        state.last_compiled_dss_file = None
        state.input_digests = None
        state.watched_inputs = None
        return _ok(
            {"cleared": True, "circuit_loaded": False, "solution_available": False}
        )
    except Exception as e:
        return _err(str(e))


def register_configuration_tools(mcp: FastMCP) -> None:
    mcp.tool()(compile_opendss_file)
    mcp.tool()(clear_all_opendss_memory)
