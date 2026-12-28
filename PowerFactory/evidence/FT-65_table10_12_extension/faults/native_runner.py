"""Native runner for the separately approved, sealed stage 2 launches of PR #183.

It is the FT-64 runner with four changes. A three-phase load flow measures the
LV minus HV voltage angle, launch 2 stops after the readback, the results keep
measured values without copies of the sealed predictions, and the creator
commit is new. The inventory, cleanup and console-capture gates are unchanged.
"""
import cmath
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import subprocess
import sys
import traceback
from uuid import uuid4

# Load native and package modules only after the immutable inputs are verified.
CREATOR_COMMIT = "cd1c394d5eba57066d2e0b6a339b2dc516fba47f"
# Fixtures and faults per launch.
LAUNCH_COUNTS = {1: (56, 112), 2: (8, 0)}


def native_call(method, *args):
    status = method(*args)
    if status not in (0, None):
        raise RuntimeError(f"Native {getattr(method, '__name__', repr(method))} returned {status}")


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


def tol_current(want):
    return max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(want))


def failed_fields(actual, expected, kind):
    """
    List the readings outside the sealed tolerance.

    Inputs:
        - actual (dict), expected (dict): Measured and predicted values with the same keys.
        - kind (str): "power" for load-flow values and "current" for fault currents.

    Outputs:
        - list: Names of the failed fields. An empty list means that every field passed.
    """
    failed = []
    for k, want in expected.items():
        tol = (ref.VOLTAGE_ABS_PU if k == "voltage_pu" else
               max(ref.POWER_ABS_MVA, ref.POWER_REL*abs(want)) if kind == "power" else tol_current(want))
        err = abs(actual[k]-want)
        if not (math.isfinite(err) and err <= tol):
            failed.append(k)
    return failed


def positive_sequence_deg(bus):
    """
    Read the positive-sequence voltage angle of a bus after a three-phase load flow.

    Inputs:
        - bus (object): ElmTerm with calculated phase voltages.

    Outputs:
        - float: Angle in degrees.

    Raises:
        RuntimeError: If a phase voltage is missing, not finite or not positive.

    Formula:
        V1 = (Va + a * Vb + a^2 * Vc) / 3
    """
    phasors = []
    for ph in "ABC":
        mag, deg = bus.GetAttribute("m:u:"+ph), bus.GetAttribute("m:phiu:"+ph)
        if not (math.isfinite(mag) and mag > 0 and math.isfinite(deg)):
            raise RuntimeError(f"Invalid phase voltage {ph}")
        phasors.append(cmath.rect(mag, math.radians(deg)))
    return math.degrees(cmath.phase((phasors[0]+ref.A*phasors[1]+ref.A**2*phasors[2])/3))


def angle_error_deg(measured, expected):
    """Return the absolute difference of two angles in degrees between 0 and 180."""
    return abs((measured-expected+180) % 360-180)


def active_context(app, net):
    return dict(project=path(app.GetActiveProject()), case=path(app.GetActiveStudyCase()),
                scenario=path(app.GetActiveScenario()), physical_grids=sorted(fixture.active_grids(app, net)))


