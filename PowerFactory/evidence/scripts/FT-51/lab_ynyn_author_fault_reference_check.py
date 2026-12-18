"""Source-assignment-faithful YNyn faults with no-load branch disabled; no creator enablement.

Uses verified type-input helper plus existing isolation/short-circuit utilities.
MCP must be stopped. Existing cached calculation results may be invalidated.
"""
import hashlib
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT=r"\<user>.IntUser\test.IntPrj"
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import lab_ynyn_internal_delta_mapping_check as native
import lab_transformer_earth_fault_reference_check as engine
import lab_ynyn_author_mapping_check as author

REL_TOL,ABS_KA=.005,1e-5


def reference(control,fault_side,source_x0_ratio=1.,neutral_h_ohm=0.,neutral_l_ohm=0.):
    """Known T branches + finite single source. All sequence impedances on 100 MVA base.

    The source is on the opposite terminal; its Z0 is NOT blocked in YNyn.
    No solver current or measured terminal impedance is used to fit this model.
    """
    if fault_side not in ("HV","LV"):
        raise ValueError("fault_side must be HV or LV")
    if any(not math.isfinite(v) or v<0 for v in (source_x0_ratio,neutral_h_ohm,neutral_l_ohm)):
        raise ValueError("Finite nonnegative source/neutral inputs required")
    h,l,t=(control[k] for k in ("hv","lv","tertiary"))
    ztr=complex(.00405,math.sqrt(.15**2-.00405**2))
    sx=.1/math.sqrt(1+.1**2)  # 100 MVA / 1000 MVA, source c=1 and R/X=.1
    zs1=complex(.1*sx,sx)
    zs0=complex(.1*source_x0_ratio*sx,source_x0_ratio*sx)
    h+=3*neutral_h_ohm/(380.**2/100.)
    l+=3*neutral_l_ohm/(110.**2/100.)
    fault_branch,source_branch=(h,l+zs0) if fault_side=="HV" else (l,h+zs0)
    z0=fault_branch+t*source_branch/(t+source_branch)
    z1=ztr+zs1
    i0=1/(2*z1+z0)
    i0source=i0*t/(t+source_branch)
    ibh,ibl=100./(math.sqrt(3)*380.),100./(math.sqrt(3)*110.)
    if fault_side=="HV":
        i0h,i0l=abs(i0)*ibh,abs(i0source)*ibl
    else:
        i0h,i0l=abs(i0source)*ibh,abs(i0)*ibl
    ib=ibh if fault_side=="HV" else ibl
    return dict(three_phase_ka=ib/abs(z1),earth_fault_ka=3*ib*abs(i0),
        hv_terminal_I0_ka=i0h,lv_terminal_I0_ka=i0l,
        Z1_pu=native.pair(z1),Z2_pu=native.pair(z1),Z0_pu=native.pair(z0),
        source_Z0_pu=native.pair(zs0),fault_branch_pu=native.pair(fault_branch),
        source_branch_pu=native.pair(source_branch),shunt_branch_pu=native.pair(t))


def compare(actual,predicted):
    errors={}
    passed=True
    for key in ("three_phase_ka","earth_fault_ka","hv_terminal_I0_ka","lv_terminal_I0_ka"):
        a,p=actual[key],predicted[key]
        errors[key]=abs(a-p)/max(abs(p),1e-30)
        passed=passed and math.isfinite(a) and math.isclose(a,p,rel_tol=REL_TOL,abs_tol=ABS_KA)
    return passed,errors


def controls():
    # Fixed independent reference inputs; fresh native distributions must match,
    # not be fitted or overwritten. These defaults were captured in the Lab.
    r1, x1 = .00405, math.sqrt(.15**2-.00405**2)
    for c in author.controls():
        z0 = complex(c['r0_r1']*r1, c['x0_x1']*x1)
        yield dict(c, hv=.9*z0, lv=.1*z0, tertiary=complex(0, c['zx0hl_n']*abs(z0)))


def configure_fresh(typ, control, transitions):
    fresh = native.snapshot(typ)
    for field in ('r1pu', 'x1pu', 'r0pu', 'x0pu'):
        if str(typ.GetAttributeUnit(field)).strip() != 'p.u.':
            raise RuntimeError('Unverified per-unit impedance field: '+field)
    native.common.verify(typ, dict(iIntDelta=0, itrdr0=.9, itrdl0=.9))
    mapped = author.apply_inputs(typ, control, transitions)
    native.commit(typ, dict(pfe=0., curmg=0.), transitions)
    z0 = control['hv']+control['lv']
    native.common.verify(typ, dict(iIntDelta=0, itrmt=0, itrldf=0,
        r0pu=z0.real, x0pu=z0.imag, zx0hl_n=control['zx0hl_n'], rtox0_n=0.,
        itrdr0=.9, itrdl0=.9, pfe=0., curmg=0.))
    return dict(fresh_defaults=fresh, author_mapping=mapped, final_zero_no_load_inputs=native.snapshot(typ))


