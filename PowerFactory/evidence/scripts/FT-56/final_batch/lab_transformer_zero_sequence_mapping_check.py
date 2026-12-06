"""Temporary-copy zero-sequence interface diagnostic; no fault calculations.

Run inside interactive ComPython with MCP stopped and test / Case 1 active.
Dyn/YNd ratios are numerical candidates. YNyn series-vs-magnetizing inputs are
explicitly compared, NOT assumed to be interchangeable Table 10 mappings.
"""
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
SOURCES = {"YNd": "EvEMTBench Test Type 110-20", "YNyn": "Trf Grid 1400 MVA 345/300 kV (EMT)"}
FIELDS = ("loc_name", "nt2ph", "strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag",
          "itrmt", "itrldf", "iLimb", "iIntDelta", "iHyster", "it0mt", "uktr", "pcutr", "pfe", "curmg",
          "r1pu", "x1pu", "r0pu", "x0pu", "ur0tr", "uk0tr", "itrdr", "itrdl",
          "itrdr0", "itrdl0", "itrdr0_lv", "itrdl0_lv", "zx0hl_n", "rtox0_n", "xmlin", "gm1")
PROFILES = (
    dict(label="Dyn5 LV star", source="YNd", rating=.4, hv=20., lv=.4, high="D", low="YN", clock=5,
         uk=5., pcu=4.925, pfe=.77, curmg=1.15, limbs=3, rr=1.5, xr=.975, mag=100.,
         interpretation="Table 10 Dyn numerical ratio candidate; grounding/fault response not validated"),
    dict(label="YNd11 25MVA", source="YNd", rating=25., hv=110., lv=20., high="YN", low="D", clock=11,
         uk=11., pcu=112.5, pfe=17.5, curmg=.45, limbs=3, rr=2.15, xr=.925, mag=100.,
         interpretation="Larger-rating Table 10 YNd numerical ratio candidate; fault response not validated"),
    dict(label="YNyn series input", source="YNyn", rating=100., hv=380., lv=110., high="YN", low="YN", clock=0,
         uk=15., pcu=405., pfe=50., curmg=.405, limbs=3, rr=1., xr=7.5, mag=100.,
         interpretation="Interface probe only: put ratio in series x0pu; not a claimed paper mapping"),
    dict(label="YNyn magnetizing 3", source="YNyn", rating=100., hv=380., lv=110., high="YN", low="YN", clock=0,
         uk=15., pcu=405., pfe=50., curmg=.405, limbs=3, rr=1., xr=1., mag=7.5,
         interpretation="Interface probe only: fixed series impedance and separate magnetizing ratio; paper meaning unresolved"),
    dict(label="YNyn magnetizing 5", source="YNyn", rating=100., hv=380., lv=110., high="YN", low="YN", clock=0,
         uk=15., pcu=405., pfe=50., curmg=.405, limbs=5, rr=1., xr=1., mag=55.,
         interpretation="Interface probe only: five-limb selector plus magnetizing ratio; not core/fault-response validation"),
)


def path(obj):
    return None if obj is None else obj.GetFullName()


def sanitize(value):
    if isinstance(value, dict):
        return {sanitize(k): sanitize(v) for k,v in value.items()}
    if isinstance(value, (tuple,list)):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"(\\+)[A-Za-z0-9_-]+\.IntUser", r"\g<1><user>.IntUser", value)
        value = re.sub(r'(\\+(?:Users|Studenten)\\+)[^\\"\s]+', r"\g<1><user>", value)
        return re.sub(r"(\\{2,})[A-Za-z0-9_-]+(?=\\+EES\\)", r"\g<1><lab-host>", value)
    return value


def snapshot(obj):
    values = {field: obj.GetAttribute(field) for field in FIELDS}
    json.dumps(values, allow_nan=False)
    return values


def verify(obj, fields):
    for field, expected in fields.items():
        actual = obj.GetAttribute(field)
        ok = (isinstance(actual, (float,int)) and math.isfinite(actual)
              and math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-7)) if isinstance(expected,(int,float)) else actual == expected
        if not ok:
            raise RuntimeError("Readback mismatch for " + field + ": expected " + str(expected) + ", got " + str(actual))


def write(obj, fields):
    for field, value in fields.items():
        code = obj.SetAttribute(field, value)
        if code not in (0,None):
            raise RuntimeError("Write failed: " + field + " code=" + str(code))
        verify(obj, {field:value})


