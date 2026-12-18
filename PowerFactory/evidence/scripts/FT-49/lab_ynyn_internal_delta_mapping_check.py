"""Temporary YNyn type copies only; no creator enablement or fault calculation.

Run inside interactive ComPython with test / Case 1 active and MCP stopped.
Uses known passive T circuits, NOT an assumed interpretation of paper Table 10.
"""
import cmath
import hashlib
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_transformer_zero_sequence_mapping_check as common

MEASURE_FIELDS = tuple(f"{kind}0pu_{suffix}" for suffix in ("hls", "hlo", "lho") for kind in ("r", "x"))
EXTRA_FIELDS = MEASURE_FIELDS + ("zx0hl_h", "zx0hl_l", "uk0_hls", "uk0_hlo", "uk0_lho", "ur0_hls", "ur0_hlo", "ur0_lho")
FIELDS = tuple(dict.fromkeys(common.FIELDS + EXTRA_FIELDS))


def pair(value):
    return dict(real=value.real, imag=value.imag)


def terminal_measurements(hv, lv, tertiary):
    """HV injection/LV short, HV injection/LV open, LV injection/HV open."""
    if abs(lv + tertiary) == 0:
        raise ValueError("Singular passive-T short-circuit measurement")
    return dict(hls=hv + lv*tertiary/(lv+tertiary), hlo=hv+tertiary, lho=lv+tertiary)


def recover_passive_t(measured):
    """Native reference equations 28-39; restrict this diagnostic to passive branches."""
    root = cmath.sqrt(measured["lho"]*(measured["hlo"]-measured["hls"]))
    candidates=[]
    for tertiary in (root, -root):
        hv,lv=measured["hlo"]-tertiary,measured["lho"]-tertiary
        if all(z.imag > 0 for z in (hv+lv,hv+tertiary,lv+tertiary)):
            candidates.append((hv,lv,tertiary))
    if not candidates:
        raise ValueError("No positive pairwise-reactance solution")
    hv,lv,tertiary=min(candidates,key=lambda branch:(branch[0]+branch[1]).imag)
    if any(z.real < -1e-10 or z.imag < -1e-10 for z in (hv,lv,tertiary)):
        raise ValueError("Selected equivalent is outside passive diagnostic scope")
    return hv,lv,tertiary


def controls():
    r1=.00405
    x1=math.sqrt(.15**2-r1*r1)
    leakage=complex(r1,x1)
    for limbs in (3,5):
        for internal in (False,True):
            # Engineering interface probes only, NOT accepted Table 10 ratios.
            ratio=(2.4 if limbs==3 else 3.5) if internal else (7.5 if limbs==3 else 55.)
            for frequency in (50.,60.):
                yield dict(limbs=limbs,internal_delta=internal,frequency_hz=frequency,
                    shunt_branch_role="internal-delta equivalent" if internal else "zero-sequence magnetizing equivalent",
                    branch_ratio=ratio,hv=.4*leakage,lv=.6*leakage,tertiary=ratio*leakage)


def snapshot(obj):
    result={field:obj.GetAttribute(field) for field in FIELDS}
    json.dumps(result,allow_nan=False)
    return result


def commit(obj, values, transitions):
    """Sequential native writes may recalculate coupled measurement inputs."""
    for field,value in values.items():
        code=obj.SetAttribute(field,value)
        if code not in (0,None):
            raise RuntimeError("Write failed: "+field+" code="+str(code))
        obj.WriteChangesToDb()
        transitions.append(dict(field=field,requested=value,retained=snapshot(obj)))
    # Check the final set, not just each transient write's echo.
    common.verify(obj,values)


