"""Record the approved EMT runs with saturation under load and during a cleared earth fault.

The runner builds every network in its own temporary study case and grid, reads all fields back, stores the raw
instantaneous values and deletes the temporary objects. It does not judge the saturation, which is scored offline. The
launch "check" builds and deletes all objects without a calculation and needs no EMT licence. The transformer part
follows the runner of FT-67, and line, load and fault follow the runner of FT-66.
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


T_LAUNCHES = ("check", "main")
S_PROJECT_NAME = "test"
S_CASE_NAME = "Case 1"
# Channel, role of the object, unit and variable.
T_CHANNELS = (
    ("flux_a", "transformer", "p.u.", "s:psim_a"), ("magnetising_a", "transformer", "p.u.", "s:im_a"),
    ("flux_b", "transformer", "p.u.", "s:psim_b"), ("magnetising_b", "transformer", "p.u.", "s:im_b"),
    ("flux_c", "transformer", "p.u.", "s:psim_c"), ("magnetising_c", "transformer", "p.u.", "s:im_c"),
    ("hv_voltage_a_kv", "fault_bus", "kV", "m:U:A"), ("hv_voltage_b_kv", "fault_bus", "kV", "m:U:B"),
    ("hv_voltage_c_kv", "fault_bus", "kV", "m:U:C"), ("hv_current_a_ka", "transformer", "kA", "m:I:bushv:A"),
    ("hv_current_b_ka", "transformer", "kA", "m:I:bushv:B"), ("hv_current_c_ka", "transformer", "kA", "m:I:bushv:C"),
    ("fault_ka", "fault_bus", "kA", "m:Ishc:A"),
)
F_READBACK_TOLERANCE = 1e-6
# Fields that the project comparison reads in addition to the object names.
D_SNAPSHOT_FIELDS = {
    "TypTr2": ("strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag", "r1pu", "x1pu", "r0pu", "x0pu",
               "pfe", "curmg", "itrdl0", "itrdr0", "itrmt", "psi0", "ksat", "xmair", "iLimb", "iInterPol", "smoothfac"),
    "ElmTr2": ("outserv", "neutConfig", "cgnd_h", "cgnd_l"), "ElmNet": ("frnom",), "StaSwitch": ("on_off",),
    "ElmTerm": ("uknom", "outserv"), "ElmXnet": ("outserv", "usetp", "snss"),
    "ElmLne": ("outserv", "dline"), "ElmLod": ("outserv", "plini", "qlini"),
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


def find_channels(o_result, d_objects):
    """
    Add all channels to the result object.

    Inputs:
        - o_result (object), d_objects (dict): Result object of the run and role to PowerFactory object.

    Raises:
        RuntimeError: If a channel does not exist with the right unit. The message names all of them.

    Notes:
        - time (text): The names exist only after the initial conditions of an EMT run.
    """
    l_missing = []
    for s_channel, s_role, s_unit, s_name in T_CHANNELS:
        try:
            s_found = str(d_objects[s_role].GetAttributeUnit(s_name)).strip()
            s_found = {"pu": "p.u."}.get(s_found.lower(), s_found)
        except Exception as exc:
            s_found = str(exc)
        if s_found != s_unit:
            l_missing.append(f"{s_channel} ({s_name}={s_found})")
        elif o_result.AddVariable(d_objects[s_role], s_name) not in (0, None):
            l_missing.append(f"{s_channel} ({s_name} not added)")
    if l_missing:
        raise RuntimeError("Channel not found: " + "; ".join(l_missing))


def read_trace(o_result, d_objects, f_step_s, f_stop_s):
    """
    Read the raw instantaneous values.

    Inputs:
        - o_result (object), d_objects (dict): Result object and role to PowerFactory object.
        - f_step_s (float), f_stop_s (float): Requested step and end time.

    Outputs:
        - list: Rows with the time in s and all channels, rounded to nine significant digits.

    Raises:
        RuntimeError: If a channel is missing or the trace is incomplete.
    """
    call(o_result, "Load")
    try:
        l_columns = [-1] + [o_result.FindColumn(d_objects[s_role], s_name) for _, s_role, _, s_name in T_CHANNELS]
        if min(l_columns[1:]) < 0:
            raise RuntimeError("An EMT channel is missing in the result")
        l_trace = []
        for i_row in range(o_result.GetNumberOfRows()):
            l_values = []
            for i_column in l_columns:
                i_code, f_value = o_result.GetValue(i_row, i_column)
                if i_code != 0 or not math.isfinite(f_value):
                    raise RuntimeError("An EMT sample is not readable")
                l_values.append(float(f"{f_value:.9g}"))
            l_trace.append(l_values)
    finally:
        call(o_result, "Release")
    l_time = [l_row[0] for l_row in l_trace]
    if not l_time or l_time[0] > 1e-6 or l_time[-1] < f_stop_s - 1e-6:
        raise RuntimeError("The EMT trace is incomplete")
    if any(not -1e-12 <= b - a <= 1.02 * f_step_s for a, b in zip(l_time, l_time[1:])):
        raise RuntimeError("The EMT trace does not use the requested step")
    return l_trace


def check_clearing(l_trace, f_clear_s):
    """
    Require that the fault current continues after the clearing command.

    Inputs:
        - l_trace (list), f_clear_s (float): Trace and time of the clearing command.

    Raises:
        RuntimeError: If the current is zero 0.5 ms after the command, so the option means "immediately".

    Notes:
        - reason (text): PowerFactory gives no text for the numbers of i_clearShc. In all runs of the matrix the zero
          of the current is more than 3 ms after the command.
    """
    f_peak = max(abs(l_row[-1]) for l_row in l_trace)
    f_left = max(abs(l_row[-1]) for l_row in l_trace if f_clear_s + 4e-4 <= l_row[0] <= f_clear_s + 6e-4)
    if not f_peak or f_left < 1e-3 * f_peak:
        raise RuntimeError("The fault current does not wait for its zero, i_clearShc has the other meaning")


def run_row(o_app, d_plan, d_row, d_context, d_before, d_report, b_calculate):
    """
    Build one network, record its EMT run and delete all temporary objects.

    Inputs:
        - o_app (object): PowerFactory application.
        - d_plan (dict), d_row (dict): Sealed matrix and one of its rows. The dictionary "fields" holds the values of
          all elements except the transformer type.
        - d_context (dict), d_before (dict): Original context and project snapshot.
        - d_report (dict): Record that is completed here.
        - b_calculate (bool): False builds and deletes the objects only.

    Raises:
        RuntimeError: If a value is not stored, a command fails or the isolation is lost.
    """
    o_old_case, o_old_scenario = o_app.GetActiveStudyCase(), o_app.GetActiveScenario()
    o_net, o_study, o_equip = (o_app.GetProjectFolder(s) for s in ("netdat", "study", "equip"))
    s_tag = "Load fault " + uuid4().hex[:8]
    d_type, d_sealed = d_row["type_fields"], d_row["fields"]
    l_roots, l_written = [], []

    def create(o_parent, s_class, s_name, b_root=False):
        """Create an object and remember it if it has to be deleted separately."""
        o_item = o_parent.CreateObject(s_class, s_name)
        if o_item is None:
            raise RuntimeError(f"{s_class} was not created")
        if b_root:
            l_roots.append(o_item)
        return o_item

    def cubicle(o_bus, s_name):
        """Create a connection with a closed circuit breaker."""
        o_cubicle = create(o_bus, "StaCubic", s_name)
        write(create(o_cubicle, "StaSwitch", "Switch"), aUsage="cbk", on_off=1)
        return o_cubicle

    def store(s_record, o_item):
        """Write the sealed fields of one object, which are read again before the calculation."""
        write(o_item, **d_sealed[s_record])
        l_written.append((s_record, o_item, d_sealed[s_record]))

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
        # The types come first, so they are deleted last.
        o_type = create(l_folders[0], "TypTr2", s_tag + " type", True)
        write_type(o_type, d_row["type_write_stages"])
        l_written.append(("type", o_type, d_type))
        o_line_type = create(o_equip, "TypLne", s_tag + " line type", True)
        store("line_type", o_line_type)
        o_load_type = create(o_equip, "TypLod", s_tag + " load type", True)
        store("load_type", o_load_type)
        for s_field in ("cP", "cQ"):
            # PowerFactory calculates the share with constant impedance from the other two shares.
            verify(o_load_type.GetAttribute(s_field), 1., "load type " + s_field)
        o_case = create(o_study, "IntCase", s_tag, True)
        call(o_case, "Activate")
        for o_other in active_grids(o_app).values():
            call(o_other, "Deactivate")
        o_grid = create(o_net, "ElmNet", s_tag, True)
        write(o_grid, frnom=d_type["frnom"])
        call(o_grid, "Activate")
        isolated()
        o_source_bus, o_hv, o_lv = (create(o_grid, "ElmTerm", s) for s in ("Supply", "HV", "LV"))
        for o_bus, s_field in ((o_source_bus, "utrn_h"), (o_hv, "utrn_h"), (o_lv, "utrn_l")):
            write(o_bus, uknom=d_type[s_field], outserv=0)

        o_supply = create(o_grid, "ElmXnet", "Stiff supply")
        verify(str(o_supply.GetAttributeUnit("snss")).strip(), "MVA", "snss unit")
        write(o_supply, bus1=cubicle(o_source_bus, "Supply"))
        store("supply", o_supply)
        o_line = create(o_grid, "ElmLne", "Line")
        write(o_line, typ_id=o_line_type, bus1=cubicle(o_source_bus, "Line"), bus2=cubicle(o_hv, "Line"))
        store("line", o_line)
        o_transformer = create(o_grid, "ElmTr2", "Transformer")
        write(o_transformer, typ_id=o_type, bushv=cubicle(o_hv, "Transformer HV"),
              buslv=cubicle(o_lv, "Transformer LV"))
        store("element", o_transformer)
        d_report["residual_flux"] = {s: o_transformer.GetAttribute(s) for s in (
            "iResFlux", "PsiresA", "PsiresB", "PsiresC") if o_transformer.HasAttribute(s)}
        if any(d_report["residual_flux"].values()):
            raise RuntimeError("The new transformer has a residual flux")
        o_load = create(o_grid, "ElmLod", "Load")
        write(o_load, outserv=1, bus1=cubicle(o_lv, "Load"), typ_id=o_load_type)
        store("load", o_load)

        o_events = create(o_case, "IntEvt", "EMT events")
        d_report["events"] = {}
        for s_record, s_name in (("fault", "Earth fault"), ("clearing", "Clear earth fault")):
            o_event = create(o_events, "EvtShc", s_name)
            i_default = o_event.GetAttribute("i_clearShc")
            write(o_event, p_target=o_hv)
            store(s_record, o_event)
            d_report["events"][s_record] = {
                s: dict(value=o_event.GetAttribute(s), text=str(o_event.GetAttributeDescription(s)))
                for s in ("time", "hrtime", "mtime", "i_shc", "i_pspgf", "i_clearShc", "ZfaultInp", "R_f", "X_f",
                          "outserv") if o_event.HasAttribute(s)} | dict(i_clearShc_default=i_default)
        o_result = create(o_case, "ElmRes", "EMT load and fault")
        o_inc, o_sim = create(o_case, "ComInc", "EMT start"), create(o_case, "ComSim", "EMT run")
        write(o_inc, iopt_sim="ins", iopt_net="rst", iopt_show=0, iopt_adapt=0, tstart=0., p_event=o_events,
              p_resvar=o_result)
        s_step = emt_step_field(o_inc)
        write(o_inc, **{s_step: d_plan["step_s"]})
        write(o_sim, tstop=d_plan["stop_s"])
        # PowerFactory can add its own load-flow command to a new case. This call returns the one that PowerFactory
        # uses and creates it if there is none, so the case has to hold exactly this one.
        o_ldf = o_app.GetFromStudyCase("ComLdf")
        store("load_flow", o_ldf)
        l_ldf = [full_name(o) for o in o_case.GetContents("*.ComLdf", 1) or []]
        if l_ldf != [full_name(o_ldf)]:
            raise RuntimeError(f"The case must hold one load-flow command, found {len(l_ldf)}")

        # The fields are read after all objects exist, directly before the calculation.
        d_report["readback"] = {}
        for s_record, o_item, d_fields in l_written:
            d_read = d_report["readback"][s_record] = {s: o_item.GetAttribute(s) for s in d_fields}
            for s_field, expected in d_fields.items():
                verify(d_read[s_field], expected, f"{s_record} {s_field}")
        d_report["readback_passed"] = True
        isolated()
        if not b_calculate:
            return

        # The first start makes the EMT channels available, so their units can be checked.
        d_objects = dict(transformer=o_transformer, fault_bus=o_hv)
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        find_channels(o_result, d_objects)
        o_app.ResetCalculation()
        call(o_result, "Clear")
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        execute(o_sim, "ComSim")
        d_report["trace"] = read_trace(o_result, d_objects, d_plan["step_s"], d_plan["stop_s"])
        check_clearing(d_report["trace"], d_sealed["clearing"]["time"])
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
        # Grid and case go first, because their elements refer to the types.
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
        - s_launch (str): check or main.
        - s_matrix_sha256 (str): Hash of the sealed matrix.

    Outputs:
        - dict: Summary without the traces.

    Raises:
        RuntimeError: If the matrix, approval, project or one-shot marker does not allow the launch.
    """
    p_package = Path(__file__).resolve().parent
    b_calculate = s_launch != "check"
    p_matrix = p_package / "load_fault_sealed.json"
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
                     channels=["time_s", *(t[0] for t in T_CHANNELS)], warnings_before=messages(o_app, "Warn"),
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
                o_app.PrintPlain(f"Load and fault {s_launch}: {d_row['id']}, recorded={d_report['success']}")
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
        o_app.PrintPlain(f"Load and fault {s_launch} finished, success={d_summary['success']}, "
                         f"rows={len(d_summary['rows'])} of {len(l_rows)}")
    return d_summary
