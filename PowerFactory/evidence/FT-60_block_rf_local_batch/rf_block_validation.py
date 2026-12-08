"""Execute the frozen Block zero-sequence and Rf-convention matrix from one ComPython launch.

Derived from combined_validation_v2 (same fixtures, isolation, cleanup, tab-group-only inventory
gate, m:Ikss:B/C scoring for two-phase faults, and native_call return-code reporting).
Block fixtures read back the PowerFactory zero-sequence defaults and fail before any calculation
if they differ from the frozen basis. Rf cases score each frozen fault-impedance convention and
record which ones match.
"""
from datetime import datetime, timezone
import cmath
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
import rf_block_reference as rb

def native_call(method, *args):
    status = method(*args)
    if status not in (0, None):
        raise RuntimeError(f"Native {getattr(method, '__name__', repr(method))} returned {status}")


fixture.native_call = native_call   # fixture.write looks this up at call time
Agent = fixture.DIgSILENTAgent
path, verify, write, read = fixture.path, fixture.verify, fixture.write, fixture.read
SHC_CODE = {"SLG": "spgf", "LL": "2psc", "LLG": "2pgf", "LL_RF": "2psc", "LLG_RF": "2pgf"}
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
    p = HERE/"rf_block_frozen.json"
    if sha(p) != os.environ["RF_BLOCK_FROZEN_MATRIX_SHA256"]:
        raise RuntimeError("Frozen matrix hash mismatch")
    plan = json.loads(p.read_bytes())
    checks = [(HERE/"rf_block_reference.py", plan["reference_sha256"]),
              (HERE/"combined_reference.py", plan["base_reference_sha256"]),
              (REPO/"PowerFactory/data/evemtbench_transformers.json", plan["catalog_sha256"]),
              (REPO/"PowerFactory/evemtbench.py", plan["creator_sha256"]),
              *((REPO/"PowerFactory/evidence"/n, d) for n, d in plan["prior_evidence_sha256"].items())]
    if any(sha(f) != d for f, d in checks):
        raise RuntimeError("A frozen input, archived report, or verdict changed")
    return plan


def tol_current(want):
    return max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(want))


def score_scalars(actual, expected, kind):
    out = {}
    for k, want in expected.items():
        if k not in actual:
            continue
        tol = (ref.VOLTAGE_ABS_PU if k == "voltage_pu" else
               max(ref.POWER_ABS_MVA, ref.POWER_REL*abs(want)) if kind == "power" else tol_current(want))
        err = abs(actual[k]-want)
        out[k] = dict(actual=actual[k], expected=want, absolute_error=err, tolerance=tol,
                      passed=math.isfinite(err) and err <= tol)
    return out


def score_phasors(measured, expected):
    out = {}
    for key, wanted in expected.items():
        group = []
        for a, b in zip(measured[key], wanted, strict=True):
            target = complex(*b)
            tol = ref.VOLTAGE_ABS_PU if "voltage" in key else tol_current(target)
            err = abs(a-target)
            group.append(dict(actual=a, expected=target, absolute_error=err, tolerance=tol,
                              passed=math.isfinite(err) and err <= tol))
        out[key] = group
    return out


def all_passed(checks):
    flat = []
    for v in checks.values():
        flat.extend(v if isinstance(v, list) else [v])
    return all(c["passed"] for c in flat)


