"""The TARA MCP server against a fake pyPowerGEM: no TARA install or license needed."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import shutil
import sys
import threading
import types
from pathlib import Path

import pytest

TARA_DIR = Path(__file__).resolve().parents[1] / "TARA"
if str(TARA_DIR) not in sys.path:
    sys.path.insert(0, str(TARA_DIR))

import tara_batch  # noqa: E402
import tara_mcp  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "tara"
JOB = DATA / "job"
CASE33 = DATA / "case33.raw"
CON = DATA / "contingencies.con"


class Element:
    """A pyPowerGEM-like element: plain attributes, plus one method the server must skip."""

    def __init__(self, **attributes):
        self.__dict__.update(attributes)

    def describe(self):
        return "element"


def _network():
    return {
        "buses": [
            Element(number=101, name="NORTH", nominalVoltage=345.0, type=3, voltageMagnitude=1.00, area=1, zone=1),
            Element(number=201, name="SOUTH", nominalVoltage=345.0, type=1, voltageMagnitude=1.00, area=1, zone=1),
            Element(number=205, name="LOWV", nominalVoltage=115.0, type=1, voltageMagnitude=0.97, area=2, zone=1),
            Element(number=301, name="HIGHV", nominalVoltage=115.0, type=2, voltageMagnitude=1.03, area=2, zone=1),
            Element(number=999, name="OFF", nominalVoltage=115.0, type=4, voltageMagnitude=0.0, area=2, zone=1),
        ],
        "generators": [
            Element(busNumber=101, id="1", pGen=200.0, qGen=50.0, status=1),
            Element(busNumber=301, id="1", pGen=100.0, qGen=10.0, status=1),
        ],
        "loads": [
            Element(
                busNumber=201,
                id="1",
                status=1,
                pConstantPower=100.0,
                qConstantPower=50.0,
                pConstantCurrent=10.0,
                qConstantCurrent=0.0,
                pConstantAdmit=0.0,
                qConstantAdmit=0.0,
            ),
        ],
        "lines": [
            Element(
                fromBusNumber=101, toBusNumber=201, id="1", name="N-S", status=1, ratings=[100.0, 110.0, 120.0],
                pFlowFrom=80.0, qFlowFrom=0.0, pFlowTo=-79.0, qFlowTo=0.0,
            ),
            Element(
                fromBusNumber=201, toBusNumber=205, id="1", name="S-L", status=1, ratings=[50.0, 60.0, 70.0],
                pFlowFrom=30.0, qFlowFrom=0.0, pFlowTo=-30.0, qFlowTo=0.0,
            ),
        ],
        "transformers": [
            Element(
                fromBusNumber=101, toBusNumber=102, id="1", name="T1", status=1, ratings=[200.0, 210.0, 220.0],
                pFlowFrom=150.0, qFlowFrom=0.0, pFlowTo=-150.0, qFlowTo=0.0, tap=1.0, angle=0.0,
            ),
        ],
        "switched_shunts": [Element(busNumber=205, status=1, bInitial=0.0)],
        "bus_shunts": [Element(busNumber=205, id="1", status=1, b=10.0)],
        "areas": [Element(number=1, name="AREA1"), Element(number=2, name="AREA2")],
        "zones": [Element(number=1, name="ZONE1")],
    }


class FakeTaraAPI:
    """Stands in for pyPowerGEM.pyTARA.taraAPI, with the methods the server calls."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []
        self.threads = set()
        self.loaded = None
        self.saved = []
        self.updated = []
        self.warnings = ["Bus 999 is isolated"]
        self.isACSolutionConverged = False
        self.iterations = 0
        self._reset_case()

    def _note(self, name, **arguments):
        self.calls.append((name, arguments))
        self.threads.add(threading.current_thread().name)

    def _reset_case(self):
        self.net = _network()
        self.effect = None

    def loadPowerFlowCase(self, caseFilePath, version=None):
        self._note("loadPowerFlowCase", caseFilePath=caseFilePath, version=version)
        self.loaded = caseFilePath
        self._reset_case()

    def saveRawCase(self, caseFilePath, rawVerOut):
        self._note("saveRawCase", caseFilePath=caseFilePath, rawVerOut=rawVerOut)
        Path(caseFilePath).write_text("saved\n", encoding="utf-8")
        self.saved.append((caseFilePath, rawVerOut))

    def applyInchFile(self, inchFilePath):
        self._note("applyInchFile", inchFilePath=inchFilePath)

    def solveCase(self):
        """Solve the loaded case.

        The fake converges in 4 iterations unless an applied contingency says otherwise.
        """
        self._note("solveCase")
        if self.effect == "CRASH":
            raise RuntimeError("solver crashed")
        if self.effect == "DIVERGE":
            self.isACSolutionConverged, self.iterations = False, 50
            return
        if self.effect == "OPEN 101-201":
            self.net["lines"][1].pFlowFrom = 65.0
            self.net["buses"][2].voltageMagnitude = 0.93
        self.isACSolutionConverged, self.iterations = True, 4

    def numBuses(self):
        return len(self.net["buses"])

    def numBranches(self):
        return len(self.net["lines"]) + len(self.net["transformers"])

    def numGenerators(self):
        return len(self.net["generators"])

    def numLoads(self):
        return len(self.net["loads"])

    def getSwingBus(self):
        return [bus for bus in self.net["buses"] if bus.type == 3]

    def loopBuses(self):
        return list(self.net["buses"])

    def loopLines(self):
        return list(self.net["lines"])

    def loopTransformers(self):
        return list(self.net["transformers"])

    def loopGenerators(self):
        return list(self.net["generators"])

    def loopLoads(self):
        return list(self.net["loads"])

    def loopSwitchedShunts(self):
        return list(self.net["switched_shunts"])

    def loopBusShunts(self):
        return list(self.net["bus_shunts"])

    def loopAreas(self):
        return list(self.net["areas"])

    def loopZones(self):
        return list(self.net["zones"])

    def numWarnMessages(self):
        return len(self.warnings)

    def loopWarningMessages(self):
        return [Element(message=text, level=1) for text in self.warnings]

    def _find(self, items, **wanted):
        for item in items:
            if all(getattr(item, key) == value for key, value in wanted.items()):
                return item
        return None

    def getBus(self, busNum):
        return self._find(self.net["buses"], number=busNum)

    def getGenerator(self, busNum, genId):
        return self._find(self.net["generators"], busNumber=busNum, id=genId)

    def getLoad(self, busNum, loadId):
        return self._find(self.net["loads"], busNumber=busNum, id=loadId)

    def getLine(self, frBus, toBus, cktId, addFlows=False):
        self._note("getLine", frBus=frBus, toBus=toBus, cktId=cktId, addFlows=addFlows)
        return self._find(self.net["lines"], fromBusNumber=frBus, toBusNumber=toBus, id=cktId)

    def getTransformer(self, frBus, toBus, cktId):
        return self._find(self.net["transformers"], fromBusNumber=frBus, toBusNumber=toBus, id=cktId)

    def getSwitchedShunt(self, busNum):
        return self._find(self.net["switched_shunts"], busNumber=busNum)

    def getBusShunt(self, busNum, shuntId):
        return self._find(self.net["bus_shunts"], busNumber=busNum, id=shuntId)

    def updateCase(self, element):
        self._note("updateCase")
        self.updated.append(element)


class FakeContingency:
    def __init__(self, name):
        self.name = name


class FakeContingencyAPI:
    """Stands in for pyPowerGEM.contingency.ContingencyAPI."""

    def __init__(self, tara=None):
        self.api = tara
        self.contingencies = []
        self.restores = 0
        self.fail_restore = False
        self.saved_net = None

    def loadContingencyFile(self, cont_fp, sub_fp=None):
        self.api._note("loadContingencyFile", cont_fp=cont_fp, sub_fp=sub_fp)
        text = Path(cont_fp).read_text(encoding="utf-8")
        self.contingencies = [FakeContingency(name) for name in re.findall(r"CONTINGENCY '([^']*)'", text)]

    def numContingencies(self):
        return len(self.contingencies)

    def loopContingencies(self):
        return list(self.contingencies)

    def getContingency(self, contName):
        return next((item for item in self.contingencies if item.name == contName), None)

    def applyContingency(self, contObj):
        self.api._note("applyContingency", contObj=contObj.name)
        self.saved_net = copy.deepcopy(self.api.net)
        self.api.effect = contObj.name
        if contObj.name == "OPEN 101-201":
            self.api.net["lines"][0].status = 0

    def restoreCase(self):
        self.api._note("restoreCase")
        self.restores += 1
        if self.fail_restore:
            raise RuntimeError("restore failed")
        self.api.net = self.saved_net
        self.api.effect = None


class FakeCaseComparison:
    """Stands in for pyPowerGEM.caseComparison.CaseComparison."""

    seen_threads = []

    def __init__(self, caseAFilePath, caseBFilePath, outputDirectory):
        self.paths = (caseAFilePath, caseBFilePath)
        self.output = Path(outputDirectory)

    def compareCases(self):
        FakeCaseComparison.seen_threads.append(threading.current_thread().name)
        return {"cases": self.paths}

    def writeAllComparisonReports(self, caseDiffObj):
        (self.output / "Comparison_Summary.csv").write_text("Item,Change,\n", encoding="utf-8")


class FakeTara:
    """Puts a fake pyPowerGEM package in sys.modules for one test."""

    def __init__(self, monkeypatch):
        self.created = []
        self.init_threads = []
        self.fail = None
        package = types.ModuleType("pyPowerGEM")
        package.__path__ = []
        package.__version__ = "2503.1"
        self.py_tara = types.ModuleType("pyPowerGEM.pyTARA")
        self.contingency = types.ModuleType("pyPowerGEM.contingency")
        self.contingency.ContingencyAPI = FakeContingencyAPI
        self.comparison = types.ModuleType("pyPowerGEM.caseComparison")
        self.comparison.CaseComparison = FakeCaseComparison
        package.pyTARA = self.py_tara
        package.contingency = self.contingency
        package.caseComparison = self.comparison
        monkeypatch.setitem(sys.modules, "pyPowerGEM", package)
        monkeypatch.setitem(sys.modules, "pyPowerGEM.pyTARA", self.py_tara)
        monkeypatch.setitem(sys.modules, "pyPowerGEM.contingency", self.contingency)
        monkeypatch.setitem(sys.modules, "pyPowerGEM.caseComparison", self.comparison)
        self.use(FakeTaraAPI)

    def use(self, base):
        """Make taraAPI() build a `base`, a FakeTaraAPI subclass; fails while self.fail is set."""
        fake = self

        class TaraAPI(base):
            def __init__(self, **kwargs):
                fake.init_threads.append(threading.current_thread().name)
                if fake.fail:
                    raise RuntimeError(fake.fail)
                super().__init__(**kwargs)
                fake.created.append(self)

        self.py_tara.taraAPI = TaraAPI

    @property
    def api(self):
        return self.created[-1]


@pytest.fixture
def fake_tara(monkeypatch, isolated_config):
    fake = FakeTara(monkeypatch)
    monkeypatch.setattr(tara_mcp, "_session", tara_mcp._Session())
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: None)
    return fake


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "small.raw"
    shutil.copyfile(CASE33, path)
    return path


@pytest.fixture
def opened(fake_tara, case_file):
    result = tara_mcp.open_case(str(case_file))
    assert result["status"] == "success", result
    return fake_tara.api


