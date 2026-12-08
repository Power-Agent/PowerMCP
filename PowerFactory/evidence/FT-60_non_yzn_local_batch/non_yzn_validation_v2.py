"""Execute a pre-frozen non-Yzn matrix from one PowerFactory ComPython launch.

v2 gate: SetTabgroup objects directly under the original study case's
Graphics Board.SetDesktop are GUI layout objects that PowerFactory rebuilds on
case reactivation. They are excluded from the pass/fail inventory comparison
and every excluded entry is recorded. Any other inventory change still stops
the batch. The v1 attempt and its failed verdict are preserved separately.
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
import non_yzn_reference as ref

Agent = fixture.DIgSILENTAgent
path = fixture.path
verify = fixture.verify
write = fixture.write
native_call = fixture.native_call
read = fixture.read


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_digest(inventory):
    return hashlib.sha256(json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


GATE_POLICY = ("Pass/fail inventory comparison excludes only SetTabgroup objects whose parent is "
               "<original study case>\\Graphics Board.SetDesktop; excluded entries are recorded.")


def gated(inventory, case_path):
    board = case_path + "\\Graphics Board.SetDesktop"
    kept = {k: v for k, v in inventory.items()
            if not (v["class"] == "SetTabgroup" and v["parent"] == board)}
    return kept, sorted(k for k in inventory if k not in kept)


def load_plan():
    p = HERE / "non_yzn_frozen.json"
    if sha(p) != os.environ["NON_YZN_FROZEN_MATRIX_SHA256"]:
        raise RuntimeError("Frozen matrix hash mismatch")
    plan = json.loads(p.read_bytes())
    checks = [
        (HERE/"non_yzn_reference.py", plan["reference_sha256"]),
        (REPO/"PowerFactory/data/evemtbench_transformers.json", plan["catalog_sha256"]),
        (REPO/"PowerFactory/evemtbench.py",plan["creator_sha256"]),
        *((REPO/"PowerFactory/evidence"/name, digest) for name,digest in plan["prior_evidence_sha256"].items()),
    ]
    if any(sha(p) != digest for p,digest in checks):
        raise RuntimeError("A frozen input, archived report, or verdict changed")
    return plan


def score(actual, expected, fault=False):
    results={}
    for key,want in expected.items():
        tolerance=(max(ref.CURRENT_ABS_KA,ref.CURRENT_REL*abs(want)) if fault else
                   ref.VOLTAGE_ABS_PU if key=="voltage_pu" else
                   max(ref.POWER_ABS_MVA,ref.POWER_REL*abs(want)))
        error=abs(actual[key]-want)
        results[key]=dict(actual=actual[key],expected=want,absolute_error=error,
                          tolerance=tolerance,passed=math.isfinite(error) and error<=tolerance)
    return results


def active_context(app, net):
    return dict(project=path(app.GetActiveProject()),case=path(app.GetActiveStudyCase()),
                scenario=path(app.GetActiveScenario()),physical_grids=sorted(fixture.active_grids(app,net)))


def execute_profile(app, project, original_context, inventory_sha, row, report):
    net, study, equip = (app.GetProjectFolder(k) for k in ("netdat","study","equip"))
    old_case, old_scenario = app.GetActiveStudyCase(),app.GetActiveScenario()
    if active_context(app,net) != original_context:
        raise RuntimeError("Original study context changed before opening the fixture")
    type_folder = fixture.parent_named(equip,"IntPrjfolder","Transformer Types")
    e=row["expected"]
    p=row["parameters"]
    sn=p["rated_power_mva"]
    tag="NonYzn "+uuid4().hex[:8]
    type_name=tag+" type"
    case=grid=None
    roots=[]

    def create(parent,kind,name,owned_root=False):
        obj=parent.CreateObject(kind,name)
        if obj is None:
            raise RuntimeError(f"Could not create {kind} {name}")
        if owned_root:
            roots.append(obj)
        return obj

    def cubic(bus,name):
        cub=create(bus,"StaCubic",name)
        write(create(cub,"StaSwitch","Switch"),aUsage="cbk",on_off=1)
        return cub

    def isolated():
        if (path(app.GetActiveProject())!=path(project) or path(app.GetActiveStudyCase())!=path(case)
                or app.GetActiveScenario() is not None
                or set(fixture.active_grids(app,net))!={path(grid)}):
            raise RuntimeError("Isolation gate failed")

    def execute(command,kind):
        isolated()
        verify(command.GetParent(),case,"owned command case")
        report["commands"].append(kind)
        native_call(command.Execute)

    def verify_map(obj,fields):
        actual={k:obj.GetAttribute(k) for k in fields}
        for k,want in fields.items():
            verify(actual[k],want,k)
        return actual

    try:
        case=create(study,"IntCase",tag,True)
        native_call(case.Activate)
        for inherited in fixture.active_grids(app,net).values():
            native_call(inherited.Deactivate)
        grid=create(net,"ElmNet",tag,True)
        write(grid,frnom=p["nominal_frequency_hz"])
        native_call(grid.Activate)
        isolated()
        hv,lv=(create(grid,"ElmTerm",side) for side in ("HV","LV"))
        write(hv,uknom=p["high_voltage_kv"],outserv=0)
        write(lv,uknom=p["low_voltage_kv"],outserv=0)
        buses={"HV":hv,"LV":lv}
        args=dict(row["options"],out_of_service=True,open_digsilent=False,
                  transformer_name=tag,type_name=type_name,high_voltage_bus_name="HV",
                  low_voltage_bus_name="LV",grid_name=tag)
        original=Agent.__dict__["_get_application"]
        try:
            Agent._get_application=classmethod(lambda cls,open_digsilent: app)
            preview=Agent.create_evemtbench_component("transformer",args)
            if not preview["success"] or preview["applied"]:
                raise RuntimeError(preview["message"])
            if preview["item"]["parameters"]!=p:
                raise RuntimeError("Creator inputs changed since the freeze")
            applied=Agent.create_evemtbench_component(
                "transformer",dict(args,confirmation=preview["confirmation_required"]))
        finally:
            Agent._get_application=original
        types=[o for o in type_folder.GetContents("*.TypTr2",1) if o.GetAttribute("loc_name")==type_name]
        if len(types)==1:
            roots.insert(0,types[0])
        if not applied["success"] or not applied["applied"] or len(types)!=1:
            raise RuntimeError(applied["message"])
        typ=types[0]
        tr=fixture.parent_named(grid,"ElmTr2",tag)
        verify(tr.GetAttribute("typ_id"),typ,"creator type link")
        for field,bus in (("bushv",hv),("buslv",lv)):
            cub=tr.GetAttribute(field)
            verify(cub.GetParent(),bus,field+" cubicle parent")
            verify(cub.GetAttribute("obj_id"),tr,field+" cubicle element")
        zero=preview["item"].get("zero_sequence",{})
        report["element_readback"]=verify_map(tr,dict(outserv=1,**zero.get("element_attributes",{})))
        declared=dict(e["type_expected"],**{
            k:preview["item"]["powerfactory_attributes"][k]
            for k in ("tr2cn_h","tr2cn_l","nt2ag","itrmt")})
        declared.update(zero.get("type_attributes",{}))
        declared.update(zero.get("derived_type_attributes",{}))
        report["type_readback"]=verify_map(typ,declared)
        feed,receiving=e["feed"],e["receiving"]
        supply=create(grid,"ElmXnet","Slack")
        write(supply,outserv=1,bus1=cubic(buses[feed],"Supply"),bustp="SL",usetp=1.,phiini=0.)
        if "fault_side" in e:
            write(supply,snss=10*sn,snssmin=10*sn,rntxn=.1,rntxnmin=.1,z2tz1=1.,r0tx0=.1,x0tx1=1.)
            factors={k:1. for k in ("c","cfac","cfactor","c_factor","cmax","cmin")
                     if supply.HasAttribute(k) and "factor" in supply.GetAttributeDescription(k).lower()}
            if not factors:
                raise RuntimeError("No verified source c-factor controls")
            write(supply,**factors)
        load_type=create(equip,"TypLod",tag+" load type")
        roots.insert(0,load_type)
        load=create(grid,"ElmLod","Owned balanced delta load")
        write(load_type,phtech=0,loddy=0,aP=0.,bP=0.,aQ=0.,bQ=0.,kpu=2.,kqu=2.)
        verify_map(load_type,dict(cP=1.,cQ=1.))
        write(load,outserv=1,bus1=cubic(buses[receiving],"Load"),typ_id=load_type)
        write(load,mode_inp="PQ",i_sym=0,plini=ref.LOAD_P_PU*sn,qlini=ref.LOAD_Q_PU*sn,scale0=1.)
        ldf=create(case,"ComLdf",tag)
        write(ldf,iopt_net=0,iopt_at=0,iopt_pq=1,errlf=.0001,allowedBusErrMv=.0001,allowedBusErrLv=.0001)
        if "fault_side" in e:
            shc=create(case,"ComShc",tag)
            write(shc,iopt_mde=3,iopt_cur=0,iopt_allbus=0,iopt_shc="spgf",
                  shcobj=buses[e["fault_side"]],Rf=e["rf_ohm"],Xf=0.)
            for field in ("Rf","Xf"):
                verify(shc.GetAttributeUnit(field).strip().lower(),"ohm",field+" unit")
        for obj in (tr,supply,load):
            write(obj,outserv=0)
        execute(ldf,"ComLdf:loaded")
        suffix={"HV":"bushv","LV":"buslv"}
        f,r=suffix[feed],suffix[receiving]
        pin=read(tr,"m:P:"+f,"MW")
        pout=read(tr,"m:P:"+r,"MW")
        actual=dict(voltage_pu=read(buses[receiving],"m:u","p.u."),p_feed_mw=pin,p_receiving_mw=pout,
                    q_feed_mvar=read(tr,"m:Q:"+f,"Mvar"),q_receiving_mvar=read(tr,"m:Q:"+r,"Mvar"),
                    p_loss_mw=pin+pout)
        checks=score(actual,e["load_flow"])
        passed=all(check["passed"] for check in checks.values())
        report["load_flow"]=dict(success=passed,checks=checks)
        if "fault_side" in e:
            record=report["fault"]=dict(success=False)
            if not passed:
                record["reason"]="Loaded reference gate failed; ComShc was not executed."
            else:
                verify(load.GetAttribute("outserv"),0,"load remains in service")
                execute(shc,"ComShc:grounded-SLG")
                actual=dict(fault_current_ka=read(buses[e["fault_side"]],"m:Ikss","kA"),
                            transformer_hv_i0_ka=read(tr,"m:I0:bushv","kA"),
                            transformer_lv_i0_ka=read(tr,"m:I0:buslv","kA"))
                checks={k:score(actual,e[k],fault=True) for k in ("retained_delta_load","omitted_incremental_load")}
                matches=[k for k,values in checks.items() if all(ch["passed"] for ch in values.values())]
                record.update(success="retained_delta_load" in matches,checks=checks,matching_fault_models=matches)
    finally:
        errors=report["cleanup_errors"]=[]
        try:
            native_call(old_case.Activate)
            if path(old_scenario)!=path(app.GetActiveScenario()):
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
        inventory=fixture.snapshot(project)
        kept,ignored=gated(inventory,original_context["case"])
        report["full_inventory_after_sha256"]=snapshot_digest(inventory)
        report["ignored_tabgroup_entries"]=ignored
        report["inventory_after_sha256"]=snapshot_digest(kept)
        report["context_restored"]=active_context(app,net)==original_context
        report["inventory_passed"]=(not errors and report["context_restored"]
                                    and report["inventory_after_sha256"]==inventory_sha)


def write_json(path, value):
    with path.open("x",encoding="utf-8") as file:
        json.dump(value,file,indent=2,allow_nan=False)
        file.write("\n")


def main():
    directory=Path(os.environ["YZN_RESULT_DIR"])
    name=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid4().hex[:8]
    plan=load_plan()
    app=powerfactory.GetApplication()
    project=app.GetActiveProject()
    if path(project) != os.environ["YZN_APPROVED_PROJECT"] or app.GetActiveStudyCase() is None:
        raise RuntimeError("Approved active PowerFactory project and study case required")
    net=app.GetProjectFolder("netdat")
    context=active_context(app,net)
    original=fixture.snapshot(project)
    kept_original,ignored_before=gated(original,context["case"])
    digest=snapshot_digest(kept_original)
    write_json(directory/f"non_yzn_batch_v2_{name}_inventory_before.json",original)
    output=app.GetOutputWindow()
    category=powerfactory.OutputWindow.MessageType
    errors=fixture.capture(output,category.Error)
    warnings=fixture.capture(output,category.Warn)
    report=dict(success=False,runner_sha256=sha(Path(__file__)),
                matrix_sha256=os.environ["NON_YZN_FROZEN_MATRIX_SHA256"],
                reference_sha256=plan["reference_sha256"], inventory_before_count=len(original),
                inventory_before_sha256=digest, full_inventory_before_sha256=snapshot_digest(original),
                gate_policy=GATE_POLICY, ignored_tabgroup_entries_before=ignored_before, capture_scope="PowerFactory warning and error categories",
                warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"non_yzn_batch_v2_{name}_journal.ndjson").open("x",encoding="utf-8") as journal:
            for row in plan["rows"]:
                modes=("load_flow","fault") if "fault_side" in row["expected"] else ("load_flow",)
                result=dict(profile=row["id"],family=row["family"],commands=[],inventory_passed=False)
                try:
                    execute_profile(app,project,context,digest,row,result)
                except Exception:
                    result["failure"]=traceback.format_exc()
                result["native_error_count_after"]=len(fixture.capture(output,category.Error))
                result["success"]=(result["inventory_passed"] and "failure" not in result
                                   and all(result.get(m,{}).get("success",False) for m in modes)
                                   and fixture.capture(output,category.Error)==errors)
                report["rows"].append(result)
                journal.write(json.dumps(result,allow_nan=False)+"\n")
                journal.flush()
                if not result["inventory_passed"] or fixture.capture(output,category.Error)!=errors:
                    report["stopped_after"]=row["id"]
                    break
                if len(report["rows"]) % 8 == 0:
                    app.PrintPlain(f"Non-Yzn local batch: {len(report['rows'])} profile fixtures checked")
    except Exception:
        report["failure"]=traceback.format_exc()
    finally:
        after=fixture.snapshot(project)
        kept_after,ignored_after=gated(after,context["case"])
        report["inventory_after_sha256"]=snapshot_digest(kept_after)
        report["full_inventory_after_sha256"]=snapshot_digest(after)
        report["ignored_tabgroup_entries_after"]=ignored_after
        report["full_inventory_unchanged"]=after==original
        report["context_restored"]=active_context(app,net)==context
        report["inventory_passed"]=(kept_after==kept_original and report["context_restored"])
        write_json(directory/f"non_yzn_batch_v2_{name}_inventory_after.json",after)
        report["warnings_after"]=fixture.capture(output,category.Warn)
        report["errors_after"]=fixture.capture(output,category.Error)
        report["success"]=(report["inventory_passed"] and report["errors_before"]==report["errors_after"]
            and len(report["rows"])==len(plan["rows"])
            and all(row["success"] for row in report["rows"]) and "failure" not in report)
        write_json(directory/f"non_yzn_batch_v2_{name}_result.json",report)
        app.PrintPlain(f"Non-Yzn local batch completed: success={report['success']}; profiles={len(report['rows'])}")


if __name__=="__main__":
    main()

