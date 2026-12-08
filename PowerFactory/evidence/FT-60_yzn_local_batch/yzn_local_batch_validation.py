"""Execute a pre-frozen Yzn5 matrix from one PowerFactory ComPython launch."""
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
import yzn_unbalanced_validation as phase_reader
import yzn_local_batch_reference as ref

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


def load_plan():
    p = HERE / "yzn_local_batch_frozen.json"
    if sha(p) != os.environ["YZN_FROZEN_MATRIX_SHA256"]:
        raise RuntimeError("Frozen matrix hash mismatch")
    plan = json.loads(p.read_bytes())
    checks = [
        (HERE/"yzn_local_batch_reference.py", plan["reference_sha256"]),
        (REPO/"PowerFactory/data/evemtbench_transformers.json", plan["catalog_sha256"]),
        (REPO/"PowerFactory/evidence/FT-60_yzn_creator/yzn_creator_native_result.json",
         plan["original_creator_result_sha256"]),
        *((HERE/name, digest) for name, digest in plan["prior_report_hashes"].items()),
    ]
    if any(sha(p) != digest for p,digest in checks):
        raise RuntimeError("A frozen input, archived report, or verdict changed")
    return plan


def check_phasors(measured, expected):
    result = {}
    for key, wanted in expected.items():
        values = measured[key]
        if not isinstance(values, tuple):
            values, wanted = (values,), (wanted,)
        checks = []
        for a,b in zip(values,wanted,strict=True):
            target = complex(*b) if isinstance(b,list) else b
            tol = ref.VOLTAGE_TOL_PU if "voltage" in key else max(ref.CURRENT_ABS_TOL_KA, ref.CURRENT_REL_TOL*abs(target))
            err = abs(a-target)
            checks.append(dict(actual=a, expected=target, absolute_error=err, tolerance=tol,
                               passed=math.isfinite(err) and err <= tol))
        result[key]=checks
    return result


def active_context(app, net):
    return dict(project=path(app.GetActiveProject()),case=path(app.GetActiveStudyCase()),
                scenario=path(app.GetActiveScenario()),physical_grids=sorted(fixture.active_grids(app,net)))