CON_TEXT = """CONTINGENCY 'OPEN 101-201'
 OPEN BRANCH FROM BUS 101 TO BUS 201 CKT 1
END
CONTINGENCY 'CLEAN'
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
CONTINGENCY 'DIVERGE'
 OPEN BRANCH FROM BUS 101 TO BUS 102 CKT 1
END
CONTINGENCY 'CRASH'
 REMOVE MACHINE 1 FROM BUS 301
END
"""


@pytest.fixture
def con_file(tmp_path):
    path = tmp_path / "screen.con"
    path.write_text(CON_TEXT, encoding="utf-8")
    return path


def test_status_without_pypowergem(monkeypatch, isolated_config):
    monkeypatch.setitem(sys.modules, "pyPowerGEM", None)
    monkeypatch.setattr(tara_mcp, "_session", tara_mcp._Session())
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: None)
    status = tara_mcp.get_tara_status()
    assert status["status"] == "success"
    assert status["pypowergem"]["installed"] is False
    assert status["engine"]["licensed"] is False
    assert "pyPowerGEM is not installed" in status["error"]
    assert "pypowergem-<version>-py3-none-any.whl" in status["error"]
    assert status["batch"] == {"tara_exe": None, "found_in": None}
    assert status["python"]["bits"] in (32, 64)


def test_a_failed_license_check_is_reported_and_retried(fake_tara):
    fake_tara.fail = "License not found"
    status = tara_mcp.get_tara_status()
    assert status["pypowergem"] == {"installed": True, "version": "2503.1", "location": None}
    assert status["engine"]["licensed"] is False
    assert "often a missing or invalid license" in status["error"]
    assert "RuntimeError: License not found" in status["error"]
    fake_tara.fail = None
    assert tara_mcp.get_tara_status()["engine"]["licensed"] is True
    assert len(fake_tara.created) == 1


def test_status_with_a_licensed_engine(fake_tara):
    status = tara_mcp.get_tara_status()
    assert status["engine"]["licensed"] is True
    assert status["engine"]["case"] is None
    assert status["error"].startswith("No tara.exe found")
    assert fake_tara.api.kwargs == {}
    assert fake_tara.init_threads and all(name.startswith("tara-engine") for name in fake_tara.init_threads)
    tara_mcp.get_tara_status()
    assert len(fake_tara.created) == 1


def test_the_configured_dll_is_passed_to_taraapi(fake_tara, monkeypatch, tmp_path):
    dll = tmp_path / "tara.dll"
    dll.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_DLL", str(dll))
    assert tara_mcp.get_tara_status()["engine"]["licensed"] is True
    assert fake_tara.api.kwargs == {"dllFilePath": str(dll)}
    monkeypatch.setattr(tara_mcp, "_session", tara_mcp._Session())
    monkeypatch.setenv("POWERMCP_TARA_DLL", str(tmp_path / "missing.dll"))
    with pytest.raises(tara_mcp.TaraError, match="configured TARA dll is not a file") as raised:
        tara_mcp._engine_call(tara_mcp._ensure_tara)
    assert "POWERMCP_TARA_DLL" in str(raised.value)


def test_engine_calls_run_on_one_named_thread(fake_tara):
    name = tara_mcp._engine_call(lambda: threading.current_thread().name)
    assert name.startswith("tara-engine")
    finished = []

    def nested_call():
        finished.append(tara_mcp._engine_call(lambda: tara_mcp._engine_call(lambda: threading.current_thread().name)))

    runner = threading.Thread(target=nested_call, daemon=True)
    runner.start()
    runner.join(timeout=5)
    assert finished == [name], "a nested engine call must run directly, not wait for the busy engine thread"
    assert tara_mcp._ENGINE._max_workers == 1


def test_describe_tara_api_lists_the_installed_methods(fake_tara):
    described = tara_mcp.describe_tara_api(name_filter="solve")
    assert described["target"] == "pyPowerGEM.pyTARA.taraAPI"
    assert described["methods"] == [{"name": "solveCase", "signature": "()", "doc": "Solve the loaded case."}]
    restore = tara_mcp.describe_tara_api("contingencyapi", "restore")
    assert [(method["name"], method["signature"]) for method in restore["methods"]] == [("restoreCase", "()")]
    assert tara_mcp.describe_tara_api("psspy") == {
        "status": "error",
        "message": "target must be taraAPI, ContingencyAPI or caseComparison.",
    }
    assert fake_tara.created == []


class RawOnly(FakeTaraAPI):
    """A pyPowerGEM whose only loader is loadRawCase."""

    loadPowerFlowCase = None

    def loadRawCase(self, caseFilePath, rawVer):
        self._note("loadRawCase", caseFilePath=caseFilePath, rawVer=rawVer)
        self.loaded = caseFilePath
        self._reset_case()


class OldSignature(RawOnly):
    """loadPowerFlowCase exists but takes other arguments."""

    def loadPowerFlowCase(self, path):
        raise AssertionError("open_case must not reach this body")


class NoLoader(FakeTaraAPI):
    loadPowerFlowCase = None


def test_open_case_loads_the_case_on_the_engine_thread(fake_tara, case_file):
    result = tara_mcp.open_case(str(case_file))
    assert result["status"] == "success"
    assert result["case"] == str(case_file)
    assert (result["loader"], result["raw_version"]) == ("loadPowerFlowCase", 33)
    assert result["counts"] == {"buses": 5, "branches": 3, "generators": 2, "loads": 1}
    assert result["swing_buses"] == [{"number": 101, "name": "NORTH", "area": 1}]
    api = fake_tara.api
    assert api.calls[0] == ("loadPowerFlowCase", {"caseFilePath": str(case_file), "version": None})
    assert api.threads and all(name.startswith("tara-engine") for name in api.threads)


def test_open_case_falls_back_to_load_raw_case(fake_tara, case_file):
    fake_tara.use(RawOnly)
    result = tara_mcp.open_case(str(case_file))
    assert (result["loader"], result["raw_version"]) == ("loadRawCase", 33)
    assert fake_tara.api.calls[0] == ("loadRawCase", {"caseFilePath": str(case_file), "rawVer": 33})


def test_open_case_falls_back_when_load_power_flow_case_takes_other_arguments(fake_tara, case_file):
    fake_tara.use(OldSignature)
    result = tara_mcp.open_case(str(case_file), version=34)
    assert (result["loader"], result["raw_version"]) == ("loadRawCase", 34)
    assert fake_tara.api.calls[0] == ("loadRawCase", {"caseFilePath": str(case_file), "rawVer": 34})


def test_open_case_names_the_load_methods_when_none_fits(fake_tara, case_file):
    fake_tara.use(NoLoader)
    assert tara_mcp.open_case(str(case_file)) == {
        "status": "error",
        "message": "Cannot load small.raw with this pyPowerGEM. Its load* methods: none.",
    }