def inputs(profile, frequency):
    r1 = profile["pcu"]/(profile["rating"]*1000)
    x1 = math.sqrt((profile["uk"]/100)**2-r1*r1)
    return dict(nt2ph=3, frnom=frequency, itrmt=0, itrldf=0, iHyster=0, iIntDelta=0,
        iLimb=profile["limbs"], it0mt=0, tr2cn_h=profile["high"], tr2cn_l=profile["low"],
        nt2ag=profile["clock"], strn=profile["rating"], utrn_h=profile["hv"], utrn_l=profile["lv"],
        r1pu=r1, x1pu=x1, pfe=profile["pfe"], curmg=profile["curmg"],
        itrdr=.5, itrdl=.5, r0pu=profile["rr"]*r1, x0pu=profile["xr"]*x1,
        itrdr0=.5, itrdl0=.5, zx0hl_n=profile["mag"], rtox0_n=0.)


def grounding_metadata(project):
    matches = [o for o in (project.GetContents("*.ElmTr2",1) or [])
               if o.GetAttribute("loc_name") == "EvEMTBench Test Trf 110-20"]
    result = dict(matches=[path(o) for o in matches], fields=[], limitation="Read-only field discovery; enum interpretations not guessed")
    if len(matches) != 1:
        return result
    obj = matches[0]
    for field in sorted(dir(obj)):
        if field.startswith("_"):
            continue
        try:
            description = obj.GetAttributeDescription(field)
            if not any(word in str(description).lower() for word in ("ground", "neutral", "star point")):
                continue
            item = dict(attribute=field, description=description, unit=obj.GetAttributeUnit(field), type=obj.GetAttributeType(field))
            result["fields"].append(item)
            try:
                value = obj.GetAttribute(field)
                if callable(getattr(value,"GetFullName",None)):
                    value = dict(full_name=path(value), class_name=value.GetClassName())
                json.dumps(value, allow_nan=False)
                item["value"] = value
            except Exception as exc:
                item["value_error"] = str(exc)
        except Exception:
            pass
    return result


