"""Run the frozen FT-62 Block matrix in one approved ComPython launch.

The runner independently reads every declared type and element field before
energising the isolated fixture. It scores the same readings against the
Table 10 reference and the old-default control, and retains the established
inventory, cleanup and console-capture gates.
"""
from datetime import datetime, timezone
import hashlib
import json
import math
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
import combined_reference as ref

def native_call(method, *args):
    status = method(*args)
    if status not in (0, None):
        raise RuntimeError(f"Native {getattr(method, '__name__', repr(method))} returned {status}")


fixture.native_call = native_call   # fixture.write looks this up at call time
Agent = fixture.DIgSILENTAgent
path, verify, write, read = fixture.path, fixture.verify, fixture.write, fixture.read
SHC_CODE = {"SLG": "spgf", "LLG": "2pgf"}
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


def encode(value):
    if isinstance(value, complex):
        return [value.real, value.imag]
    raise TypeError(type(value).__name__)


def load_plan():
    p = HERE/"ft62_frozen.json"
    if sha(p) != os.environ["FT62_FROZEN_MATRIX_SHA256"]:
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


def tol_current(want):
    return max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(want))


def score_scalars(actual, expected, kind):
    out = {}
    for k, want in expected.items():
        tol = (ref.VOLTAGE_ABS_PU if k == "voltage_pu" else
               max(ref.POWER_ABS_MVA, ref.POWER_REL*abs(want)) if kind == "power" else tol_current(want))
        err = abs(actual[k]-want)
        out[k] = dict(actual=actual[k], expected=want, absolute_error=err, tolerance=tol,
                      passed=math.isfinite(err) and err <= tol)
    return out


def active_context(app, net):
    return dict(project=path(app.GetActiveProject()), case=path(app.GetActiveStudyCase()),
                scenario=path(app.GetActiveScenario()), physical_grids=sorted(fixture.active_grids(app, net)))