def test_open_case_checks_the_path_before_starting_tara(fake_tara, tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("POWERIO_MCP_ALLOWED_ROOTS", str(allowed))
    outside = tara_mcp.open_case(str(tmp_path / "outside.raw"))
    assert outside["status"] == "error"
    assert "outside allowed MCP roots" in outside["message"]
    missing = allowed / "missing.raw"
    assert tara_mcp.open_case(str(missing)) == {"status": "error", "message": f"Case file not found: {missing}"}
    assert fake_tara.created == []


def test_save_case_writes_a_new_raw_file(opened, case_file, tmp_path):
    out = tmp_path / "saved.raw"
    result = tara_mcp.save_case(str(out), 33)
    assert result == {"status": "success", "saved": str(out), "raw_version": 33, "source_case": str(case_file)}
    assert out.read_text(encoding="utf-8") == "saved\n"
    assert opened.saved == [(str(out), 33)]
    assert "never overwrites it" in tara_mcp.save_case(str(case_file))["message"]
    assert tara_mcp.save_case(str(tmp_path / "x.sav"))["message"] == (
        "save_case writes PSS/E RAW, so out_path must end in .raw."
    )
    assert tara_mcp.save_case(str(out), raw_version=32)["message"] == "raw_version must be 33, 34 or 35."


def test_save_case_needs_an_open_case(fake_tara, tmp_path):
    assert tara_mcp.save_case(str(tmp_path / "out.raw")) == {
        "status": "error",
        "message": "No case is open: call open_case first.",
    }


def test_apply_inch_file_changes_the_case(opened, tmp_path):
    inch = tmp_path / "change.inch"
    inch.write_text("/ an INCH file\n", encoding="utf-8")
    result = tara_mcp.apply_inch_file(str(inch))
    assert result["next_step"] == "Call solve_case: the changed case is not solved yet."
    assert opened.calls[-1] == ("applyInchFile", {"inchFilePath": str(inch)})
    assert tara_mcp._session.unsaved_edits is True
    missing = tara_mcp.apply_inch_file(str(tmp_path / "missing.inch"))
    assert missing["message"].startswith("INCH file not found")


def test_open_case_without_pypowergem(monkeypatch, isolated_config, case_file):
    monkeypatch.setitem(sys.modules, "pyPowerGEM", None)
    monkeypatch.setattr(tara_mcp, "_session", tara_mcp._Session())
    result = tara_mcp.open_case(str(case_file))
    assert result["status"] == "error"
    assert "pyPowerGEM is not installed in this Python" in result["message"]


class NoFlowsArgument(FakeTaraAPI):
    """An older getLine without the addFlows argument."""

    def getLine(self, frBus, toBus, cktId):
        return super().getLine(frBus, toBus, cktId)


def test_list_elements_pages_filters_and_skips_methods(opened):
    buses = tara_mcp.list_elements("bus", limit=2)
    assert (buses["total"], len(buses["elements"])) == (5, 2)
    assert buses["elements"][0]["name"] == "NORTH"
    assert "describe" not in buses["elements"][0]
    lines = tara_mcp.list_elements("LINE", bus_number=201)
    assert [(line["fromBusNumber"], line["toBusNumber"]) for line in lines["elements"]] == [(101, 201), (201, 205)]
    assert tara_mcp.list_elements("line", bus_number=201, offset=1)["elements"][0]["toBusNumber"] == 205
    assert tara_mcp.list_elements("area", bus_number=1)["message"] == "bus_number does not apply to areas and zones."
    assert "must be one of bus, line" in tara_mcp.list_elements("breaker")["message"]
    assert tara_mcp.list_elements("bus", limit=0)["message"] == "limit must be 1 or more."


def test_get_element_reads_one_element(opened):
    line = tara_mcp.get_element("line", from_bus=201, to_bus=101)
    assert line["element"]["pFlowFrom"] == 80.0
    assert ("getLine", {"frBus": 201, "toBus": 101, "cktId": "1", "addFlows": True}) in opened.calls
    assert tara_mcp.get_element("generator", bus_number=301)["element"]["pGen"] == 100.0
    assert tara_mcp.get_element("switched_shunt", bus_number=205)["element"]["bInitial"] == 0.0
    assert tara_mcp.get_element("bus_shunt", bus_number=205)["element"]["b"] == 10.0
    assert tara_mcp.get_element("transformer", from_bus=101, to_bus=102)["element"]["tap"] == 1.0
    assert tara_mcp.get_element("load", bus_number=101)["message"] == "No load '1' at bus 101 in the case."
    assert tara_mcp.get_element("line", from_bus=101)["message"] == "A line needs from_bus and to_bus (and ckt)."
    assert tara_mcp.get_element("generator")["message"] == "A generator needs bus_number."
    assert tara_mcp.get_element("zone")["message"] == "Areas and zones are listed, not fetched: use list_elements."


def test_get_element_retries_get_line_without_add_flows(fake_tara, case_file):
    fake_tara.use(NoFlowsArgument)
    tara_mcp.open_case(str(case_file))
    line = tara_mcp.get_element("line", from_bus=101, to_bus=201)
    assert line["status"] == "success"
    assert line["element"]["name"] == "N-S"


def test_warnings_and_case_summary(opened):
    assert tara_mcp.get_warnings() == {
        "status": "success",
        "total": 1,
        "returned": 1,
        "warnings": [{"level": 1, "message": "Bus 999 is isolated"}],
    }
    assert tara_mcp.get_warnings(limit=0)["message"] == "limit must be between 1 and 500."
    summary = tara_mcp.get_case_summary()
    assert summary["generation"] == {"in_service": 2, "p_mw": 300.0}
    assert summary["load"] == {"in_service": 1, "constant_power_p_mw": 100.0}
    assert summary["warnings"] == 1
    assert "voltage_pu" not in summary
    tara_mcp.solve_case()
    assert tara_mcp.get_case_summary()["voltage_pu"] == {"min": 0.97, "max": 1.03, "mean": 1.0}


def test_solve_case_reports_convergence(opened):
    assert tara_mcp.solve_case() == {"status": "success", "converged": True, "iterations": 4}
    opened.effect = "DIVERGE"
    diverged = tara_mcp.solve_case()
    assert (diverged["converged"], diverged["iterations"]) == (False, 50)
    assert "undo arguments" in diverged["advice"]
    assert "open the case again" in diverged["advice"]
    opened.effect = "CRASH"
    assert tara_mcp.solve_case() == {"status": "error", "message": "RuntimeError: solver crashed"}
    assert tara_mcp._session.last_solve is None


def test_check_violations_screens_the_solved_case(opened):
    assert tara_mcp.check_violations()["message"] == "The case is not solved: call solve_case first."
    tara_mcp.solve_case()
    clean = tara_mcp.check_violations()
    assert (clean["voltage_violations"], clean["thermal_violations"]) == (0, 0)
    assert "MVA screen" in clean["note"]
    tight = tara_mcp.check_violations(v_lo=0.98, loading_limit=70)
    assert [(row["bus"], row["side"], row["deviation_pu"]) for row in tight["voltage"]] == [(205, "low", 0.01)]
    assert [(row["type"], row["from_bus"], row["to_bus"], row["loading_pct"]) for row in tight["thermal"]] == [
        ("line", 101, 201, 80.0),
        ("transformer", 101, 102, 75.0),
    ]
    lte = tara_mcp.check_violations(rating_set="lte", loading_limit=50)
    assert [row["loading_pct"] for row in lte["thermal"]] == [72.73, 71.43]
    assert lte["rating_set"] == "LTE"


def test_check_violations_refuses_bad_limits_and_a_diverged_case(opened):
    tara_mcp.solve_case()
    assert tara_mcp.check_violations(v_lo=1.1)["message"] == (
        "Voltage limits need 0.5 <= v_lo < v_hi <= 1.5 per unit."
    )
    assert tara_mcp.check_violations(loading_limit=0)["message"] == "loading_limit must be above 0."
    assert tara_mcp.check_violations(rating_set="X")["message"] == (
        "rating_set must be NORM, LTE or STE (rate A, B or C)."
    )
    assert tara_mcp.check_violations(max_rows=0)["message"] == "max_rows must be between 1 and 500."
    opened.effect = "DIVERGE"
    tara_mcp.solve_case()
    assert tara_mcp.check_violations()["message"].startswith("The last solve did not converge")


class NoAngle(FakeTaraAPI):
    """A transformer without any phase-angle attribute."""

    def _reset_case(self):
        super()._reset_case()
        del self.net["transformers"][0].angle


class FailingUpdate(FakeTaraAPI):
    def updateCase(self, element):
        raise RuntimeError("update refused")


def test_set_generator_changes_and_undoes(opened):
    tara_mcp.solve_case()
    result = tara_mcp.set_generator(301, p_mw=80, status=0)
    assert result["status"] == "success"
    assert result["element"] == "generator '1' at bus 301"
    assert result["previous"] == {"pGen": 100.0, "qGen": 10.0, "status": 1}
    assert result["new"] == {"pGen": 80.0, "qGen": 10.0, "status": 0}
    assert result["undo"] == {
        "tool": "set_generator",
        "arguments": {"bus_number": 301, "gen_id": "1", "p_mw": 100.0, "status": 1},
    }
    assert opened.updated[-1].pGen == 80.0
    assert tara_mcp._session.unsaved_edits is True
    assert tara_mcp._session.last_solve is None
    undone = tara_mcp.set_generator(**result["undo"]["arguments"])
    assert undone["new"] == {"pGen": 100.0, "qGen": 10.0, "status": 1}


def test_edits_check_their_arguments(opened):
    checks = [
        (tara_mcp.set_generator(301), "Give at least one of p_mw, q_mvar or status."),
        (tara_mcp.set_generator(301, status=2), "status must be 0 (out of service) or 1 (in service)."),
        (tara_mcp.set_generator(205, p_mw=1), "No generator '1' at bus 205."),
        (
            tara_mcp.set_load(201, scale=0.5, p_mw=1),
            "scale multiplies every P and Q component, so it cannot be combined with p_mw or q_mvar.",
        ),
        (tara_mcp.set_load(201, scale=0), "scale must be positive."),
        (tara_mcp.set_load(201), "Give at least one of scale, p_mw, q_mvar or status."),
        (tara_mcp.set_load(205, p_mw=1), "No load '1' at bus 205."),
        (tara_mcp.set_switched_shunt(205), "Give at least one of status or b_init."),
        (tara_mcp.set_switched_shunt(101, status=0), "No switched shunt at bus 101."),
        (tara_mcp.set_transformer(101, 102), "Give at least one of tap, angle_deg or status."),
        (tara_mcp.set_transformer(101, 999, tap=1.0), "No transformer 101-999 circuit 1 in the case."),
        (tara_mcp.set_branch_status(101, 999, status=0), "No line 101-999 circuit 1 in the case."),
        (tara_mcp.set_branch_status(101, 201, status=5), "status must be 0 (out of service) or 1 (in service)."),
    ]
    for result, message in checks:
        assert result == {"status": "error", "message": message}
    assert opened.updated == []


def test_set_load_scales_every_component(opened):
    result = tara_mcp.set_load(201, scale=0.5)
    new = result["new"]
    assert (new["pConstantPower"], new["qConstantPower"], new["pConstantCurrent"]) == (50.0, 25.0, 5.0)
    assert result["undo"] == {"tool": "set_load", "arguments": {"bus_number": 201, "load_id": "1", "scale": 2.0}}
    tara_mcp.set_load(**result["undo"]["arguments"])
    assert opened.net["loads"][0].pConstantPower == 100.0


def test_set_load_sets_p_and_status(opened):
    result = tara_mcp.set_load(201, p_mw=120, status=0)
    assert (result["new"]["pConstantPower"], result["new"]["status"]) == (120, 0)
    assert result["undo"]["arguments"] == {"bus_number": 201, "load_id": "1", "p_mw": 100.0, "status": 1}


def test_set_switched_shunt(opened):
    result = tara_mcp.set_switched_shunt(205, b_init=30)
    assert result["previous"] == {"status": 1, "bInitial": 0.0}
    assert result["new"] == {"status": 1, "bInitial": 30.0}
    assert result["undo"]["arguments"] == {"bus_number": 205, "b_init": 0.0}


def test_set_transformer_finds_either_bus_order(opened):
    result = tara_mcp.set_transformer(102, 101, tap=1.05, angle_deg=-5)
    assert (result["new"]["tap"], result["new"]["angle"]) == (1.05, -5.0)
    assert result["undo"]["arguments"] == {"from_bus": 102, "to_bus": 101, "ckt": "1", "tap": 1.0, "angle_deg": 0.0}


def test_set_transformer_names_the_missing_angle_attribute(fake_tara, case_file):
    fake_tara.use(NoAngle)
    tara_mcp.open_case(str(case_file))
    result = tara_mcp.set_transformer(101, 102, angle_deg=5)
    assert result["status"] == "error"
    assert result["message"].startswith("This transformer has none of angle, phaseShift, shiftAngle, angleDegrees;")


def test_set_branch_status_opens_a_line(opened):
    result = tara_mcp.set_branch_status(201, 101, status=0)
    assert result["new"] == {"status": 0}
    assert result["undo"]["arguments"] == {"from_bus": 201, "to_bus": 101, "ckt": "1", "status": 1}
    assert opened.net["lines"][0].status == 0


def test_a_failed_update_puts_the_old_values_back(fake_tara, case_file):
    fake_tara.use(FailingUpdate)
    tara_mcp.open_case(str(case_file))
    result = tara_mcp.set_generator(101, p_mw=50)
    assert result["status"] == "error"
    assert result["message"].startswith("updateCase failed (RuntimeError: update refused)")
    assert "old values were put back on the element" in result["message"]
    assert "may be partly changed" in result["message"]
    assert fake_tara.api.net["generators"][0].pGen == 200.0


class WithContingencyAttribute(FakeTaraAPI):
    """A taraAPI that carries its own ContingencyAPI instance."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.ContingencyAPI = FakeContingencyAPI(tara=self)


def test_load_and_list_contingencies(opened, con_file):
    assert tara_mcp.list_contingencies()["message"] == "No contingencies are loaded: call load_contingencies first."
    loaded = tara_mcp.load_contingencies(str(con_file))
    assert loaded["count"] == 4
    assert loaded["first_names"] == ["OPEN 101-201", "CLEAN", "DIVERGE", "CRASH"]
    assert opened.calls[-1] == ("loadContingencyFile", {"cont_fp": str(con_file), "sub_fp": None})
    assert tara_mcp.list_contingencies(offset=1, limit=2)["names"] == ["CLEAN", "DIVERGE"]
    assert tara_mcp.list_contingencies(name_filter="open")["names"] == ["OPEN 101-201"]
    assert tara_mcp.get_tara_status()["engine"]["contingencies"] == 4


def test_an_attached_contingency_api_is_used(fake_tara, case_file, con_file):
    fake_tara.use(WithContingencyAttribute)
    tara_mcp.open_case(str(case_file))
    assert tara_mcp.load_contingencies(str(con_file))["count"] == 4
    assert tara_mcp._session.cont_api is fake_tara.api.ContingencyAPI


def test_run_contingencies_screens_and_restores(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    tara_mcp.solve_case()
    result = tara_mcp.run_contingencies()
    counts = result["counts"]
    assert (counts["run"], counts["converged"], counts["diverged"], counts["errors"], counts["with_violations"]) == (
        4,
        2,
        1,
        1,
        1,
    )
    assert [entry["contingency"] for entry in result["results"]] == ["DIVERGE", "CRASH", "OPEN 101-201"]
    crash = result["results"][1]
    assert (crash["outcome"], crash["error"]) == ("error", "RuntimeError: solver crashed")
    opened_line = result["results"][2]
    assert opened_line["worst_thermal"][0]["loading_pct"] == 130.0
    assert opened_line["worst_voltage"][0]["bus"] == 205
    assert tara_mcp._session.cont_api.restores == 4
    assert opened.net["lines"][0].status == 1
    assert tara_mcp._session.last_solve is None
    assert "run_batch_contingency_analysis" in result["note"]


def test_run_contingencies_selects_names_and_caps(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies(contingency_names=["clean", "crash", "nope"], max_contingencies=1)
    assert (result["counts"]["run"], result["counts"]["skipped_over_cap"]) == (1, 1)
    assert result["names_not_found"] == ["nope"]
    assert result["results"] == []
    assert tara_mcp.run_contingencies(max_contingencies=0)["message"] == "max_contingencies must be 1 or more."


def test_run_single_contingency(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_single_contingency("open 101-201")
    assert (result["contingency"], result["outcome"]) == ("OPEN 101-201", "violations")
    assert (result["voltage_violations"], result["thermal_violations"]) == (1, 1)
    assert result["thermal"][0]["from_bus"] == 201
    assert result["next_step"] == "The case was restored. Call solve_case before check_violations."
    assert tara_mcp.run_single_contingency("OPEN 101-20")["message"] == (
        "No contingency named 'OPEN 101-20' is loaded. Close names: OPEN 101-201."
    )


def test_a_failed_restore_closes_the_case(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    tara_mcp._session.cont_api.fail_restore = True
    result = tara_mcp.run_single_contingency("CLEAN")
    assert result["message"].startswith("restoreCase failed after contingency 'CLEAN' (restore failed)")
    assert tara_mcp.get_case_summary()["message"] == "No case is open: call open_case first."


class OldCaseComparison(FakeCaseComparison):
    """The argument names of the licensed prototype."""

    def __init__(self, caseFilePath1, caseFilePath2, outputDirectory):
        super().__init__(caseFilePath1, caseFilePath2, outputDirectory)


def test_compare_cases_writes_reports_and_closes_the_case(opened, case_file, tmp_path):
    other = tmp_path / "other.raw"
    shutil.copyfile(case_file, other)
    result = tara_mcp.compare_cases(str(case_file), str(other), str(tmp_path / "compare"))
    assert result["status"] == "success"
    assert result["reports"] == [str(tmp_path / "compare" / "Comparison_Summary.csv")]
    assert result["closed_case"] == str(case_file)
    assert "open it again" in result["next_step"]
    assert tara_mcp._session.case_path is None


def test_compare_cases_refuses_while_edits_are_unsaved(opened, case_file, tmp_path):
    tara_mcp.set_generator(101, p_mw=150)
    result = tara_mcp.compare_cases(str(case_file), str(case_file), str(tmp_path / "compare"))
    assert result["status"] == "error"
    assert result["message"].startswith("The open case has unsaved edits.")
    assert tara_mcp._session.case_path == str(case_file)


def test_compare_cases_accepts_the_older_argument_names(fake_tara, case_file, tmp_path):
    fake_tara.comparison.CaseComparison = OldCaseComparison
    result = tara_mcp.compare_cases(str(case_file), str(case_file), str(tmp_path / "compare"))
    assert result["status"] == "success"
    assert result["closed_case"] is None
    assert "next_step" not in result


def _fake_tara_run(exe, job_dir, timeout_s):
    """Stands in for tara_batch.run_tara: copies the fixture job's reports and log into the job."""
    for report in (JOB / "Results").iterdir():
        shutil.copyfile(report, Path(job_dir) / "Results" / report.name)
    shutil.copyfile(JOB / "tara.log", Path(job_dir) / "tara.log")
    return {
        "command": [str(exe), "%read", "run.dir"],
        "cwd": str(job_dir),
        "return_code": 0,
        "seconds": 1.0,
        "timed_out": False,
    }


def test_a_dry_run_writes_the_job_folder_only(fake_tara, tmp_path, monkeypatch):
    def must_not_run(*args, **kwargs):
        raise AssertionError("a dry run must not start tara.exe")

    monkeypatch.setattr(tara_batch, "run_tara", must_not_run)
    result = tara_mcp.run_batch_contingency_analysis(
        str(CASE33), str(CON), output_dir=str(tmp_path / "runs"), dry_run=True
    )
    assert (result["status"], result["dry_run"]) == ("success", True)
    job = Path(result["job_dir"])
    assert job.parent == tmp_path / "runs"
    assert (job / "run.dir").is_file()
    assert result["command"] == ["tara.exe", "%read", "run.dir"]
    assert result["cwd"] == str(job)
    assert result["manifest"]["contingencies"]["selected"] == 3


def test_a_batch_run_runs_tara_and_summarizes_its_reports(fake_tara, tmp_path, monkeypatch):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(exe))
    monkeypatch.setattr(tara_batch, "run_tara", _fake_tara_run)
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(tmp_path / "runs"))
    assert result["status"] == "success", result.get("message")
    assert result["run"]["found_in"] == "config"
    assert result["run"]["finished"] is True
    assert result["run"]["log_problems"] == []
    thermal = result["summary"]["thermal"]
    assert thermal["violations"] == 2
    assert thermal["worst"][1]["contingency_original"] == "O'BRIEN TIE"
    record = json.loads((Path(result["job_dir"]) / "job.json").read_text(encoding="utf-8"))
    assert set(record) == {"manifest", "run", "summary"}