def check_native(obj, control):
    hv,lv,tertiary=(control[k] for k in ("hv","lv","tertiary"))
    leakage=hv+lv
    measurements=terminal_measurements(hv,lv,tertiary)
    expected=dict(r0pu=leakage.real,x0pu=leakage.imag,uk0tr=100*abs(leakage),ur0tr=100*leakage.real,
        zx0hl_n=abs(tertiary)/abs(leakage),rtox0_n=tertiary.real/tertiary.imag)
    reference=dict(expected_measurements={k:pair(v) for k,v in measurements.items()})
    if not control["internal_delta"]:
        # Native capture: delta-specific fields can retain old source values here.
        expected.update(itrdr0=.4,itrdl0=.4,itrdr0_lv=.6,itrdl0_lv=.6)
        common.verify(obj,expected)
        return dict(reference,expected_native=expected,recovered_branches=None,
            measurement_verification="Not performed: internal delta off; alternative measurement/distribution fields may retain old values",
            retained_unverified_alternative_fields={k:obj.GetAttribute(k) for k in EXTRA_FIELDS})
    expected.update(zx0hl_h=.4,zx0hl_l=.6)
    for suffix,z in measurements.items():
        expected.update({"r0pu_"+suffix:z.real,"x0pu_"+suffix:z.imag,
                         "uk0_"+suffix:100*abs(z),"ur0_"+suffix:100*z.real})
    common.verify(obj,expected)
    measured={s:complex(obj.GetAttribute("r0pu_"+s),obj.GetAttribute("x0pu_"+s)) for s in measurements}
    recovered=recover_passive_t(measured)
    for label,actual,wanted in zip(("hv","lv","tertiary"),recovered,(hv,lv,tertiary)):
        if not math.isclose(abs(actual-wanted),0.,abs_tol=1e-5*max(1.,abs(wanted))):
            raise RuntimeError("Passive branch recovery mismatch: "+label)
    return dict(reference,expected_native=expected,
                measurement_verification="Internal-delta retained measurements and derived passive branches checked",
                retained_unverified_r_x_split_fields={k:obj.GetAttribute(k) for k in ("itrdr0","itrdl0","itrdr0_lv","itrdl0_lv")},
                recovered_branches={k:pair(v) for k,v in zip(("hv","lv","tertiary"),recovered)})


def configure_copy(obj,control,transitions):
    """Apply the native input modes verified by the type-copy diagnostic."""
    z=control["hv"]+control["lv"]
    values=dict(nt2ph=3,frnom=control["frequency_hz"],itrmt=0,itrldf=0,iHyster=0,iIntDelta=0,
        iLimb=control["limbs"],it0mt=0,tr2cn_h="YN",tr2cn_l="YN",nt2ag=0,strn=100.,utrn_h=380.,utrn_l=110.,
        r1pu=.00405,x1pu=math.sqrt(.15**2-.00405**2),pfe=50.,curmg=.405,itrdr=.5,itrdl=.5,
        r0pu=z.real,x0pu=z.imag,itrdr0=.4,itrdl0=.4,zx0hl_n=control["branch_ratio"],rtox0_n=z.real/z.imag)
    commit(obj,values,transitions)
    if control["internal_delta"]:
        commit(obj,dict(iIntDelta=1),transitions)
        measurements=terminal_measurements(control["hv"],control["lv"],control["tertiary"])
        values={field:value for suffix,m in measurements.items() for field,value in (("r0pu_"+suffix,m.real),("x0pu_"+suffix,m.imag))}
        commit(obj,values,transitions)
    common.verify(obj,dict(iIntDelta=int(control["internal_delta"]),iLimb=control["limbs"],frnom=control["frequency_hz"],strn=100.,utrn_h=380.,utrn_l=110.,tr2cn_h="YN",tr2cn_l="YN",nt2ag=0))
    result=check_native(obj,control)
    common.verify(obj,dict(uktr=15.,pcutr=405.,pfe=50.,curmg=.405))
    return result


