"""Single monitored-line apparent-power assessment through native and MCP entry points."""
import asyncio
import copy
import json
import math
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pandas as pd
import pandapower as pp
import pytest

SERVER = str(Path(__file__).resolve().parents[1] / "pandapower")
sys.path.insert(0, SERVER)
try:
    from security_assessment import assess_line_mva_after_outages
finally:
    sys.path.remove(SERVER)


def mesh():
    net = pp.create_empty_network()
    buses = [pp.create_bus(net, vn_kv=110, index=i) for i in (101, 203, 305, 407)]
    pp.create_ext_grid(net, buses[0])
    for idx, (f, t) in enumerate(((0, 1), (1, 2), (2, 3), (0, 3), (0, 2), (1, 3)), 1):
        pp.create_line_from_parameters(net, buses[f], buses[t], length_km=10, r_ohm_per_km=.13,
            x_ohm_per_km=.4, c_nf_per_km=11, max_i_ka=.02, index=10*idx)
    pp.create_load(net, buses[1], p_mw=14, q_mvar=10)
    pp.create_load(net, buses[3], p_mw=16, q_mvar=8)
    return net


def native(net):
    network = copy.deepcopy(net)
    network.line.loc[[10,20], "in_service"] = False
    pp.runpp(network, algorithm="nr", init="flat", calculate_voltage_angles=True,
             enforce_q_lims=False, distributed_slack=False, max_iteration=30,
             tolerance_mva=1e-8, voltage_depend_loads=False, numba=False, lightsim2grid=False)
    assert network.converged
    return network.res_line.loc[40]


def test_native_mva_both_ends_exact_threshold_and_state_isolation():
    net = mesh()
    pp.runpp(net, numba=False)
    expected = native(net)
    flags, previous = net.line.in_service.copy(), net.res_line.copy()
    pp.set_user_pf_options(net, algorithm="bfsw", max_iteration=1)
    s = max(math.hypot(expected.p_from_mw, expected.q_from_mvar),
            math.hypot(expected.p_to_mw, expected.q_to_mvar))
    assert expected.loading_percent > 100
    assert math.hypot(expected.p_to_mw, expected.q_to_mvar) > math.hypot(expected.p_from_mw, expected.q_from_mvar)
    for rating, alarm in ((s-1,True), (s,False), (s+1,False)):
        got = assess_line_mva_after_outages(net, [10,20], 40, rating)
        assert got["overload"] is alarm
        assert (got["from_bus"], got["to_bus"]) == (101,407)
        for field in ("p_from_mw", "p_to_mw", "q_from_mvar", "q_to_mvar"):
            assert got[field] == pytest.approx(expected[field],abs=1e-8)
        assert got["margin_mva"] == pytest.approx(rating-s,abs=1e-8)
        assert net.user_pf_options["max_iteration"] == 1
        pd.testing.assert_series_equal(net.line.in_service,flags)
        pd.testing.assert_frame_equal(net.res_line,previous)


@pytest.mark.parametrize("outages,monitor,limit", [
    ([10,10],40,10), ([10,20],10,10), ([0,1],40,10), ([10],40,10), ([True,20],40,10),
    ([10,20],40,True), ([10,20],40,float("nan")), ([10,20],40,float("inf")), ([10,20],40,-1),
])
def test_invalid_ids_and_ratings(outages,monitor,limit):
    with pytest.raises(ValueError):
        assess_line_mva_after_outages(mesh(),outages,monitor,limit)


@pytest.mark.parametrize("condition", ["open monitored", "open outage", "offline", "offline bus",
                                        "island", "two slacks", "no slack", "duplicate index"])
def test_unsupported_topology(condition):
    net = mesh()
    if condition.startswith("open"):
        line = 40 if condition == "open monitored" else 10
        pp.create_switch(net,bus=net.line.at[line,"from_bus"],element=line,et="l",closed=False)
    elif condition == "offline":
        net.line.at[20,"in_service"] = False
    elif condition == "offline bus":
        net.bus.at[203,"in_service"] = False
    elif condition == "island":
        net.line.at[60,"in_service"] = False
    elif condition == "two slacks":
        pp.create_ext_grid(net,bus=101)
    elif condition == "no slack":
        net.ext_grid["in_service"] = False
    elif condition == "duplicate index":
        net.line.index = [10,20,30,40,50,50]
    with pytest.raises(ValueError):
        assess_line_mva_after_outages(net,[10,20],40,50)


@pytest.mark.parametrize("failure", ["nonconverged", "nan_line", "nan_bus"])
def test_missing_solver_output(failure,monkeypatch):
    net = mesh()
    pp.runpp(net, numba=False)
    before = net.res_line.copy()
    def faulty(case, **kwargs):
        if failure == "nonconverged":
            return
        case.converged = True
        if failure == "nan_line":
            case.res_line.at[40,"q_to_mvar"] = float("nan")
        else:
            case.res_bus.at[305,"vm_pu"] = float("nan")
    monkeypatch.setattr(pp,"runpp",faulty)
    with pytest.raises(ValueError):
        assess_line_mva_after_outages(net,[10,20],40,50)
    pd.testing.assert_frame_equal(net.res_line,before)


def test_live_stdio_accepts_native_ids_and_preserves_network(tmp_path):
    net = mesh()
    pp.runpp(net, numba=False)
    expected = native(net)
    path = tmp_path / "mesh.json"
    pp.to_json(net, str(path))
    args = {"outage_line_ids":[10,20], "monitor_line_id":40, "limit_mva":2.0}
    async def drive():
        params = StdioServerParameters(command=sys.executable,
            args=["-m","powermcp","run","pandapower"], env=dict(os.environ))
        async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
            await session.initialize()
            assert "assess_line_mva_after_outages" in {t.name for t in (await session.list_tools()).tools}
            async def call(tool,arg):
                result = await session.call_tool(tool,arg)
                assert not result.is_error,result.content[0].text
                return json.loads(result.content[0].text)
            absent = await call("assess_line_mva_after_outages",args)
            assert absent["status"] == "unavailable" and absent["overload"] is None
            assert (await call("load_network",{"file_path":str(path)}))["status"] == "success"
            report = await call("assess_line_mva_after_outages",args)
            assert report["status"] == "success" and report["overload"] is True
            assert report["profile"] == "basic-ac-flat-nr"
            for k in ("p_from_mw","q_from_mvar","p_to_mw","q_to_mvar"):
                assert report[k] == pytest.approx(expected[k],abs=1e-8)
            unavailable = await call("assess_line_mva_after_outages",{**args,"monitor_line_id":10})
            assert unavailable["status"] == "unavailable" and unavailable["overload"] is None
            # A repeated call would reject already-outaged lines if the tool
            # mutated the active network.
            assert report == await call("assess_line_mva_after_outages",args)
    asyncio.run(asyncio.wait_for(drive(), timeout=90))

@pytest.mark.parametrize("source_type", ["ext_grid", "gen"])
def test_offline_bus_source_does_not_disqualify_energized_grid(source_type):
    net = mesh()
    baseline = assess_line_mva_after_outages(net, [10, 20], 40, 2.0)
    bus = pp.create_bus(net, vn_kv=110, in_service=False)
    if source_type == "ext_grid":
        pp.create_ext_grid(net, bus)
    else:
        pp.create_gen(net, bus, p_mw=0.0, slack=True)
    assert assess_line_mva_after_outages(net, [10, 20], 40, 2.0) == baseline