def test_a_failed_batch_run_reports_the_log_problem(fake_tara, tmp_path, monkeypatch):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(exe))

    def unlicensed(exe_path, job_dir, timeout_s):
        (Path(job_dir) / "tara.log").write_text("Unable to validate license\n", encoding="utf-8")
        return {
            "command": [str(exe_path), "%read", "run.dir"],
            "cwd": str(job_dir),
            "return_code": 1,
            "seconds": 0.5,
            "timed_out": False,
        }

    monkeypatch.setattr(tara_batch, "run_tara", unlicensed)
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(tmp_path / "runs"))
    assert result["status"] == "error"
    assert result["message"].startswith("TARA reported a problem (license)")
    assert result["run"]["log_tail"] == ["Unable to validate license"]
    assert result["summary"]["missing_reports"]


def test_without_tara_exe_the_job_folder_is_left_ready(fake_tara, tmp_path):
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(tmp_path / "runs"))
    assert result["status"] == "error"
    assert result["message"].startswith("No tara.exe found")
    assert (Path(result["job_dir"]) / "run.dir").is_file()
    assert result["command"] == ["tara.exe", "%read", "run.dir"]


def test_one_batch_runs_at_a_time(fake_tara, tmp_path):
    runs = tmp_path / "runs"
    tara_mcp._BATCH_LOCK.acquire()
    try:
        busy = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(runs))
        assert busy == {
            "status": "error",
            "message": "A batch run is already in progress; this server runs one at a time.",
        }
        assert not runs.exists()
        dry = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(runs), dry_run=True)
        assert dry["status"] == "success"
    finally:
        tara_mcp._BATCH_LOCK.release()


def test_batch_inputs_are_checked_before_anything_is_written(fake_tara, tmp_path, monkeypatch):
    runs = tmp_path / "runs"

    def run(**options):
        return tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(runs), **options)

    assert run(timeout_s=10)["message"] == "timeout_s must be between 60 and 86400 seconds."
    assert run(loading_cutoff=20)["message"] == "loading_cutoff must be between 50 and 200 percent."
    assert run(max_contingencies=0)["message"] == "max_contingencies must be 1 or more."
    assert not runs.exists()
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("POWERIO_MCP_ALLOWED_ROOTS", str(allowed))
    refused = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(allowed), dry_run=True)
    assert "outside allowed MCP roots" in refused["message"]


def test_the_default_job_root_is_the_powermcp_runs_folder(fake_tara, isolated_config):
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), dry_run=True)
    assert Path(result["job_dir"]).parent == isolated_config / "runs" / "tara"


def test_summarize_batch_results_reads_a_job_folder(fake_tara):
    result = tara_mcp.summarize_batch_results(str(JOB), top=2)
    assert result["status"] == "success"
    assert result["stem"] == "case33"
    assert result["summary"]["thermal"]["violations"] == 2
    assert len(result["summary"]["thermal"]["worst"]) == 2
    assert result["log"] == {"problems": [], "finished": True}
    assert tara_mcp.summarize_batch_results(str(JOB), top=0)["message"] == "top must be between 1 and 100."


def test_read_tara_report_pages_a_report(fake_tara):
    result = tara_mcp.read_tara_report(
        str(JOB / "Results" / "ConThermal_case33.csv"),
        columns=["Cont Name", "Final AC %Loading"],
        sort_by="Final AC %Loading",
        limit=1,
    )
    assert result["status"] == "success"
    assert result["rows"] == [{"Cont Name": "LINE 1-2 CKT 1", "Final AC %Loading": "113.00"}]
    assert tara_mcp.read_tara_report(str(JOB / "tara.log")) == {
        "status": "error",
        "message": "tara.log is not a .csv report.",
    }


def test_every_tool_is_registered():
    names = sorted(tool.name for tool in asyncio.run(tara_mcp.mcp.list_tools()))
    assert names == sorted(
        [
            "get_tara_status",
            "describe_tara_api",
            "open_case",
            "save_case",
            "apply_inch_file",
            "get_case_summary",
            "list_elements",
            "get_element",
            "get_warnings",
            "solve_case",
            "check_violations",
            "set_generator",
            "set_load",
            "set_switched_shunt",
            "set_transformer",
            "set_branch_status",
            "load_contingencies",
            "list_contingencies",
            "run_contingencies",
            "run_single_contingency",
            "compare_cases",
            "run_batch_contingency_analysis",
            "summarize_batch_results",
            "read_tara_report",
        ]
    )


def test_a_tara_exe_that_cannot_start_names_the_kept_job_folder(fake_tara, tmp_path, monkeypatch):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(exe))

    def cannot_start(exe_path, job_dir, timeout_s):
        raise tara_batch.BatchError(f"{exe_path} could not be started: access denied")

    monkeypatch.setattr(tara_batch, "run_tara", cannot_start)
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(tmp_path / "runs"))
    assert result["status"] == "error"
    job = Path(result["job_dir"])
    assert job.parent == tmp_path / "runs"
    assert (job / "run.dir").is_file()
    assert "could not be started" in result["message"]
    assert str(job) in result["message"]
    assert result["command"] == [str(exe), "%read", "run.dir"]


def test_read_tara_report_takes_numeric_where_values_and_a_bare_column_name(fake_tara):
    report = str(JOB / "Results" / "ConThermal_case33.csv")
    first = tara_mcp.read_tara_report(report, limit=1)
    assert first["status"] == "success"
    assert {"table", "next_offset", "caveats", "other_tables"} <= set(first)
    assert isinstance(first["rows"][0], dict)
    wanted = first["rows"][0]["Cont ID"]

    async def call(arguments):
        result = await tara_mcp.mcp.call_tool("read_tara_report", {"report_path": report, **arguments})
        assert not result.is_error, result.content
        return result.structured_content["result"]

    numeric = asyncio.run(call({"where": {"Cont ID": int(float(wanted))}, "columns": "Cont Name", "table": 0}))
    assert numeric["status"] == "success", numeric
    assert numeric["columns"] == ["Cont Name"]
    assert numeric["rows"] and all(set(row) == {"Cont Name"} for row in numeric["rows"])
    bad_table = tara_mcp.read_tara_report(report, table=5)
    assert bad_table["status"] == "error"


# ---------------------------------------------------------------------------
# Fix round: import failures, engine invariants, non-finite numbers, open order
# ---------------------------------------------------------------------------


def _break_pytara_import(fake_tara, monkeypatch, tmp_path, source):
    """Make `from pyPowerGEM import pyTARA` run a real module whose source is given."""
    folder = tmp_path / "brokenpkg"
    folder.mkdir()
    (folder / "pyTARA.py").write_text(source, encoding="utf-8")
    package = sys.modules["pyPowerGEM"]
    package.__path__ = [str(folder)]
    del package.pyTARA
    monkeypatch.delitem(sys.modules, "pyPowerGEM.pyTARA")


