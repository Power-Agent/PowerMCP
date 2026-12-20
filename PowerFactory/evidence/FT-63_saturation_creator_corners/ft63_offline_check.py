"""Exercise the actual FT-63 launcher and runner using the repository fake creator fixtures."""
import json
import math
import os
from pathlib import Path
import runpy
import sys
import types
from unittest.mock import patch


def check(launcher, checkout, staging, wrong=False):
    """Run the full dispatch path with a fresh fake project and retain every output."""
    sys.path[:0] = [str(checkout), str(checkout / "PowerFactory"), str(checkout / "PowerFactory" / "tests")]
    from test_transformer_type_library import DEFAULTS, FakeObject

    project = FakeObject(None, "IntPrj", "test")
    folders = {key: project.CreateObject("IntPrjfolder", key) for key in ("netdat", "study", "equip")}
    folders["equip"].CreateObject("IntPrjfolder", "Transformer Types")
    original_case = folders["study"].CreateObject("IntCase", "Case 1")
    original_grid = folders["netdat"].CreateObject("ElmNet", "Original Grid")
    original_grid.SetAttribute("frnom", 60.)
    scenario = project.CreateObject("IntScenario", "Original Scenario")
    board = original_case.CreateObject("SetDesktop", "Graphics Board")
    board.CreateObject("SetTabgroup", "Tab Group")
    state = {"case": original_case, "grids": {original_grid}, "scenario": scenario}
    counts = {"application_lookups": 0, "transformers_created": 0, "transformer_types_created": 0}
    output = types.SimpleNamespace(GetContent=lambda *args: [], Flush=lambda: None)
    categories = types.SimpleNamespace(Error="Error", Warn="Warn")

    def get_application():
        counts["application_lookups"] += 1
        return app

    app = types.SimpleNamespace(
        GetActiveProject=lambda: project, GetActiveStudyCase=lambda: state["case"],
        GetActiveScenario=lambda: state["scenario"], GetProjectFolder=folders.__getitem__,
        GetCalcRelevantObjects=lambda query: list(state["grids"]) if query == "*.ElmNet" else [],
        GetOutputWindow=lambda: output, PrintPlain=lambda message: None,
    )
    pf = types.ModuleType("powerfactory")
    pf.GetApplication = get_application
    pf.OutputWindow = types.SimpleNamespace(MessageType=categories)

    base_contents = FakeObject.GetContents
    base_attribute = FakeObject.GetAttribute
    base_create = FakeObject.CreateObject
    def contents(obj, query, recursive):
        if query != "*" or not recursive:
            return base_contents(obj, query, recursive)
        children = base_contents(obj, "*", 0)
        return children + [nested for child in children for nested in contents(child, "*", 1)]

    def attribute(obj, field):
        if obj.class_name == "TypTr2":
            d_values = obj.attributes
            if field in ("itrdl0_lv", "itrdr0_lv"):
                return 1 - d_values[field.removesuffix("_lv")]
            if field in ("xmlin", "gm1"):
                g = d_values["pfe"] / (1000 * d_values["strn"])
                return g if field == "gm1" else 1 / math.sqrt((d_values["curmg"] / 100) ** 2 - g ** 2)
        return base_attribute(obj, field)

    def create(obj, kind, name):
        if kind.startswith("Com"):
            raise AssertionError(f"Unexpected calculation object {kind}")
        created = base_create(obj, kind, name)
        if kind == "ElmTr2":
            counts["transformers_created"] += 1
            if wrong:
                created.attributes["nntap"] = 1
        elif kind == "TypTr2":
            counts["transformer_types_created"] += 1
        return created

    def activate(obj):
        if obj.class_name == "IntCase":
            state["case"] = obj
            state["scenario"] = scenario if obj is original_case else None
            state["grids"] = {original_grid}
        elif obj.class_name == "ElmNet":
            state["grids"].add(obj)
        elif obj.class_name == "IntScenario":
            state["scenario"] = obj
        else:
            raise AssertionError(obj.class_name)

    def deactivate(obj):
        if obj.class_name == "ElmNet":
            state["grids"].remove(obj)
        elif obj.class_name == "IntScenario":
            state["scenario"] = None
        else:
            raise AssertionError(obj.class_name)

    defaults = {
        "TypTr2": dict(DEFAULTS["TypTr2"], iLimb=3, iIntDelta=0, iHyster=0, itrldf=0,
                       psi0=1.1, ksat=3, xmair=0., nntap0=0, itrdl0=.9, itrdr0=.9),
        "ElmTr2": dict(DEFAULTS["ElmTr2"], nntap=0),
    }
    directory = staging / ("wrong_field" if wrong else "passing")
    work = directory / "work"
    results = work / "FT-63_native_v2"
    work.mkdir(parents=True)
    env_before = {key: os.environ.get(key) for key in (
        "POWERMCP_CHECKOUT", "FT63_RESULT_DIR", "FT63_APPROVED_PROJECT", "FT63_FROZEN_MATRIX_SHA256"
    )}
    with patch.dict(sys.modules, {"powerfactory": pf}), patch.dict(DEFAULTS, defaults), \
            patch.multiple(FakeObject, GetContents=contents, GetAttribute=attribute, CreateObject=create,
                           GetParent=lambda obj: obj.parent, HasAttribute=lambda obj, key: key in obj.attributes,
                           Activate=activate, Deactivate=deactivate, create=True):
        launch = runpy.run_path(str(launcher))["main"]
        g = launch.__globals__
        g.update(WORK=work, PACKAGE=staging, RESULTS=results, CHECKOUT=checkout, PROJECT=project.GetFullName())
        launch()
        journal = next(results.glob("*_journal.ndjson"))
        report = json.loads(next(results.glob("*_result.json")).read_bytes())
        assert [json.loads(line) for line in journal.read_bytes().splitlines()] == report["rows"]
        assert report["full_inventory_unchanged"] and report["inventory_passed"] and report["context_restored"]
        assert next(results.glob("*_inventory_before.json")).read_bytes() == next(
            results.glob("*_inventory_after.json")).read_bytes()
        assert all(not row["cleanup_errors"] and row["calculations_run"] == 0 for row in report["rows"])
        assert (results / "console.json").exists() and (results / "launch_once.json").exists()
        assert counts["application_lookups"] == 1
        assert {key: os.environ.get(key) for key in env_before} == env_before
        expected = 1 if wrong else 8
        assert counts["transformers_created"] == counts["transformer_types_created"] == len(report["rows"]) == expected
        if wrong:
            row = report["rows"][0]
            assert not report["success"] and not row["success"]
            assert report["stopped_after"] == row["fixture"] and "nntap: expected 0, read 1" in row["failure"]
            assert row["element_readback"]["nntap"] == 1
        else:
            assert report["success"] and all(row["readback_passed"] for row in report["rows"])
        # Test that a journal on its own blocks a subsequent dispatch before any application call.
        marker = results / "launch_once.json"
        marker.rename(results / "offline_test_marker.json")
        try:
            launch()
        except RuntimeError as exc:
            assert "journal or launch marker" in str(exc)
        else:
            raise AssertionError("Journal guard allowed a repeat launch")
        finally:
            (results / "offline_test_marker.json").rename(marker)
        assert counts["application_lookups"] == 1
        # Test the marker on its own even if a run stopped before writing a journal.
        journal.rename(journal.with_suffix(".offline"))
        try:
            launch()
        except RuntimeError as exc:
            assert "journal or launch marker" in str(exc)
        else:
            raise AssertionError("Launch-marker guard allowed a repeat launch")
        finally:
            journal.with_suffix(".offline").rename(journal)
        assert counts["application_lookups"] == 1
        bad_work = directory / "blocked"
        bad_work.mkdir()
        g.update(WORK=bad_work, RESULTS=bad_work / "native", MATRIX_SHA256="0" * 64)
        try:
            launch()
        except RuntimeError as exc:
            assert "matrix hash mismatch" in str(exc)
        else:
            raise AssertionError("Hash guard allowed a changed matrix")
        assert counts["application_lookups"] == 1 and not g["RESULTS"].exists()
        g.update(MATRIX_SHA256=report["matrix_sha256"], PROJECT="Wrong project")
        try:
            launch()
        except RuntimeError as exc:
            assert "Expected project test" in str(exc)
        else:
            raise AssertionError("Project guard allowed a different project")
        assert counts["application_lookups"] == 2 and not g["RESULTS"].exists()
    assert state == {"case": original_case, "grids": {original_grid}, "scenario": scenario}
    return report


if __name__ == "__main__":
    p_launcher, p_checkout, p_staging = (Path(arg).resolve() for arg in sys.argv[1:])
    for wrong in (False, True):
        report = check(p_launcher, p_checkout, p_staging, wrong)
        print(f"wrong_field={wrong}: success={report['success']}; rows={len(report['rows'])}; "
              f"restored={report['context_restored']}; inventory={report['full_inventory_unchanged']}")
    print("Both launcher passes, one-shot guards, wrong-project and hash rejection verified offline.")