def execute_profile(app, project, original_context, inventory_sha, row, report):
    net, study, equip = (app.GetProjectFolder(k) for k in ("netdat","study","equip"))
    old_case, old_scenario = app.GetActiveStudyCase(),app.GetActiveScenario()
    if active_context(app,net) != original_context:
        raise RuntimeError("Original study context changed before opening the fixture")
    type_folder = fixture.parent_named(equip,"IntPrjfolder","Transformer Types")
    c, profile = row["control"],row["profile"]
    tag = "YznBatch " + uuid4().hex[:8]
    type_name = tag+" type"
    case = grid = None
    roots = []

    def create(parent, kind, name, owned_root=False):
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
        if (path(app.GetActiveProject()) != path(project) or path(app.GetActiveStudyCase()) != path(case)
                or app.GetActiveScenario() is not None
                or set(fixture.active_grids(app,net)) != {path(grid)}):
            raise RuntimeError("Isolation gate failed")

    def execute(command, kind):
        isolated()
        verify(command.GetParent(),case,"owned command case")
        report["commands"].append(kind)
        native_call(command.Execute)

    def verify_map(obj,fields):
        actual={k:obj.GetAttribute(k) for k in fields}
        for k,want in fields.items():
            verify(actual[k],want,k)
        return actual

    def configure_load(tech,exponent,p,q):
        write(load,outserv=1)
        write(load_type,phtech=tech,loddy=0,aP=0.,bP=0.,aQ=0.,bQ=0.,kpu=exponent,kqu=exponent)
        verify_map(load_type,dict(cP=1.,cQ=1.))
        write(load,mode_inp="PQ",plini=p,qlini=q,scale0=1.)
        if tech == 0:
            write(load,i_sym=0)
        write(load,outserv=0)

    try:
        case=create(study,"IntCase",tag,True)
        native_call(case.Activate)
        for inherited in fixture.active_grids(app,net).values():
            native_call(inherited.Deactivate)
        grid=create(net,"ElmNet",tag,True)
        write(grid,frnom=c["frequency_hz"])
        native_call(grid.Activate)
        isolated()
        hv,lv=(create(grid,"ElmTerm",side) for side in ("HV","LV"))
        write(hv,uknom=ref.HV_KV,outserv=0)
        write(lv,uknom=ref.LV_KV,outserv=0)
        args=dict(voltage_class="20/0.4",rated_power_mva=c["sn"],nominal_frequency_hz=c["frequency_hz"],
                  vector_group="Yzn",clock_number=5,seed=0,out_of_service=True,open_digsilent=False,
                  transformer_name=tag,type_name=type_name,high_voltage_bus_name="HV",low_voltage_bus_name="LV",
                  grid_name=tag,zero_sequence_model="yzn_ft60",yzn_profile=profile)
        original=Agent.__dict__["_get_application"]
        try:
            Agent._get_application=classmethod(lambda cls,open_digsilent: app)
            preview=Agent.create_evemtbench_component("transformer",args)
            if not preview["success"] or preview["applied"]:
                raise RuntimeError(preview["message"])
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
        report["element_readback"]=verify_map(tr,dict(outserv=1,neutConfig=0,cgnd_h=1,cgnd_l=0,
                    re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.))
        z,z0,ym=ref.type_values(c)
        declared=dict(strn=c["sn"],frnom=c["frequency_hz"],utrn_h=ref.HV_KV,utrn_l=ref.LV_KV,
            tr2cn_h="Y",tr2cn_l="ZN",nt2ag=5,r1pu=z.real,x1pu=z.imag,r0pu=z0.real,x0pu=z0.imag,
            pfe=c["pfe"],curmg=c["curmg"],zx0hl_n=c["mag_ratio"],rtox0_n=0.,itrmt=0,itrldf=0,
            iHyster=0,iIntDelta=0,itrdr0=.9,itrdl0=.9)
        if ym:
            declared.update(gm1=ym.real,xmlin=-1/ym.imag)
        report["type_readback"]=verify_map(typ,declared)
        supply=create(grid,"ElmXnet","HV slack")
        write(supply,outserv=1,bus1=cubic(hv,"Supply"),bustp="SL",usetp=1.,phiini=0.)
        load_type=create(equip,"TypLod",tag+" load type")
        roots.insert(0,load_type)
        load=create(grid,"ElmLod","Owned LV load")
        write(load,outserv=1,bus1=cubic(lv,"Load"),typ_id=load_type)
        ldf=create(case,"ComLdf",tag)
        write(ldf,iopt_net=1,iopt_at=0,iopt_pq=0,errlf=.0001,allowedBusErrMv=.0001,allowedBusErrLv=.0001)
        write(tr,outserv=0)
        write(supply,outserv=0)

        if "unbalanced" in row["modes"]:
            configure_load(9,0.,.075*c["sn"],.025*c["sn"])
            phase=load.GetAttribute("bus1").GetAttribute("cPhInfo")
            verify(phase,"a","phase A load connection")
            execute(ldf,"ComLdf:unbalanced")
            checks=check_phasors(phase_reader.measure(hv,lv,tr),row["expected"]["unbalanced"])
            report["unbalanced"]=dict(success=all(ch["passed"] for group in checks.values() for ch in group),
                                      phase=phase,checks=checks)

        if "fault" in row["modes"]:
            configure_load(0,2.,.375*c["sn"],.1875*c["sn"])
            write(supply,outserv=1,snss=10*c["sn"],snssmin=10*c["sn"],rntxn=.1,rntxnmin=.1,
                  z2tz1=1.,r0tx0=.1,x0tx1=1.)
            factors={k:1. for k in ("c","cfac","cfactor","c_factor","cmax","cmin")
                     if supply.HasAttribute(k) and "factor" in supply.GetAttributeDescription(k).lower()}
            if not factors:
                raise RuntimeError("No verified source c-factor controls")
            write(supply,**factors)
            write(supply,outserv=0)
            write(ldf,iopt_net=0,iopt_at=0,iopt_pq=1)
            shc=create(case,"ComShc",tag)
            write(shc,iopt_mde=3,iopt_cur=0,iopt_allbus=0,iopt_shc="spgf",
                  shcobj=lv,Rf=.02*ref.LV_KV**2/c["sn"],Xf=0.)
            for field in ("Rf","Xf"):
                verify(shc.GetAttributeUnit(field).strip().lower(),"ohm",field+" unit")
            expected=row["expected"]["fault"]
            execute(ldf,"ComLdf:prefault")
            actual=dict(lv_voltage_pu=read(lv,"m:u","p.u."),load_mw=read(load,"m:P:bus1","MW"),
                        load_mvar=read(load,"m:Q:bus1","Mvar"),
                        transformer_hv_mw=read(tr,"m:P:bushv","MW"),
                        transformer_hv_mvar=read(tr,"m:Q:bushv","Mvar"))
            checks=fixture.compare(actual,expected["prefault"])
            record=report["fault"]=dict(success=False,prefault_checks=checks)
            if not all(ch["passed"] for ch in checks.values()):
                record["reason"]="Pre-fault gate failed; ComShc was not executed."
            else:
                verify(load.GetAttribute("outserv"),0,"load remains in service")
                execute(shc,"ComShc:LV-SLG")
                actual=dict(fault_current_ka=read(lv,"m:Ikss","kA"),
                            transformer_lv_i0_ka=read(tr,"m:I0:buslv","kA"),
                            transformer_hv_i0_ka=read(tr,"m:I0:bushv","kA"))
                checks={k:fixture.compare(actual,expected[k],is_fault=True)
                        for k in ("retained_delta_load","omitted_incremental_load")}
                matches=[k for k,values in checks.items() if all(ch["passed"] for ch in values.values())]
                record.update(success=matches==["retained_delta_load"],checks=checks,matching_fault_models=matches)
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
        report["inventory_after_sha256"]=snapshot_digest(inventory)
        report["context_restored"]=active_context(app,net)==original_context
        report["inventory_passed"]=(not errors and report["context_restored"]
                                    and report["inventory_after_sha256"]==inventory_sha)