def check_sensitivities(group):
    base = group[0]
    checks = []
    for row in group[1:]:
        engine.require_close(row['three_phase_ka'], base['three_phase_ka'],
            'Three-phase control invariant', rel=REL_TOL, absolute=ABS_KA)
        measured = 1-row['earth_fault_ka']/base['earth_fault_ka']
        predicted = 1-row['reference']['earth_fault_ka']/base['reference']['earth_fault_ka']
        tolerance = max(2e-6, abs(predicted)*.01)
        if predicted <= 0 or measured <= 0 or abs(measured-predicted) > tolerance:
            raise RuntimeError('Ground-fault sensitivity disagrees with independent prediction')
        checks.append(dict(label=row['label'], measured_fractional_decrease=measured,
            predicted_fractional_decrease=predicted, absolute_tolerance=tolerance, passed=True))
    return checks


def run_case(app,control,checkpoint):
    report=dict(success=False,rows=[],source_controls=[],restored=False,cleanup_ok=False,remaining_objects=[],
        control={k:native.pair(v) if isinstance(v,complex) else v for k,v in control.items()},
        scope="Author-code zero-sequence assignments, fresh-type defaults, linear isolated faults with no-load branch disabled",
        creator_support_changed=False,calculation_executions=0)
    roots=[]
    project=original_case=None
    baseline={}
    tag="MCP YNyn Src "+uuid.uuid4().hex[:8]
    report["test_name"]=tag
    common=native.common
    try:
        report["author_source"]=author.source_provenance()
        project,original_case=app.GetActiveProject(),app.GetActiveStudyCase()
        if "<user>" in PROJECT or engine.name(project)!=PROJECT or engine.name(original_case)!=PROJECT+r"\Study Cases.IntPrjfolder\Case 1.IntCase":
            raise RuntimeError("Set PROJECT and activate existing test / Case 1")
        old_grids=engine.active_grids(app)
        old_scenario=engine.name(app.GetActiveScenario())
        report["original_context"]=dict(project=PROJECT,case=engine.name(original_case),scenario=old_scenario,calculation_relevant_physical_grids=old_grids)
        baseline={engine.name(o):native.snapshot(o) for o in project.GetContents("*.TypTr2",1) or []}
        report["existing_types_before"]=baseline
        source_path=PROJECT+r"\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\Trf Grid 1400 MVA 345/300 kV (EMT).TypTr2"
        sources=[o for o in project.GetContents("*.TypTr2",1) or [] if engine.name(o)==source_path]
        if len(sources)!=1:
            raise RuntimeError("Expected inspected YNyn source type absent or ambiguous")
        source=sources[0]
        common.verify(source,dict(strn=1400.,utrn_h=345.,utrn_l=300.,tr2cn_h="YN",tr2cn_l="YN",nt2ag=0,iIntDelta=0,itrmt=0,itrldf=0))
        templates=original_case.GetContents(engine.METHOD_TEMPLATE+".ComShc",0) or []
        if len(templates)!=1 or engine.name(templates[0])!=engine.name(original_case)+"\\"+engine.METHOD_TEMPLATE+".ComShc":
            raise RuntimeError("Expected existing Complete Method template at Case 1 root")
        template=templates[0]
        method=template.GetAttribute("iopt_mde")
        if isinstance(method,bool) or method!=3:
            raise RuntimeError("Template no longer has the Lab-verified Complete Method code 3")
        report["method_template"]=dict(full_name=engine.name(template),iopt_mde=method)
        def create(parent,cls,label,root=False):
            expected=engine.name(parent)+"\\"+label+"."+cls
            if project.GetContents(label+"."+cls,1):
                raise RuntimeError("Name collision; no existing object will be reused")
            if root:
                roots.append(expected)
            obj=parent.CreateObject(cls,label)
            if obj is None or engine.name(obj)!=expected:
                raise RuntimeError("Creation identity mismatch")
            report.setdefault('created_objects', []).append(dict(class_name=cls, full_name=expected))
            return obj
        def cubicle(bus,label):
            obj=create(bus,"StaCubic",label)
            switch=create(obj,"StaSwitch",label+" Sw")
            engine.set_values(switch,dict(aUsage="cbk",on_off=1))
            return obj
        def isolated():
            if engine.name(app.GetActiveStudyCase())!=engine.name(case) or engine.active_grids(app)!=[engine.name(grid)] or app.GetActiveScenario() is not None:
                raise RuntimeError("Isolation check failed; original/other networks must not be calculated")
        def execute(command):
            isolated()
            report["calculation_executions"]+=1
            engine.command(command,"Execute")
        case=create(app.GetProjectFolder("study"),"IntCase",tag,True)
        engine.command(case,"Activate")
        if engine.name(app.GetActiveStudyCase())!=engine.name(case):
            raise RuntimeError("Temporary case activation not retained")
        for obj in engine.network_grids(app):
            engine.command(obj,"Deactivate")
        grid=create(app.GetProjectFolder("netdat"),"ElmNet",tag,True)
        engine.set_values(grid,dict(frnom=control["frequency_hz"]))
        engine.command(grid,"Activate")
        isolated()
        buses={}
        for side,voltage in (("HV",380.),("LV",110.)):
            bus=create(grid,"ElmTerm",tag+" "+side)
            if str(bus.GetAttributeUnit("uknom")).strip()!="kV":
                raise RuntimeError("Unverified bus voltage unit")
            engine.set_values(bus,dict(uknom=voltage,outserv=0))
            buses[side]=bus
        expected_type=engine.name(source.GetParent())+"\\"+tag+".TypTr2"
        if project.GetContents(tag+".TypTr2",1):
            raise RuntimeError("Temporary type name collision")
        roots.append(expected_type)
        typ=source.GetParent().CreateObject("TypTr2",tag)
        if typ is None or engine.name(typ)!=expected_type:
            raise RuntimeError("Fresh type identity mismatch; no type writes attempted")
        report.setdefault('created_objects', []).append(dict(class_name='TypTr2', full_name=expected_type))
        transitions=[]
        report["type_write_transitions"]=transitions
        report["type_mapping"]=configure_fresh(typ,control,transitions)
        report["zero_no_load_type_inputs"]=native.snapshot(typ)
        supplies={}
        report["source_configuration"]={}
        for side in ("HV","LV"):
            supply=create(grid,"ElmXnet",tag+" "+side+" Supply")
            engine.set_values(supply,dict(bus1=cubicle(buses[side],tag+" "+side+" Supply Cub"),bustp="SL",usetp=1.,outserv=1,snss=1000.,rntxn=.1,x0tx1=1.,r0tx0=.1))
            if str(supply.GetAttributeUnit("snss")).strip()!="MVA":
                raise RuntimeError("Unverified source short-circuit power unit")
            report["source_configuration"][side]=engine.configure_reference_source(supply)
            supplies[side]=supply
        tr=create(grid,"ElmTr2",tag+" Transformer")
        grounding=dict(neutConfig=0,cgnd_h=0,cgnd_l=0,re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.)
        for field in ("re0tr_h","xe0tr_h","re0tr_l","xe0tr_l"):
            if str(tr.GetAttributeUnit(field)).strip().casefold()!="ohm":
                raise RuntimeError("Unverified neutral impedance unit: "+field)
        engine.set_values(tr,dict(grounding,typ_id=typ,bushv=cubicle(buses["HV"],tag+" HV Tr Cub"),buslv=cubicle(buses["LV"],tag+" LV Tr Cub"),outserv=1,nntap=typ.GetAttribute("nntap0")))
        ldf=create(case,"ComLdf",tag+" Load Flow")
        engine.set_values(ldf,dict(iopt_net=0,iopt_at=0))
        shc=create(case,"ComShc",tag+" Fault")
        engine.set_values(shc,dict(iopt_mde=method,iopt_allbus=0,Rf=0.,Xf=0.))
        report['temporary_command_inputs'] = dict(
            load_flow=dict(full_name=engine.name(ldf), iopt_net=ldf.GetAttribute('iopt_net'), iopt_at=ldf.GetAttribute('iopt_at')),
            short_circuit=dict(full_name=engine.name(shc), **{k:shc.GetAttribute(k) for k in ('iopt_mde', 'iopt_allbus', 'Rf', 'Xf')}))
        for fault_side in ("HV","LV"):
            source_side="LV" if fault_side=="HV" else "HV"
            for side,supply in supplies.items():
                engine.set_values(supply,dict(outserv=0 if side==source_side else 1,x0tx1=1.))
            engine.set_values(tr,dict(outserv=1))
            engine.set_values(shc,dict(shcobj=buses[source_side]))
            # Source-only 3-phase AND ground-fault checks: no tuning to measured currents.
            for ratio in (1.,4.):
                engine.set_values(supplies[source_side],dict(x0tx1=ratio))
                for kind in ("3psc","spgf"):
                    engine.set_values(shc,dict(iopt_shc=kind))
                    execute(ldf)
                    execute(shc)
                    measured=engine.read_ka(buses[source_side],"m:Ikss")
                    source_voltage=380. if source_side=="HV" else 110.
                    expected=1000./(math.sqrt(3)*source_voltage)*(1. if kind=="3psc" else 3./(2.+ratio))
                    passed=math.isclose(measured,expected,rel_tol=REL_TOL,abs_tol=ABS_KA)
                    report["source_controls"].append(dict(source_side=source_side,kind=kind,x0tx1=ratio,measured_ka=measured,expected_ka=expected,passed=passed))
                    if not passed:
                        raise RuntimeError("Source-only control failed; do not fit transformer inputs/reference")
            engine.set_values(tr,dict(outserv=0))
            engine.set_values(shc,dict(shcobj=buses[fault_side]))
            for label,ratio,rh,rl in (("baseline",1.,0.,0.),("source_X0_x4",4.,0.,0.),
                    ("HV_neutral_R",1.,.1*380.**2/100.,0.),("LV_neutral_R",1.,0.,.1*110.**2/100.)):
                engine.set_values(supplies[source_side],dict(x0tx1=ratio))
                engine.set_values(tr,dict(re0tr_h=rh,re0tr_l=rl))
                execute(ldf)
                if str(buses[fault_side].GetAttributeUnit("m:u")).strip()!="p.u.":
                    raise RuntimeError("Unverified prefault voltage unit")
                prefault=float(buses[fault_side].GetAttribute("m:u"))
                engine.require_close(prefault,1.,"Unloaded prefault voltage",rel=1e-5,absolute=1e-5)
                row=dict(label=label,fault_side=fault_side,source_side=source_side,prefault_voltage_pu=prefault,
                    source_inputs={k:supplies[source_side].GetAttribute(k) for k in ("snss","snssmin","rntxn","rntxnmin","z2tz1","x0tx1","r0tx0","usetp")},
                    grounding_inputs={k:tr.GetAttribute(k) for k in grounding},passed=False)
                report["rows"].append(row)
                engine.set_values(shc,dict(iopt_shc="3psc"))
                execute(shc)
                row["three_phase_ka"]=engine.read_ka(buses[fault_side],"m:Ikss")
                engine.set_values(shc,dict(iopt_shc="spgf"))
                execute(ldf)
                execute(shc)
                row.update(earth_fault_ka=engine.read_ka(buses[fault_side],"m:Ikss"),
                    hv_terminal_I0_ka=engine.read_ka(tr,"m:I0:bushv"),lv_terminal_I0_ka=engine.read_ka(tr,"m:I0:buslv"))
                rh_native=float(tr.GetAttribute("re0tr_h"))
                rl_native=float(tr.GetAttribute("re0tr_l"))
                predicted=reference(control,fault_side,ratio,rh_native,rl_native)
                row["reference"]=predicted
                row["passed"],row["relative_errors"]=compare(row,predicted)
                fault_i0=row["hv_terminal_I0_ka"] if fault_side=="HV" else row["lv_terminal_I0_ka"]
                engine.require_close(3*fault_i0,row["earth_fault_ka"],"3*I0 at fault-side terminal",rel=REL_TOL,absolute=ABS_KA)
                checkpoint(report)
                if not row["passed"]:
                    raise RuntimeError("Independent current reference mismatch; stop without fitting inputs")
            group=[r for r in report["rows"] if r["fault_side"]==fault_side]
            report.setdefault("sensitivity_checks",{})[fault_side]=check_sensitivities(group)
        report["success"]=len(report["rows"])==8 and len(report["source_controls"])==8
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        errors=[]
        if roots:
            try:
                if engine.name(app.GetActiveStudyCase())!=engine.name(original_case):
                    engine.command(original_case,"Activate")
                if (engine.name(app.GetActiveStudyCase())!=engine.name(original_case) or engine.active_grids(app)!=old_grids
                        or engine.name(app.GetActiveScenario())!=old_scenario):
                    raise RuntimeError("Original case/grid/scenario context not restored")
                if template.GetAttribute("iopt_mde")!=method:
                    raise RuntimeError("Existing Complete Method template changed")
                report['restored_context'] = dict(project=engine.name(app.GetActiveProject()),
                    case=engine.name(app.GetActiveStudyCase()), scenario=engine.name(app.GetActiveScenario()),
                    calculation_relevant_physical_grids=engine.active_grids(app))
                if report['restored_context'] != report['original_context']:
                    raise RuntimeError('Original project/context identity not restored')
                report["restored"]=True
            except Exception as exc:
                errors.append("Restoration: "+str(exc))
            if report["restored"]:
                for full_name in roots:
                    try:
                        for obj in project.GetContents("*",1) or []:
                            if engine.name(obj)!=full_name:
                                continue
                            if full_name.endswith(".TypTr2"):
                                if any(engine.name(tr.GetAttribute("typ_id"))==full_name for tr in project.GetContents("*.ElmTr2",1) or []):
                                    raise RuntimeError("Retaining type referenced by surviving transformer")
                            engine.command(obj,"Delete")
                    except Exception as exc:
                        errors.append("Cleanup "+full_name+": "+str(exc))
            try:
                remaining={engine.name(o) for o in project.GetContents("*",1) or []}
                report["remaining_objects"]=[p for p in roots if p in remaining]
            except Exception as exc:
                errors.append("Remaining-object inventory: "+str(exc))
                report["remaining_objects"]=list(roots)
        elif baseline:
            report["restored"]=True
        if baseline:
            try:
                after={engine.name(o):native.snapshot(o) for o in project.GetContents("*.TypTr2",1) or []}
                report['existing_types_after'] = {p:v for p,v in after.items() if p in baseline}
                report["existing_types_unchanged"]=report['existing_types_after']==baseline
                report["type_inventory_unchanged"]=set(after)==set(baseline)
            except Exception as exc:
                errors.append("Preservation: "+str(exc))
        report["cleanup_errors"]=errors
        report["cleanup_ok"]=report["restored"] and not errors and not report["remaining_objects"]
        report["success"]=(report["success"] and report["cleanup_ok"] and report.get("existing_types_unchanged",False) and report.get("type_inventory_unchanged",False))
    return common.sanitize(report)


