"""Live checks against a licensed TARA install.

Skipped unless pyPowerGEM imports and TARA_TEST_CASE names a PSS/E RAW case.
TARA_TEST_CON, a contingency file for that case, turns on the contingency and
batch checks. On a licensed machine:

    $env:TARA_TEST_CASE = "C:\\cases\\study.raw"
    $env:TARA_TEST_CON = "C:\\cases\\study.con"
    python -m pytest TARA/tests/test_live_tara.py -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("pyPowerGEM")

CASE = os.environ.get("TARA_TEST_CASE")
CON = os.environ.get("TARA_TEST_CON")
if not CASE:
    pytest.skip("TARA_TEST_CASE is not set", allow_module_level=True)

TARA_DIR = Path(__file__).resolve().parents[1]
if str(TARA_DIR) not in sys.path:
    sys.path.insert(0, str(TARA_DIR))

import tara_mcp  # noqa: E402


@pytest.fixture(autouse=True)
def allowed_roots(monkeypatch, tmp_path):
    """Let the tools read the case and contingency folders and write under tmp_path."""
    roots = [str(Path(CASE).resolve().parent), str(tmp_path)]
    if CON:
        roots.append(str(Path(CON).resolve().parent))
    monkeypatch.setenv("POWERIO_MCP_ALLOWED_ROOTS", os.pathsep.join(roots))


def _needs_con():
    if not CON:
        pytest.skip("TARA_TEST_CON is not set")


def test_the_engine_is_licensed():
    status = tara_mcp.get_tara_status()
    assert status["status"] == "success"
    assert status["pypowergem"]["installed"] is True
    assert status["engine"]["licensed"] is True, status["error"]


def test_open_solve_and_summarize():
    opened = tara_mcp.open_case(CASE)
    assert opened["status"] == "success", opened
    assert opened["counts"]["buses"]
    solved = tara_mcp.solve_case()
    assert solved["status"] == "success", solved
    assert solved["converged"] is True
    summary = tara_mcp.get_case_summary()
    assert summary["status"] == "success", summary
    assert 0.5 < summary["voltage_pu"]["min"] <= summary["voltage_pu"]["max"] < 1.5
    checked = tara_mcp.check_violations()
    assert checked["status"] == "success", checked
    assert checked["branches_skipped"]["no_flow"] == 0, checked["caveats"]
    assert checked["buses_skipped"] == 0, checked["caveats"]


def test_one_contingency_is_applied_and_restored():
    _needs_con()
    assert tara_mcp.open_case(CASE)["status"] == "success"
    loaded = tara_mcp.load_contingencies(CON)
    assert loaded["status"] == "success", loaded
    assert loaded["count"] > 0
    result = tara_mcp.run_single_contingency(loaded["first_names"][0])
    assert result["status"] == "success", result
    assert result["outcome"] in ("clean", "violations", "diverged", "error")
    assert tara_mcp.solve_case()["converged"] is True


def test_a_twenty_contingency_batch_run(tmp_path):
    _needs_con()
    result = tara_mcp.run_batch_contingency_analysis(CASE, CON, output_dir=str(tmp_path), max_contingencies=20)
    assert result["status"] == "success", result.get("message")
    summary = result["summary"]
    assert summary["base_case"]["converged"] is True
    assert 0 < summary["contingencies"] <= 20
    assert summary["contingencies"] == result["manifest"]["contingencies"]["selected"], summary["caveats"]
