"""JSON response helpers and precondition guards."""

from typing import Any, Dict, Optional

from core import state


def _json_safe(obj: Any) -> Any:
    """Recursively convert numpy/pandas scalar-like values to native Python for JSON MCP payloads."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(x) for x in obj]
    if hasattr(obj, "item") and callable(getattr(obj, "item")):
        try:
            return _json_safe(obj.item())
        except Exception:
            pass
    return obj


def _ok(payload: Any = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"success": True}
    if payload is not None:
        out["payload"] = _json_safe(payload)
    return out


def _err(msg: str) -> Dict[str, Any]:
    return {"success": False, "error": msg}


def _require_circuit_loaded() -> Optional[Dict[str, Any]]:
    """Return an error response if no case has been compiled in this MCP session."""
    if not state.circuit_loaded:
        return _err("No circuit loaded; call compile_opendss_file first.")
    return None


def _require_solution() -> Optional[Dict[str, Any]]:
    """Return an error response if no snapshot solve has converged since compile/clear."""
    if not state.solution_available:
        return _err("No converged snapshot solution; call solve_snapshot first.")
    return None
