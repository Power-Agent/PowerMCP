import unittest
from unittest.mock import MagicMock, AsyncMock, patch
import asyncio
import os
import time

# Import the tools we want to test
from pscad_mcp.tools.project_tools import (
    get_component_parameters, 
    set_component_parameters,
    validate_component_parameters,
    get_project_settings
)
from pscad_mcp.core.executor import RobustExecutor
from pscad_mcp.tools.simset_tools import (
    add_task_to_set,
    create_simulation_set,
    list_simulation_sets,
    run_simulation_set,
)

class TestEnhancedPSCADTools(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        # Setup mocks for the PSCAD hierarchy
        self.mock_pscad = MagicMock()
        self.mock_project = MagicMock()
        self.mock_component = MagicMock()
        self.mock_sim_set = MagicMock()
        
        # Configure the hierarchy
        self.mock_pscad.project.return_value = self.mock_project
        self.mock_project.component.return_value = self.mock_component
        # Simulation sets belong to the workspace (PSCAD), not to a project.
        self.mock_pscad.simulation_set.return_value = self.mock_sim_set
        self.mock_project.simulation_set.side_effect = AttributeError("Project has no simulation sets")
        self.mock_project.simulation_sets.side_effect = AttributeError("Project has no simulation sets")
        
        # Patch the connection manager to return our mock pscad
        self.conn_patcher = patch('pscad_mcp.tools.project_tools.pscad_manager')
        self.mock_manager = self.conn_patcher.start()
        self.mock_manager.pscad = self.mock_pscad
        
        # Also patch for simset tools
        self.simset_conn_patcher = patch('pscad_mcp.tools.simset_tools.pscad_manager')
        self.mock_simset_manager = self.simset_conn_patcher.start()
        self.mock_simset_manager.pscad = self.mock_pscad

        # Mock the robust executor to just run the function
        self.exec_patcher = patch('pscad_mcp.core.executor.robust_executor.run_safe', 
                                  side_effect=lambda f, *args, **kwargs: f(*args, **kwargs))
        self.mock_executor = self.exec_patcher.start()

    def tearDown(self):
        self.conn_patcher.stop()
        self.simset_conn_patcher.stop()
        self.exec_patcher.stop()

    async def test_get_component_parameters(self):
        """Test retrieving parameters from a mock component."""
        self.mock_component.parameters.return_value = {"KV": 138.0, "Name": "Bus1"}
        
        result = await get_component_parameters("TestProj", 101)
        
        self.assertEqual(result["KV"], 138.0)
        self.mock_project.component.assert_called_with(101)

    async def test_validate_parameters_success(self):
        """Test parameter validation against a mock range."""
        # Mock the range() method found in enriched docs
        self.mock_component.range.return_value = (0.0, 200.0)
        
        params_to_test = {"KV": 138.0}
        result = await validate_component_parameters("TestProj", 101, params_to_test)
        
        self.assertTrue(result["KV"]["valid"])
        self.assertEqual(result["KV"]["range"], "(0.0, 200.0)")

    async def test_validate_parameters_error(self):
        """Test validation behavior when a parameter doesn't exist."""
        self.mock_component.range.side_effect = ValueError("No such parameter")

        params_to_test = {"InvalidParam": 1.0}
        result = await validate_component_parameters("TestProj", 101, params_to_test)

        self.assertFalse(result["InvalidParam"]["valid"])
        self.assertIn("No such parameter", result["InvalidParam"]["reason"])

    async def test_validate_parameters_out_of_range(self):
        """A value outside the range must not be reported as valid."""
        self.mock_component.range.return_value = (0.0, 200.0)

        result = await validate_component_parameters("TestProj", 101, {"KV": 500.0})

        self.assertFalse(result["KV"]["valid"])

    async def test_list_simulation_sets(self):
        """Simulation sets and their tasks come from the workspace."""
        self.mock_pscad.simulation_sets.return_value = ["Batch1"]
        self.mock_sim_set.list_tasks.return_value = ["CaseA", "CaseB"]

        result = await list_simulation_sets()

        self.assertEqual(result["simulation_sets"], {"Batch1": ["CaseA", "CaseB"]})
        self.mock_pscad.simulation_set.assert_called_with("Batch1")

    async def test_create_and_add_task(self):
        await create_simulation_set("Batch1")
        self.mock_pscad.create_simulation_set.assert_called_once_with("Batch1")

        await add_task_to_set(sim_set_name="Batch1", task_project_name="CaseA")
        self.mock_sim_set.add_tasks.assert_called_once_with("CaseA")

    async def test_run_simulation_set(self):
        """The set runs to completion under its own, longer watchdog."""
        with patch("pscad_mcp.tools.simset_tools.robust_executor.run_safe",
                   new=AsyncMock(side_effect=lambda f, *a, **k: f(*a))) as run_safe:
            result = await run_simulation_set(sim_set_name="Batch1", project_name="TestProj")

        self.assertEqual(result["status"], "finished")
        self.mock_sim_set.run.assert_called_once()
        self.assertEqual(run_safe.await_args_list[-1].kwargs.get("_timeout"), 3600)

    async def test_run_simulation_set_timeout_is_reported(self):
        """A set stuck behind a dialog must not hang the caller."""
        self.mock_sim_set.run.side_effect = lambda: time.sleep(0.5)
        with patch("pscad_mcp.tools.simset_tools.robust_executor", RobustExecutor()):
            result = await run_simulation_set("Batch1", timeout_seconds=0.05)

        self.assertEqual(result["status"], "timeout")
        self.assertIn("not cancelled", result["message"])

    async def test_run_simulation_set_zero_means_no_limit(self):
        self.mock_sim_set.run.side_effect = lambda: time.sleep(0.1)
        # A short default watchdog shows that 0 disables it.
        with patch("pscad_mcp.tools.simset_tools.robust_executor", RobustExecutor(timeout=0.05)):
            result = await run_simulation_set("Batch1", timeout_seconds=0)

        self.assertEqual(result["status"], "finished")

    async def test_run_simulation_set_does_not_hide_pscad_errors(self):
        self.mock_sim_set.run.side_effect = RuntimeError("no tasks")
        with patch("pscad_mcp.tools.simset_tools.robust_executor", RobustExecutor()):
            with self.assertRaisesRegex(RuntimeError, "no tasks"):
                await run_simulation_set("Batch1")

    async def test_run_simulation_set_rejects_invalid_timeout(self):
        for value in (-1, True, float("nan"), float("inf"), "60"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                await run_simulation_set("Batch1", timeout_seconds=value)
        self.mock_sim_set.run.assert_not_called()

    async def test_get_project_settings(self):
        """Test retrieving project settings."""
        self.mock_project.parameters.return_value = {"Duration": "0.5", "TimeStep": "50"}

        result = await get_project_settings("TestProj")

        self.assertEqual(result["Duration"], "0.5")
        self.mock_project.parameters.assert_called_once()

if __name__ == '__main__':
    unittest.main()
