"""FT-63 out-of-service creation and independent readback. No calculation commands."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
from uuid import uuid4

import powerfactory

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ["POWERMCP_CHECKOUT"])
sys.path[:0] = [str(HERE), str(REPO)]

import yzn_loaded_fault_250_lossy_validation as fixture

def native_call(method, *args):
    status = method(*args)
    if status not in (0, None):
        raise RuntimeError(f"Native {getattr(method, '__name__', repr(method))} returned {status}")


fixture.native_call = native_call   # fixture.write looks this up at call time
Agent = fixture.DIgSILENTAgent
path, verify, write, read = fixture.path, fixture.verify, fixture.write, fixture.read
GATE_POLICY = ("Pass/fail inventory comparison excludes only SetTabgroup objects whose parent is "
               "<original study case>\\Graphics Board.SetDesktop; excluded entries are recorded.")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def snapshot_digest(inventory):
    return hashlib.sha256(json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def gated(inventory, case_path):
    board = case_path + "\\Graphics Board.SetDesktop"
    kept = {k: v for k, v in inventory.items() if not (v["class"] == "SetTabgroup" and v["parent"] == board)}
    return kept, sorted(k for k in inventory if k not in kept)


def load_plan():
    p = HERE/"ft63_frozen.json"
    if sha(p) != os.environ["FT63_FROZEN_MATRIX_SHA256"]:
        raise RuntimeError("Frozen matrix hash mismatch")
    plan = json.loads(p.read_bytes())
    checks = [
        *((HERE/n, d) for n, d in plan["package_sha256"].items()),
        *((REPO/n, d) for n, d in plan["checkout_sha256"].items()),
    ]
    for file, digest in checks:
        if sha(file) != digest:
            raise RuntimeError(f"A frozen input or prior verdict changed: {file.name}")
    return plan


def active_context(app, net):
    return dict(project=path(app.GetActiveProject()), case=path(app.GetActiveStudyCase()),
                scenario=path(app.GetActiveScenario()), physical_grids=sorted(fixture.active_grids(app, net)))


def execute_profile(app, project, original_context, inventory_sha, row, report):
    net, study, equip = (app.GetProjectFolder(k) for k in ("netdat", "study", "equip"))
    old_case, old_scenario = app.GetActiveStudyCase(), app.GetActiveScenario()
    if active_context(app, net) != original_context:
        raise RuntimeError("Original study context changed before opening the fixture")
    type_folder = fixture.parent_named(equip, "IntPrjfolder", "Transformer Types")
    p = row["type_readback"]
    tag = "FT63 "+uuid4().hex[:8]
    type_name = tag+" type"
    case = grid = None
    roots = []

    def create(parent, kind, name, owned_root=False):
        obj = parent.CreateObject(kind, name)
        if obj is None:
            raise RuntimeError(f"Could not create {kind} {name}")
        if owned_root:
            roots.append(obj)
        return obj

    def isolated():
        if (path(app.GetActiveProject()) != path(project) or path(app.GetActiveStudyCase()) != path(case)
                or app.GetActiveScenario() is not None or set(fixture.active_grids(app, net)) != {path(grid)}):
            raise RuntimeError("Isolation gate failed")

    def verify_map(obj, fields, label):
        d_actual = {key: obj.GetAttribute(key) for key in fields}
        report[label] = d_actual
        for key, expected in fields.items():
            verify(d_actual[key], expected, key)

    try:
        case = create(study, "IntCase", tag, True)
        native_call(case.Activate)
        for inherited in fixture.active_grids(app, net).values():
            native_call(inherited.Deactivate)
        grid = create(net, "ElmNet", tag, True)
        write(grid, frnom=p["frnom"])
        verify(grid.GetAttribute("frnom"), p["frnom"], "grid frequency")
        native_call(grid.Activate)
        isolated()
        hv, lv = (create(grid, "ElmTerm", side) for side in ("HV", "LV"))
        write(hv, uknom=p["utrn_h"], outserv=0)
        write(lv, uknom=p["utrn_l"], outserv=0)
        args = dict(row["options"], out_of_service=True, open_digsilent=False, transformer_name=tag,
                    type_name=type_name, high_voltage_bus_name="HV", low_voltage_bus_name="LV", grid_name=tag)
        original = Agent.__dict__["_get_application"]
        try:
            Agent._get_application = classmethod(lambda cls, open_digsilent: app)
            preview = Agent.create_evemtbench_component("transformer", args)
            if not preview["success"] or preview["applied"]:
                raise RuntimeError(preview["message"])
            applied = Agent.create_evemtbench_component(
                "transformer", dict(args, confirmation=preview["confirmation_required"]))
        finally:
            Agent._get_application = original
        types = [o for o in type_folder.GetContents("*.TypTr2", 1) if o.GetAttribute("loc_name") == type_name]
        if len(types) == 1:
            roots.insert(0, types[0])
        if not applied["success"] or not applied["applied"] or len(types) != 1:
            raise RuntimeError(applied["message"])
        typ = types[0]
        tr = fixture.parent_named(grid, "ElmTr2", tag)
        verify(tr.GetAttribute("typ_id"), typ, "creator type link")
        for field, bus in (("bushv", hv), ("buslv", lv)):
            cub = tr.GetAttribute(field)
            verify(cub.GetParent(), bus, field+" cubicle parent")
            verify(cub.GetAttribute("obj_id"), tr, field+" cubicle element")
        report["grid_frequency_hz"] = grid.GetAttribute("frnom")
        verify_map(hv, dict(uknom=p["utrn_h"], outserv=0), "hv_bus_readback")
        verify_map(lv, dict(uknom=p["utrn_l"], outserv=0), "lv_bus_readback")
        verify_map(tr, row["element_readback"], "element_readback")
        verify_map(typ, dict(row["type_readback"], loc_name=type_name), "type_readback")
        report["readback_passed"] = True

    finally:
        errors = report["cleanup_errors"] = []
        try:
            native_call(old_case.Activate)
            if path(old_scenario) != path(app.GetActiveScenario()):
                if old_scenario is None:
                    native_call(app.GetActiveScenario().Deactivate)
                else:
                    native_call(old_scenario.Activate)
        except Exception as exc:
            errors.append(str(exc))
        for obj in reversed(roots):
            try:
                native_call(obj.Delete)
            except Exception as exc:
                errors.append(str(exc))
        inventory = fixture.snapshot(project)
        kept, ignored = gated(inventory, original_context["case"])
        report["full_inventory_after_sha256"] = snapshot_digest(inventory)
        report["ignored_tabgroup_entries"] = ignored
        report["inventory_after_sha256"] = snapshot_digest(kept)
        report["context_restored"] = active_context(app, net) == original_context
        report["inventory_passed"] = (not errors and report["context_restored"]
                                      and report["inventory_after_sha256"] == inventory_sha)


def write_json(p, value):
    with p.open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2, allow_nan=False)
        file.write("\n")


def main(app=None):
    directory = Path(os.environ["FT63_RESULT_DIR"])
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid4().hex[:8]
    plan = load_plan()
    if any(directory.glob("ft63_batch_*_journal.ndjson")):
        raise RuntimeError("An FT-63 journal already exists")
    if app is None:
        app = powerfactory.GetApplication()
    project = app.GetActiveProject()
    if path(project) != os.environ["FT63_APPROVED_PROJECT"] or app.GetActiveStudyCase() is None:
        raise RuntimeError("Approved active PowerFactory project and study case required")
    net = app.GetProjectFolder("netdat")
    context = active_context(app, net)
    original = fixture.snapshot(project)
    kept_original, ignored_before = gated(original, context["case"])
    digest = snapshot_digest(kept_original)
    write_json(directory/f"ft63_batch_{name}_inventory_before.json", original)
    output = app.GetOutputWindow()
    category = powerfactory.OutputWindow.MessageType
    errors = fixture.capture(output, category.Error)
    warnings = fixture.capture(output, category.Warn)
    report = dict(success=False, runner_sha256=sha(Path(__file__)),
                  matrix_sha256=os.environ["FT63_FROZEN_MATRIX_SHA256"],
                  inventory_before_count=len(original),
                  inventory_before_sha256=digest, full_inventory_before_sha256=snapshot_digest(original),
                  gate_policy=GATE_POLICY, ignored_tabgroup_entries_before=ignored_before,
                  capture_scope="PowerFactory warning and error categories",
                  warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"ft63_batch_{name}_journal.ndjson").open("x", encoding="utf-8") as journal:
            for row in plan["rows"]:
                result = dict(fixture=row["id"], family="YNd11", purpose="lossy_saturation_corner_readback",
                              calculations_run=0, inventory_passed=False)
                try:
                    execute_profile(app, project, context, digest, row, result)
                except Exception:
                    result["failure"] = traceback.format_exc()
                now_errors = fixture.capture(output, category.Error)
                result["native_error_count_after"] = len(now_errors)
                result["success"] = (result["inventory_passed"] and "failure" not in result
                                     and result.get("readback_passed", False)
                                     and now_errors == errors)
                report["rows"].append(result)
                journal.write(json.dumps(result, allow_nan=False)+"\n")
                journal.flush()
                if not result["success"]:
                    report["stopped_after"] = row["id"]
                    break
    except Exception:
        report["failure"] = traceback.format_exc()
    finally:
        after = fixture.snapshot(project)
        kept_after, ignored_after = gated(after, context["case"])
        report["inventory_after_sha256"] = snapshot_digest(kept_after)
        report["full_inventory_after_sha256"] = snapshot_digest(after)
        report["ignored_tabgroup_entries_after"] = ignored_after
        report["full_inventory_unchanged"] = after == original
        report["context_restored"] = active_context(app, net) == context
        report["inventory_passed"] = kept_after == kept_original and report["context_restored"]
        write_json(directory/f"ft63_batch_{name}_inventory_after.json", after)
        report["warnings_after"] = fixture.capture(output, category.Warn)
        report["errors_after"] = fixture.capture(output, category.Error)
        report["success"] = (report["inventory_passed"] and report["errors_before"] == report["errors_after"]
                             and len(report["rows"]) == len(plan["rows"])
                             and all(r["success"] for r in report["rows"]) and "failure" not in report)
        write_json(directory/f"ft63_batch_{name}_result.json", report)
        app.PrintPlain(f"FT-63 saturation readback completed: success={report['success']}; fixtures={len(report['rows'])}")


if __name__ == "__main__":
    main()