def run(app, profiles=PROFILES):
    report = dict(success=False, scope="Temporary TypTr2 writes/readback and grounding metadata only",
        rows=[], cleanup_ok=False, remaining_objects=[], existing_types_unchanged=False,
        calculations_run=False, creator_support_changed=False,
        limitations=["No fault current, neutral grounding, terminal I0 or core behavior is validated.",
            "YNyn series and magnetizing ratios are distinct native inputs; paper mapping remains unresolved.",
            "Internal-delta YNyn, Yzn and block transformers are not written/enabled by this diagnostic.",
            "Nameplate midpoint choices are explicit diagnostic controls, not seeded Table 11 samples.",
            "YNyn clock 0 is an explicit engineering test choice, not inferred from the paper family."])
    project = case = None
    baseline = {}
    created_names = []
    tag = "MCP Z0 Map " + uuid.uuid4().hex[:8]
    report["test_name"] = tag
    try:
        project, case = app.GetActiveProject(), app.GetActiveStudyCase()
        if "<user>" in PROJECT or path(project) != PROJECT or path(case) != PROJECT + r"\Study Cases.IntPrjfolder\Case 1.IntCase":
            raise RuntimeError("Set PROJECT and manually activate test / existing Case 1")
        scenario = path(app.GetActiveScenario())
        report.update(project=PROJECT, case=path(case), scenario=scenario)
        all_types = project.GetContents("*.TypTr2",1) or []
        sources = {}
        for key, name in SOURCES.items():
            full = PROJECT + r"\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder" + "\\" + name + ".TypTr2"
            found = [t for t in all_types if path(t) == full]
            if len(found) != 1:
                raise RuntimeError("Expected inspected source type absent or ambiguous: " + name)
            sources[key] = found[0]
        baseline = {path(t):snapshot(t) for t in all_types}
        report["before"] = baseline
        for key, source in sources.items():
            expected_source = (dict(strn=20., utrn_h=110., utrn_l=20., tr2cn_h="YN", tr2cn_l="D")
                               if key == "YNd" else dict(strn=1400., utrn_h=345., utrn_l=300., tr2cn_h="YN", tr2cn_l="YN"))
            verify(source, dict(expected_source, iIntDelta=0, itrmt=0, itrldf=0))
            for field, expected_unit in (("strn","mva"),("utrn_h","kv"),("utrn_l","kv"),
                                         ("frnom","hz"),("pcutr","kw"),("pfe","kw"),("curmg","%"),
                                         ("r0pu","p.u."),("x0pu","p.u.")):
                if str(source.GetAttributeUnit(field)).strip().lower() != expected_unit:
                    raise RuntimeError("Unexpected source unit for " + field)
        report["grounding_discovery"] = grounding_metadata(project)
        template = case.GetContents("MCP Complete Method Template.ComShc",1) or []
        report["complete_method_template"] = [dict(full_name=path(o), iopt_mde=o.GetAttribute("iopt_mde")) for o in template]
        for profile in profiles:
            for frequency in (50.,60.):
                label = tag + " " + str(len(created_names)+1)
                if project.GetContents(label+".TypTr2",1):
                    raise RuntimeError("Temporary name collision; no existing object will be deleted")
                created_names.append(label)
                source = sources[profile["source"]]
                obj = source.GetParent().AddCopy(source,label)
                if obj is None or path(obj) == path(source) or obj.GetAttribute("loc_name") != label:
                    raise RuntimeError("Temporary-copy identity mismatch; no attribute writes attempted")
                row = dict(profile=profile, frequency_hz=frequency, temporary_type=path(obj))
                report["rows"].append(row)
                expected = inputs(profile,frequency)
                row["requested"] = expected
                write(obj,expected)
                row["retained"] = snapshot(obj)
                derived = dict(uktr=profile["uk"], pcutr=profile["pcu"],
                    ur0tr=100*expected["r0pu"], uk0tr=100*math.hypot(expected["r0pu"],expected["x0pu"]),
                    itrdr0_lv=.5, itrdl0_lv=.5)
                row["expected_derived"] = derived
                verify(obj,derived)
                row["metadata"] = {n:dict(unit=obj.GetAttributeUnit(n),description=obj.GetAttributeDescription(n))
                                   for n in ("r0pu","x0pu","zx0hl_n","rtox0_n","itrdr0","itrdl0","iLimb","iIntDelta")}
                row["passed"] = True
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        errors = []
        if project is not None:
            for label in reversed(created_names):
                try:
                    for obj in project.GetContents(label+".TypTr2",1) or []:
                        if obj.GetAttribute("loc_name") != label or not label.startswith(tag+" "):
                            raise RuntimeError("Cleanup identity mismatch")
                        code = obj.Delete()
                        if code not in (None,0):
                            raise RuntimeError("Delete returned " + str(code))
                except Exception as exc:
                    errors.append(label+": "+str(exc))
            try:
                after = project.GetContents("*.TypTr2",1) or []
                report["remaining_objects"] = [path(o) for o in after if o.GetAttribute("loc_name") in created_names]
                report["existing_types_unchanged"] = bool(baseline) and {path(o):snapshot(o) for o in after if path(o) in baseline} == baseline
                report["type_inventory_unchanged"] = bool(baseline) and {path(o) for o in after} == set(baseline)
                report["context_unchanged"] = (path(app.GetActiveProject()) == report.get("project")
                    and path(app.GetActiveStudyCase()) == report.get("case") and path(app.GetActiveScenario()) == report.get("scenario"))
            except Exception as exc:
                errors.append("Preservation check: "+str(exc))
        report["cleanup_errors"] = errors
        report["cleanup_ok"] = not errors and not report["remaining_objects"]
    report["success"] = ("error" not in report and len(report["rows"]) == 2*len(profiles)
        and all(r.get("passed") for r in report["rows"]) and report["cleanup_ok"]
        and report["existing_types_unchanged"] and report.get("type_inventory_unchanged",False)
        and report.get("context_unchanged",False))
    report["success_meaning"] = "Type parameter round trips only, not a physical mapping or fault-response pass"
    return sanitize(report)


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Use interactive ComPython with MCP stopped")
    folder = Path(__file__).resolve().parent/"lab_results"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = folder/("TRANSFORMER_Z0_MAPPING_"+stamp+"_"+uuid.uuid4().hex[:8]+".json")
    with output.open("x",encoding="utf-8") as stream:
        report = run(app)
        report["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        json.dump(report,stream,indent=2,allow_nan=False)
        stream.write("\n")
    app.PrintPlain("TRANSFORMER_Z0_MAPPING_RESULT_FILE: "+str(output))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ("success","error","existing_types_unchanged","cleanup_ok","remaining_objects")}))


if __name__ == "__main__":
    main()
