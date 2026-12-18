"""Isolated lossless YNd11 EMT characteristic diagnostic, PowerFactory 2026.

Run inside interactive ComPython, with MCP stopped and test / Case 1 active.
Only temporary objects receive attribute writes. No source equipment is edited.
Reference: transformer technical reference, section 6.2.1.1, equations 134-146.
"""
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
SOURCE_NAME = "EvEMTBench Test Type 110-20"
DISCOVERY_ONLY = True  # Leave enabled until the saved channel evidence is reviewed.
STEPS = (0.00005, 0.000025)
VOLTAGES = (0.8, 1.6)
STOP = 0.1
WINDOW_START = 0.04
RELATIVE_TOLERANCE = 0.01
ABSOLUTE_TOLERANCE_PU = 1e-5
FIELDS = ("loc_name", "strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag",
          "uktr", "pcutr", "pfe", "curmg", "r1pu", "x1pu", "r0pu", "x0pu", "itrldf",
          "itrmt", "iLimb", "iIntDelta", "iHyster", "psi0", "ksat", "xmlin", "xmair",
          "itrdr", "itrdl", "nntap0")


def name(obj):
    return None if obj is None else obj.GetFullName()


def sanitize(value):
    if isinstance(value, dict):
        return {sanitize(k): sanitize(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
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


def check(actual, expected, label):
    if isinstance(expected, (int, float)):
        ok = isinstance(actual, (int, float)) and math.isfinite(actual) and math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-8)
    elif isinstance(expected, str):
        ok = actual == expected
    else:
        ok = name(actual) == name(expected)
    if not ok:
        raise RuntimeError(label + ": requested value/reference was not retained")


def write(obj, fields):
    for field, value in fields.items():
        code = obj.SetAttribute(field, value)
        if code not in (0, None):
            raise RuntimeError("SetAttribute failed: " + field + " code=" + str(code))
        check(obj.GetAttribute(field), value, name(obj) + ":" + field)


def command(obj, method):
    code = getattr(obj, method)()
    if code not in (0, None):
        raise RuntimeError(str(name(obj)) + "." + method + " returned " + str(code))


def active_grids(app):
    folder = app.GetProjectFolder("netdat")
    if folder is None:
        raise RuntimeError("Network Data folder missing")
    prefix = name(folder) + "\\"
    return sorted(name(o) for o in (app.GetCalcRelevantObjects("*.ElmNet") or []) if name(o).startswith(prefix))


def reference_current(psi, linear_x, air_x, psi0, exponent, mode):
    """Independent evaluator of documented native polynomial, not a PF result fit.

    Raw phase flux and current use the model's reported p.u. bases. No fitted
    scaling, sqrt(2) correction, time shift or smoothing is applied to results.
    """
    if not all(math.isfinite(v) for v in (psi, linear_x, air_x, psi0, exponent)):
        raise ValueError("Nonfinite reference input")
    if linear_x <= 0 or mode not in (0, 2):
        raise ValueError("Invalid linear reactance or model")
    if mode == 0:
        return psi / linear_x
    if not (0 < air_x < linear_x and psi0 > 0 and exponent >= 1):
        raise ValueError("Invalid saturation inputs")
    knee = (exponent + 1) / exponent * psi0
    internal_psi0 = knee * ((exponent + 1) / (linear_x / air_x - 1)) ** (1 / exponent)
    x = abs(psi)
    if x <= knee:
        current = x / linear_x * (1 + (x / internal_psi0) ** exponent)
    else:
        knee_current = knee / linear_x * (1 + (knee / internal_psi0) ** exponent)
        current = knee_current + (x - knee) / air_x
    return math.copysign(current, psi)


def analyze(trace, retained, mode):
    scope = dict(strn=20., frnom=60., utrn_h=110., utrn_l=20., tr2cn_h="YN", tr2cn_l="D",
                 nt2ag=11, iLimb=3, iIntDelta=0, iHyster=0, pfe=0., itrmt=mode)
    if any(retained.get(field) != value for field, value in scope.items()):
        raise RuntimeError("Flux projection is restricted to the validated lossless 60 Hz 20 MVA 110/20 YNd11 configuration")
    if any(len(row) != 7 or not all(math.isfinite(v) for v in row) for row in trace):
        raise RuntimeError("Invalid/nonfinite EMT trace sample")
    if not trace or trace[0][0] > 1e-6 or trace[-1][0] < STOP - 1e-6:
        raise RuntimeError("Missing or incomplete EMT interval")
    if any(b[0] <= a[0] for a, b in zip(trace, trace[1:])):
        raise RuntimeError("EMT times are not strictly increasing")
    points = [row for row in trace if row[0] >= WINDOW_START]
    if len(points) < 100:
        raise RuntimeError("Too few comparison samples")
    common = [(r[1] + r[3] + r[5]) / 3 for r in points]
    result = dict(phases=[], reference="Technical reference equations 134-146; gm=0; positive/negative-sequence flux projection",
                  flux_projection="psi_j - (psi_a + psi_b + psi_c)/3; no fitted scale or time shift",
                  maximum_abs_common_flux_pu=max(map(abs, common)),
                  interpretation_limit="Observed lossless three-limb 60 Hz 20 MVA 110/20 YNd11 only; not a general core-model mapping")
    k = retained["ksat"]
    knee = (k + 1) / k * retained["psi0"]
    for phase in range(3):
        actual = [r[2 + 2 * phase] for r in points]
        raw_flux = [r[1 + 2 * phase] for r in points]
        flux = [v - z for v, z in zip(raw_flux, common)]
        expected = [reference_current(v, retained["xmlin"], retained["xmair"], retained["psi0"], k, mode) for v in flux]
        raw_expected = [reference_current(v, retained["xmlin"], retained["xmair"], retained["psi0"], k, mode) for v in raw_flux]
        scale = max(abs(v) for v in expected)
        error = max(abs(a - e) for a, e in zip(actual, expected))
        allowed = ABSOLUTE_TOLERANCE_PU + RELATIVE_TOLERANCE * scale
        below = sum(abs(v) < 0.8 * knee for v in flux)
        above = sum(abs(v) > 1.02 * knee for v in flux)
        enhancement = max(abs(e - v / retained["xmlin"]) for e, v in zip(expected, flux))
        result["phases"].append(dict(phase="ABC"[phase], max_abs_error_pu=error,
            raw_reference_max_abs_error_pu=max(abs(a - e) for a, e in zip(actual, raw_expected)),
            raw_flux_peak_pu=max(map(abs, raw_flux)),
            allowed_error_pu=allowed, reference_peak_pu=scale, flux_peak_pu=max(map(abs, flux)),
            samples_below_knee=below, samples_above_knee=above,
            nonlinear_enhancement_pu=enhancement, passed=error <= allowed))
    result["reference_passed"] = all(p["passed"] for p in result["phases"])
    result["saturation_exercised"] = mode == 2 and all(
        p["samples_above_knee"] >= 10 and p["samples_below_knee"] >= 10
        and p["nonlinear_enhancement_pu"] > 100 * ABSOLUTE_TOLERANCE_PU for p in result["phases"])
    return result


def find_channels(transformer, report):
    channels = []
    missing = []
    for phase in "abc":
        for field, keyword in (("psim_" + phase, "flux"), ("im_" + phase, "current")):
            chosen = None
            attempts = []
            for prefix in ("s:", "c:", "m:", ""):
                candidate = prefix + field
                try:
                    unit = transformer.GetAttributeUnit(candidate)
                    description = transformer.GetAttributeDescription(candidate)
                    kind = transformer.GetAttributeType(candidate)
                    attempts.append(dict(variable=candidate, unit=unit, description=description, type=kind))
                    if isinstance(kind, int) and kind >= 0 and str(unit).strip().lower() in ("p.u.", "pu") and keyword in str(description).lower():
                        chosen = candidate
                        break
                except Exception as exc:
                    attempts.append(dict(variable=candidate, error=str(exc)))
            report.append(dict(field=field, attempts=attempts, chosen=chosen))
            if chosen is None:
                missing.append(field)
            channels.append(chosen)
    if missing:
        raise RuntimeError("No verified p.u. EMT result channels for " + ", ".join(missing))
    return channels


def initialize_and_discover(app, ldf, inc, transformer, result, isolation, report):
    """Initialize only; never execute ComSim or interpret initialization as response validation."""
    isolation()
    report["initialization"] = dict(loadflow_completed=False, emt_completed=False)
    report["calculations_run"] = True
    command(ldf, "Execute")
    report["initialization"]["loadflow_completed"] = True
    command(inc, "Execute")
    report["initialization"]["emt_completed"] = True
    isolation()
    exposed = sorted(dir(transformer))
    report["post_initialization_exposed_names"] = exposed
    report["post_initialization_signal_inventory"] = []
    for field in exposed:
        if field.startswith("_"):
            continue
        try:
            description = transformer.GetAttributeDescription(field)
            if not any(term in (field + " " + str(description)).lower()
                       for term in ("psim", "magnetis", "magnetiz", "flux")):
                continue
            item = dict(variable=field, description=description,
                        unit=transformer.GetAttributeUnit(field), type=transformer.GetAttributeType(field))
            report["post_initialization_signal_inventory"].append(item)
            try:
                value = transformer.GetAttribute(field)
                json.dumps(value, allow_nan=False)
                item["value"] = value
            except Exception as exc:
                item["value_error"] = str(exc)
        except Exception as exc:
            if "psim" in field.lower():
                report["post_initialization_signal_inventory"].append(dict(variable=field, error=str(exc)))
    report["channel_discovery"] = []
    channels = find_channels(transformer, report["channel_discovery"])
    report["result_registration"] = []
    for var in channels:
        code = result.AddVariable(transformer, var)
        report["result_registration"].append(dict(variable=var, return_code=code))
        if code not in (None, 0):
            raise RuntimeError("EMT channel registration failed: " + var)
    report["channel_discovery_passed"] = True
    report["channel_validation_limit"] = "Post-initialization metadata and registration only; recorded traces not yet verified"
    return channels


def read_trace(result, transformer, channels):
    command(result, "Load")
    try:
        columns = [result.FindColumn(transformer, v) for v in channels]
        if any(c < 0 for c in columns):
            raise RuntimeError("Registered EMT channel absent from result file")
        count = result.GetNumberOfRows()
        if not 100 <= count <= 100000:
            raise RuntimeError("Unexpected result length; refusing truncation: " + str(count))
        rows = []
        for i in range(count):
            row = []
            for col in [-1] + columns:
                code, value = result.GetValue(i, col)
                if code != 0 or not math.isfinite(value):
                    raise RuntimeError("Unreadable/nonfinite EMT trace sample")
                row.append(value)
            rows.append(row)
        return rows
    finally:
        command(result, "Release")


def run(app):
    report = dict(success=False, rows=[], restored=False, cleanup_ok=False, remaining_objects=[],
        discovery_only=DISCOVERY_ONLY, response_test_run=False,
        scope="EMT initialization and channel discovery only" if DISCOVERY_ONLY else "Isolated native EMT characteristic response diagnostic",
        calculations_run=False, limitations=["Isolated lossless no-load native characteristic test only.",
        "Independent native-equation check, not equivalence to the paper's complete piecewise characteristic.",
        "Not inrush, remanence, hysteresis, zero-sequence, loaded-transformer or full paper-model validation.",
        "Existing type preservation checks cover explicitly listed attributes; no source writes are made."])
    created = []
    project = original_case = None
    baseline = {}
    original_grids = []
    original_scenario = None
    context_changed = False
    tag = "MCP Sat EMT " + uuid.uuid4().hex[:8]
    report["test_name"] = tag

    def create(parent, cls, label):
        obj = parent.CreateObject(cls, label)
        if obj is None:
            raise RuntimeError("Cannot create " + cls)
        return obj

    def activate(case):
        if name(app.GetActiveStudyCase()) != name(case):
            command(case, "Activate")
        if name(app.GetActiveStudyCase()) != name(case):
            raise RuntimeError("Case activation identity mismatch")

    try:
        project, original_case = app.GetActiveProject(), app.GetActiveStudyCase()
        if "<user>" in PROJECT or name(project) != PROJECT or name(original_case) != PROJECT + r"\Study Cases.IntPrjfolder\Case 1.IntCase":
            raise RuntimeError("Set PROJECT and activate test / existing Case 1; no writes attempted")
        types = project.GetContents("*.TypTr2", 1) or []
        expected = PROJECT + r"\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder" + "\\" + SOURCE_NAME + ".TypTr2"
        matches = [t for t in types if name(t) == expected]
        if len(matches) != 1:
            raise RuntimeError("Source type absent or ambiguous")
        source_type = matches[0]
        baseline = {name(t): snapshot(t) for t in types}
        original = baseline[expected]
        for field, value in dict(strn=20., utrn_h=110., utrn_l=20., tr2cn_h="YN", tr2cn_l="D", nt2ag=11, itrmt=0, itrldf=0).items():
            check(original[field], value, "Source " + field)
        if original["xmlin"] <= 0:
            raise RuntimeError("Source has no positive linear magnetizing reactance")
        original_grids, original_scenario = active_grids(app), name(app.GetActiveScenario())
        report.update(original_study_case=name(original_case), original_active_grids=original_grids,
            original_scenario=original_scenario, source_type=expected, original_types=baseline,
            reference_equations="PowerFactory 2026 transformer technical reference, printed pp.43-45, equations 134-146",
            reference_parameters=dict(psi0=1.225, ksat=15, xmair=0.15),
            diagnostic_parameters_not_paper_samples=True,
            comparison_tolerances=dict(relative=RELATIVE_TOLERANCE, absolute_pu=ABSOLUTE_TOLERANCE_PU))
        case_folder, net_folder = app.GetProjectFolder("study"), app.GetProjectFolder("netdat")
        if case_folder is None or net_folder is None:
            raise RuntimeError("Required existing project folders missing")
        case = create(case_folder, "IntCase", tag)
        created.append(case)
        context_changed = True
        activate(case)
        for other in app.GetCalcRelevantObjects("*.ElmNet") or []:
            if name(other) in active_grids(app):
                command(other, "Deactivate")
        if app.GetActiveScenario() is not None:
            raise RuntimeError("Unexpected scenario in temporary case")
        grid = create(net_folder, "ElmNet", tag)
        created.append(grid)
        write(grid, dict(frnom=original["frnom"]))
        command(grid, "Activate")

        def isolation():
            if name(app.GetActiveStudyCase()) != name(case) or active_grids(app) != [name(grid)]:
                raise RuntimeError("Temporary case/grid isolation failed")

        isolation()
        hv, lv = create(grid, "ElmTerm", "HV 110"), create(grid, "ElmTerm", "LV 20 open")
        for bus, voltage in ((hv, 110.), (lv, 20.)):
            if str(bus.GetAttributeUnit("uknom")).strip() != "kV":
                raise RuntimeError("Unexpected nominal voltage units")
            write(bus, dict(uknom=voltage, outserv=0))

        def cubicle(bus, label):
            cub = create(bus, "StaCubic", label)
            switch = create(cub, "StaSwitch", "Switch")
            write(switch, dict(aUsage="cbk", on_off=1))
            return cub

        typ = source_type.GetParent().AddCopy(source_type, tag)
        if typ is None:
            raise RuntimeError("Temporary type copy failed")
        created.append(typ)
        if name(typ) != name(source_type.GetParent()) + "\\" + tag + ".TypTr2":
            raise RuntimeError("Copy identity mismatch; no type writes attempted")
        # Preserve source excitation reactance while removing only temporary iron losses.
        write(typ, dict(pfe=0., curmg=100 / original["xmlin"], iHyster=0,
                        psi0=1.225, ksat=15, xmair=0.15, itrldf=0, itrmt=0))
        check(typ.GetAttribute("xmlin"), original["xmlin"], "Lossless linear reactance")
        supply = create(grid, "ElmXnet", "Isolated stiff HV supply")
        if str(supply.GetAttributeUnit("snss")).strip() != "MVA":
            raise RuntimeError("Unexpected supply short-circuit power units")
        write(supply, dict(bus1=cubicle(hv, "Supply"), bustp="SL", usetp=0.8,
            outserv=0, snss=100000., rntxn=0.1, x0tx1=1., r0tx0=0.1))
        tr = create(grid, "ElmTr2", "No-load YNd11")
        write(tr, dict(typ_id=typ, bushv=cubicle(hv, "Transformer HV"), buslv=cubicle(lv, "Transformer LV"),
                       outserv=0, neutConfig=0, cgnd_h=0, re0tr_h=0., xe0tr_h=0., nntap=original["nntap0"]))
        ldf = create(case, "ComLdf", "EMT prefault")
        write(ldf, dict(iopt_net=0, iopt_at=0))
        events = create(case, "IntEvt", "Empty EMT events")
        result = create(case, "ElmRes", "EMT current flux")
        inc, sim = create(case, "ComInc", "Isolated EMT initial conditions"), create(case, "ComSim", "Isolated EMT simulation")
        report["initial_condition_exposed_names"] = sorted(dir(inc))
        write(inc, dict(iopt_sim="ins", iopt_net="rst", iopt_show=0, iopt_adapt=0,
                        tstart=0., p_event=events, p_resvar=result))
        write(sim, dict(tstop=STOP))
        # Discover EMT step field by metadata, never silently reuse the RMS step.
        step_candidates = []
        for field in dir(inc):
            if field.startswith("_"):
                continue
            try:
                description = str(inc.GetAttributeDescription(field))
                unit = str(inc.GetAttributeUnit(field)).strip()
                if "electromagnetic" in description.lower() and "step" in description.lower() and unit == "s":
                    step_candidates.append(dict(field=field, description=description, unit=unit))
            except Exception:
                pass
        report["emt_step_candidates"] = step_candidates
        if len(step_candidates) != 1:
            raise RuntimeError("Cannot uniquely identify the EMT integration step from metadata; no simulation run")
        step_field = step_candidates[0]["field"]
        report["emt_command"] = dict(method=inc.GetAttribute("iopt_sim"), network=inc.GetAttribute("iopt_net"),
            step_field=step_field, stop_s=STOP, events=name(events), results=name(result), loadflow=name(ldf))
        # A version may expose a direct reference or use study-case command lookup.
        if "p_ldf" in dir(inc):
            write(inc, {"p_ldf": ldf})
            report["emt_command"]["loadflow_binding"] = "explicit p_ldf reference, read back"
        else:
            owned = case.GetContents("*.ComLdf", 1) or []
            if len(owned) != 1 or name(owned[0]) != name(ldf) or name(app.GetFromStudyCase("ComLdf")) != name(ldf):
                raise RuntimeError("No unique temporary-case load-flow command resolved")
            report["emt_command"]["loadflow_binding"] = "unique owned ComLdf and active-case lookup verified"
        write(inc, {step_field: STEPS[0]})
        report["emt_command"]["initialization_step_s"] = inc.GetAttribute(step_field)
        channels = initialize_and_discover(app, ldf, inc, tr, result, isolation, report)
        report["trace_columns"] = ["time_s"] + channels
        for mode in (() if DISCOVERY_ONLY else (0, 2)):
            for voltage in VOLTAGES:
                for dt in STEPS:
                    isolation()
                    app.ResetCalculation()
                    write(typ, dict(itrmt=mode))
                    write(supply, dict(usetp=voltage))
                    write(inc, {step_field: dt})
                    retained = snapshot(typ)
                    row = dict(model="linear" if mode == 0 else "polynomial", voltage_setpoint_pu=voltage,
                               time_step_s=dt, retained_type=retained)
                    report["rows"].append(row)
                    command(result, "Clear")
                    report["calculations_run"] = True
                    command(ldf, "Execute")
                    command(inc, "Execute")
                    isolation()
                    report["response_test_run"] = True
                    command(sim, "Execute")
                    row["trace"] = read_trace(result, tr, channels)
                    gaps = [b[0] - a[0] for a, b in zip(row["trace"], row["trace"][1:])]
                    if max(gaps) > dt * 1.02:
                        raise RuntimeError("Recorded EMT sampling is coarser than the requested integration step")
                    row["analysis"] = analyze(row["trace"], retained, mode)
        # Test agreement on both steps; do not compare unrelated phase-shifted traces.
        report["reference_passed"] = bool(report["rows"]) and all(r["analysis"]["reference_passed"] for r in report["rows"])
        high_runs = [r for r in report["rows"] if r["model"] == "polynomial" and r["voltage_setpoint_pu"] == max(VOLTAGES)]
        report["saturation_exercised_on_both_steps"] = len(high_runs) == 2 and all(r["analysis"]["saturation_exercised"] for r in high_runs)
        report["response_passed"] = report["reference_passed"] and report["saturation_exercised_on_both_steps"]
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        errors = []
        if context_changed:
            try:
                app.ResetCalculation()
                activate(original_case)
                if name(app.GetActiveProject()) != PROJECT or active_grids(app) != original_grids or name(app.GetActiveScenario()) != original_scenario:
                    raise RuntimeError("Original project/grid/scenario context mismatch")
                report["restored"] = True
            except Exception as exc:
                errors.append("Restoration: " + str(exc))
        else:
            report["restored"] = True
        if report["restored"]:
            for obj in created:  # Delete the temporary case/grid before their referenced type.
                path = name(obj)
                try:
                    command(obj, "Delete")
                except Exception as exc:
                    errors.append("Cleanup " + str(path) + ": " + str(exc))
        if project is not None:
            try:
                all_objects = project.GetContents("*", 1) or []
                report["remaining_objects"] = [name(o) for o in all_objects
                    if o.GetAttribute("loc_name") == tag or name(o).startswith(PROJECT + "\\Study Cases.IntPrjfolder\\" + tag + ".IntCase\\")]
                if baseline:
                    current = {name(t): snapshot(t) for t in project.GetContents("*.TypTr2", 1) or [] if name(t) in baseline}
                    report["existing_types_unchanged"] = current == baseline
                    report["source_unchanged"] = current.get(report["source_type"]) == baseline.get(report["source_type"])
            except Exception as exc:
                errors.append("Verification: " + str(exc))
        report["cleanup_errors"] = errors
        report["cleanup_ok"] = not errors and not report["remaining_objects"]
    completed = report.get("channel_discovery_passed") if DISCOVERY_ONLY else report.get("response_passed")
    report["success_meaning"] = "Channel discovery/registration only; no response validation" if DISCOVERY_ONLY else "Isolated native characteristic response checks"
    report["success"] = bool(completed and "error" not in report
        and report["restored"] and report["cleanup_ok"] and report.get("existing_types_unchanged"))
    return sanitize(report)


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Run in interactive PowerFactory with MCP stopped")
    folder = Path(__file__).resolve().parent / "lab_results"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    prefix = "TRANSFORMER_EMT_CHANNELS_" if DISCOVERY_ONLY else "TRANSFORMER_SAT_EMT_"
    output = folder / (prefix + stamp + "_" + uuid.uuid4().hex[:8] + ".json")
    with output.open("x", encoding="utf-8") as stream:
        report = run(app)
        report["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    app.PrintPlain("TRANSFORMER_SAT_EMT_RESULT_FILE: " + str(output))
    app.PrintPlain(json.dumps({k: report.get(k) for k in ("success", "error", "restored", "cleanup_ok", "remaining_objects")}))


if __name__ == "__main__":
    main()
