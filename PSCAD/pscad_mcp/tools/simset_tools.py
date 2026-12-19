"""Simulation sets (batch runs).

In mhi-pscad 3.x simulation sets belong to the workspace, not to a project:
the API is ``PSCAD.simulation_sets()``, ``PSCAD.simulation_set(name)`` and
``PSCAD.create_simulation_set(name)``. ``project_name`` is still accepted by
the tools for compatibility and ignored.
"""
import time
from typing import Any, Dict, Optional
from mcp.server.mcpserver import MCPServer as FastMCP
from pscad_mcp.core.connection_manager import pscad_manager
from pscad_mcp.core.executor import robust_executor


async def list_simulation_sets(project_name: Optional[str] = None) -> Dict[str, Any]:
    """List the workspace's simulation sets and the tasks in each one.

    ``project_name`` is ignored: simulation sets belong to the workspace.
    """
    pscad = pscad_manager.pscad

    def collect() -> Dict[str, Any]:
        result = {}
        for name in pscad.simulation_sets() or []:
            try:
                tasks = [str(task) for task in pscad.simulation_set(name).list_tasks()]
            except Exception as exc:
                tasks = [f"<could not list tasks: {exc}>"]
            result[name] = tasks
        return result

    return {"simulation_sets": await robust_executor.run_safe(collect)}


async def create_simulation_set(sim_set_name: str) -> str:
    """Create an empty simulation set in the current workspace."""
    pscad = pscad_manager.pscad
    await robust_executor.run_safe(pscad.create_simulation_set, sim_set_name)
    return f"Simulation set '{sim_set_name}' created. Add tasks with add_task_to_set."


async def add_task_to_set(
    sim_set_name: str,
    task_project_name: str,
    project_name: Optional[str] = None,
) -> str:
    """Add a loaded case project as a task of an existing simulation set.

    ``project_name`` is ignored: simulation sets belong to the workspace.
    """
    pscad = pscad_manager.pscad
    sim_set = await robust_executor.run_safe(pscad.simulation_set, sim_set_name)
    await robust_executor.run_safe(sim_set.add_tasks, task_project_name)
    return f"Task '{task_project_name}' added to set '{sim_set_name}'."


async def run_simulation_set(sim_set_name: str, project_name: Optional[str] = None) -> Dict[str, Any]:
    """Build and run every task of a simulation set, and return when it ends.

    ``SimulationSet.run()`` blocks until the whole set has run, so the
    executor watchdog is disabled for it and no other PSCAD tool can run in
    the meantime. ``project_name`` is ignored.
    """
    pscad = pscad_manager.pscad
    sim_set = await robust_executor.run_safe(pscad.simulation_set, sim_set_name)
    started = time.monotonic()
    await robust_executor.run_safe(sim_set.run, _timeout=0)
    return {
        "status": "finished",
        "simulation_set": sim_set_name,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "note": "Check each task's results with get_build_messages and list_output_channels.",
    }


def register_simset_tools(mcp: FastMCP):
    """Register tools for batch simulation management."""
    mcp.tool()(list_simulation_sets)
    mcp.tool()(create_simulation_set)
    mcp.tool()(run_simulation_set)
    mcp.tool()(add_task_to_set)
