"""Run once from ComPython v2 in the approved test project.

The launcher sets POWERMCP_CHECKOUT and YZN_RESULT_DIR before running this file.
Each invocation saves a fresh report and uses a uniquely named fixture.
"""
import cmath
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
sys.path.insert(0, str(HERE))
import yzn_phase_reference as ref

REPO = Path(os.environ["POWERMCP_CHECKOUT"])
sys.path.insert(0, str(REPO))
from PowerFactory.Agent_DIgSILENT import DIgSILENTAgent


FIELDS = {
    "ElmNet": ("frnom",), "ElmTerm": ("uknom", "phtech", "outserv"),
    "ElmTr2": ("typ_id", "outserv", "bushv", "buslv", "neutConfig", "cgnd_h", "cgnd_l",
               "re0tr_h", "xe0tr_h", "re0tr_l", "xe0tr_l"),
    "TypTr2": ("strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag",
               "r1pu", "x1pu", "r0pu", "x0pu", "pfe", "curmg", "itrdl0", "itrdr0"),
    "StaCubic": ("obj_id",), "StaSwitch": ("on_off", "aUsage"),
    "ElmLod": ("typ_id", "bus1", "outserv", "mode_inp", "plini", "qlini", "scale0"),
    "ElmXnet": ("bus1", "outserv", "bustp", "usetp", "phiini"),
    "ComLdf": ("iopt_net", "iopt_at", "iopt_pq", "errlf", "allowedBusErrMv", "allowedBusErrLv"),
    "IntRef": ("obj_id",),
}

def path(obj):
    return obj.GetFullName() if obj is not None else None


def value(first):
    return path(first) if hasattr(first, "GetFullName") else first


def verify(actual, expected, field):
    good = math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6) if isinstance(expected, float) else value(actual) == value(expected)
    if not good:
        raise RuntimeError(f"{field}: expected {value(expected)!r}, read {value(actual)!r}")


def native_call(method, *args):
    status = method(*args)
    if status not in (0, None):
        raise RuntimeError(f"Native {method.__name__} returned {status}")


def write(obj, **fields):
    for field, expected in fields.items():
        native_call(obj.SetAttribute, field, expected)
    native_call(obj.WriteChangesToDb)
    for field, expected in fields.items():
        verify(obj.GetAttribute(field), expected, field)


def snapshot(project):
    inventory = {}
    for obj in project.GetContents("*", 1):
        key = path(obj)
        if key in inventory:
            raise RuntimeError(f"Ambiguous inventory identity: {key}")
        kind = obj.GetClassName()
        attrs = {f: value(obj.GetAttribute(f)) for f in FIELDS.get(kind, ()) if obj.HasAttribute(f)}
        inventory[key] = {"class": kind, "parent": path(obj.GetParent()), "fields": attrs}
    return inventory


def active_grids(app, net):
    prefix = path(net) + "\\"
    return {path(g): g for g in app.GetCalcRelevantObjects("*.ElmNet") if path(g).startswith(prefix)}


def sample(obj, magnitude, angle, phases="ABC"):
    readings = []
    for phase in phases:
        mag, deg = obj.GetAttribute(f"{magnitude}:{phase}"), obj.GetAttribute(f"{angle}:{phase}")
        if not math.isfinite(mag) or mag < 0:
            raise RuntimeError(f"Invalid {magnitude}:{phase} magnitude")
        if mag == 0:
            readings.append(0j)
        else:
            readings.append(cmath.rect(mag, math.radians(deg)))
    return tuple(readings)


def measure(hv, lv, tr):
    h = sample(hv, "m:u", "m:phiu")
    l = sample(lv, "m:u", "m:phiu")
    ih = sample(tr, "m:I:bushv", "m:phii:bushv")
    il = sample(tr, "m:I:buslv", "m:phii:buslv")
    rot = cmath.rect(1., -cmath.phase(h[0]))
    measured = {k: tuple(rot * item for item in v) for k, v in (
        ("hv_voltage_pu", h), ("lv_voltage_pu", l),
        ("hv_current_into_transformer_ka", ih), ("lv_current_into_transformer_ka", il),
    )}
    measured["lv_neutral_current_ka"] = abs(sum(il))
    measured["hv_zero_current_ka"] = abs(sum(ih)) / 3
    return measured