def run(app):
    report=dict(success=False,rows=[],calculations_run=False,creator_support_changed=False,
        baseline_captured=False,existing_types_unchanged=None,type_inventory_unchanged=None,
        context_unchanged=None,cleanup_ok=False,remaining_objects=[],
        scope="YNyn passive T interface/native derived-parameter checks on eight temporary copies",
        limitations=["Engineering passive-T probes; paper Table 10 series/magnetizing interpretation remains unresolved.",
            "No fault current, neutral grounding, terminal I0, physical core/limb or electromagnetic response validation.",
            "No element, cubicle, network or calculation command created; no existing equipment/type written.",
            "Internal-delta measurement inputs are checked against known branches, not inferred from insufficient paper ratios.",
            "With internal delta off, alternative measurement/distribution fields are recorded but not asserted or used for branch recovery; native fields can retain old source values.",
            "Only 100 MVA 380/110 kV YNyn0 midpoint nameplate, 3/5-limb selectors and 50/60 Hz."])
    project=case=None
    before={}
    owned=[]
    tag="MCP YNyn Map "+uuid.uuid4().hex[:8]
    report["test_name"]=tag
    try:
        project,case=app.GetActiveProject(),app.GetActiveStudyCase()
        report["actual_context"]=dict(project=common.path(project),case=common.path(case),scenario=common.path(app.GetActiveScenario()))
        if "<user>" in PROJECT or common.path(project)!=PROJECT or common.path(case)!=PROJECT+r"\Study Cases.IntPrjfolder\Case 1.IntCase":
            raise RuntimeError("Set PROJECT in THIS script and activate existing test / Case 1 in the interactive ComPython session")
        before={common.path(o):snapshot(o) for o in project.GetContents("*.TypTr2",1) or []}
        if not before:
            raise RuntimeError("No existing transformer type baseline")
        report.update(baseline_captured=True,existing_types_before=before)
        source_path=PROJECT+r"\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\Trf Grid 1400 MVA 345/300 kV (EMT).TypTr2"
        sources=[o for o in project.GetContents("*.TypTr2",1) or [] if common.path(o)==source_path]
        if len(sources)!=1:
            raise RuntimeError("Inspected YNyn source type absent or ambiguous")
        source=sources[0]
        common.verify(source,dict(strn=1400.,utrn_h=345.,utrn_l=300.,tr2cn_h="YN",tr2cn_l="YN",nt2ag=0.,iIntDelta=0,itrmt=0,itrldf=0))
        report["native_metadata"]={k:dict(description=source.GetAttributeDescription(k),unit=source.GetAttributeUnit(k),type=source.GetAttributeType(k)) for k in FIELDS}
        for field in MEASURE_FIELDS+("r0pu","x0pu"):
            if str(source.GetAttributeUnit(field)).strip()!="p.u.":
                raise RuntimeError("Unverified native measurement unit: "+field)
        for index,control in enumerate(controls(),1):
            label=tag+" "+str(index)
            planned=common.path(source.GetParent())+"\\"+label+".TypTr2"
            if project.GetContents(label+".TypTr2",1):
                raise RuntimeError("Temporary name collision; no copy created")
            owned.append(planned)
            obj=source.GetParent().AddCopy(source,label)
            if obj is None or common.path(obj)!=planned or obj.GetAttribute("loc_name")!=label:
                raise RuntimeError("Copy identity mismatch; no attribute writes attempted")
            row=dict(control={k:pair(v) if isinstance(v,complex) else v for k,v in control.items()},temporary_type=planned,transitions=[],passed=False)
            report["rows"].append(row)
            row.update(configure_copy(obj,control,row["transitions"]))
            row.update(retained=snapshot(obj),passed=True)
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        errors=[]
        if project is not None:
            for full_name in reversed(owned):
                try:
                    for obj in project.GetContents("*.TypTr2",1) or []:
                        if common.path(obj)==full_name:
                            code=obj.Delete()
                            if code not in (0,None):
                                raise RuntimeError("Delete returned "+str(code))
                except Exception as exc:
                    errors.append(full_name+": "+str(exc))
            try:
                after={common.path(o):snapshot(o) for o in project.GetContents("*.TypTr2",1) or []}
                report["remaining_objects"]=[p for p in after if p in owned]
                if before:
                    report["existing_types_after"]={p:v for p,v in after.items() if p in before}
                    report["existing_types_unchanged"]=report["existing_types_after"]==before
                    report["type_inventory_unchanged"]=set(after)==set(before)
                    now=dict(project=common.path(app.GetActiveProject()),case=common.path(app.GetActiveStudyCase()),scenario=common.path(app.GetActiveScenario()))
                    report["context_unchanged"]=now==report["actual_context"]
            except Exception as exc:
                errors.append("Preservation check: "+str(exc))
        report["cleanup_errors"]=errors
        report["cleanup_ok"]=not errors and not report["remaining_objects"]
    report["success"]=("error" not in report and len(report["rows"])==8 and all(r["passed"] for r in report["rows"])
        and report["cleanup_ok"] and report["existing_types_unchanged"] is True
        and report["type_inventory_unchanged"] is True and report["context_unchanged"] is True)
    return common.sanitize(report)


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Use interactive ComPython with MCP stopped")
    output_folder=HERE/"lab_results"
    output_folder.mkdir(exist_ok=True)
    output=output_folder/("YNYN_DELTA_MAPPING_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex[:8]+".json")
    with output.open("x",encoding="utf-8") as stream:
        report=run(app)
        report["script_sha256"]={name:hashlib.sha256((HERE/name).read_bytes()).hexdigest() for name in (Path(__file__).name,"lab_transformer_zero_sequence_mapping_check.py")}
        json.dump(report,stream,indent=2,allow_nan=False)
        stream.write("\n")
    app.PrintPlain("YNYN_DELTA_MAPPING_RESULT_FILE: "+str(output))
    app.PrintPlain(json.dumps({key:report.get(key) for key in ("success","error","baseline_captured","existing_types_unchanged","cleanup_ok","remaining_objects")}))


if __name__=="__main__":
    main()