def execute_profile(app, project, original_context, inventory_sha, row, report):
    net, study, equip = (app.GetProjectFolder(k) for k in ("netdat", "study", "equip"))
    old_case, old_scenario = app.GetActiveStudyCase(), app.GetActiveScenario()
    if active_context(app, net) != original_context:
        raise RuntimeError("Original study context changed before opening the fixture")
    type_folder = fixture.parent_named(equip, "IntPrjfolder", "Transformer Types")
    p = row["parameters"]
    sn = p["rated_power_mva"]
    tag = "FT62 "+uuid4().hex[:8]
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

    def cubic(bus, name):
        cub = create(bus, "StaCubic", name)
        write(create(cub, "StaSwitch", "Switch"), aUsage="cbk", on_off=1)
        return cub

    def isolated():
        if (path(app.GetActiveProject()) != path(project) or path(app.GetActiveStudyCase()) != path(case)
                or app.GetActiveScenario() is not None or set(fixture.active_grids(app, net)) != {path(grid)}):
            raise RuntimeError("Isolation gate failed")

    def execute(command, kind):
        isolated()
        verify(command.GetParent(), case, "owned command case")
        report["commands"].append(kind)
        native_call(command.Execute)

    def verify_map(obj, fields):
        actual = {k: obj.GetAttribute(k) for k in fields}
        for k, want in fields.items():
            verify(actual[k], want, k)
        return actual

    try:
        case = create(study, "IntCase", tag, True)
        native_call(case.Activate)
        for inherited in fixture.active_grids(app, net).values():
            native_call(inherited.Deactivate)
        grid = create(net, "ElmNet", tag, True)
        write(grid, frnom=p["nominal_frequency_hz"])
        verify(grid.GetAttribute("frnom"), p["nominal_frequency_hz"], "grid frequency")
        native_call(grid.Activate)
        isolated()
        hv, lv = (create(grid, "ElmTerm", side) for side in ("HV", "LV"))
        write(hv, uknom=p["high_voltage_kv"], outserv=0)
        write(lv, uknom=p["low_voltage_kv"], outserv=0)
        buses = {"HV": hv, "LV": lv}
        args = dict(row["options"], out_of_service=True, open_digsilent=False, transformer_name=tag,
                    type_name=type_name, high_voltage_bus_name="HV", low_voltage_bus_name="LV", grid_name=tag)
        original = Agent.__dict__["_get_application"]
        try:
            Agent._get_application = classmethod(lambda cls, open_digsilent: app)
            preview = Agent.create_evemtbench_component("transformer", args)
            if not preview["success"] or preview["applied"]:
                raise RuntimeError(preview["message"])
            if preview["item"]["parameters"] != p:
                raise RuntimeError("Creator inputs changed since the freeze")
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
        report["bus_readback"] = {
            side: verify_map(bus, dict(uknom=p[key], outserv=0))
            for side, bus, key in (("HV", hv, "high_voltage_kv"), ("LV", lv, "low_voltage_kv"))
        }
        report["element_readback"] = verify_map(tr, row["element_readback"])
        report["type_readback"] = verify_map(typ, row["type_readback"])
        report["readback_passed"] = True

        feed, receiving = row["feed"], row["receiving"]
        supply = create(grid, "ElmXnet", "Slack")
        write(supply, outserv=1, bus1=cubic(buses[feed], "Supply"), bustp="SL", usetp=1., phiini=0.)
        write(supply, snss=ref.SOURCE_RATIO*sn, snssmin=ref.SOURCE_RATIO*sn, rntxn=.1, rntxnmin=.1,
              z2tz1=1., r0tx0=.1, x0tx1=1.)
        factors = {k: 1. for k in ("c", "cfac", "cfactor", "c_factor", "cmax", "cmin")
                   if supply.HasAttribute(k) and "factor" in supply.GetAttributeDescription(k).lower()}
        if not factors:
            raise RuntimeError("No verified source c-factor controls")
        write(supply, **factors)
        load_type = create(equip, "TypLod", tag+" load type")
        roots.insert(0, load_type)
        load = create(grid, "ElmLod", "Owned receiving load")
        write(load, outserv=1, bus1=cubic(buses[receiving], "Load"), typ_id=load_type)

        def configure_load(tech, p_mw, q_mvar):
            write(load, outserv=1)
            write(load_type, phtech=tech, loddy=0, aP=0., bP=0., aQ=0., bQ=0., kpu=2., kqu=2.)
            verify_map(load_type, dict(cP=1., cQ=1.))
            write(load, mode_inp="PQ", plini=p_mw, qlini=q_mvar, scale0=1.)
            if tech == 0:
                write(load, i_sym=0)
            write(load, outserv=0)

        ldf = create(case, "ComLdf", tag)
        write(ldf, iopt_net=0, iopt_at=0, iopt_pq=1, errlf=.0001, allowedBusErrMv=.0001, allowedBusErrLv=.0001)
        write(tr, outserv=0)
        write(supply, outserv=0)
        cases = row["cases"]

        configure_load(0, ref.LOAD_P_PU*sn, ref.LOAD_Q_PU*sn)
        write(ldf, iopt_net=0, iopt_pq=1)
        execute(ldf, "ComLdf:loaded")
        f, r = {"HV": "bushv", "LV": "buslv"}[feed], {"HV": "bushv", "LV": "buslv"}[receiving]
        pin, pout = read(tr, "m:P:"+f, "MW"), read(tr, "m:P:"+r, "MW")
        actual = dict(voltage_pu=read(buses[receiving], "m:u", "p.u."), p_feed_mw=pin, p_receiving_mw=pout,
                      q_feed_mvar=read(tr, "m:Q:"+f, "Mvar"), q_receiving_mvar=read(tr, "m:Q:"+r, "Mvar"),
                      p_loss_mw=pin+pout)
        lf_checks = score_scalars(actual, row["load_flow"], "power")
        lf_ok = all(c["passed"] for c in lf_checks.values())
        report["load_flow"] = dict(success=lf_ok, scope=row["load_flow_scope"], checks=lf_checks)

        shc = create(case, "ComShc", tag)
        for kind, e in cases.items():
            record = report[kind] = dict(success=False)
            if not lf_ok:
                record["reason"] = "Loaded reference gate failed; ComShc was not executed."
                continue
            rf = e.get("rf_ohm", 0.)
            write(shc, iopt_mde=3, iopt_cur=0, iopt_allbus=0, iopt_shc=SHC_CODE[kind],
                  shcobj=buses[e["fault_side"]], Rf=rf, Xf=0.)
            for field in ("Rf", "Xf"):
                verify(shc.GetAttributeUnit(field).strip().lower(), "ohm", field+" unit")
            verify(load.GetAttribute("outserv"), 0, "load remains in service")
            execute(shc, "ComShc:"+kind)
            bus = buses[e["fault_side"]]
            got = {"transformer_hv_i0_ka": read(tr, "m:I0:bushv", "kA"),
                   "transformer_lv_i0_ka": read(tr, "m:I0:buslv", "kA")}
            ikss = read(bus, "m:Ikss", "kA")
            raw = {"m:Ikss": ikss}
            for ph in "ABC":
                if bus.HasAttribute("m:Ikss:"+ph):
                    raw["m:Ikss:"+ph] = read(bus, "m:Ikss:"+ph, "kA")
            record["raw_fault_bus_ka"] = raw
            record["raw_transformer_i0_ka"] = got
            if kind == "LLG":
                if not {"m:Ikss:B", "m:Ikss:C"} <= raw.keys():
                    raise RuntimeError("Per-phase fault fields m:Ikss:B/C unavailable")
                actual = dict(got, phase_b_ka=raw["m:Ikss:B"], phase_c_ka=raw["m:Ikss:C"])
            else:
                actual = dict(got, fault_current_ka=ikss)
            checks = score_scalars(actual, e["retained_delta_load"], "current")
            control = score_scalars(actual, e["old_defaults"], "current")
            primary_passed = all(check["passed"] for check in checks.values())
            control_rejected = any(not check["passed"] for check in control.values())
            record.update(success=primary_passed and control_rejected, rf_ohm=rf,
                          checks=checks, old_default_checks=control, old_defaults_rejected=control_rejected)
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
        json.dump(value, file, indent=2, allow_nan=False, default=encode)
        file.write("\n")