def compare(measured):
    results = {}
    for field, expected in ref.reference().items():
        actual = measured[field]
        wanted = expected if isinstance(expected, tuple) else (expected,)
        read = actual if isinstance(actual, tuple) else (actual,)
        checks = []
        for m, r in zip(read, wanted, strict=True):
            tol = ref.VOLTAGE_TOL_PU if "voltage" in field else max(ref.CURRENT_ABS_TOL_KA, ref.CURRENT_REL_TOL * abs(r))
            checks.append(dict(actual=m, expected=r, absolute_error=abs(m-r), tolerance=tol, passed=abs(m-r) <= tol))
        results[field] = checks
    return results


def parent_named(parent, kind, name):
    matches = [o for o in parent.GetContents(f"*.{kind}", 1) if o.GetAttribute("loc_name") == name]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {kind} object named {name}")
    return matches[0]


def run(app, report):
    project = app.GetActiveProject()
    old_case = app.GetActiveStudyCase()
    old_scenario = app.GetActiveScenario()
    approved = os.environ.get("YZN_APPROVED_PROJECT")
    if not approved or path(project) != approved or old_case is None:
        raise RuntimeError("The exact approved project and an existing study case must be active")
    net = app.GetProjectFolder("netdat")
    study = app.GetProjectFolder("study")
    equip = app.GetProjectFolder("equip")
    type_folder = parent_named(equip, "IntPrjfolder", "Transformer Types")
    old_grids = set(active_grids(app, net))
    report["context_before"] = dict(project=path(project), case=path(old_case), scenario=path(old_scenario),
                                    physical_grids=sorted(old_grids))
    before = report["inventory_before"] = snapshot(project)
    tag = "Yzn1ph " + uuid4().hex[:8]
    type_name = tag + " type"
    roots = []
    case = grid = None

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

    def isolate():
        if (path(app.GetActiveProject()) != approved or path(app.GetActiveStudyCase()) != path(case)
                or app.GetActiveScenario() is not None or set(active_grids(app, net)) != {path(grid)}):
            raise RuntimeError("Isolation gate failed")

    try:
        case = create(study, "IntCase", tag, True)
        native_call(case.Activate)
        for inherited in active_grids(app, net).values():
            native_call(inherited.Deactivate)
        grid = create(net, "ElmNet", tag, True)
        write(grid, frnom=ref.HZ)
        native_call(grid.Activate)
        isolate()
        hv, lv = (create(grid, "ElmTerm", side) for side in ("HV", "LV"))
        write(hv, uknom=ref.HV_KV, outserv=0)
        write(lv, uknom=ref.LV_KV, outserv=0)
        plan = dict(voltage_class="20/0.4", vector_group="Yzn", clock_number=5, seed=0,
                    rated_power_mva=ref.MVA, nominal_frequency_hz=ref.HZ, out_of_service=True,
                    zero_sequence_model="yzn_ft60", yzn_profile=ref.PROFILE, grid_name=tag,
                    transformer_name=tag, type_name=type_name, high_voltage_bus_name="HV",
                    low_voltage_bus_name="LV", open_digsilent=False)
        descriptor = DIgSILENTAgent.__dict__["_get_application"]
        try:
            DIgSILENTAgent._get_application = classmethod(lambda cls, open_digsilent: app)
            preview = DIgSILENTAgent.create_evemtbench_component("transformer", plan)
            if not preview["success"] or preview["applied"]:
                raise RuntimeError(preview["message"])
            applied = DIgSILENTAgent.create_evemtbench_component(
                "transformer", dict(plan, confirmation=preview["confirmation_required"]))
        finally:
            DIgSILENTAgent._get_application = descriptor
        candidates = [o for o in type_folder.GetContents("*.TypTr2", 1) if o.GetAttribute("loc_name") == type_name]
        if len(candidates) == 1:
            roots.insert(0, candidates[0])
        if not applied["success"] or not applied["applied"]:
            raise RuntimeError(applied["message"])
        tr = parent_named(grid, "ElmTr2", tag)
        verify(tr.GetAttribute("outserv"), 1, "creator outserv")
        supply = create(grid, "ElmXnet", "Ideal HV slack")
        write(supply, outserv=1, bus1=cubic(hv, "Supply"), bustp="SL", usetp=1., phiini=0.)
        load = create(grid, "ElmLod", "Phase A only")
        load_type = create(equip, "TypLod", tag + " load type")
        roots.insert(0, load_type)
        write(load_type, phtech=9, loddy=0, aP=0., bP=0., aQ=0., bQ=0., kpu=0., kqu=0.)
        write(load, outserv=1, bus1=cubic(lv, "Load"), typ_id=load_type, mode_inp="PQ", scale0=1.)
        write(load, plini=ref.P_MW, qlini=ref.Q_MVAR)
        report["load_technology"] = load_type.GetAttributeDescription("phtech")
        report["load_phase_cubicle"] = load.GetAttribute("bus1").GetAttribute("cPhInfo")
        cmd = create(case, "ComLdf", tag)
        write(cmd, iopt_net=1, iopt_at=0, iopt_pq=0, errlf=.0001,
              allowedBusErrMv=.0001, allowedBusErrLv=.0001)
        for obj in (tr, supply, load):
            write(obj, outserv=0)
        isolate()
        if path(cmd.GetParent()) != path(case):
            raise RuntimeError("The isolated command changed ownership")
        report["calculation_count"] += 1
        native_call(cmd.Execute)
        report["checks"] = compare(measure(hv, lv, tr))
        report["electrical_passed"] = all(c["passed"] for group in report["checks"].values() for c in group)
    finally:
        cleanup = report["cleanup_errors"] = []
        try:
            native_call(old_case.Activate)
            if path(app.GetActiveScenario()) != path(old_scenario):
                if old_scenario is None:
                    native_call(app.GetActiveScenario().Deactivate)
                else:
                    native_call(old_scenario.Activate)
        except Exception as exc:
            cleanup.append(f"Context restoration: {exc}")
        for obj in reversed(roots):
            try:
                native_call(obj.Delete)
            except Exception as exc:
                cleanup.append(f"Owned fixture cleanup: {exc}")
        report["context_after"] = dict(project=path(app.GetActiveProject()), case=path(app.GetActiveStudyCase()),
            scenario=path(app.GetActiveScenario()), physical_grids=sorted(active_grids(app, net)))
        after = report["inventory_after"] = snapshot(project)
        report["inventory_diff"] = dict(added=sorted(after.keys()-before.keys()),
            removed=sorted(before.keys()-after.keys()),
            changed=sorted(k for k in before.keys() & after.keys() if before[k] != after[k]))
        report["inventory_passed"] = (not cleanup and report["context_before"] == report["context_after"]
            and not any(report["inventory_diff"].values()))