def execute_profile(app, project, original_context, inventory_sha, row, report, angle_tolerance_deg):
    net, study, equip = (app.GetProjectFolder(k) for k in ("netdat", "study", "equip"))
    old_case, old_scenario = app.GetActiveStudyCase(), app.GetActiveScenario()
    if active_context(app, net) != original_context:
        raise RuntimeError("Original study context changed before opening the fixture")
    type_folder = fixture.parent_named(equip, "IntPrjfolder", "Transformer Types")
    p = row["parameters"]
    sn = p["rated_power_mva"]
    tag = "PR183 "+uuid4().hex[:8]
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

    def verify_map(obj, fields, record_as=None):
        actual = {k: obj.GetAttribute(k) for k in fields}
        if record_as is not None:
            report[record_as] = actual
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
        verify_map(tr, row["element_readback"], "element_readback")
        verify_map(typ, row["type_readback"], "type_readback")
        report["readback_passed"] = True
        if "load_flow" not in row:
            return   # Launch 2 checks the saturation readback without any calculation.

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
        # The angle comes first, because the Complete fault method uses the last load-flow settings.
        write(ldf, iopt_net=1, iopt_pq=1)
        execute(ldf, "ComLdf:three-phase")
        measured_deg = (positive_sequence_deg(lv)-positive_sequence_deg(hv)+180) % 360-180
        angle = row["angle"]
        angle_ok = angle_error_deg(measured_deg, angle["lv_minus_hv_deg"]) <= angle_tolerance_deg
        control_rejected = angle_error_deg(measured_deg, angle["control_lv_minus_hv_deg"]) > angle_tolerance_deg
        report["angle"] = dict(success=angle_ok and control_rejected, lv_minus_hv_deg=measured_deg,
                               control_rejected=control_rejected)
        if not report["angle"]["success"]:
            return
        write(ldf, iopt_net=0, iopt_pq=1)
        execute(ldf, "ComLdf:loaded")
        f, r = {"HV": "bushv", "LV": "buslv"}[feed], {"HV": "bushv", "LV": "buslv"}[receiving]
        pin, pout = read(tr, "m:P:"+f, "MW"), read(tr, "m:P:"+r, "MW")
        actual = dict(voltage_pu=read(buses[receiving], "m:u", "p.u."), p_feed_mw=pin, p_receiving_mw=pout,
                      q_feed_mvar=read(tr, "m:Q:"+f, "Mvar"), q_receiving_mvar=read(tr, "m:Q:"+r, "Mvar"),
                      p_loss_mw=pin+pout)
        failed = failed_fields(actual, row["load_flow"], "power")
        lf_ok = not failed
        report["load_flow"] = dict(success=lf_ok, actual=actual, failed=failed)

        if not lf_ok or not cases:
            return
        shc = create(case, "ComShc", tag)
        for kind, e in cases.items():
            record = report[kind] = dict(success=False)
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
            failed = failed_fields(actual, e["expected"], "current")
            control_rejected = bool(failed_fields(actual, e["control"], "current"))
            record.update(success=not failed and control_rejected, rf_ohm=rf, failed=failed,
                          control_rejected=control_rejected)
            if not record["success"]:
                return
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


def verify_seal(package, checkout, launch, matrix_sha256):
    matrix = package / f"launch_{launch}_sealed.json"
    payload = matrix.read_bytes()
    if hashlib.sha256(payload).hexdigest() != matrix_sha256:
        raise RuntimeError("Matrix hash mismatch")
    plan = json.loads(payload)
    if (plan["status"], plan["creator_commit"], plan["launch"]) != ("sealed", CREATOR_COMMIT, launch):
        raise RuntimeError("Sealed matrix identity mismatch")
    for scope, root in (("package", package), ("checkout", checkout)):
        for name, expected in plan[f"{scope}_sha256"].items():
            if sha(root / name) != expected:
                raise RuntimeError(f"{scope} file hash mismatch: {name}")
    def git(*args):
        env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
        return subprocess.check_output(["git", "-C", str(checkout), *args], env=env, text=True).strip()

    if git("rev-parse", "HEAD") != CREATOR_COMMIT or git("status", "--porcelain"):
        raise RuntimeError("The sealed creator checkout must be clean at the exact commit")
    return plan