def main():
    directory = Path(os.environ["FT62_RESULT_DIR"])
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid4().hex[:8]
    plan = load_plan()
    app = powerfactory.GetApplication()
    project = app.GetActiveProject()
    if path(project) != os.environ["FT62_APPROVED_PROJECT"] or app.GetActiveStudyCase() is None:
        raise RuntimeError("Approved active PowerFactory project and study case required")
    net = app.GetProjectFolder("netdat")
    context = active_context(app, net)
    original = fixture.snapshot(project)
    kept_original, ignored_before = gated(original, context["case"])
    digest = snapshot_digest(kept_original)
    write_json(directory/f"ft62_batch_{name}_inventory_before.json", original)
    output = app.GetOutputWindow()
    category = powerfactory.OutputWindow.MessageType
    errors = fixture.capture(output, category.Error)
    warnings = fixture.capture(output, category.Warn)
    report = dict(success=False, runner_sha256=sha(Path(__file__)),
                  matrix_sha256=os.environ["FT62_FROZEN_MATRIX_SHA256"],
                  reference_sha256=plan["package_sha256"]["rf_block_reference.py"], inventory_before_count=len(original),
                  inventory_before_sha256=digest, full_inventory_before_sha256=snapshot_digest(original),
                  gate_policy=GATE_POLICY, ignored_tabgroup_entries_before=ignored_before,
                  capture_scope="PowerFactory warning and error categories",
                  warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"ft62_batch_{name}_journal.ndjson").open("x", encoding="utf-8") as journal:
            for row in plan["rows"]:
                result = dict(fixture=row["id"], family=row["family"], purpose=row["purpose"],
                              commands=[], inventory_passed=False)
                try:
                    execute_profile(app, project, context, digest, row, result)
                except Exception:
                    result["failure"] = traceback.format_exc()
                now_errors = fixture.capture(output, category.Error)
                result["native_error_count_after"] = len(now_errors)
                result["success"] = (result["inventory_passed"] and "failure" not in result
                                     and result.get("readback_passed", False)
                                     and result.get("load_flow", {}).get("success", False)
                                     and all(result.get(k, {}).get("success", False)
                                             for k in row["cases"])
                                     and now_errors == errors)
                report["rows"].append(result)
                journal.write(json.dumps(result, allow_nan=False, default=encode)+"\n")
                journal.flush()
                if not result["inventory_passed"] or now_errors != errors:
                    report["stopped_after"] = row["id"]
                    break
                if len(report["rows"]) % 12 == 0:
                    app.PrintPlain(f"FT-62 Block batch: {len(report['rows'])} fixtures checked")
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
        write_json(directory/f"ft62_batch_{name}_inventory_after.json", after)
        report["warnings_after"] = fixture.capture(output, category.Warn)
        report["errors_after"] = fixture.capture(output, category.Error)
        report["success"] = (report["inventory_passed"] and report["errors_before"] == report["errors_after"]
                             and len(report["rows"]) == len(plan["rows"])
                             and all(r["success"] for r in report["rows"]) and "failure" not in report)
        write_json(directory/f"ft62_batch_{name}_result.json", report)
        app.PrintPlain(f"FT-62 Block batch completed: success={report['success']}; fixtures={len(report['rows'])}")


if __name__ == "__main__":
    main()
