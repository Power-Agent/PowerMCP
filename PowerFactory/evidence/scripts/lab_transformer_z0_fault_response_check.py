"""Isolated Dyn5 / YNd11 fault checks. Run with both companion scripts beside it."""
import hashlib
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_transformer_broader_earth_fault_reference_check as reference
import lab_transformer_zero_sequence_mapping_check as mapping


def run(app, checkpoint):
    report = dict(success=False, runs=[], existing_types_unchanged=False,
                  limitations=["Lossless unloaded controls, not lossy equipment certification.",
                               "No YNyn, Yzn, internal delta, core response or block-transformer validation.",
                               "Calculations can invalidate existing cached results; no original network is recalculated.",
                               "Historical hv/lv reference result keys mean star/delta; each run records physical-side labels."])
    try:
        project, case = app.GetActiveProject(), app.GetActiveStudyCase()
        if "<user>" in PROJECT or mapping.path(project) != PROJECT or mapping.path(case) != PROJECT + r"\Study Cases.IntPrjfolder\Case 1.IntCase":
            raise RuntimeError("Set PROJECT and manually activate test / existing Case 1")
        before = {mapping.path(o): mapping.snapshot(o) for o in project.GetContents("*.TypTr2", 1) or []}
        report["existing_types_before"] = before
        reference.PROJECT = PROJECT
        for profile in mapping.PROFILES[:2]:
            for frequency in (50.0, 60.0):
                result = reference.validate(app, profile=profile, frequency=frequency)
                report["runs"].append(result)
                checkpoint(mapping.sanitize(report))
                if not result.get("success"):
                    raise RuntimeError("Stopped after failed run; inspect its error/restoration/cleanup fields")
        report["success"] = True
    except Exception as exc:
        report["success"] = False
        report["error"] = str(exc)
    finally:
        if report.get("existing_types_before"):
            try:
                after = {mapping.path(o): mapping.snapshot(o) for o in project.GetContents("*.TypTr2", 1) or []}
                report["existing_types_after"] = after
                report["existing_types_unchanged"] = after == before
            except Exception as exc:
                report["preservation_error"] = str(exc)
        report["success"] = report["success"] and report["existing_types_unchanged"]
    return mapping.sanitize(report)


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Use interactive ComPython with MCP stopped")
    folder = HERE / "lab_results"
    folder.mkdir(exist_ok=True)
    output = folder / ("TRANSFORMER_Z0_FAULT_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8] + ".json")
    hashes = {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in
              (Path(__file__).name, "lab_transformer_broader_earth_fault_reference_check.py", "lab_transformer_zero_sequence_mapping_check.py")}
    # Reserve output before mutations, checkpoint each completed run, never overwrite another run.
    with output.open("x+", encoding="utf-8") as stream:
        def save(report):
            report["script_sha256"] = hashes
            text = json.dumps(report, indent=2, allow_nan=False) + "\n"
            stream.seek(0)
            stream.write(text)
            stream.truncate()
            stream.flush()
        save(dict(success=False, status="Started; incomplete until final report"))
        result = run(app, save)
        save(result)
    app.PrintPlain("TRANSFORMER_Z0_FAULT_RESULT_FILE: " + str(output))
    app.PrintPlain(json.dumps({key: result.get(key) for key in ("success", "error", "existing_types_unchanged")}))


if __name__ == "__main__":
    main()
