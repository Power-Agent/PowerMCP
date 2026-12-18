"""Run the loaded LV ground-fault case once in ComPython v2.

The launcher sets POWERMCP_CHECKOUT and YZN_RESULT_DIR before running this file.
Each invocation saves a fresh report and uses a uniquely named fixture.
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
sys.path.insert(0, str(HERE))
import yzn_loaded_fault_250_lossy_reference as fault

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


def read(obj, field, unit):
    verify(obj.GetAttributeUnit(field).strip(), unit, field + " unit")
    result = obj.GetAttribute(field)
    if not math.isfinite(result):
        raise RuntimeError(f"Nonfinite {field}")
    return result


def compare(actual, expected, is_fault=False):
    results = {}
    for key, wanted in expected.items():
        tolerance = (max(fault.CURRENT_ABS_KA, fault.CURRENT_REL_TOL * abs(wanted))
                     if is_fault else fault.VOLTAGE_TOL)
        error = abs(actual[key] - wanted)
        results[key] = dict(actual=actual[key], expected=wanted, absolute_error=error,
                            tolerance=tolerance, passed=error <= tolerance)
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
    tag = "YznLossSLGF " + uuid4().hex[:8]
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
        write(grid, frnom=fault.HZ)
        native_call(grid.Activate)
        isolate()
        hv, lv = (create(grid, "ElmTerm", side) for side in ("HV", "LV"))
        write(hv, uknom=fault.HV_KV, outserv=0)
        write(lv, uknom=fault.LV_KV, outserv=0)
        plan = dict(voltage_class="20/0.4", vector_group="Yzn", clock_number=5, seed=0,
                    rated_power_mva=fault.MVA, nominal_frequency_hz=fault.HZ, out_of_service=True,
                    zero_sequence_model="yzn_ft60", yzn_profile=fault.PROFILE, grid_name=tag,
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
        typ = candidates[0]
        r1 = fault.COPPER_KW / (1000 * fault.MVA)
        x1 = math.sqrt(fault.UK_PU**2 - r1**2)
        declared = dict(strn=fault.MVA, frnom=fault.HZ, utrn_h=fault.HV_KV,
                        utrn_l=fault.LV_KV, tr2cn_h="Y", tr2cn_l="ZN", nt2ag=5,
                        r1pu=r1, x1pu=x1, r0pu=fault.R0_RATIO*r1, x0pu=fault.X0_RATIO*x1,
                        pfe=fault.PFE_KW, curmg=fault.EXCITATION_PCT,
                        gm1=fault.magnetizing_admittance().real,
                        xmlin=-1/fault.magnetizing_admittance().imag,
                        zx0hl_n=fault.HV_MAG_RATIO, rtox0_n=0.,
                        itrmt=0, itrldf=0, iHyster=0, iIntDelta=0, itrdr0=.9, itrdl0=.9)
        report["creator_type_readback"] = {k: typ.GetAttribute(k) for k in declared}
        for k, expected in declared.items():
            verify(report["creator_type_readback"][k], expected, k)
        supply = create(grid, "ElmXnet", "HV slack")
        write(supply, outserv=1, bus1=cubic(hv, "Supply"), bustp="SL", usetp=1., phiini=0.,
              snss=fault.SOURCE_MVA, snssmin=fault.SOURCE_MVA, rntxn=.1, rntxnmin=.1,
              z2tz1=1., r0tx0=.1, x0tx1=1.)
        factors = {k: 1. for k in ("c", "cfac", "cfactor", "c_factor", "cmax", "cmin")
                   if supply.HasAttribute(k) and "factor" in supply.GetAttributeDescription(k).lower()}
        if not factors:
            raise RuntimeError("No verified source c-factor controls")
        write(supply, **factors)
        report["source_c_factors"] = factors
        load = create(grid, "ElmLod", "Balanced delta impedance")
        load_type = create(equip, "TypLod", tag + " load type")
        roots.insert(0, load_type)
        write(load_type, phtech=0, loddy=0, aP=0., bP=0., aQ=0., bQ=0., kpu=2., kqu=2.)
        verify(load_type.GetAttribute("cP"), 1., "constant impedance P coefficient")
        verify(load_type.GetAttribute("cQ"), 1., "constant impedance Q coefficient")
        write(load, outserv=1, bus1=cubic(lv, "Load"), typ_id=load_type, mode_inp="PQ", scale0=1.)
        write(load, i_sym=0, plini=fault.P_MW, qlini=fault.Q_MVAR)
        cmd = create(case, "ComLdf", tag)
        write(cmd, iopt_net=0, iopt_at=0, iopt_pq=1, errlf=.0001,
              allowedBusErrMv=.0001, allowedBusErrLv=.0001)
        shc = create(case, "ComShc", tag)
        write(shc, iopt_mde=3, iopt_cur=0, iopt_allbus=0, iopt_shc="spgf",
              shcobj=lv, Rf=fault.FAULT_R_OHM, Xf=0.)
        for field in ("Rf", "Xf"):
            verify(shc.GetAttributeUnit(field).strip().lower(), "ohm", field + " unit")
        report["command_modes"] = {
            k: dict(value=value(shc.GetAttribute(k)), description=shc.GetAttributeDescription(k))
            for k in ("iopt_mde", "iopt_cur", "iopt_shc", "iopt_allbus", "iopt_init",
                      "iopt_inig", "iopt_lf", "iopt_ldf", "iopt_load", "iopt_lod")
            if shc.HasAttribute(k)
        }
        for obj in (tr, supply, load):
            write(obj, outserv=0)
        isolate()
        for command in (cmd, shc):
            verify(command.GetParent(), case, "owned command parent")

        expected = fault.reference()
        report["calculation_count"] += 1
        report["command_executions"].append("ComLdf")
        native_call(cmd.Execute)
        actual = dict(lv_voltage_pu=read(lv, "m:u", "p.u."),
                      load_mw=read(load, "m:P:bus1", "MW"),
                      load_mvar=read(load, "m:Q:bus1", "Mvar"),
                      transformer_hv_mw=read(tr, "m:P:bushv", "MW"),
                      transformer_hv_mvar=read(tr, "m:Q:bushv", "Mvar"))
        report["prefault_checks"] = compare(actual, expected["prefault"])
        if not all(c["passed"] for c in report["prefault_checks"].values()):
            raise RuntimeError("Pre-fault model comparison failed; fault was not executed")
        isolate()
        verify(load.GetAttribute("outserv"), 0, "load remains in service")
        report["calculation_count"] += 1
        report["command_executions"].append("ComShc")
        native_call(shc.Execute)
        actual = dict(fault_current_ka=read(lv, "m:Ikss", "kA"),
                      transformer_lv_i0_ka=read(tr, "m:I0:buslv", "kA"),
                      transformer_hv_i0_ka=read(tr, "m:I0:bushv", "kA"))
        report["fault_checks"] = {k: compare(actual, expected[k], is_fault=True)
                                  for k in ("retained_delta_load", "omitted_incremental_load")}
        report["matching_fault_models"] = [k for k, v in report["fault_checks"].items()
                                            if all(c["passed"] for c in v.values())]
        report["electrical_passed"] = report["matching_fault_models"] == ["retained_delta_load"]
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
    expected_hash = "6d18692c52692773bcbf60e1ac7ed3554b3974d2ff300afaa78af41735c22726"
    if hashlib.sha256((HERE/"yzn_loaded_fault_250_lossy_reference.py").read_bytes()).hexdigest() != expected_hash:
        raise RuntimeError("Frozen reference hash mismatch")
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    report = dict(success=False, electrical_passed=False, inventory_passed=False, calculation_count=0, command_executions=[],
                  profile=fault.PROFILE, script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  reference_sha256=hashlib.sha256((HERE/"yzn_loaded_fault_250_lossy_reference.py").read_bytes()).hexdigest(),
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
                             and report["command_executions"] == ["ComLdf", "ComShc"] and "failure" not in report
                             and report["errors_before"] == report["errors_after"])
        with (directory / f"yzn_loaded_fault_250_lossy_{name}.json").open("x", encoding="utf-8") as file:
            json.dump(report, file, default=encode, indent=2)
        app.PrintPlain(f"Yzn loaded LV A-ground validation success={report['success']}; solves={report['calculation_count']}")

if __name__ == "__main__":
    main()