def test_an_installed_pypowergem_that_cannot_be_imported_says_so(fake_tara, monkeypatch, tmp_path):
    _break_pytara_import(fake_tara, monkeypatch, tmp_path, "import not_a_real_dependency_of_pypowergem\n")
    status = tara_mcp.get_tara_status()
    assert status["pypowergem"]["installed"] is True
    message = status["error"]
    assert message.startswith("pyPowerGEM is installed but cannot be imported in this Python")
    assert "not_a_real_dependency_of_pypowergem" in message
    assert "not installed" not in message
    assert "check its dependencies" in message


def test_any_other_error_while_importing_pypowergem_is_wrapped_the_same_way(fake_tara, monkeypatch, tmp_path):
    _break_pytara_import(fake_tara, monkeypatch, tmp_path, 'raise OSError("tara.dll is not a valid Win32 application")\n')
    message = tara_mcp.get_tara_status()["error"]
    assert message.startswith("pyPowerGEM is installed but cannot be imported in this Python")
    assert "OSError: tara.dll is not a valid Win32 application" in message
    assert tara_mcp.open_case(str(CASE33))["message"].startswith("pyPowerGEM is installed but cannot be imported")


class ExitsOnLicense(FakeTaraAPI):
    def __init__(self, **kwargs):
        raise SystemExit(3)


class ExitsOnSolve(FakeTaraAPI):
    def solveCase(self):
        raise SystemExit(1)


def test_a_system_exit_from_the_vendor_package_is_an_error_result(fake_tara, case_file):
    fake_tara.use(ExitsOnLicense)
    status = tara_mcp.get_tara_status()
    assert status["engine"]["licensed"] is False
    assert "SystemExit" in status["error"]
    fake_tara.use(ExitsOnSolve)
    assert tara_mcp.open_case(str(case_file))["status"] == "success"
    result = tara_mcp.solve_case()
    assert result == {"status": "error", "message": "SystemExit: 1"}


def test_a_malformed_config_file_is_named(fake_tara, isolated_config):
    config = isolated_config / "config.toml"
    config.write_text("tara = [\n", encoding="utf-8")
    message = tara_mcp.get_tara_status()["error"]
    assert str(config) in message
    assert "not valid TOML" in message


def test_the_advice_for_a_missing_exe_depends_on_where_it_was_configured(fake_tara, isolated_config, monkeypatch):
    missing = str(isolated_config / "missing" / "tara.exe")
    (isolated_config / "config.toml").write_text("[tara]\nexe = " + json.dumps(missing) + "\n", encoding="utf-8")
    with pytest.raises(tara_mcp.TaraError) as from_file:
        tara_mcp._configured("exe")
    assert "powermcp config set tara.exe" in str(from_file.value)
    assert "POWERMCP_TARA_EXE" not in str(from_file.value)
    monkeypatch.setenv("POWERMCP_TARA_EXE", missing)
    with pytest.raises(tara_mcp.TaraError) as from_env:
        tara_mcp._configured("exe")
    assert "POWERMCP_TARA_EXE" in str(from_env.value)
    assert "unset" in str(from_env.value)


def test_describe_tara_api_runs_on_the_engine_thread(fake_tara, monkeypatch):
    seen = []
    real = tara_mcp.importlib.import_module

    def spy(name, *args, **kwargs):
        seen.append(threading.current_thread().name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(tara_mcp.importlib, "import_module", spy)
    assert tara_mcp.describe_tara_api(name_filter="solve")["status"] == "success"
    assert seen and all(name.startswith("tara-engine") for name in seen)


def test_describe_tara_api_ignores_case_and_lists_attributes(fake_tara):
    described = tara_mcp.describe_tara_api(name_filter="SOLVE")
    assert [method["name"] for method in described["methods"]] == ["solveCase"]
    assert described["attributes"] == []


def test_describe_tara_api_on_a_module_skips_what_the_module_imported(fake_tara, monkeypatch):
    monkeypatch.setattr(FakeCaseComparison, "__module__", "pyPowerGEM.caseComparison")
    fake_tara.comparison.os = os
    fake_tara.comparison.Path = Path
    fake_tara.comparison.LIMIT = 5
    described = tara_mcp.describe_tara_api("caseComparison")
    assert described["target"] == "pyPowerGEM.caseComparison"
    assert [method["name"] for method in described["methods"]] == ["CaseComparison"]
    assert "os" not in described["attributes"]
    assert "Path" not in [method["name"] for method in described["methods"]]
    assert described["attributes"] == ["LIMIT"]


# --- R1: non-finite numbers ---

NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    "call, name",
    [
        (lambda: tara_mcp.set_generator(301, p_mw=NAN), "p_mw"),
        (lambda: tara_mcp.set_generator(301, q_mvar=INF), "q_mvar"),
        (lambda: tara_mcp.set_load(201, scale=INF), "scale"),
        (lambda: tara_mcp.set_load(201, scale=NAN), "scale"),
        (lambda: tara_mcp.set_load(201, p_mw=NAN), "p_mw"),
        (lambda: tara_mcp.set_load(201, q_mvar=-INF), "q_mvar"),
        (lambda: tara_mcp.set_switched_shunt(205, b_init=NAN), "b_init"),
        (lambda: tara_mcp.set_transformer(101, 102, tap=INF), "tap"),
        (lambda: tara_mcp.set_transformer(101, 102, angle_deg=NAN), "angle_deg"),
        (lambda: tara_mcp.check_violations(loading_limit=NAN), "loading_limit"),
        (lambda: tara_mcp.check_violations(loading_limit=INF), "loading_limit"),
        (lambda: tara_mcp.check_violations(v_hi=INF), "v_hi"),
        (lambda: tara_mcp.check_violations(v_lo=NAN), "v_lo"),
        (lambda: tara_mcp.run_contingencies(v_hi=INF), "v_hi"),
        (lambda: tara_mcp.run_contingencies(loading_limit=NAN), "loading_limit"),
        (lambda: tara_mcp.run_single_contingency("X", v_lo=NAN), "v_lo"),
    ],
)
def test_non_finite_numbers_are_refused(opened, call, name):
    assert call() == {"status": "error", "message": f"{name} must be a finite number."}
    assert opened.updated == []
    assert tara_mcp._session.unsaved_edits is False


def test_a_scale_whose_undo_would_not_be_finite_is_refused(opened):
    result = tara_mcp.set_load(201, scale=1e-320)
    assert result["status"] == "error"
    assert "scale" in result["message"]
    assert opened.updated == []
    assert opened.net["loads"][0].pConstantPower == 100.0


def test_a_nan_string_through_the_sdk_changes_nothing(opened):
    async def call(name, arguments):
        result = await tara_mcp.mcp.call_tool(name, arguments)
        assert not result.is_error, result.content
        return result.structured_content["result"]

    generator = asyncio.run(call("set_generator", {"bus_number": 301, "p_mw": "nan"}))
    assert generator == {"status": "error", "message": "p_mw must be a finite number."}
    load = asyncio.run(call("set_load", {"bus_number": 201, "scale": "inf"}))
    assert load == {"status": "error", "message": "scale must be a finite number."}
    assert asyncio.run(call("check_violations", {"loading_limit": "nan"}))["status"] == "error"
    assert opened.updated == []
    assert opened.net["generators"][1].pGen == 100.0


# --- R2: a refused open keeps the open case ---


def test_a_refused_open_keeps_the_open_edited_case(fake_tara, case_file, tmp_path):
    fake_tara.use(RawOnly)
    assert tara_mcp.open_case(str(case_file))["status"] == "success"
    assert tara_mcp.set_generator(101, p_mw=150)["status"] == "success"
    bad_header = tmp_path / "bad.raw"
    bad_header.write_text("this is not a RAW header\n", encoding="utf-8")
    other_suffix = tmp_path / "case.sav"
    other_suffix.write_bytes(b"x")
    for refused in (bad_header, other_suffix):
        result = tara_mcp.open_case(str(refused))
        assert result["status"] == "error", result
        assert tara_mcp._session.case_path == str(case_file)
        assert tara_mcp._session.unsaved_edits is True
    assert tara_mcp.get_case_summary()["status"] == "success"
    assert fake_tara.api.net["generators"][0].pGen == 150
    assert [name for name, _ in fake_tara.api.calls if name.startswith("load")] == ["loadRawCase"]


def test_the_bad_header_error_on_the_raw_loader_path_suggests_version(fake_tara, tmp_path):
    fake_tara.use(RawOnly)
    bad_header = tmp_path / "bad.raw"
    bad_header.write_text("this is not a RAW header\n", encoding="utf-8")
    result = tara_mcp.open_case(str(bad_header))
    assert result["status"] == "error"
    assert "version=" in result["message"]
    assert tara_mcp.open_case(str(bad_header), version=33)["loader"] == "loadRawCase"


def test_a_bad_header_opens_through_load_power_flow_case_with_no_version(fake_tara, tmp_path):
    bad_header = tmp_path / "bad.raw"
    bad_header.write_text("this is not a RAW header\n", encoding="utf-8")
    result = tara_mcp.open_case(str(bad_header))
    assert (result["status"], result["loader"], result["raw_version"]) == ("success", "loadPowerFlowCase", None)


# --- R3: no convergence flag ---


class NoConvergedFlag(FakeTaraAPI):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        del self.isACSolutionConverged

    def solveCase(self):
        self._note("solveCase")


def test_an_api_without_the_convergence_flag_is_reported(fake_tara, case_file, con_file):
    fake_tara.use(NoConvergedFlag)
    tara_mcp.open_case(str(case_file))
    result = tara_mcp.solve_case()
    assert result["status"] == "error"
    assert "isACSolutionConverged" in result["message"]
    assert tara_mcp._session.last_solve is None
    tara_mcp.load_contingencies(str(con_file))
    screened = tara_mcp.run_single_contingency("CLEAN")
    assert screened["status"] == "error"
    assert "isACSolutionConverged" in screened["message"]
    assert tara_mcp._session.cont_api.restores == 1


# --- R4: tests that pin the session and element behavior ---


def test_reopening_a_case_resets_the_session_state(opened, case_file):
    tara_mcp.set_generator(301, p_mw=80)
    tara_mcp.solve_case()
    assert tara_mcp._session.unsaved_edits is True
    assert tara_mcp._session.last_solve is not None
    assert tara_mcp.open_case(str(case_file))["status"] == "success"
    assert tara_mcp._session.unsaved_edits is False
    assert tara_mcp._session.last_solve is None


def test_save_case_clears_the_unsaved_edits_flag(opened, tmp_path):
    tara_mcp.set_generator(301, p_mw=80)
    assert tara_mcp._session.unsaved_edits is True
    assert tara_mcp.save_case(str(tmp_path / "edited.raw"), 33)["status"] == "success"
    assert tara_mcp._session.unsaved_edits is False


def test_apply_inch_file_forgets_the_last_solve(opened, tmp_path):
    inch = tmp_path / "change.inch"
    inch.write_text("/ an INCH file\n", encoding="utf-8")
    tara_mcp.solve_case()
    assert tara_mcp._session.last_solve is not None
    tara_mcp.apply_inch_file(str(inch))
    assert tara_mcp._session.last_solve is None


