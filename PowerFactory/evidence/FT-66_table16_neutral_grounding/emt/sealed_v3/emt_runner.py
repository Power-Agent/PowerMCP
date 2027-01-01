"""Record the approved EMT runs of the Table 16 grounding in the interactive PowerFactory session.

The runner builds every test network in its own temporary study case and grid, reads all fields back, stores the raw
instantaneous values and deletes the temporary objects. It writes the same values in the same order as the PowerMCP
creator and does not need PowerMCP. It does not judge the results, which are scored offline. The launch "check" builds
and deletes all objects without a calculation and needs no EMT licence. The gates follow the runner of PR #183.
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
F_READBACK_TOLERANCE = 1e-6
# Channel, role of the object, unit and possible names with their factor. The first name that exists is used.
T_CHANNELS = (
    ("grounding_ka", "neutral_earthing_element", "kA", (("m:I0x3:bus1", 1.), ("m:I0:bus1", 3.))),
    ("resistor_ka", "resistor", "kA", (("m:I:bus1:N", 1.), ("m:I:bus1:A", 1.), ("m:I0x3:bus1", 1.))),
    ("coil_ka", "coil", "kA", (("m:I:bus1:N", 1.), ("m:I:bus1:A", 1.), ("m:I0x3:bus1", 1.))),
    ("neutral_kv", "neutral_terminal", "kV", (("m:Un", 1.), ("m:U:N", 1.))),
    ("voltage_a_kv", "fault_bus", "kV", (("m:U:A", 1.),)),
    ("voltage_b_kv", "fault_bus", "kV", (("m:U:B", 1.),)),
    ("voltage_c_kv", "fault_bus", "kV", (("m:U:C", 1.),)),
    ("fault_ka", "fault_bus", "kA", (("m:Ishc:A", 1.),)),
)
# Fields that the project comparison reads in addition to the object names.
D_SNAPSHOT_FIELDS = {
    "TypTr2": ("strn", "frnom", "utrn_h", "utrn_l", "tr2cn_h", "tr2cn_l", "nt2ag", "r1pu", "x1pu", "r0pu", "x0pu",
               "pfe", "curmg", "itrdl0", "itrdr0", "itrmt", "psi0", "ksat", "xmair", "iLimb"),
    "ElmTr2": ("outserv", "neutConfig", "cgnd_h", "cgnd_l"), "ElmNet": ("frnom",), "StaSwitch": ("on_off",),
    "ElmTerm": ("uknom", "outserv", "phtech"), "ElmXnet": ("outserv", "usetp", "snss"),
    "ElmNec": ("outserv", "iintgnd", "cgnd"), "ElmVac": ("outserv", "R1", "X1"), "ElmLne": ("outserv", "dline"),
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
        - value (object), expected (object): Read and requested value. Objects are compared by full name.
        - s_field (str): Name used in the error message.

    Raises:
        RuntimeError: If the values differ.
    """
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
    """
    for d_stage in l_stages:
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
        - o_result (object): Result object of the run.
        - d_objects (dict): Role to PowerFactory object. The coil exists only for the resonant grounding.

    Outputs:
        - list: Channel, object, variable and factor.

    Raises:
        RuntimeError: If no name of a channel exists with the right unit.

    Notes:
        - time (text): The names exist only after the initial conditions of an EMT run.
    """
    l_channels, l_missing = [], []
    for s_channel, s_role, s_unit, t_names in T_CHANNELS:
        if s_role not in d_objects:
            continue
        o_item, l_read = d_objects[s_role], []
        for s_name, f_factor in t_names:
            try:
                s_found = str(o_item.GetAttributeUnit(s_name)).strip() if o_item.HasAttribute(s_name) else None
            except Exception as exc:
                s_found = str(exc)
            if s_found == s_unit:
                i_code = o_result.AddVariable(o_item, s_name)
                if i_code in (0, None):
                    l_channels.append((s_channel, o_item, s_name, f_factor))
                    break
                s_found = f"not added, code {i_code}"
            l_read.append(f"{s_name}={s_found}")
        else:
            l_missing.append(f"{s_channel} ({', '.join(l_read)})")
    if l_missing:
        raise RuntimeError("Channel not found: " + "; ".join(l_missing))
    return l_channels


