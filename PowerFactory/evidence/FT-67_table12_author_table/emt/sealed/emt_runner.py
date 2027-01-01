"""Record the approved EMT runs of the saturation table option in the interactive PowerFactory session.

The runner builds every transformer in its own temporary study case and grid, reads all fields back,
stores the raw flux and current traces and deletes the temporary objects. It does not judge the
saturation, which is scored offline. A launch that ends with "_check" builds and deletes all objects without a
calculation and needs no EMT licence. The runner is the one of FT-65 with the write order of the table.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import time
import traceback
from uuid import uuid4


T_LAUNCHES = ("pilot_check", "pilot", "main_check", "main")
S_PROJECT_NAME = "test"
S_CASE_NAME = "Case 1"
T_CHANNELS = ("s:psim_a", "s:im_a", "s:psim_b", "s:im_b", "s:psim_c", "s:im_c")
F_READBACK_TOLERANCE = 1e-6
# Fields that the project comparison reads in addition to the object names.
D_SNAPSHOT_FIELDS = {
    "TypTr2": ("strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag", "r1pu", "x1pu", "r0pu", "x0pu",
               "pfe", "curmg", "itrdl0", "itrdr0", "itrmt", "psi0", "ksat", "xmair", "iLimb", "iInterPol", "smoothfac"),
    "ElmTr2": ("outserv", "neutConfig", "cgnd_h", "cgnd_l"), "ElmNet": ("frnom",), "StaSwitch": ("on_off",),
    "ElmTerm": ("uknom", "outserv"), "ElmXnet": ("outserv", "usetp", "snss"),
}


def sha256(p_file):
    """Return the SHA-256 of a file."""
    return hashlib.sha256(p_file.read_bytes()).hexdigest()


def full_name(o_item):
    """Return the full object name, or None for a missing object."""
    return None if o_item is None else o_item.GetFullName()


def sanitize(value):
    """Replace the PowerFactory user, the Windows user and network hosts in all stored text."""
    if isinstance(value, dict):
        return {sanitize(k): sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"(\\+)[^\\\s]+\.IntUser", r"\g<1><user>.IntUser", value)
        value = re.sub(r"([\\/]+(?:Users|Studenten)[\\/]+)[^\\/\"\s]+", r"\g<1><user>", value)
        value = re.sub(r"(?<![\\\w:>])(\\\\+)[A-Za-z0-9_.-]+(?=\\+[A-Za-z0-9_$-]+\\)", r"\g<1><host>", value)
    return value


def call(o_item, s_method, *t_args):
    """
    Call a PowerFactory method that returns an error code.

    Inputs:
        - o_item (object), s_method (str), t_args (tuple): Object, method name and arguments.

    Raises:
        RuntimeError: If the method reports an error.
    """
    i_code = getattr(o_item, s_method)(*t_args)
    if i_code not in (0, None):
        raise RuntimeError(f"{o_item.GetClassName()}.{s_method} returned {i_code}")


def verify(value, expected, s_field):
    """
    Compare one read value with the requested value.

    Inputs:
        - value (object), expected (object): Read and requested value. Objects are compared by full name and lists
          value by value.
        - s_field (str): Name used in the error message.

    Raises:
        RuntimeError: If the values differ.
    """
    if isinstance(expected, list):
        if not isinstance(value, (list, tuple)) or len(value) != len(expected):
            raise RuntimeError(f"{s_field}: expected {len(expected)} values, read {value}")
        for i, (f_read, f_want) in enumerate(zip(value, expected)):
            verify(f_read, f_want, f"{s_field}[{i}]")
        return
    if hasattr(expected, "GetFullName"):
        b_equal = full_name(value) == full_name(expected)
    elif isinstance(expected, (int, float)):
        b_equal = isinstance(value, (int, float)) and math.isclose(
            value, expected, rel_tol=F_READBACK_TOLERANCE, abs_tol=1e-9)
    else:
        b_equal = value == expected
    if not b_equal:
        raise RuntimeError(f"{s_field}: expected {expected}, read {value}")


def write(o_item, **d_fields):
    """Write fields, commit them and read them back."""
    for s_field, value in d_fields.items():
        call(o_item, "SetAttribute", s_field, value)
    call(o_item, "WriteChangesToDb")
    for s_field, value in d_fields.items():
        verify(o_item.GetAttribute(s_field), value, s_field)


def write_type(o_type, l_stages):
    """
    Write a transformer type in the order of the PowerMCP creator.

    Inputs:
        - o_type (object): New TypTr2.
        - l_stages (list): Field groups. Every group is committed before the next one starts.

    Notes:
        - table (text): The saturation table is written as a whole while the type is linear, as in the creator.
          FT-58 got conversion errors in another order.
    """
    for d_stage in l_stages:
        if "satcur" in d_stage:
            verify(o_type.GetAttribute("itrmt"), 0, "itrmt before the table")
            write(o_type, **d_stage)
            continue
        for s_field, value in d_stage.items():
            setattr(o_type, s_field, value)
            verify(o_type.GetAttribute(s_field), value, s_field)
        call(o_type, "WriteChangesToDb")
        for s_field, value in d_stage.items():
            verify(o_type.GetAttribute(s_field), value, s_field)


def active_grids(o_app):
    """Return the active grids of the network data folder by full name."""
    s_prefix = full_name(o_app.GetProjectFolder("netdat")) + "\\"
    return {full_name(o): o for o in o_app.GetCalcRelevantObjects("*.ElmNet") or []
            if full_name(o).startswith(s_prefix)}


def context(o_app):
    """Return project, study case, scenario and active grids."""
    return dict(project=full_name(o_app.GetActiveProject()), case=full_name(o_app.GetActiveStudyCase()),
                scenario=full_name(o_app.GetActiveScenario()), grids=sorted(active_grids(o_app)))


def snapshot(o_project, s_case):
    """
    Read the names and selected fields of all project objects.

    Inputs:
        - o_project (object): Active project.
        - s_case (str): Full name of the original study case.

    Outputs:
        - dict: Class and fields by full name.

    Notes:
        - exclusion (text): PowerFactory renames the tab groups of the Graphics Board itself, so they are left out.
    """
    d_objects = {}
    s_board = s_case + "\\Graphics Board.SetDesktop\\"
    for o_item in o_project.GetContents("*", 1) or []:
        s_name, s_class = full_name(o_item), o_item.GetClassName()
        if s_class == "SetTabgroup" and s_name.startswith(s_board):
            continue
        if s_name in d_objects:
            raise RuntimeError("Two project objects have the same name")
        d_objects[s_name] = [s_class, [o_item.GetAttribute(s) if o_item.HasAttribute(s) else None
                                       for s in D_SNAPSHOT_FIELDS.get(s_class, ())]]
    return d_objects


def differences(d_before, d_after):
    """List up to 20 added, removed or changed project objects."""
    return sorted(s for s in d_before.keys() | d_after.keys() if d_before.get(s) != d_after.get(s))[:20]


def messages(o_app, s_kind):
    """Return the warnings or errors of the output window."""
    import powerfactory

    o_output = o_app.GetOutputWindow()
    o_output.Flush()
    return [str(o) for o in o_output.GetContent(getattr(powerfactory.OutputWindow.MessageType, s_kind))]


def emt_step_field(o_inc):
    """
    Find the EMT step size of the initial-conditions command from its descriptions, as in FT-61.

    Outputs:
        - str: Field name.

    Raises:
        RuntimeError: If the field is not unique.
    """
    l_fields = []
    for s_field in dir(o_inc):
        if s_field.startswith("_"):
            continue
        try:
            s_text = str(o_inc.GetAttributeDescription(s_field)).lower()
            if "electromagnetic" in s_text and "step" in s_text and str(o_inc.GetAttributeUnit(s_field)).strip() == "s":
                l_fields.append(s_field)
        except Exception:  # Some listed names are methods without a description.
            continue
    if len(l_fields) != 1:
        raise RuntimeError(f"The EMT step field is not unique: {l_fields}")
    return l_fields[0]


def read_trace(o_result, o_transformer, f_step_s, f_stop_s):
    """
    Read the raw flux and current traces.

    Inputs:
        - o_result (object), o_transformer (object): Result object and transformer.
        - f_step_s (float), f_stop_s (float): Requested step and end time.

    Outputs:
        - list: Rows with the time and the six channels, rounded to ten significant digits.

    Raises:
        RuntimeError: If a channel is missing or the trace is incomplete.
    """
    call(o_result, "Load")
    try:
        l_columns = [-1] + [o_result.FindColumn(o_transformer, s) for s in T_CHANNELS]
        if min(l_columns[1:]) < 0:
            raise RuntimeError("An EMT channel is missing in the result")
        l_trace = []
        for i_row in range(o_result.GetNumberOfRows()):
            l_values = []
            for i_column in l_columns:
                i_code, f_value = o_result.GetValue(i_row, i_column)
                if i_code != 0 or not math.isfinite(f_value):
                    raise RuntimeError("An EMT sample is not readable")
                l_values.append(float(f"{f_value:.10g}"))
            l_trace.append(l_values)
    finally:
        call(o_result, "Release")
    l_time = [l_row[0] for l_row in l_trace]
    if not l_time or l_time[0] > 1e-6 or l_time[-1] < f_stop_s - 1e-6:
        raise RuntimeError("The EMT trace is incomplete")
    if any(not -1e-12 <= b - a <= 1.02 * f_step_s for a, b in zip(l_time, l_time[1:])):
        raise RuntimeError("The EMT trace does not use the requested step")
    return l_trace


def run_row(o_app, d_plan, d_row, d_context, d_before, d_report, b_calculate):
    """
    Build one transformer, record its EMT run and delete all temporary objects.

    Inputs:
        - o_app (object): PowerFactory application.
        - d_plan (dict), d_row (dict): Sealed matrix and one of its rows.
        - d_context (dict), d_before (dict): Original context and project snapshot.
        - d_report (dict): Record that is completed here.
        - b_calculate (bool): False builds and deletes the objects only.

    Raises:
        RuntimeError: If a value is not stored, a command fails or the isolation is lost.
    """
    o_old_case, o_old_scenario = o_app.GetActiveStudyCase(), o_app.GetActiveScenario()
    o_net, o_study, o_equip = (o_app.GetProjectFolder(s) for s in ("netdat", "study", "equip"))
    s_tag = "Table EMT " + uuid4().hex[:8]
    d_type, d_source = d_row["type_fields"], d_row["source"]
    l_roots = []

    def create(o_parent, s_class, s_name, b_root=False):
        """Create an object and remember it if it has to be deleted separately."""
        o_item = o_parent.CreateObject(s_class, s_name)
        if o_item is None:
            raise RuntimeError(f"{s_class} was not created")
        if b_root:
            l_roots.append(o_item)
        return o_item

    def cubicle(o_bus, s_name, i_closed=1):
        """Create a connection with a circuit breaker."""
        o_cubicle = create(o_bus, "StaCubic", s_name)
        write(create(o_cubicle, "StaSwitch", "Switch"), aUsage="cbk", on_off=i_closed)
        return o_cubicle

    def isolated():
        """Require that only the temporary case and grid are active."""
        d_now = context(o_app)
        if (d_now["project"], d_now["case"], d_now["scenario"], d_now["grids"]) != (
                d_context["project"], full_name(o_case), None, [full_name(o_grid)]):
            raise RuntimeError("The temporary case is not isolated")

    def execute(o_command, s_name):
        """Run one calculation inside the temporary case."""
        if not b_calculate:
            raise RuntimeError("The check launch must not calculate")
        isolated()
        d_report["commands"].append(s_name)
        call(o_command, "Execute")

    try:
        l_folders = [o for o in o_equip.GetContents("Transformer Types.IntPrjfolder", 0) or []]
        if len(l_folders) != 1:
            raise RuntimeError("The folder Transformer Types is missing or not unique")
        o_type = create(l_folders[0], "TypTr2", s_tag + " type", True)
        write_type(o_type, d_row["type_write_stages"])
        o_case = create(o_study, "IntCase", s_tag, True)
        call(o_case, "Activate")
        for o_other in active_grids(o_app).values():
            call(o_other, "Deactivate")
        o_grid = create(o_net, "ElmNet", s_tag, True)
        write(o_grid, frnom=d_type["frnom"])
        call(o_grid, "Activate")
        isolated()
        o_hv, o_lv = (create(o_grid, "ElmTerm", s) for s in ("HV", "LV open"))
        write(o_hv, uknom=d_type["utrn_h"], outserv=0)
        write(o_lv, uknom=d_type["utrn_l"], outserv=0)

        o_supply = create(o_grid, "ElmXnet", "Stiff supply")
        verify(str(o_supply.GetAttributeUnit("snss")).strip(), "MVA", "snss unit")
        write(o_supply, bus1=cubicle(o_hv, "Supply"), bustp="SL", usetp=d_source["voltage_pu"], phiini=0., outserv=0,
              snss=d_row["source_snss_mva"], rntxn=d_source["r_pu"] / d_source["x_pu"], x0tx1=1., r0tx0=.1)
        b_inrush = "closing_s" in d_source
        o_transformer = create(o_grid, "ElmTr2", "Transformer")
        d_element = dict(d_row["element_fields"], outserv=0)
        write(o_transformer, typ_id=o_type, bushv=cubicle(o_hv, "Transformer HV", int(not b_inrush)),
              buslv=cubicle(o_lv, "Transformer LV"), **d_element)
        d_report["residual_flux"] = {s: o_transformer.GetAttribute(s) for s in (
            "iResFlux", "PsiresA", "PsiresB", "PsiresC") if o_transformer.HasAttribute(s)}
        if any(d_report["residual_flux"].values()):
            raise RuntimeError("The new transformer has a residual flux")

        o_ldf = create(o_case, "ComLdf", "EMT prefault")
        write(o_ldf, iopt_net=0, iopt_at=0)
        o_events = create(o_case, "IntEvt", "EMT events")
        if b_inrush:
            o_event = create(o_events, "EvtSwitch", "Energisation")
            write(o_event, p_target=o_transformer, time=d_source["closing_s"], i_switch=1)
            d_report["event_fields"] = {s: o_event.GetAttribute(s) for s in ("hrtime", "mtime", "i_allph")
                                        if o_event.HasAttribute(s)}
            for s_field, expected in (("hrtime", 0), ("mtime", 0), ("i_allph", 1)):
                if s_field in d_report["event_fields"]:
                    verify(d_report["event_fields"][s_field], expected, s_field)
        o_result = create(o_case, "ElmRes", "EMT flux and current")
        o_inc, o_sim = create(o_case, "ComInc", "EMT start"), create(o_case, "ComSim", "EMT run")
        write(o_inc, iopt_sim="ins", iopt_net="rst", iopt_show=0, iopt_adapt=0, tstart=0., p_event=o_events,
              p_resvar=o_result)
        s_step = emt_step_field(o_inc)
        write(o_inc, **{s_step: d_plan["step_s"]})
        if "p_ldf" in dir(o_inc):
            write(o_inc, p_ldf=o_ldf)
        elif full_name(o_app.GetFromStudyCase("ComLdf")) != full_name(o_ldf):
            raise RuntimeError("The load-flow command of the EMT start is not unique")
        write(o_sim, tstop=d_plan["stop_s"])

        # The fields are read after all objects exist, directly before the calculation.
        d_report["type_readback"] = {s: o_type.GetAttribute(s) for s in d_type}
        d_report["element_readback"] = {s: o_transformer.GetAttribute(s) for s in d_element}
        for d_read, d_want in ((d_report["type_readback"], d_type), (d_report["element_readback"], d_element)):
            for s_field, expected in d_want.items():
                verify(d_read[s_field], expected, s_field)
        d_report["readback_passed"] = True
        isolated()
        if not b_calculate:
            return

        # The first start makes the EMT channels available, so their units can be checked.
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        for s_channel in T_CHANNELS:
            verify(str(o_transformer.GetAttributeUnit(s_channel)).strip().lower() in ("p.u.", "pu"), True, s_channel)
            i_code = o_result.AddVariable(o_transformer, s_channel)
            if i_code not in (0, None):
                raise RuntimeError(f"Channel {s_channel} was not added")
        o_app.ResetCalculation()
        call(o_result, "Clear")
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        execute(o_sim, "ComSim")
        d_report["trace"] = read_trace(o_result, o_transformer, d_plan["step_s"], d_plan["stop_s"])
    finally:
        l_errors = d_report["cleanup_errors"] = []
        try:
            o_app.ResetCalculation()
            call(o_old_case, "Activate")
            if full_name(o_app.GetActiveScenario()) != full_name(o_old_scenario):
                if o_old_scenario is None:
                    call(o_app.GetActiveScenario(), "Deactivate")
                else:
                    call(o_old_scenario, "Activate")
        except Exception as exc:
            l_errors.append(str(exc))
        # Grid and case go first, because the transformer refers to the type.
        for o_root in reversed(l_roots):
            try:
                call(o_root, "Delete")
            except Exception as exc:
                l_errors.append(str(exc))
        d_report["context_restored"] = context(o_app) == d_context
        d_report["project_differences"] = differences(
            d_before, snapshot(o_app.GetActiveProject(), d_context["case"]))


def run_sealed(s_launch, s_matrix_sha256):
    """
    Check all gates and run one launch once.

    Inputs:
        - s_launch (str): pilot_check, pilot, main_check or main.
        - s_matrix_sha256 (str): Hash of the sealed matrix.

    Outputs:
        - dict: Summary without the traces.

    Raises:
        RuntimeError: If the matrix, approval, project or one-shot marker does not allow the launch.
    """
    p_package = Path(__file__).resolve().parent
    b_calculate = not s_launch.endswith("_check")
    p_matrix = p_package / f"{s_launch.removesuffix('_check')}_sealed.json"
    if s_launch not in T_LAUNCHES or sha256(p_matrix) != s_matrix_sha256:
        raise RuntimeError("Unknown launch or matrix hash mismatch")
    d_plan = json.loads(p_matrix.read_bytes())
    l_rows = d_plan["rows"]
    p_approval = p_package / "approvals" / f"{s_launch}.json"
    if not p_approval.is_file():
        raise RuntimeError(f"The launch {s_launch} has no approval file")
    if json.loads(p_approval.read_bytes()) != dict(launch=s_launch, matrix_sha256=s_matrix_sha256):
        raise RuntimeError("The approval does not match the sealed matrix")
    p_results = p_package / "results" / s_launch
    if p_results.exists():
        raise RuntimeError(f"The launch {s_launch} has already been started")

    import powerfactory

    o_app = powerfactory.GetApplication()
    if o_app is None:
        raise RuntimeError("Run this script inside PowerFactory")
    o_project, o_case = o_app.GetActiveProject(), o_app.GetActiveStudyCase()
    if (o_project is None or o_case is None or o_project.GetAttribute("loc_name") != S_PROJECT_NAME
            or full_name(o_case) != full_name(o_app.GetProjectFolder("study")) + f"\\{S_CASE_NAME}.IntCase"):
        raise RuntimeError(f"Activate project {S_PROJECT_NAME} and study case {S_CASE_NAME} first")
    p_results.mkdir(parents=True)
    s_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    d_context = context(o_app)
    d_before = snapshot(o_project, d_context["case"])
    l_errors = messages(o_app, "Error")
    d_summary = dict(success=False, launch=s_launch, started_utc=s_stamp, matrix_sha256=s_matrix_sha256,
                     runner_sha256=sha256(Path(__file__).resolve()), project_objects=len(d_before),
                     channels=["time_s", *T_CHANNELS], warnings_before=messages(o_app, "Warn"),
                     errors_before=l_errors, rows=[])
    p_rows = p_results / f"{s_launch}_{s_stamp}_rows.ndjson"
    try:
        with p_rows.open("x", encoding="utf-8", newline="\n") as o_file:
            for d_row in l_rows:
                d_report = dict(id=d_row["id"], commands=[])
                f_start = time.perf_counter()
                try:
                    run_row(o_app, d_plan, d_row, d_context, d_before, d_report, b_calculate)
                except Exception:
                    d_report["failure"] = traceback.format_exc()
                l_new = [s for s in messages(o_app, "Error") if s not in l_errors]
                d_report.update(seconds=round(time.perf_counter() - f_start, 2), new_errors=l_new)
                d_report["success"] = bool(
                    d_report.get("readback_passed") and "failure" not in d_report and not l_new
                    and not d_report["cleanup_errors"] and not d_report["project_differences"]
                    and d_report["context_restored"] and (not b_calculate or "trace" in d_report))
                o_file.write(json.dumps(sanitize(d_report), allow_nan=False) + "\n")
                o_file.flush()
                d_summary["rows"].append(dict(id=d_row["id"], success=d_report["success"], seconds=d_report["seconds"]))
                o_app.PrintPlain(f"Saturation table stage 3 {s_launch}: {d_row['id']}, recorded={d_report['success']}")
                if not d_report["success"]:
                    d_summary["stopped_at"] = d_row["id"]
                    break
    except Exception:
        d_summary["failure"] = traceback.format_exc()
    finally:
        d_summary.update(
            rows_sha256=sha256(p_rows), context_restored=context(o_app) == d_context,
            project_differences=differences(d_before, snapshot(o_app.GetActiveProject(), d_context["case"])),
            warnings_after=messages(o_app, "Warn"), errors_after=messages(o_app, "Error"))
        d_summary["success"] = (
            "failure" not in d_summary and len(d_summary["rows"]) == len(l_rows)
            and all(d["success"] for d in d_summary["rows"]) and d_summary["context_restored"]
            and not d_summary["project_differences"])
        with (p_results / f"{s_launch}_{s_stamp}_summary.json").open("x", encoding="utf-8", newline="\n") as o_file:
            json.dump(sanitize(d_summary), o_file, indent=1, allow_nan=False)
            o_file.write("\n")
        o_app.PrintPlain(f"Saturation table stage 3 {s_launch} finished, success={d_summary['success']}, "
                         f"rows={len(d_summary['rows'])} of {len(l_rows)}")
    return d_summary