def test_save_case_refuses_the_source_case_under_another_spelling(opened, case_file, tmp_path):
    (tmp_path / "sub").mkdir()
    spellings = [str(tmp_path / "sub" / ".." / case_file.name)]
    if os.name == "nt":
        spellings.append(str(case_file).upper())
    for spelling in spellings:
        result = tara_mcp.save_case(spelling)
        assert result["status"] == "error", spelling
        assert "never overwrites it" in result["message"]
    assert opened.saved == []


def test_save_case_refuses_a_hard_link_to_the_source_case(opened, case_file, tmp_path):
    link = tmp_path / "link.raw"
    try:
        os.link(case_file, link)
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not available here")
    result = tara_mcp.save_case(str(link))
    assert result["status"] == "error"
    assert "never overwrites it" in result["message"]
    assert opened.saved == []


def test_list_elements_filters_on_a_bus_only_one_line_touches(opened):
    at_205 = tara_mcp.list_elements("line", bus_number=205)
    assert [(line["fromBusNumber"], line["toBusNumber"]) for line in at_205["elements"]] == [(201, 205)]
    at_101 = tara_mcp.list_elements("line", bus_number=101)
    assert [(line["fromBusNumber"], line["toBusNumber"]) for line in at_101["elements"]] == [(101, 201)]
    assert tara_mcp.list_elements("bus", bus_number=205)["total"] == 1


def test_paging_refuses_a_negative_offset_and_caps_the_limit(opened):
    assert tara_mcp.list_elements("bus", offset=-1)["message"] == "offset must be 0 or more."
    capped = tara_mcp.list_elements("bus", limit=9999)
    assert capped["limit"] == 500
    assert capped["total"] == 5


class RatingAttributes(FakeTaraAPI):
    """Branches that carry rateA, rateB and rateC instead of a ratings list."""

    def _reset_case(self):
        super()._reset_case()
        for branch in self.net["lines"] + self.net["transformers"]:
            branch.rateA, branch.rateB, branch.rateC = branch.ratings
            del branch.ratings


def test_check_violations_skips_out_of_service_branches(opened):
    assert tara_mcp.set_branch_status(101, 201, status=0)["status"] == "success"
    tara_mcp.solve_case()
    result = tara_mcp.check_violations(loading_limit=70)
    assert [(row["type"], row["from_bus"]) for row in result["thermal"]] == [("transformer", 101)]


def test_check_violations_cuts_the_rows_but_not_the_counts(opened):
    tara_mcp.solve_case()
    result = tara_mcp.check_violations(loading_limit=10, max_rows=1)
    assert result["thermal_violations"] == 3
    assert len(result["thermal"]) == 1
    assert result["thermal"][0]["loading_pct"] == 80.0


def test_check_violations_reads_rate_a_b_c_attributes(fake_tara, case_file):
    fake_tara.use(RatingAttributes)
    tara_mcp.open_case(str(case_file))
    tara_mcp.solve_case()
    norm = tara_mcp.check_violations(loading_limit=70)
    assert [row["loading_pct"] for row in norm["thermal"]] == [80.0, 75.0]
    lte = tara_mcp.check_violations(rating_set="LTE", loading_limit=50)
    assert [row["loading_pct"] for row in lte["thermal"]] == [72.73, 71.43]


def test_check_violations_needs_voltage_limits_in_the_batch_range(opened):
    tara_mcp.solve_case()
    message = "Voltage limits need 0.5 <= v_lo < v_hi <= 1.5 per unit."
    assert tara_mcp.check_violations(v_lo=0)["message"] == message
    assert tara_mcp.check_violations(v_lo=-1)["message"] == message
    assert tara_mcp.check_violations(v_lo=0.4)["message"] == message
    assert tara_mcp.check_violations(v_hi=1.6)["message"] == message
    assert tara_mcp.check_violations(v_lo=0.5, v_hi=1.5)["status"] == "success"


def test_the_summary_leaves_out_of_service_generators_and_diverged_voltages(opened):
    tara_mcp.set_generator(301, status=0)
    summary = tara_mcp.get_case_summary()
    assert summary["generation"] == {"in_service": 1, "p_mw": 200.0}
    opened.effect = "DIVERGE"
    tara_mcp.solve_case()
    assert "voltage_pu" not in tara_mcp.get_case_summary()


def test_edits_refuse_a_bad_status_on_every_tool(opened):
    bad = "status must be 0 (out of service) or 1 (in service)."
    assert tara_mcp.set_load(201, status=3) == {"status": "error", "message": bad}
    assert tara_mcp.set_switched_shunt(205, status=2) == {"status": "error", "message": bad}
    assert tara_mcp.set_transformer(101, 102, status=-1) == {"status": "error", "message": bad}
    assert opened.updated == []


def test_edits_return_the_q_and_status_undo_arguments(opened):
    generator = tara_mcp.set_generator(301, q_mvar=5)
    assert generator["undo"]["arguments"] == {"bus_number": 301, "gen_id": "1", "q_mvar": 10.0}
    load = tara_mcp.set_load(201, q_mvar=70)
    assert load["undo"]["arguments"] == {"bus_number": 201, "load_id": "1", "q_mvar": 50.0}
    transformer = tara_mcp.set_transformer(101, 102, status=0)
    assert transformer["undo"]["arguments"] == {"from_bus": 101, "to_bus": 102, "ckt": "1", "status": 1}


class NoQGen(FakeTaraAPI):
    def _reset_case(self):
        super()._reset_case()
        del self.net["generators"][0].qGen


def test_an_edit_names_the_attribute_a_generator_lacks(fake_tara, case_file):
    fake_tara.use(NoQGen)
    tara_mcp.open_case(str(case_file))
    result = tara_mcp.set_generator(101, q_mvar=1)
    assert result["status"] == "error"
    assert result["message"].startswith("This Element has no qGen; its attributes:")
    assert fake_tara.api.updated == []


# --- R5: smaller code fixes ---


def test_a_direct_call_stores_an_int_status(opened):
    tara_mcp.set_generator(301, status=True)
    tara_mcp.set_load(201, status=0.0)
    status_types = (opened.net["generators"][1].status, opened.net["loads"][0].status)
    assert status_types == (1, 0)
    assert all(type(value) is int for value in status_types)


def test_scaling_a_load_leaves_a_missing_component_missing(opened):
    opened.net["loads"][0].pConstantAdmit = None
    result = tara_mcp.set_load(201, scale=2)
    assert result["status"] == "success"
    assert opened.net["loads"][0].pConstantAdmit is None
    assert opened.net["loads"][0].qConstantAdmit == 0.0
    assert opened.net["loads"][0].pConstantPower == 200.0


# --- B1, B2: batch runs ---


def _batch_with(monkeypatch, tmp_path, run):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(exe))
    monkeypatch.setattr(tara_batch, "run_tara", run)
    return tara_mcp.run_batch_contingency_analysis(str(CASE33), str(CON), output_dir=str(tmp_path / "runs"))


def _run_result(job_dir, return_code=0, timed_out=False):
    return {
        "command": ["tara.exe", "%read", "run.dir"],
        "cwd": str(job_dir),
        "return_code": return_code,
        "seconds": 2.0,
        "timed_out": timed_out,
    }


def test_a_run_whose_log_never_finished_is_an_error(fake_tara, tmp_path, monkeypatch):
    def unfinished(exe, job_dir, timeout_s):
        for report in (JOB / "Results").iterdir():
            shutil.copyfile(report, Path(job_dir) / "Results" / report.name)
        (Path(job_dir) / "tara.log").write_text("Opened run.dir\nreading the case\n", encoding="utf-8")
        return _run_result(job_dir)

    result = _batch_with(monkeypatch, tmp_path, unfinished)
    assert result["status"] == "error"
    assert "does not show TARA finishing" in result["message"]
    assert result["run"]["finished"] is False
    assert result["run"]["log_tail"] == ["Opened run.dir", "reading the case"]
    assert result["summary"]["thermal"] is not None
    assert (Path(result["job_dir"]) / "job.json").is_file()


def test_a_timed_out_run_reports_the_timeout(fake_tara, tmp_path, monkeypatch):
    def slow(exe, job_dir, timeout_s):
        (Path(job_dir) / "tara.log").write_text("Opened run.dir\n", encoding="utf-8")
        return {**_run_result(job_dir, return_code=None, timed_out=True), "seconds": 61.0}

    result = _batch_with(monkeypatch, tmp_path, slow)
    assert result["status"] == "error"
    assert result["message"].startswith("tara.exe did not finish within the timeout (61.0 s); it was stopped.")
    assert result["run"]["timed_out"] is True


def test_a_log_problem_fails_the_run_even_with_exit_code_zero(fake_tara, tmp_path, monkeypatch):
    def unlicensed(exe, job_dir, timeout_s):
        (Path(job_dir) / "tara.log").write_text("Unable to validate license\n", encoding="utf-8")
        return _run_result(job_dir, return_code=0)

    result = _batch_with(monkeypatch, tmp_path, unlicensed)
    assert result["status"] == "error"
    assert result["message"].startswith("TARA reported a problem (license)")


def test_a_non_zero_exit_with_a_finished_clean_log_is_a_success(fake_tara, tmp_path, monkeypatch):
    def finished(exe, job_dir, timeout_s):
        for report in (JOB / "Results").iterdir():
            shutil.copyfile(report, Path(job_dir) / "Results" / report.name)
        shutil.copyfile(JOB / "tara.log", Path(job_dir) / "tara.log")
        return _run_result(job_dir, return_code=3)

    result = _batch_with(monkeypatch, tmp_path, finished)
    assert result["status"] == "success"
    assert result["run"]["return_code"] == 3
    assert "log_tail" not in result["run"]


def test_the_batch_lock_is_released_after_tara_exe_cannot_write_its_log(fake_tara, tmp_path, monkeypatch):
    def denied(exe, job_dir, timeout_s):
        raise PermissionError("tara.log is locked")

    result = _batch_with(monkeypatch, tmp_path, denied)
    assert result["status"] == "error"
    assert "PermissionError: tara.log is locked" in result["message"]
    assert result["job_dir"] in result["message"]
    assert (Path(result["job_dir"]) / "run.dir").is_file()
    assert tara_mcp._BATCH_LOCK.acquire(blocking=False) is True
    tara_mcp._BATCH_LOCK.release()


def test_a_dry_run_reports_a_misconfigured_exe(fake_tara, tmp_path, monkeypatch):
    missing = tmp_path / "gone" / "tara.exe"
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(missing))
    result = tara_mcp.run_batch_contingency_analysis(
        str(CASE33), str(CON), output_dir=str(tmp_path / "runs"), dry_run=True
    )
    assert result["status"] == "success"
    assert result["tara_exe"] is None
    assert "not a file" in result["tara_exe_problem"]
    assert str(missing) in result["tara_exe_problem"]


def test_summarize_batch_results_includes_the_log_tail_and_names_a_missing_folder(fake_tara, tmp_path):
    job = tmp_path / "job"
    shutil.copytree(JOB, job)
    (job / "tara.log").write_text("Opened run.dir\nUnable to validate license\n", encoding="utf-8")
    result = tara_mcp.summarize_batch_results(str(job))
    assert result["status"] == "success"
    assert result["log"]["problems"][0]["kind"] == "license"
    assert result["log"]["tail"] == ["Opened run.dir", "Unable to validate license"]
    missing = tara_mcp.summarize_batch_results(str(tmp_path / "nope"))
    assert missing["status"] == "error"
    assert "does not exist" in missing["message"]
    assert "broken link" not in missing["message"]