def read_trace(o_result, l_channels, f_stop_s):
    """
    Read the raw instantaneous values.

    Inputs:
        - o_result (object): Result object of the run.
        - l_channels (list): Result of find_channels.
        - f_stop_s (float): Requested end time.

    Outputs:
        - list: Rows with the time in s and all channels, rounded to eight significant digits.

    Raises:
        RuntimeError: If a channel is missing or the trace is incomplete.
    """
    call(o_result, "Load")
    try:
        l_columns = [(-1, 1.)] + [(o_result.FindColumn(o_item, s_name), f_factor)
                                  for _, o_item, s_name, f_factor in l_channels]
        if min(i_column for i_column, _ in l_columns[1:]) < 0:
            raise RuntimeError("An EMT channel is missing in the result")
        l_trace = []
        for i_row in range(o_result.GetNumberOfRows()):
            l_values = []
            for i_column, f_factor in l_columns:
                i_code, f_value = o_result.GetValue(i_row, i_column)
                if i_code != 0 or not math.isfinite(f_value):
                    raise RuntimeError("An EMT sample is not readable")
                l_values.append(float(f"{f_factor * f_value:.8g}"))
            l_trace.append(l_values)
    finally:
        call(o_result, "Release")
    if not l_trace or l_trace[0][0] > 1e-6 or l_trace[-1][0] < f_stop_s - 1e-6:
        raise RuntimeError("The EMT trace is incomplete")
    return l_trace