def capture(output, kind):
    output.Flush()
    return [str(msg) for msg in output.GetContent(kind)]


def encode(obj):
    if isinstance(obj, complex):
        return [obj.real, obj.imag]
    raise TypeError(type(obj).__name__)


def main():
    directory = Path(os.environ["YZN_RESULT_DIR"])
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    report = dict(success=False, electrical_passed=False, inventory_passed=False, calculation_count=0,
                  profile=ref.PROFILE, script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  reference_sha256=hashlib.sha256((HERE/"yzn_phase_reference.py").read_bytes()).hexdigest(),
                  capture_scope="PowerFactory Output Window warning and error categories")
    app = powerfactory.GetApplication()
    output = app.GetOutputWindow()
    category = powerfactory.OutputWindow.MessageType
    report["warnings_before"] = capture(output, category.Warn)
    report["errors_before"] = capture(output, category.Error)
    try:
        run(app, report)
    except Exception:
        report["failure"] = traceback.format_exc()
    finally:
        report["warnings_after"] = capture(output, category.Warn)
        report["errors_after"] = capture(output, category.Error)
        report["success"] = (report["electrical_passed"] and report["inventory_passed"]
                             and report["calculation_count"] == 1 and "failure" not in report
                             and report["errors_before"] == report["errors_after"])
        with (directory / f"yzn_unbalanced_{name}.json").open("x", encoding="utf-8") as file:
            json.dump(report, file, default=encode, indent=2)
        app.PrintPlain(f"Yzn unbalanced validation success={report['success']}; solves={report['calculation_count']}")

if __name__ == "__main__":
    main()