def test_the_batch_docstrings_give_the_voltage_range(fake_tara):
    for tool in (
        tara_mcp.run_batch_contingency_analysis,
        tara_mcp.check_violations,
        tara_mcp.run_contingencies,
        tara_mcp.run_single_contingency,
    ):
        assert "0.5 to 1.5" in tool.__doc__, tool.__name__


# --- B3: compare_cases ---


class FailingComparison(FakeCaseComparison):
    def compareCases(self):
        raise RuntimeError("boom")


class StrictComparison:
    def __init__(self, first, second, third):
        pass


def test_a_failed_comparison_says_it_closed_the_case(fake_tara, opened, case_file, tmp_path):
    fake_tara.comparison.CaseComparison = FailingComparison
    result = tara_mcp.compare_cases(str(case_file), str(case_file), str(tmp_path / "compare"))
    assert result["status"] == "error"
    assert "RuntimeError: boom" in result["message"]
    assert result["message"].endswith("compare_cases closed small.raw: open it again with open_case.")
    assert tara_mcp._session.case_path is None


def test_a_comparison_class_that_rejects_both_spellings_is_explained(fake_tara, case_file, tmp_path):
    fake_tara.comparison.CaseComparison = StrictComparison
    result = tara_mcp.compare_cases(str(case_file), str(case_file), str(tmp_path / "compare"))
    assert result["status"] == "error"
    assert "caseAFilePath" in result["message"]
    assert "caseFilePath1" in result["message"]
    assert "describe_tara_api" in result["message"]


def test_unsaved_edits_refuse_a_comparison_before_the_output_folder_exists(opened, case_file, tmp_path):
    tara_mcp.set_generator(101, p_mw=150)
    target = tmp_path / "never_created"
    result = tara_mcp.compare_cases(str(case_file), str(case_file), str(target))
    assert result["message"].startswith("The open case has unsaved edits.")
    assert not target.exists()


# --- B4, B5: contingencies ---


class NoCount(FakeContingencyAPI):
    numContingencies = None


def test_the_contingency_count_falls_back_to_the_list(fake_tara, case_file, con_file):
    fake_tara.contingency.ContingencyAPI = NoCount
    tara_mcp.open_case(str(case_file))
    assert tara_mcp.load_contingencies(str(con_file))["count"] == 4
    assert tara_mcp.list_contingencies()["loaded"] == 4
    assert tara_mcp.run_single_contingency("CLEAN")["outcome"] == "clean"
    assert tara_mcp.run_contingencies()["counts"]["run"] == 4


PADDED_TEXT = """CONTINGENCY 'PAD '
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
CONTINGENCY 'DUP'
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
CONTINGENCY 'DUP'
 OPEN BRANCH FROM BUS 101 TO BUS 102 CKT 1
END
CONTINGENCY 'CLEAN'
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
"""


@pytest.fixture
def padded_con(tmp_path):
    path = tmp_path / "padded.con"
    path.write_text(PADDED_TEXT, encoding="utf-8")
    return path


def test_a_name_with_trailing_blanks_is_looked_up_exactly(opened, padded_con):
    loaded = tara_mcp.load_contingencies(str(padded_con))
    assert loaded["first_names"][0] == "PAD "
    single = tara_mcp.run_single_contingency("pad")
    assert (single["contingency"], single["outcome"]) == ("PAD ", "clean")
    selected = tara_mcp.run_contingencies(contingency_names=["Pad"])
    assert selected["counts"]["run"] == 1
    assert selected["counts"]["errors"] == 0


def test_duplicate_contingency_names_are_reported_and_run_once(opened, padded_con):
    loaded = tara_mcp.load_contingencies(str(padded_con))
    assert loaded["count"] == 4
    assert loaded["duplicate_names"] == ["DUP"]
    result = tara_mcp.run_contingencies()
    assert result["counts"]["run"] == 3
    assert [call for call in opened.calls if call[0] == "applyContingency"] == [
        ("applyContingency", {"contObj": "PAD "}),
        ("applyContingency", {"contObj": "DUP"}),
        ("applyContingency", {"contObj": "CLEAN"}),
    ]
    assert len(result["caveats"]) == 1
    assert "DUP" in result["caveats"][0]
    assert "only the first block of each is screened" in result["caveats"][0]


def test_no_duplicate_names_means_no_caveat(opened, con_file):
    loaded = tara_mcp.load_contingencies(str(con_file))
    assert loaded["duplicate_names"] == []
    assert tara_mcp.run_contingencies()["caveats"] == []


# --- B6, B7: screening ---


def test_every_engine_call_of_the_screening_tools_runs_on_the_engine_thread(opened, con_file, case_file, tmp_path):
    tara_mcp.load_contingencies(str(con_file))
    tara_mcp.run_contingencies()
    tara_mcp.run_single_contingency("CLEAN")
    assert {name for name, _ in opened.calls} >= {"loadContingencyFile", "applyContingency", "restoreCase"}
    assert opened.threads and all(name.startswith("tara-engine") for name in opened.threads)
    FakeCaseComparison.seen_threads.clear()
    other = tmp_path / "other.raw"
    shutil.copyfile(case_file, other)
    assert tara_mcp.compare_cases(str(case_file), str(other), str(tmp_path / "compare"))["status"] == "success"
    assert FakeCaseComparison.seen_threads
    assert all(name.startswith("tara-engine") for name in FakeCaseComparison.seen_threads)