def run_row(o_app, d_plan, d_row, d_context, d_before, d_report, b_calculate):
    """
    Build one test network, record its EMT run and delete all temporary objects.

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
    s_tag = "NG3 " + uuid4().hex[:8]
    d_type, d_line = d_row["type_fields"], d_row["line"]
    f_mva, f_hz, f_kv = d_type["strn"], d_type["frnom"], d_row["voltage_kv"]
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

    def store(s_record, o_item, **d_fields):
        """Write fields that are read again before the calculation."""
        write(o_item, **d_fields)
        l_written.append((s_record, o_item, d_fields))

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
        l_written.append(("transformer_type", o_type, d_type))
        o_line_type = create(o_equip, "TypLne", s_tag + " line type", True)
        store("line_type", o_line_type, uline=f_kv, sline=1., frnom=f_hz, rline=d_line["r1"], xline=d_line["x1"],
              cline=d_line["c1"] / 1000, rline0=d_line["r0"], xline0=d_line["x0"], cline0=d_line["c0"] / 1000)
        o_load_type = create(o_equip, "TypLod", s_tag + " load type", True)
        o_case = create(o_study, "IntCase", s_tag, True)
        call(o_case, "Activate")
        for o_other in active_grids(o_app).values():
            call(o_other, "Deactivate")
        o_grid = create(o_net, "ElmNet", s_tag, True)
        write(o_grid, frnom=f_hz)
        call(o_grid, "Activate")
        isolated()
        d_kv = dict(HV=d_type["utrn_h"], LV=d_type["utrn_l"])
        d_buses = {s: create(o_grid, "ElmTerm", s) for s in ("HV", "LV")}
        for s, o_bus in d_buses.items():
            write(o_bus, uknom=d_kv[s], outserv=0)
        o_feed_bus, o_fault_bus = d_buses[d_row["feed"]], d_buses[d_row["receiving"]]

        o_supply = create(o_grid, "ElmXnet", "Stiff supply")
        verify(str(o_supply.GetAttributeUnit("snss")).strip(), "MVA", "snss unit")
        write(o_supply, bus1=cubicle(o_feed_bus, "Supply"))
        store("supply", o_supply, bustp="SL", usetp=1., phiini=0., outserv=0, snss=d_row["source_ratio"] * f_mva,
              rntxn=d_row["source_r_x"], x0tx1=1., r0tx0=.1)
        o_transformer = create(o_grid, "ElmTr2", "Transformer")
        write(o_transformer, typ_id=o_type, bushv=cubicle(d_buses["HV"], "Transformer HV"),
              buslv=cubicle(d_buses["LV"], "Transformer LV"))
        store("transformer", o_transformer, **dict(d_row["element_fields"], outserv=0))

        o_far_end = create(o_grid, "ElmTerm", "Open end")
        write(o_far_end, uknom=f_kv, outserv=0)
        o_line = create(o_grid, "ElmLne", "Test line")
        write(o_line, typ_id=o_line_type, bus1=cubicle(o_fault_bus, "Line"), bus2=cubicle(o_far_end, "Line"))
        # i_dist = 0 is the lumped PI model that the reference uses.
        store("line", o_line, dline=d_line["length_km"], outserv=0, i_dist=0)

        o_load = create(o_grid, "ElmLod", "Load")
        write(o_load, outserv=1, bus1=cubicle(o_fault_bus, "Load"), typ_id=o_load_type)
        # Delta load with constant resistance, so it has no path to earth.
        store("load_type", o_load_type, phtech=0, loddy=0, aP=0., bP=0., aQ=0., bQ=0., kpu=2., kqu=2.)
        for s_field in ("cP", "cQ"):
            verify(o_load_type.GetAttribute(s_field), 1., "load type " + s_field)
        store("load", o_load, mode_inp="PQ", plini=d_row["load_p_pu"] * f_mva, qlini=0., scale0=1., i_sym=0)
        write(o_load, outserv=0)

        # Same order as the creator. The earthing element comes last and all elements are switched on together.
        d_objects = dict(fault_bus=o_fault_bus)
        for d_element in d_row["grounding_elements"]:
            s_role, d_fields = d_element["role"], dict(d_element["fields"])
            o_item = d_objects[s_role] = create(o_grid, d_element["class_name"], s_role.replace("_", " ").capitalize())
            if s_role != "neutral_terminal":
                o_neutral = d_objects["neutral_terminal"]
                d_buses_to = (dict(bus1=cubicle(o_fault_bus, "Grounding"), bus1n=cubicle(o_neutral, "Grounding"))
                              if s_role == "neutral_earthing_element"
                              else dict(bus1=cubicle(o_neutral, s_role.capitalize())))
                # All fields are set before the first commit. The other sealed fields are defaults that are only read.
                write(o_item, outserv=1,
                      **{s: d_fields[s] for s in ("Unom", "Curn", "nphase", "usetp", "iintgnd") if s in d_fields},
                      **d_buses_to, **{s: d_fields[s] for s in ("R1", "X1") if s in d_fields})
                l_written.append((s_role, o_item, d_fields))
            else:
                store(s_role, o_item, **d_fields)
        for s_role, o_item in d_objects.items():
            if s_role not in ("fault_bus", "neutral_terminal"):
                write(o_item, outserv=0)

        o_events = create(o_case, "IntEvt", "EMT events")
        o_event = create(o_events, "EvtShc", "Earth fault")
        # Code 2 is the single-phase short circuit to earth and phase code 0 is phase A.
        write(o_event, p_target=o_fault_bus)
        store("event", o_event, time=d_row["fault_s"], i_shc=2, i_pspgf=0, R_f=0., X_f=0.)
        d_report["event"] = {
            s: dict(value=o_event.GetAttribute(s), text=str(o_event.GetAttributeDescription(s)))
            for s in ("time", "hrtime", "mtime", "i_shc", "i_pspgf", "ZfaultInp", "R_f", "X_f", "outserv")
            if o_event.HasAttribute(s)}
        for s_field in ("hrtime", "mtime", "outserv"):
            if s_field in d_report["event"]:
                verify(d_report["event"][s_field]["value"], 0, s_field)
        o_result = create(o_case, "ElmRes", "EMT grounding")
        o_inc, o_sim = create(o_case, "ComInc", "EMT start"), create(o_case, "ComSim", "EMT run")
        write(o_inc, iopt_sim="ins", iopt_net="rst", iopt_show=0, iopt_adapt=0, tstart=0., p_event=o_events,
              p_resvar=o_result)
        s_step = emt_step_field(o_inc)
        write(o_inc, **{s_step: d_plan["step_s"]})
        write(o_sim, tstop=d_plan["stop_s"])
        # PowerFactory can add its own load-flow command to a new case. This call returns the one that PowerFactory
        # uses and creates it if there is none, so the case has to hold exactly this one.
        o_ldf = o_app.GetFromStudyCase("ComLdf")
        # iopt_pq considers the voltage dependency. Without it the EMT run sizes the load at the actual voltage and not
        # at the nominal voltage of the reference. The error limits are the ones of stage 2.
        store("load_flow", o_ldf, iopt_net=1, iopt_at=0, iopt_pq=1, errlf=.0001, allowedBusErrMv=.0001,
              allowedBusErrLv=.0001)
        l_ldf = [full_name(o) for o in o_case.GetContents("*.ComLdf", 1) or []]
        d_report["load_flow_commands"] = [s.rsplit("\\", 1)[-1] for s in l_ldf]
        if l_ldf != [full_name(o_ldf)]:
            raise RuntimeError(f"The case must hold one load-flow command, found {d_report['load_flow_commands']}")

        # The fields are read after all objects exist, directly before the calculation.
        d_report["readback"] = {}
        for s_record, o_item, d_fields in l_written:
            d_read = d_report["readback"][s_record] = {s: o_item.GetAttribute(s) for s in d_fields}
            for s_field, expected in d_fields.items():
                verify(d_read[s_field], expected, f"{s_record} {s_field}")
        for s_role, o_item in d_objects.items():
            if s_role not in ("fault_bus", "neutral_terminal"):
                verify(o_item.GetAttribute("outserv"), 0, s_role + " outserv")
                verify(o_item.GetAttribute("bus1").GetParent(),
                       o_fault_bus if s_role == "neutral_earthing_element" else d_objects["neutral_terminal"],
                       s_role + " bus1")
        verify(d_objects["neutral_earthing_element"].GetAttribute("bus1n").GetParent(), d_objects["neutral_terminal"],
               "neutral_earthing_element bus1n")
        d_report["readback_passed"] = True
        isolated()
        if not b_calculate:
            return

        # The first start makes the EMT channels available, so their units can be checked.
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        l_channels = find_channels(o_result, d_objects)
        d_report["channels"] = [dict(channel=s_channel, variable=s_name, factor=f_factor)
                                for s_channel, _, s_name, f_factor in l_channels]
        o_app.ResetCalculation()
        call(o_result, "Clear")
        execute(o_ldf, "ComLdf")
        execute(o_inc, "ComInc")
        execute(o_sim, "ComSim")
        d_report["trace"] = read_trace(o_result, l_channels, d_plan["stop_s"])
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
    p_matrix = p_package / "stage3_sealed.json"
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
                     warnings_before=messages(o_app, "Warn"),
                     errors_before=l_errors, rows=[])
    p_rows = p_results / f"{s_launch}_{s_stamp}_rows.ndjson"
    try:
        with p_rows.open("x", encoding="utf-8", newline="\n") as o_file:
            for d_row in l_rows:
                d_report = dict(id=d_row["id"], commands=[])
                f_start = time.perf_counter()
                try:
                    run_row(o_app, d_plan, d_row, d_context, d_before, d_report, s_launch != "check")
                except Exception:
                    d_report["failure"] = traceback.format_exc()
                l_new = [s for s in messages(o_app, "Error") if s not in l_errors]
                d_report.update(seconds=round(time.perf_counter() - f_start, 2), new_errors=l_new)
                d_report["success"] = bool(
                    d_report.get("readback_passed") and "failure" not in d_report and not l_new
                    and not d_report["cleanup_errors"] and not d_report["project_differences"]
                    and d_report["context_restored"] and (s_launch == "check" or "trace" in d_report))
                o_file.write(json.dumps(sanitize(d_report), allow_nan=False) + "\n")
                o_file.flush()
                d_summary["rows"].append(dict(id=d_row["id"], success=d_report["success"], seconds=d_report["seconds"]))
                o_app.PrintPlain(f"Grounding stage 3 {s_launch}: {d_row['id']}, recorded={d_report['success']}")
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
        o_app.PrintPlain(f"Grounding stage 3 {s_launch} finished, success={d_summary['success']}, "
                         f"rows={len(d_summary['rows'])} of {len(l_rows)}")
    return d_summary