def run_sealed(package, checkout, launch, matrix_sha256, approval_path, directory):
    plan = verify_seal(package, checkout, launch, matrix_sha256)
    if (len(plan["rows"]), sum(len(r.get("cases", {})) for r in plan["rows"])) != LAUNCH_COUNTS[launch]:
        raise RuntimeError("Incorrect sealed fixture or fault count")
    marker = directory / "launch_once.json"
    if marker.exists() or any(directory.glob(f"launch_{launch}_*_journal.ndjson")):
        raise RuntimeError("A journal or launch marker already exists for this launch")
    if not approval_path.is_file():
        raise RuntimeError("Separate launch approval is required")
    approval = json.loads(approval_path.read_bytes())
    if (approval["launch"], approval["matrix_sha256"], approval["creator_commit"]) != (
        launch, matrix_sha256, CREATOR_COMMIT
    ):
        raise RuntimeError("Approval does not match the sealed launch")
    approved_project, approved_case = approval["project"], approval["study_case"]
    if not approved_project or not approved_case or not approved_case.startswith(approved_project + "\\"):
        raise RuntimeError("Approval must name an exact project and its study case")

    global powerfactory, fixture, ref, Agent, path, verify, write, read
    import powerfactory

    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("The interactive PowerFactory application is unavailable")
    project = app.GetActiveProject()
    case = app.GetActiveStudyCase()
    if (project is None or project.GetFullName() != approved_project or
            case is None or case.GetFullName() != approved_case):
        raise RuntimeError("Approved project and study case required")
    previous_path = sys.path[:]
    previous_checkout = os.environ.get("POWERMCP_CHECKOUT")
    try:
        sys.path[:0] = [str(package), str(checkout)]
        os.environ["POWERMCP_CHECKOUT"] = str(checkout)
        from PowerFactory import Agent_DIgSILENT
        from PowerFactory import evemtbench
        for module in (Agent_DIgSILENT, evemtbench):
            if Path(module.__file__).resolve().parent != (checkout / "PowerFactory").resolve():
                raise RuntimeError("A creator module is cached from a different checkout")
        # Avoid reusing a reference module cached by a previous ComPython run.
        for module_name in ("combined_reference", "yzn_loaded_fault_250_lossy_reference"):
            old = sys.modules.get(module_name)
            if old is not None and Path(old.__file__).resolve().parent != package.resolve():
                raise RuntimeError(f"Restart PowerFactory to clear the cached module {module_name}")
        import combined_reference as ref
        fixture_path = package / "yzn_loaded_fault_250_lossy_validation.py"
        from types import SimpleNamespace
        fixture = SimpleNamespace(**runpy.run_path(str(fixture_path)))
        fixture.write.__globals__["native_call"] = native_call
    finally:
        sys.path[:] = previous_path
        if previous_checkout is None:
            os.environ.pop("POWERMCP_CHECKOUT", None)
        else:
            os.environ["POWERMCP_CHECKOUT"] = previous_checkout
    Agent = fixture.DIgSILENTAgent
    if not hasattr(Agent, "_table12_point"):
        raise RuntimeError("Restart PowerFactory to clear the older creator module")
    path, verify, write, read = fixture.path, fixture.verify, fixture.write, fixture.read
    directory.mkdir(parents=True, exist_ok=True)
    name = f"launch_{launch}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    write_json(marker, dict(launch=launch, matrix_sha256=matrix_sha256, creator_commit=CREATOR_COMMIT,
                            project=approved_project, study_case=approved_case, run=name))
    net = app.GetProjectFolder("netdat")
    context = active_context(app, net)
    original = fixture.snapshot(project)
    kept_original, ignored_before = gated(original, context["case"])
    digest = snapshot_digest(kept_original)
    write_json(directory/f"{name}_inventory_before.json", original)
    output = app.GetOutputWindow()
    category = powerfactory.OutputWindow.MessageType
    errors = fixture.capture(output, category.Error)
    warnings = fixture.capture(output, category.Warn)
    report = dict(success=False, runner_sha256=sha(Path(__file__)),
                  sealed=True, launch=launch, creator_commit=CREATOR_COMMIT, matrix_sha256=matrix_sha256,
                  inventory_before_count=len(original),
                  inventory_before_sha256=digest, full_inventory_before_sha256=snapshot_digest(original),
                  gate_policy=GATE_POLICY, ignored_tabgroup_entries_before=ignored_before,
                  capture_scope="PowerFactory warning and error categories",
                  warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"{name}_journal.ndjson").open("x", encoding="utf-8") as journal:
            for row in plan["rows"]:
                result = dict(fixture=row["id"], commands=[], inventory_passed=False)
                try:
                    execute_profile(app, project, context, digest, row, result,
                                    plan["tolerances"]["angle_abs_deg"])
                except Exception:
                    result["failure"] = traceback.format_exc()
                now_errors = fixture.capture(output, category.Error)
                result["native_error_count_after"] = len(now_errors)
                result["success"] = (result["inventory_passed"] and "failure" not in result
                                     and result.get("readback_passed", False)
                                     and all(result.get(k, {}).get("success", False)
                                             for k in (["angle", "load_flow", *row["cases"]]
                                                       if "load_flow" in row else []))
                                     and now_errors == errors)
                report["rows"].append(result)
                journal.write(json.dumps(result, allow_nan=False, default=encode)+"\n")
                journal.flush()
                if not result["success"]:
                    report["stopped_after"] = row["id"]
                    break
                if len(report["rows"]) % 12 == 0:
                    app.PrintPlain(f"PR 183 stage 2: {len(report['rows'])} fixtures checked")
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
        write_json(directory/f"{name}_inventory_after.json", after)
        report["warnings_after"] = fixture.capture(output, category.Warn)
        report["errors_after"] = fixture.capture(output, category.Error)
        report["success"] = (report["inventory_passed"] and report["errors_before"] == report["errors_after"]
                             and len(report["rows"]) == len(plan["rows"])
                             and all(r["success"] for r in report["rows"]) and "failure" not in report)
        write_json(directory/f"{name}_result.json", report)
        app.PrintPlain(f"PR 183 stage 2 completed: success={report['success']}; fixtures={len(report['rows'])}")
    return report


if __name__ == "__main__":
    raise SystemExit("Use the separately approved sealed launcher for the selected launch.")