def test_run_contingencies_truncates_the_result_list(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    tara_mcp.solve_case()
    one = tara_mcp.run_contingencies(max_results=1)
    assert [entry["contingency"] for entry in one["results"]] == ["DIVERGE"]
    assert one["results_truncated"] is True
    everything = tara_mcp.run_contingencies(max_results=3)
    assert len(everything["results"]) == 3
    assert everything["results_truncated"] is False


def test_a_contingency_that_cannot_be_fetched_is_a_per_contingency_failure(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    cont_api = tara_mcp._session.cont_api
    cont_api.getContingency = lambda contName: None
    missing = tara_mcp.run_contingencies()
    assert missing["status"] == "success"
    assert missing["counts"]["errors"] == 4
    assert "found no contingency named" in missing["results"][0]["error"]

    def broken(contName):
        raise ValueError("bad lookup")

    cont_api.getContingency = broken
    raised = tara_mcp.run_contingencies()
    assert raised["counts"]["errors"] == 4
    assert raised["results"][0]["error"] == "ValueError: bad lookup"
    single = tara_mcp.run_single_contingency("CLEAN")
    assert (single["status"], single["outcome"]) == ("success", "error")
    assert cont_api.restores == 0


def test_loading_contingencies_again_replaces_the_contingency_api(opened, con_file, tmp_path):
    tara_mcp.load_contingencies(str(con_file))
    first = tara_mcp._session.cont_api
    smaller = tmp_path / "small.con"
    smaller.write_text("CONTINGENCY 'ONLY'\n OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1\nEND\n", encoding="utf-8")
    assert tara_mcp.load_contingencies(str(smaller))["count"] == 1
    assert tara_mcp._session.cont_api is not first
    assert tara_mcp.list_contingencies()["names"] == ["ONLY"]


def test_no_matching_contingency_name_is_an_error_that_lists_names(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies(contingency_names=["zzz", "yyy"])
    assert result["status"] == "error"
    assert result["message"].startswith("None of contingency_names match a loaded contingency: zzz, yyy.")
    assert "OPEN 101-201" in result["message"]
    assert [call for call in opened.calls if call[0] == "applyContingency"] == []


def test_the_cap_keeps_file_order_not_request_order(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies(contingency_names=["CRASH", "CLEAN"], max_contingencies=1)
    assert result["counts"]["run"] == 1
    assert [call for call in opened.calls if call[0] == "applyContingency"] == [
        ("applyContingency", {"contObj": "CLEAN"})
    ]


def test_a_restore_failure_part_way_says_how_many_had_run(opened, con_file):
    tara_mcp.load_contingencies(str(con_file))
    cont_api = tara_mcp._session.cont_api
    real = cont_api.restoreCase
    state = {"calls": 0}

    def flaky():
        state["calls"] += 1
        if state["calls"] == 3:
            raise RuntimeError("restore failed")
        real()

    cont_api.restoreCase = flaky
    result = tara_mcp.run_contingencies()
    assert result["status"] == "error"
    assert result["message"].startswith("restoreCase failed after contingency 'DIVERGE' (restore failed)")
    assert "2 of 4 contingencies had run" in result["message"]
    assert tara_mcp._session.case_path is None


# ---------------------------------------------------------------------------
# Final fix round: skipped checks, open order, batch counts, near-duplicate names
# ---------------------------------------------------------------------------


class NoFlows(FakeTaraAPI):
    """Lines and transformers that carry no flow attributes."""

    def _reset_case(self):
        super()._reset_case()
        for branch in self.net["lines"] + self.net["transformers"]:
            for name in ("pFlowFrom", "qFlowFrom", "pFlowTo", "qFlowTo"):
                delattr(branch, name)


class NoTransformerLoop(FakeTaraAPI):
    loopTransformers = None


class VmAlias(FakeTaraAPI):
    """Buses that name their voltage vm, not voltageMagnitude."""

    def _reset_case(self):
        super()._reset_case()
        for bus in self.net["buses"]:
            bus.vm = bus.voltageMagnitude
            del bus.voltageMagnitude


class NothingToCheck(NoFlows, VmAlias):
    pass


def _opened_as(fake_tara, case_file, base):
    fake_tara.use(base)
    assert tara_mcp.open_case(str(case_file))["status"] == "success"
    assert tara_mcp.solve_case()["converged"] is True


def test_check_violations_counts_branches_without_a_flow_and_says_so(fake_tara, case_file):
    _opened_as(fake_tara, case_file, NoFlows)
    result = tara_mcp.check_violations(loading_limit=10)
    assert result["status"] == "success"
    assert result["thermal_violations"] == 0
    assert result["branches_skipped"] == {"unrated": 0, "no_flow": 3}
    assert result["buses_skipped"] == 0
    assert result["missing_methods"] == []
    assert any("no flow" in caveat for caveat in result["caveats"])


def test_check_violations_names_a_loop_method_the_api_lacks(fake_tara, case_file):
    _opened_as(fake_tara, case_file, NoTransformerLoop)
    result = tara_mcp.check_violations(loading_limit=10)
    assert result["status"] == "success"
    assert result["missing_methods"] == ["loopTransformers"]
    assert any("loopTransformers" in caveat for caveat in result["caveats"])
    assert result["thermal_violations"] == 2


def test_check_violations_counts_buses_without_a_voltage(fake_tara, case_file):
    _opened_as(fake_tara, case_file, VmAlias)
    result = tara_mcp.check_violations()
    assert result["status"] == "success"
    assert result["buses_skipped"] == 4
    assert any("4 bus" in caveat and "no voltage" in caveat for caveat in result["caveats"])
    summary = tara_mcp.get_case_summary()
    assert "voltage_pu" not in summary
    assert any("voltage_pu" in caveat for caveat in summary["caveats"])


def test_a_clean_check_has_no_skip_caveat(opened):
    tara_mcp.solve_case()
    result = tara_mcp.check_violations()
    assert result["caveats"] == []
    assert (result["buses_skipped"], result["branches_skipped"]) == (0, {"unrated": 0, "no_flow": 0})
    assert "caveats" not in tara_mcp.get_case_summary()


def test_nothing_checkable_is_an_error_not_a_clean_result(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, NothingToCheck)
    result = tara_mcp.check_violations()
    assert result["status"] == "error"
    assert result["message"].startswith("Nothing could be checked")
    tara_mcp.load_contingencies(str(con_file))
    single = tara_mcp.run_single_contingency("CLEAN")
    assert single["status"] == "error"
    assert single["message"].startswith("Nothing could be checked")
    assert tara_mcp._session.cont_api.restores == 1


def test_run_single_contingency_does_not_say_clean_silently(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, NoFlows)
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_single_contingency("CLEAN")
    assert result["outcome"] == "clean"
    assert result["branches_skipped"] == {"unrated": 0, "no_flow": 3}
    assert result["buses_skipped"] == 0
    assert any("no flow" in caveat for caveat in result["caveats"])


def test_run_contingencies_totals_what_the_screens_skipped(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, NoFlows)
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies()
    assert result["branches_skipped"] == {"unrated": 0, "no_flow": 4}
    assert result["buses_skipped"] == 0
    assert result["missing_methods"] == []
    assert any("no flow" in caveat for caveat in result["caveats"])
    assert all("caveats" not in entry for entry in result["results"])


# --- F2: open_case ---


def test_open_case_checks_the_loader_signature_before_closing_the_case(opened, case_file):
    tara_mcp.set_generator(101, p_mw=150)
    opened.loadPowerFlowCase = lambda path: None
    opened.loadRawCase = None
    result = tara_mcp.open_case(str(case_file))
    assert result["status"] == "error"
    assert result["message"].startswith("Cannot load small.raw with this pyPowerGEM.")
    assert tara_mcp._session.case_path == str(case_file)
    assert tara_mcp._session.unsaved_edits is True


def test_open_case_picks_the_raw_loader_up_front_when_the_signature_does_not_fit(opened, case_file):
    loaded = []
    opened.loadPowerFlowCase = lambda path: loaded.append("wrong")
    opened.loadRawCase = lambda caseFilePath, rawVer: loaded.append((caseFilePath, rawVer))
    result = tara_mcp.open_case(str(case_file))
    assert (result["status"], result["loader"]) == ("success", "loadRawCase")
    assert loaded == [(str(case_file), 33)]


def test_open_case_still_tries_a_loader_whose_signature_cannot_be_read(opened, case_file, monkeypatch):
    calls = []
    opened.loadPowerFlowCase = lambda caseFilePath, version=None: calls.append(caseFilePath)
    real = tara_mcp.inspect.signature

    def unreadable(obj, *args, **kwargs):
        if obj is opened.loadPowerFlowCase:
            raise ValueError("no signature found")
        return real(obj, *args, **kwargs)

    monkeypatch.setattr(tara_mcp.inspect, "signature", unreadable)
    assert tara_mcp.open_case(str(case_file))["loader"] == "loadPowerFlowCase"
    assert calls == [str(case_file)]


def test_a_failed_load_says_the_open_case_was_closed_and_its_edits_lost(opened, case_file):
    def refuses(caseFilePath, version=None):
        raise RuntimeError("load failed")

    opened.loadPowerFlowCase = refuses
    tara_mcp.set_generator(101, p_mw=150)
    result = tara_mcp.open_case(str(case_file))
    assert result["status"] == "error"
    assert "RuntimeError: load failed" in result["message"]
    assert result["message"].endswith("The open case small.raw was closed; its unsaved edits are lost.")
    assert tara_mcp._session.case_path is None


def test_a_failed_load_of_an_unedited_case_says_it_was_closed(opened, case_file):
    def refuses(caseFilePath, version=None):
        raise RuntimeError("load failed")

    opened.loadPowerFlowCase = refuses
    result = tara_mcp.open_case(str(case_file))
    assert result["message"].endswith("The open case small.raw was closed.")
    assert tara_mcp.open_case(str(case_file))["message"] == "RuntimeError: load failed"


@pytest.mark.parametrize("version", [0, 32, 36, -1])
def test_open_case_refuses_a_version_other_than_33_to_35(fake_tara, case_file, version):
    result = tara_mcp.open_case(str(case_file), version=version)
    assert result == {
        "status": "error",
        "message": "version must be 33, 34 or 35 (leave it unset to let TARA decide).",
    }
    assert fake_tara.created == []


# --- F3: the number of contingencies TARA read ---


def test_a_batch_run_notes_when_tara_read_other_contingencies_than_were_selected(fake_tara, tmp_path, monkeypatch):
    result = _batch_with(monkeypatch, tmp_path, _fake_tara_run)
    assert result["status"] == "success"
    assert result["manifest"]["contingencies"]["selected"] == 3
    assert result["summary"]["contingencies"] == 4
    note = [caveat for caveat in result["summary"]["caveats"] if "ConList" in caveat]
    assert len(note) == 1
    assert "4" in note[0] and "3" in note[0]


def test_matching_contingency_counts_add_no_note(fake_tara, tmp_path, monkeypatch, con_file):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("POWERMCP_TARA_EXE", str(exe))
    monkeypatch.setattr(tara_batch, "run_tara", _fake_tara_run)
    result = tara_mcp.run_batch_contingency_analysis(str(CASE33), str(con_file), output_dir=str(tmp_path / "runs"))
    assert result["manifest"]["contingencies"]["selected"] == 4
    assert not [caveat for caveat in result["summary"]["caveats"] if "ConList" in caveat]


def test_summarize_batch_results_compares_the_count_when_job_json_exists(fake_tara, tmp_path):
    job = tmp_path / "job"
    shutil.copytree(JOB, job)
    record = {"manifest": {"stem": "case33", "name_map": {}, "contingencies": {"selected": 2}}}
    (job / "job.json").write_text(json.dumps(record), encoding="utf-8")
    result = tara_mcp.summarize_batch_results(str(job))
    note = [caveat for caveat in result["summary"]["caveats"] if "ConList" in caveat]
    assert len(note) == 1
    assert "4" in note[0] and "2" in note[0]
    record["manifest"]["contingencies"]["selected"] = 4
    (job / "job.json").write_text(json.dumps(record), encoding="utf-8")
    again = tara_mcp.summarize_batch_results(str(job))
    assert not [caveat for caveat in again["summary"]["caveats"] if "ConList" in caveat]
    bare = tmp_path / "bare"
    shutil.copytree(JOB, bare)
    assert not [c for c in tara_mcp.summarize_batch_results(str(bare))["summary"]["caveats"] if "ConList" in c]


# --- F4: names that differ only by case or blanks ---


NEAR_TEXT = """CONTINGENCY 'Alpha'
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
CONTINGENCY 'ALPHA '
 OPEN BRANCH FROM BUS 101 TO BUS 102 CKT 1
END
CONTINGENCY 'Beta'
 OPEN BRANCH FROM BUS 201 TO BUS 205 CKT 1
END
"""


def test_names_that_differ_only_by_case_or_blanks_are_reported(opened, tmp_path):
    path = tmp_path / "near.con"
    path.write_text(NEAR_TEXT, encoding="utf-8")
    loaded = tara_mcp.load_contingencies(str(path))
    assert loaded["duplicate_names"] == ["ALPHA "]
    unfiltered = tara_mcp.run_contingencies()
    assert unfiltered["counts"]["run"] == 3
    filtered = tara_mcp.run_contingencies(contingency_names=["alpha"])
    assert filtered["counts"]["run"] == 1
    note = [caveat for caveat in filtered["caveats"] if "differ only by case or blanks" in caveat]
    assert len(note) == 1
    assert "ALPHA " in note[0]
    assert not [c for c in tara_mcp.run_contingencies(contingency_names=["beta"])["caveats"] if "differ only" in c]


def test_a_timed_out_process_that_may_still_run_says_so(fake_tara, tmp_path, monkeypatch):
    def stubborn(exe, job_dir, timeout_s):
        (Path(job_dir) / "tara.log").write_text("Opened run.dir", encoding="utf-8")
        return {**_run_result(job_dir, return_code=None, timed_out=True), "stopped": False}

    result = _batch_with(monkeypatch, tmp_path, stubborn)
    assert result["status"] == "error"
    assert "stopping it was attempted" in result["message"]
    assert "may still be running" in result["message"]
    assert result["run"]["stopped"] is False


def test_an_exact_name_wins_over_an_earlier_near_duplicate(opened, tmp_path):
    path = tmp_path / "near.con"
    path.write_text(NEAR_TEXT, encoding="utf-8")
    tara_mcp.load_contingencies(str(path))
    result = tara_mcp.run_contingencies(contingency_names=["ALPHA "])
    assert result["counts"]["run"] == 1
    assert [call for call in opened.calls if call[0] == "applyContingency"] == [
        ("applyContingency", {"contObj": "ALPHA "})
    ]
    note = [caveat for caveat in result["caveats"] if "differ only by case or blanks" in caveat]
    assert len(note) == 1
    assert "'Alpha'" in note[0]
    both = tara_mcp.run_contingencies(contingency_names=["Alpha", "ALPHA "])
    assert both["counts"]["run"] == 2
    assert not [caveat for caveat in both["caveats"] if "differ only" in caveat]


def test_run_single_contingency_prefers_the_exact_name(opened, tmp_path):
    path = tmp_path / "near.con"
    path.write_text(NEAR_TEXT, encoding="utf-8")
    tara_mcp.load_contingencies(str(path))
    assert tara_mcp.run_single_contingency("ALPHA ")["contingency"] == "ALPHA "
    assert tara_mcp.run_single_contingency("Alpha")["contingency"] == "Alpha"
    assert tara_mcp.run_single_contingency("alpha")["contingency"] == "Alpha"


def test_run_contingencies_reports_a_missing_loop_method_once(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, NoTransformerLoop)
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies()
    assert result["missing_methods"] == ["loopTransformers"]
    note = [caveat for caveat in result["caveats"] if "loopTransformers" in caveat]
    assert len(note) == 1
    assert "summed" not in note[0]
    single = tara_mcp.run_single_contingency("CLEAN")
    assert single["missing_methods"] == ["loopTransformers"]


def test_run_contingencies_totals_buses_without_a_voltage(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, VmAlias)
    tara_mcp.load_contingencies(str(con_file))
    result = tara_mcp.run_contingencies()
    assert result["missing_methods"] == []
    assert result["buses_skipped"] == 7
    note = [caveat for caveat in result["caveats"] if "no voltage" in caveat]
    assert len(note) == 1
    assert note[0].startswith("7 bus(es) have no voltage")
    assert "summed over the screened contingencies" in note[0]


class Unrated(FakeTaraAPI):
    """Branches whose ratings are all zero."""

    def _reset_case(self):
        super()._reset_case()
        for branch in self.net["lines"] + self.net["transformers"]:
            branch.ratings = [0.0, 0.0, 0.0]


def test_branches_without_a_rating_are_counted_and_explained(fake_tara, case_file, con_file):
    _opened_as(fake_tara, case_file, Unrated)
    checked = tara_mcp.check_violations()
    assert checked["branches_skipped"] == {"unrated": 3, "no_flow": 0}
    assert checked["branches_checked"] == 0
    assert any("no rating above 0" in caveat for caveat in checked["caveats"])
    tara_mcp.load_contingencies(str(con_file))
    single = tara_mcp.run_single_contingency("CLEAN")
    assert single["branches_skipped"] == {"unrated": 3, "no_flow": 0}
    assert any("no rating above 0" in caveat for caveat in single["caveats"])
    total = tara_mcp.run_contingencies()
    assert total["branches_skipped"] == {"unrated": 5, "no_flow": 0}
    assert any("5 in-service branch(es) have no rating above 0" in caveat for caveat in total["caveats"])

