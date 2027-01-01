"""Native runner for the separately approved, sealed stage 2 launch of the author saturation table.

It creates eight out-of-service transformers with table12_author_table, reads every value back and deletes them. It
never runs a calculation. The hash, Git, approval, one-shot, isolation, inventory and cleanup gates follow the
grounding launch of FT-66.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import subprocess
import sys
import traceback
from types import SimpleNamespace
from uuid import uuid4


S_CREATOR_COMMIT = "cb04268b850485259370dbdf8b87783d6e1a793b"
I_CASES = 8
S_GATE_POLICY = ("Pass/fail inventory comparison excludes only SetTabgroup objects whose parent is "
                 "<original study case>\\Graphics Board.SetDesktop; excluded entries are recorded.")
# Values that are recorded only. The creator does not write them in table mode.
T_DIAGNOSTICS = ("psi0", "ksat", "xmair")


def native_call(f_method, *t_args):
    """Call a PowerFactory method and raise RuntimeError if it reports a failure."""
    i_status = f_method(*t_args)
    if i_status not in (0, None):
        raise RuntimeError(f"Native {getattr(f_method, '__name__', repr(f_method))} returned {i_status}")


def sha256(p_file):
    """Return the SHA-256 of a file."""
    return hashlib.sha256(Path(p_file).read_bytes()).hexdigest()


def digest(d_inventory):
    """Return the SHA-256 of a project inventory."""
    return hashlib.sha256(json.dumps(d_inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def gated(d_inventory, s_case):
    """Split an inventory into the compared part and the sorted names of ignored tab groups."""
    s_board = s_case + "\\Graphics Board.SetDesktop"
    d_kept = {s_name: d for s_name, d in d_inventory.items()
              if not (d["class"] == "SetTabgroup" and d["parent"] == s_board)}
    return d_kept, sorted(set(d_inventory) - set(d_kept))


def active_context(o_app, o_network):
    """Return the names of the active project, study case, scenario and grids."""
    return dict(project=path(o_app.GetActiveProject()), case=path(o_app.GetActiveStudyCase()),
                scenario=path(o_app.GetActiveScenario()),
                physical_grids=sorted(helper.active_grids(o_app, o_network)))


def create_with_confirmation(o_app, s_component, d_options):
    """
    Run the preview and the confirmed creation of one component.

    Inputs:
        - o_app (object), s_component (str), d_options (dict): Application, component type and creator inputs.

    Outputs:
        - tuple: Preview and creation result.

    Raises:
        RuntimeError: If one of the two steps fails.
    """
    o_original = Agent.__dict__["_get_application"]
    try:
        Agent._get_application = classmethod(lambda cls, open_digsilent: o_app)
        d_preview = Agent.create_evemtbench_component(s_component, d_options)
        if not d_preview["success"] or d_preview["applied"]:
            raise RuntimeError(d_preview["message"])
        d_applied = Agent.create_evemtbench_component(
            s_component, dict(d_options, confirmation=d_preview["confirmation_required"]))
    finally:
        Agent._get_application = o_original
    if not d_applied["success"] or not d_applied["applied"]:
        raise RuntimeError(d_applied["message"])
    return d_preview, d_applied


def verify_table(l_actual, l_expected, d_tolerances, s_field):
    """
    Compare one table column with the sealed values.

    Inputs:
        - l_actual (list), l_expected (list): Read and sealed values.
        - d_tolerances (dict), s_field (str): Sealed limits and field name.

    Raises:
        RuntimeError: If the number of points or one value differs.
    """
    if len(l_actual) != len(l_expected) or not all(
            math.isclose(f_a, f_b, rel_tol=d_tolerances["relative"], abs_tol=d_tolerances["table_absolute"])
            for f_a, f_b in zip(l_actual, l_expected)):
        raise RuntimeError(f"{s_field}: expected {l_expected!r}, read {l_actual!r}")


def execute_case(o_app, o_project, d_context, s_inventory, d_row, d_plan, d_report):
    """
    Create one transformer, compare it with the sealed values and remove it again.

    Inputs:
        - o_app (object), o_project (object): Application and approved project.
        - d_context (dict), s_inventory (str): Context and inventory hash before the launch.
        - d_row (dict), d_plan (dict): Sealed case and matrix.
        - d_report (dict): Filled with read values and the cleanup result.

    Raises:
        RuntimeError: If a readback, an isolation gate or a PowerFactory call fails.
    """
    o_network, o_study, o_equipment = (o_app.GetProjectFolder(s) for s in ("netdat", "study", "equip"))
    o_old_case, o_old_scenario = o_app.GetActiveStudyCase(), o_app.GetActiveScenario()
    if active_context(o_app, o_network) != d_context:
        raise RuntimeError("Original study context changed before opening the case")
    o_type_folder = helper.parent_named(o_equipment, "IntPrjfolder", "Transformer Types")
    d_params = d_row["parameters"]
    s_tag = "ST2 " + uuid4().hex[:8]
    l_roots = []

    def create(o_parent, s_class, s_name, b_root=False):
        o_item = o_parent.CreateObject(s_class, s_name)
        if o_item is None:
            raise RuntimeError(f"Could not create {s_class} {s_name}")
        if b_root:
            l_roots.append(o_item)
        return o_item

    try:
        o_case = create(o_study, "IntCase", s_tag, True)
        native_call(o_case.Activate)
        for o_inherited in helper.active_grids(o_app, o_network).values():
            native_call(o_inherited.Deactivate)
        o_grid = create(o_network, "ElmNet", s_tag, True)
        write(o_grid, frnom=d_params["nominal_frequency_hz"])
        native_call(o_grid.Activate)
        if (path(o_app.GetActiveProject()) != path(o_project) or path(o_app.GetActiveStudyCase()) != path(o_case)
                or o_app.GetActiveScenario() is not None
                or set(helper.active_grids(o_app, o_network)) != {path(o_grid)}):
            raise RuntimeError("Isolation gate failed")
        for s_side, s_field in (("HV", "high_voltage_kv"), ("LV", "low_voltage_kv")):
            write(create(o_grid, "ElmTerm", s_side), uknom=d_params[s_field], outserv=0)

        d_preview, _ = create_with_confirmation(o_app, "transformer", dict(
            d_row["options"], out_of_service=True, open_digsilent=False, transformer_name=s_tag,
            type_name=s_tag + " type", high_voltage_bus_name="HV", low_voltage_bus_name="LV", grid_name=s_tag))
        l_types = [o for o in o_type_folder.GetContents("*.TypTr2", 1)
                   if o.GetAttribute("loc_name") == s_tag + " type"]
        l_roots[:0] = l_types
        if d_preview["item"]["parameters"] != d_params or len(l_types) != 1:
            raise RuntimeError("Creator inputs changed since the freeze")
        o_type, = l_types
        o_transformer = helper.parent_named(o_grid, "ElmTr2", s_tag)
        verify(o_transformer.GetAttribute("typ_id"), o_type, "creator type link")
        d_report["readback"] = {}
        for s_record, o_item, d_fields in (("transformer", o_transformer, d_row["element_readback"]),
                                           ("transformer_type", o_type, d_row["type_readback"])):
            d_actual = d_report["readback"][s_record] = {
                s_field: list(value) if isinstance(value, (list, tuple)) else value
                for s_field, value in ((s, o_item.GetAttribute(s)) for s in d_fields)}
            for s_field, value in d_fields.items():
                if isinstance(value, list):
                    verify_table(d_actual[s_field], value, d_plan["tolerances"], s_field)
                else:
                    verify(d_actual[s_field], value, f"{s_record} {s_field}")
        d_report["labels"] = {s_field: [str(o_type.GetAttributeUnit(s_field)).strip(),
                                        str(o_type.GetAttributeDescription(s_field)).strip()]
                              for s_field in d_plan["labels"]}
        if d_report["labels"] != d_plan["labels"]:
            raise RuntimeError(f"Unit or description of the table fields differs: {d_report['labels']}")
        d_report["diagnostics"] = {s_field: o_type.GetAttribute(s_field) for s_field in T_DIAGNOSTICS}
        d_report["readback_passed"] = True
    finally:
        l_errors = d_report["cleanup_errors"] = []
        try:
            native_call(o_old_case.Activate)
            if path(o_old_scenario) != path(o_app.GetActiveScenario()):
                if o_old_scenario is None:
                    native_call(o_app.GetActiveScenario().Deactivate)
                else:
                    native_call(o_old_scenario.Activate)
        except Exception as exc:
            l_errors.append(str(exc))
        # Types were put in front, so the grid that uses them goes first.
        for o_item in reversed(l_roots):
            try:
                native_call(o_item.Delete)
            except Exception as exc:
                l_errors.append(str(exc))
        d_kept, _ = gated(helper.snapshot(o_project), d_context["case"])
        d_report["inventory_after_sha256"] = digest(d_kept)
        d_report["context_restored"] = active_context(o_app, o_network) == d_context
        d_report["inventory_passed"] = (not l_errors and d_report["context_restored"]
                                        and d_report["inventory_after_sha256"] == s_inventory)


def write_json(p_file, value):
    """Write a new JSON file and refuse to replace an existing one."""
    with p_file.open("x", encoding="utf-8", newline="\n") as o_file:
        json.dump(value, o_file, indent=1, allow_nan=False)
        o_file.write("\n")


def verify_seal(p_package, p_checkout, s_matrix_sha256):
    """
    Check every sealed file and the creator checkout before PowerFactory is contacted.

    Inputs:
        - p_package (Path), p_checkout (Path): Sealed package and creator checkout.
        - s_matrix_sha256 (str): Expected hash of the sealed matrix.

    Outputs:
        - dict: Sealed matrix.

    Raises:
        RuntimeError: If a hash, the commit or the working tree differs.
    """
    b_matrix = (p_package / "launch_1_sealed.json").read_bytes()
    if hashlib.sha256(b_matrix).hexdigest() != s_matrix_sha256:
        raise RuntimeError("Matrix hash mismatch")
    d_plan = json.loads(b_matrix)
    if (d_plan["status"], d_plan["creator_commit"], len(d_plan["rows"])) != ("sealed", S_CREATOR_COMMIT, I_CASES):
        raise RuntimeError("Sealed matrix identity mismatch")
    for s_scope, p_root in (("package", p_package), ("checkout", p_checkout)):
        for s_name, s_expected in d_plan[f"{s_scope}_sha256"].items():
            if sha256(p_root / s_name) != s_expected:
                raise RuntimeError(f"{s_scope} file hash mismatch: {s_name}")

    def git(*t_args):
        return subprocess.check_output(["git", "-C", str(p_checkout), *t_args], text=True,
                                       env=dict(os.environ, GIT_OPTIONAL_LOCKS="0")).strip()

    if git("rev-parse", "HEAD") != S_CREATOR_COMMIT or git("status", "--porcelain"):
        raise RuntimeError("The sealed creator checkout must be clean at the exact commit")
    return d_plan


def load_modules(p_package, p_checkout):
    """
    Load the archived helper and the creator from the sealed checkout.

    Inputs:
        - p_package (Path), p_checkout (Path): Sealed package and creator checkout.

    Raises:
        RuntimeError: If PowerFactory still holds a creator from another checkout.
    """
    global helper, Agent, path, verify, write
    l_previous_path, s_previous = sys.path[:], os.environ.get("POWERMCP_CHECKOUT")
    try:
        sys.path[:0] = [str(p_package), str(p_checkout)]
        os.environ["POWERMCP_CHECKOUT"] = str(p_checkout)
        from PowerFactory import Agent_DIgSILENT, evemtbench
        for o_module in (Agent_DIgSILENT, evemtbench):
            if Path(o_module.__file__).resolve().parent != (p_checkout / "PowerFactory").resolve():
                raise RuntimeError("Restart PowerFactory to clear the creator module of a different checkout")
        o_cached = sys.modules.pop("yzn_loaded_fault_250_lossy_reference", None)
        if o_cached is not None and Path(o_cached.__file__).resolve().parent != p_package.resolve():
            raise RuntimeError("Restart PowerFactory to clear a cached helper module")
        helper = SimpleNamespace(**runpy.run_path(str(p_package / "yzn_loaded_fault_250_lossy_validation.py")))
    finally:
        sys.path[:] = l_previous_path
        if s_previous is None:
            os.environ.pop("POWERMCP_CHECKOUT", None)
        else:
            os.environ["POWERMCP_CHECKOUT"] = s_previous
    helper.write.__globals__["native_call"] = native_call
    Agent = helper.DIgSILENTAgent
    if not hasattr(Agent, "_author_saturation_table"):
        raise RuntimeError("Restart PowerFactory to clear the older creator module")
    path, verify, write = helper.path, helper.verify, helper.write


def run_sealed(p_package, p_checkout, s_matrix_sha256, p_approval, p_results):
    """
    Run the approved launch once and stop at the first failed case.

    Inputs:
        - p_package (Path), p_checkout (Path): Sealed package and creator checkout.
        - s_matrix_sha256 (str): Expected hash of the sealed matrix.
        - p_approval (Path), p_results (Path): Approval file and result folder.

    Outputs:
        - dict: Report, also written as a JSON file.

    Raises:
        RuntimeError: If a gate rejects the launch.
    """
    d_plan = verify_seal(p_package, p_checkout, s_matrix_sha256)
    p_marker = p_results / "launch_once.json"
    if p_marker.exists() or any(p_results.glob("*_journal.ndjson")):
        raise RuntimeError("A journal or launch marker already exists for this launch")
    if not p_approval.is_file():
        raise RuntimeError("Separate launch approval is required")
    d_approval = json.loads(p_approval.read_bytes())
    if (d_approval["matrix_sha256"], d_approval["creator_commit"]) != (s_matrix_sha256, S_CREATOR_COMMIT):
        raise RuntimeError("Approval does not match the sealed launch")
    import powerfactory

    o_app = powerfactory.GetApplication()
    if o_app is None:
        raise RuntimeError("The interactive PowerFactory application is unavailable")
    o_project, o_case = o_app.GetActiveProject(), o_app.GetActiveStudyCase()
    if (o_project is None or o_case is None
            or (o_project.GetFullName(), o_case.GetFullName()) != (d_approval["project"], d_approval["study_case"])):
        raise RuntimeError("Approved project and study case required")
    load_modules(p_package, p_checkout)
    p_results.mkdir(parents=True, exist_ok=True)
    s_run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    write_json(p_marker, dict(d_approval, run=s_run))
    d_context = active_context(o_app, o_app.GetProjectFolder("netdat"))
    d_original = helper.snapshot(o_project)
    d_kept, l_ignored = gated(d_original, d_context["case"])
    s_inventory = digest(d_kept)
    write_json(p_results / f"{s_run}_inventory_before.json", d_original)
    o_output, o_kinds = o_app.GetOutputWindow(), powerfactory.OutputWindow.MessageType
    l_errors = helper.capture(o_output, o_kinds.Error)
    d_report = dict(success=False, creator_commit=S_CREATOR_COMMIT, matrix_sha256=s_matrix_sha256,
                    runner_sha256=sha256(__file__), started_utc=datetime.now(timezone.utc).isoformat(),
                    inventory_before_count=len(d_original), inventory_before_sha256=s_inventory,
                    gate_policy=S_GATE_POLICY, ignored_tabgroup_entries_before=l_ignored,
                    warnings_before=helper.capture(o_output, o_kinds.Warn), errors_before=l_errors, rows=[])
    try:
        with (p_results / f"{s_run}_journal.ndjson").open("x", encoding="utf-8", newline="\n") as o_journal:
            for d_row in d_plan["rows"]:
                d_result = dict(id=d_row["id"], inventory_passed=False)
                try:
                    execute_case(o_app, o_project, d_context, s_inventory, d_row, d_plan, d_result)
                except Exception:
                    d_result["failure"] = traceback.format_exc()
                b_no_new_error = helper.capture(o_output, o_kinds.Error) == l_errors
                d_result["success"] = (
                    d_result["inventory_passed"] and "failure" not in d_result and b_no_new_error
                    and d_result.get("readback_passed", False))
                d_report["rows"].append(d_result)
                o_journal.write(json.dumps(d_result, allow_nan=False) + "\n")
                o_journal.flush()
                if not d_result["success"]:
                    d_report["stopped_after"] = d_row["id"]
                    break
    except Exception:
        d_report["failure"] = traceback.format_exc()
    finally:
        d_after = helper.snapshot(o_project)
        d_kept_after, d_report["ignored_tabgroup_entries_after"] = gated(d_after, d_context["case"])
        d_report["inventory_after_sha256"] = digest(d_kept_after)
        d_report["context_restored"] = active_context(o_app, o_app.GetProjectFolder("netdat")) == d_context
        d_report["inventory_passed"] = d_kept_after == d_kept and d_report["context_restored"]
        write_json(p_results / f"{s_run}_inventory_after.json", d_after)
        d_report["warnings_after"] = helper.capture(o_output, o_kinds.Warn)
        d_report["errors_after"] = helper.capture(o_output, o_kinds.Error)
        d_report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        d_report["success"] = (d_report["inventory_passed"] and d_report["errors_after"] == l_errors
                               and len(d_report["rows"]) == I_CASES and "failure" not in d_report
                               and all(d_result["success"] for d_result in d_report["rows"]))
        write_json(p_results / f"{s_run}_result.json", d_report)
        o_app.PrintPlain(f"Saturation table stage 2 finished, success={d_report['success']}, "
                         f"cases={len(d_report['rows'])}")
    return d_report


if __name__ == "__main__":
    raise SystemExit("Use run_stage2.py after the launch is approved.")