def sample(obj, magnitude, angle):
    readings = []
    for ph in "ABC":
        mag, deg = obj.GetAttribute(f"{magnitude}:{ph}"), obj.GetAttribute(f"{angle}:{ph}")
        if not math.isfinite(mag) or mag < 0:
            raise RuntimeError(f"Invalid {magnitude}:{ph}")
        readings.append(0j if mag == 0 else cmath.rect(mag, math.radians(deg)))
    return tuple(readings)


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
    tag = "Combined "+uuid4().hex[:8]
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
        zero = preview["item"].get("zero_sequence", {})
        report["element_readback"] = verify_map(tr, dict(outserv=1, **zero.get("element_attributes", {})))
        declared = dict(strn=sn, frnom=p["nominal_frequency_hz"], utrn_h=p["high_voltage_kv"],
                        utrn_l=p["low_voltage_kv"], **row["powerfactory_attributes"])
        declared.update(zero.get("type_attributes", {}))
        declared.update(zero.get("derived_type_attributes", {}))
        report["type_readback"] = verify_map(typ, declared)
        gate = row.get("block_readback_gate")
        if gate:
            got_type = {k: typ.GetAttribute(k) for k in gate["type"]}
            got_elem = {k: tr.GetAttribute(k) for k in gate["element"]}
            recorded = {k: typ.GetAttribute(k) for k in gate["recorded_only"]}
            report["block_zero_sequence_readback"] = dict(type=got_type, element=got_elem, recorded=recorded)
            for k, want in gate["type"].items():
                verify(got_type[k], want, "Block default "+k)
            for k, want in gate["element"].items():
                verify(got_elem[k], want, "Block default "+k)
            if not recorded["zx0hl_n"] >= gate["min_zx0hl_n"]:
                raise RuntimeError(f"Block zx0hl_n {recorded['zx0hl_n']} below the frozen sensitivity range")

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

        if "UNB" in cases:
            configure_load(9, ref.ONE_PHASE_P_PU*sn, ref.ONE_PHASE_Q_PU*sn)
            ph = load.GetAttribute("bus1").GetAttribute("cPhInfo")
            verify(ph, "a", "phase A load connection")
            write(ldf, iopt_net=1, iopt_pq=1)   # constant-Z single-phase load needs voltage dependency
            execute(ldf, "ComLdf:unbalanced")
            raw = {"hv_voltage_pu": sample(hv, "m:u", "m:phiu"), "lv_voltage_pu": sample(lv, "m:u", "m:phiu"),
                   "hv_current_into_transformer_ka": sample(tr, "m:I:bushv", "m:phii:bushv"),
                   "lv_current_into_transformer_ka": sample(tr, "m:I:buslv", "m:phii:buslv")}
            fv = raw[feed.lower()+"_voltage_pu"]
            v1 = (fv[0]+ref.A*fv[1]+ref.A**2*fv[2])/3
            rot = cmath.rect(1., -cmath.phase(v1))
            measured = {k: tuple(rot*x for x in vals) for k, vals in raw.items()}
            hyp = {h: score_phasors(measured, exp) for h, exp in cases["UNB"].items()}
            matches = [h for h, c in hyp.items() if all_passed(c)]
            report["UNB"] = dict(success=bool(matches), matching_hypotheses=matches, phase=ph,
                                 feed_positive_sequence_angle_deg=math.degrees(cmath.phase(v1)),
                                 checks=hyp)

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
        for kind in ("LL", "LLG", "SLG", "LL_RF", "LLG_RF"):
            if kind not in cases:
                continue
            e = cases[kind]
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
            if kind in ("LL", "LLG", "LL_RF", "LLG_RF") and not {"m:Ikss:B", "m:Ikss:C"} <= set(raw):
                raise RuntimeError("Per-phase fault fields m:Ikss:B/C unavailable")
            if kind in ("LL_RF", "LLG_RF"):
                actual = dict(got, phase_b_ka=raw["m:Ikss:B"], phase_c_ka=raw["m:Ikss:C"])
                conv = {c: score_scalars(actual, {k: exp[k] for k in actual}, "current")
                        for c, exp in e["conventions"].items()}
                matching = [c for c, ch in conv.items() if all_passed(ch)]
                record.update(success=bool(matching), matching_conventions=matching, conventions=conv,
                              rf_ohm=e["rf_ohm"])
                continue
            models = {}
            for model in ("retained_delta_load", "omitted_incremental_load"):
                exp = e[model]
                if kind == "LLG":
                    actual = dict(got, phase_b_ka=raw["m:Ikss:B"], phase_c_ka=raw["m:Ikss:C"])
                    checks = score_scalars(actual, {k: exp[k] for k in actual}, "current")
                elif kind == "LL":
                    expect = {k: v for k, v in exp.items() if k.startswith("transformer_")}
                    expect.update(phase_b_ka=exp["fault_current_ka"], phase_c_ka=exp["fault_current_ka"])
                    actual = dict(got, phase_b_ka=raw["m:Ikss:B"], phase_c_ka=raw["m:Ikss:C"])
                    checks = score_scalars(actual, expect, "current")
                else:
                    checks = score_scalars(dict(got, fault_current_ka=ikss), exp, "current")
                models[model] = dict(checks=checks, passed=all_passed(checks))
            matching = [m for m, v in models.items() if v["passed"]]
            record.update(success="retained_delta_load" in matching, matching_fault_models=matching, models=models)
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
    directory = Path(os.environ["YZN_RESULT_DIR"])
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid4().hex[:8]
    plan = load_plan()
    app = powerfactory.GetApplication()
    project = app.GetActiveProject()
    if path(project) != os.environ["YZN_APPROVED_PROJECT"] or app.GetActiveStudyCase() is None:
        raise RuntimeError("Approved active PowerFactory project and study case required")
    net = app.GetProjectFolder("netdat")
    context = active_context(app, net)
    original = fixture.snapshot(project)
    kept_original, ignored_before = gated(original, context["case"])
    digest = snapshot_digest(kept_original)
    write_json(directory/f"rf_block_batch_{name}_inventory_before.json", original)
    output = app.GetOutputWindow()
    category = powerfactory.OutputWindow.MessageType
    errors = fixture.capture(output, category.Error)
    warnings = fixture.capture(output, category.Warn)
    report = dict(success=False, runner_sha256=sha(Path(__file__)),
                  matrix_sha256=os.environ["RF_BLOCK_FROZEN_MATRIX_SHA256"],
                  reference_sha256=plan["reference_sha256"], inventory_before_count=len(original),
                  inventory_before_sha256=digest, full_inventory_before_sha256=snapshot_digest(original),
                  gate_policy=GATE_POLICY, ignored_tabgroup_entries_before=ignored_before,
                  capture_scope="PowerFactory warning and error categories",
                  warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"rf_block_batch_{name}_journal.ndjson").open("x", encoding="utf-8") as journal:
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
                    app.PrintPlain(f"Block/Rf local batch: {len(report['rows'])} fixtures checked")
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
        write_json(directory/f"rf_block_batch_{name}_inventory_after.json", after)
        report["warnings_after"] = fixture.capture(output, category.Warn)
        report["errors_after"] = fixture.capture(output, category.Error)
        report["success"] = (report["inventory_passed"] and report["errors_before"] == report["errors_after"]
                             and len(report["rows"]) == len(plan["rows"])
                             and all(r["success"] for r in report["rows"]) and "failure" not in report)
        write_json(directory/f"rf_block_batch_{name}_result.json", report)
        app.PrintPlain(f"Block/Rf local batch completed: success={report['success']}; fixtures={len(report['rows'])}")


if __name__ == "__main__":
    main()