def write_json(path, value):
    with path.open("x",encoding="utf-8") as file:
        json.dump(value,file,default=ref.encode_phasor,indent=2,allow_nan=False)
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
    digest=snapshot_digest(original)
    write_json(directory/f"yzn_local_batch_{name}_inventory_before.json",original)
    output=app.GetOutputWindow()
    category=powerfactory.OutputWindow.MessageType
    errors=fixture.capture(output,category.Error)
    warnings=fixture.capture(output,category.Warn)
    report=dict(success=False,runner_sha256=sha(Path(__file__)),
                matrix_sha256=os.environ["YZN_FROZEN_MATRIX_SHA256"],
                reference_sha256=plan["reference_sha256"], inventory_before_count=len(original),
                inventory_before_sha256=digest, capture_scope="PowerFactory warning and error categories",
                warnings_before=warnings, errors_before=errors, rows=[])
    try:
        with (directory/f"yzn_local_batch_{name}_journal.ndjson").open("x",encoding="utf-8") as journal:
            for row in plan["rows"]:
                if not row["modes"]:
                    continue
                result=dict(profile=row["profile"],commands=[],inventory_passed=False)
                try:
                    execute_profile(app,project,context,digest,row,result)
                except Exception:
                    result["failure"]=traceback.format_exc()
                result["native_error_count_after"]=len(fixture.capture(output,category.Error))
                result["success"]=(result["inventory_passed"] and "failure" not in result
                                   and all(result.get(m,{}).get("success",False) for m in row["modes"])
                                   and fixture.capture(output,category.Error)==errors)
                report["rows"].append(result)
                journal.write(json.dumps(result,default=ref.encode_phasor,allow_nan=False)+"\n")
                journal.flush()
                if not result["inventory_passed"] or fixture.capture(output,category.Error)!=errors:
                    report["stopped_after"]=row["profile"]
                    break
                if len(report["rows"]) % 8 == 0:
                    app.PrintPlain(f"Yzn local batch: {len(report['rows'])} profile fixtures checked")
    except Exception:
        report["failure"]=traceback.format_exc()
    finally:
        after=fixture.snapshot(project)
        report["inventory_after_sha256"]=snapshot_digest(after)
        report["context_restored"]=active_context(app,net)==context
        report["inventory_passed"]=(after==original and report["context_restored"])
        write_json(directory/f"yzn_local_batch_{name}_inventory_after.json",after)
        report["warnings_after"]=fixture.capture(output,category.Warn)
        report["errors_after"]=fixture.capture(output,category.Error)
        report["success"]=(report["inventory_passed"] and report["errors_before"]==report["errors_after"]
            and len(report["rows"])==sum(bool(r["modes"]) for r in plan["rows"])
            and all(row["success"] for row in report["rows"]) and "failure" not in report)
        write_json(directory/f"yzn_local_batch_{name}_result.json",report)
        app.PrintPlain(f"Yzn local batch completed: success={report['success']}; profiles={len(report['rows'])}")


if __name__=="__main__":
    main()