def run(app,checkpoint):
    report=dict(success=False,runs=[],creator_support_changed=False,
        assumptions=dict(transformer_mva=100.,hv_kv=380.,lv_kv=110.,positive_pfe_kw=0.,positive_curmg_pct=0.,
            source_sk_mva=1000.,source_rx=.1,source_c_factor=1.,source_Z2_equals_Z1=True,
            transformer_Z2_equals_Z1=True,reference_relative_tolerance=REL_TOL,reference_absolute_tolerance_ka=ABS_KA),
        limitations=["Author-code native zero-sequence assignments only; not source RNG, full dataset or physical internal-delta reproduction.",
            "100 MVA midpoint positive nameplate, correlated low/mid/high controls; pfe/curmg zeroed, winding resistance retained; not full lossy, core or RMS/EMT validation.",
            "Zero-sequence source path is included; both fault orientations and both neutral impedances are checked.",
            "Only temporary network/case/types are calculated. Existing cached results may be invalidated.",
            "iIntDelta stays at native zero; delta_sampling_branch is a source sampling label, not physical internal delta.",
            "Fresh native zero-sequence distributions must match predeclared 0.9; no fitting to currents or overriding defaults."])
    try:
        report["author_source"]=author.source_provenance()
        for control in controls():
            def progress(partial):
                checkpoint(dict(report,current_run=partial))
            result=run_case(app,control,progress)
            report["runs"].append(result)
            checkpoint(report)
            if not result["success"]:
                raise RuntimeError("Stopped after failed isolated case; inspect its error/restoration/cleanup")
        report["success"]=len(report["runs"])==24
    except Exception as exc:
        report["error"]=str(exc)
    return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Use interactive ComPython with MCP stopped")
    folder=HERE/"lab_results"
    folder.mkdir(exist_ok=True)
    output=folder/("YNYN_AUTHOR_FAULT_REFERENCE_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex[:8]+".json")
    scripts=(Path(__file__).name,"lab_ynyn_internal_delta_mapping_check.py","lab_transformer_zero_sequence_mapping_check.py","lab_transformer_earth_fault_reference_check.py","lab_ynyn_author_mapping_check.py",author.SOURCE_FILE)
    hashes={n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in scripts}
    with output.open("x+",encoding="utf-8") as stream:
        def save(data):
            data=native.common.sanitize(dict(data,script_sha256=hashes))
            text=json.dumps(data,indent=2,allow_nan=False)+"\n"
            stream.seek(0)
            stream.write(text)
            stream.truncate()
            stream.flush()
        save(dict(success=False,status="Started; incomplete until final result"))
        report=run(app,save)
        save(report)
    app.PrintPlain("YNYN_AUTHOR_FAULT_REFERENCE_RESULT_FILE: "+str(output))
    app.PrintPlain(json.dumps({key:report.get(key) for key in ("success","error")}))


if __name__=="__main__":
    main()
