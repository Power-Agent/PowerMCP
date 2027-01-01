"""Native runner for the separately approved, sealed stage 2 launch of the Table 16 grounding.

It follows the FT-65 runner of PR #183. New are the grounding creator, the test line that supplies the earth fault
current, a healthy three-phase load flow and the zero-sequence impedance measured at the fault bus. The hash, Git,
approval, one-shot, isolation, inventory and cleanup gates are the same.
"""

import cmath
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


S_CREATOR_COMMIT = "ab1648a3ca8613dc6700a69a288185333fcc354d"
I_CASES = 48
S_GATE_POLICY = ("Pass/fail inventory comparison excludes only SetTabgroup objects whose parent is "
                 "<original study case>\\Graphics Board.SetDesktop; excluded entries are recorded.")
# Fields that the inventory compares in addition to the ones of the FT-60 helper.
D_EXTRA_FIELDS = {
    "ElmNec": ("bus1", "bus1n", "outserv", "iintgnd", "cgnd"), "ElmVac": ("bus1", "outserv", "R1", "X1"),
    "ElmLne": ("typ_id", "bus1", "bus2", "dline", "outserv"),
    "TypLne": ("uline", "frnom", "rline", "xline", "cline", "rline0", "xline0", "cline0"),
}
# Values that are recorded if PowerFactory offers them. No pass or fail depends on them.
D_DIAGNOSTICS = {
    "fault_bus": ("m:R0", "m:X0", "m:R1", "m:X1", "m:U0", "m:phiu0", "m:I0x3"),
    "neutral_terminal": ("m:u:N", "m:U:N", "m:phiu:N", "m:un", "m:Un"),
    "neutral_earthing_element": ("m:I0x3:bus1", "m:phii0:bus1", "m:phiu0i0:bus1", "m:I:bus1n", "cpeter"),
    "resistor": ("m:Ikss:bus1:N", "m:phii:bus1:N", "Irze"),
    "coil": ("m:Ikss:bus1:N", "m:phii:bus1:N", "Ilze"),
    "line": ("Ice", "m:I0:bus1"),
}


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


def limit(s_field, f_value, d_tolerances):
    """
    Return the sealed limit of one compared field.

    Inputs:
        - s_field (str): Field name. The suffix gives the quantity.
        - f_value (float): Predicted value.
        - d_tolerances (dict): Sealed limits.

    Outputs:
        - float: Largest accepted absolute error.
    """
    if s_field.endswith("_pu"):
        return d_tolerances["voltage_abs_pu"]
    s_kind, s_absolute = (("impedance", "impedance_abs_ohm") if s_field.endswith("_ohm") else
                          ("current", "current_abs_ka") if s_field.endswith("_ka") else ("power", "power_abs_mva"))
    return max(d_tolerances[s_absolute], d_tolerances[s_kind + "_relative"] * abs(f_value))


def failed_fields(d_actual, d_expected, d_tolerances):
    """Return the names of all fields outside their limit. An empty list means that every field passed."""
    return [s_field for s_field, f_value in d_expected.items()
            if not abs(d_actual[s_field] - f_value) <= limit(s_field, f_value, d_tolerances)]


def phasor(o_bus, s_magnitude, s_angle, s_phase, s_unit):
    """
    Read one phase quantity of a bus.

    Inputs:
        - o_bus (object), s_phase (str): Bus and phase letter.
        - s_magnitude (str), s_angle (str): Names of the magnitude and of its angle in degrees.
        - s_unit (str): Expected unit of the magnitude.

    Outputs:
        - complex: Phasor. A zero magnitude, as at a bolted fault, has no meaningful angle and gives zero.

    Raises:
        RuntimeError: If the unit differs or a value is not finite.
    """
    f_magnitude = read(o_bus, f"{s_magnitude}:{s_phase}", s_unit)
    if f_magnitude == 0:
        return 0j
    f_degrees = o_bus.GetAttribute(f"{s_angle}:{s_phase}")
    if not math.isfinite(f_degrees):
        raise RuntimeError(f"Nonfinite {s_angle}:{s_phase}")
    return cmath.rect(f_magnitude, math.radians(f_degrees))


def phase_voltages(o_bus):
    """Return the three phase voltages of a bus in per unit."""
    return [phasor(o_bus, "m:u", "m:phiu", s_phase, "p.u.") for s_phase in "ABC"]


def diagnostics(d_objects):
    """
    Read optional values.

    Inputs:
        - d_objects (dict): Role to PowerFactory object.

    Outputs:
        - dict: Role to the values that exist. Missing names are left out without a PowerFactory error.
    """
    d_found = {}
    for s_role, o_element in d_objects.items():
        for s_field in D_DIAGNOSTICS.get(s_role, ()):
            if o_element is not None and o_element.HasAttribute(s_field):
                value = o_element.GetAttribute(s_field)
                b_finite = isinstance(value, (int, float)) and math.isfinite(value)
                d_found.setdefault(s_role, {})[s_field] = value if b_finite else repr(value)
    return d_found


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


def execute_case(o_app, o_project, d_context, s_inventory, d_row, d_plan, d_report):
    """
    Build one test network, compare it with the sealed prediction and remove it again.

    Inputs:
        - o_app (object), o_project (object): Application and approved project.
        - d_context (dict), s_inventory (str): Context and inventory hash before the launch.
        - d_row (dict), d_plan (dict): Sealed case and matrix.
        - d_report (dict): Filled with measured values and the cleanup result.

    Raises:
        RuntimeError: If a readback, an isolation gate or a PowerFactory call fails.
    """
    o_network, o_study, o_equipment = (o_app.GetProjectFolder(s) for s in ("netdat", "study", "equip"))
    o_old_case, o_old_scenario = o_app.GetActiveStudyCase(), o_app.GetActiveScenario()
    if active_context(o_app, o_network) != d_context:
        raise RuntimeError("Original study context changed before opening the case")
    o_type_folder = helper.parent_named(o_equipment, "IntPrjfolder", "Transformer Types")
    d_params, d_limits, d_source = d_row["parameters"], d_plan["tolerances"], d_plan["source"]
    f_mva, f_hz = d_params["rated_power_mva"], d_params["nominal_frequency_hz"]
    s_tag = "NG2 " + uuid4().hex[:8]
    l_roots = []
    o_case = o_grid = None

    def create(o_parent, s_class, s_name, b_root=False):
        o_item = o_parent.CreateObject(s_class, s_name)
        if o_item is None:
            raise RuntimeError(f"Could not create {s_class} {s_name}")
        if b_root:
            l_roots.append(o_item)
        return o_item

    def cubicle(o_bus, s_name):
        o_cubicle = create(o_bus, "StaCubic", s_name)
        write(create(o_cubicle, "StaSwitch", "Switch"), aUsage="cbk", on_off=1)
        return o_cubicle

    def isolated():
        if (path(o_app.GetActiveProject()) != path(o_project) or path(o_app.GetActiveStudyCase()) != path(o_case)
                or o_app.GetActiveScenario() is not None
                or set(helper.active_grids(o_app, o_network)) != {path(o_grid)}):
            raise RuntimeError("Isolation gate failed")

    def execute(o_command, s_kind):
        isolated()
        verify(o_command.GetParent(), o_case, "owned command case")
        d_report["commands"].append(s_kind)
        native_call(o_command.Execute)

    def verify_fields(o_item, d_fields, s_record):
        d_actual = {s_field: o_item.GetAttribute(s_field) for s_field in d_fields}
        d_report["readback"][s_record] = d_actual
        for s_field, value in d_fields.items():
            verify(d_actual[s_field], value, f"{s_record} {s_field}")

    try:
        o_case = create(o_study, "IntCase", s_tag, True)
        native_call(o_case.Activate)
        for o_inherited in helper.active_grids(o_app, o_network).values():
            native_call(o_inherited.Deactivate)
        o_grid = create(o_network, "ElmNet", s_tag, True)
        write(o_grid, frnom=f_hz)
        native_call(o_grid.Activate)
        isolated()
        d_buses = {s_side: create(o_grid, "ElmTerm", s_side) for s_side in ("HV", "LV")}
        d_kv = dict(HV=d_params["high_voltage_kv"], LV=d_params["low_voltage_kv"])
        for s_side, o_bus in d_buses.items():
            write(o_bus, uknom=d_kv[s_side], outserv=0)
        s_feed, s_receiving = d_row["feed"], d_row["receiving"]
        o_fault_bus = d_buses[s_receiving]

        d_preview, _ = create_with_confirmation(o_app, "transformer", dict(
            d_row["options"], out_of_service=True, open_digsilent=False, transformer_name=s_tag,
            type_name=s_tag + " type", high_voltage_bus_name="HV", low_voltage_bus_name="LV", grid_name=s_tag))
        l_types = [o for o in o_type_folder.GetContents("*.TypTr2", 1)
                   if o.GetAttribute("loc_name") == s_tag + " type"]
        l_roots[:0] = l_types
        if d_preview["item"]["parameters"] != d_params or len(l_types) != 1:
            raise RuntimeError("Creator inputs changed since the freeze")
        o_transformer = helper.parent_named(o_grid, "ElmTr2", s_tag)
        verify(o_transformer.GetAttribute("typ_id"), l_types[0], "creator type link")
        d_report["readback"] = {}
        verify_fields(o_transformer, d_row["element_readback"], "transformer")
        verify_fields(l_types[0], d_row["type_readback"], "transformer_type")

        d_elements = {}
        if d_row["part"] == "A":
            if s_receiving == "HV":
                # The grounding under test has to be the only earthing at its voltage level.
                write(o_transformer, cgnd_h=1)
            d_line = d_row["line"]
            o_line_type = create(o_equipment, "TypLne", s_tag + " line type")
            l_roots.insert(0, o_line_type)
            d_line_type = dict(
                uline=d_kv[s_receiving], sline=1.0, frnom=f_hz, rline=d_line["r1"], xline=d_line["x1"],
                cline=d_line["c1"] / 1000, rline0=d_line["r0"], xline0=d_line["x0"], cline0=d_line["c0"] / 1000)
            write(o_line_type, **d_line_type)
            o_far_end = create(o_grid, "ElmTerm", "Open end")
            write(o_far_end, uknom=d_kv[s_receiving], outserv=0)
            o_line = create(o_grid, "ElmLne", "Test line")
            write(o_line, typ_id=o_line_type, dline=d_line["length_km"], bus1=cubicle(o_fault_bus, "Line"),
                  bus2=cubicle(o_far_end, "Line"), outserv=0)
            verify_fields(o_line_type, d_line_type, "line_type")
            d_grounding = d_row["grounding"]
            d_preview, d_applied = create_with_confirmation(o_app, "grounding", dict(
                d_grounding["options"], grounding_name=s_tag + " NEC", bus_name=s_receiving, grid_name=s_tag,
                out_of_service=True, open_digsilent=False))
            if d_preview["other_earthed_star_points"] or d_preview["star_points_not_read"] or d_preview["warnings"]:
                raise RuntimeError("The preview reports another earthing at the fault bus voltage")
            l_expected = [("neutral_terminal", "ElmTerm", " Neutral", dict(phtech=8, uknom=d_kv[s_receiving]))]
            for s_role, f_r, f_x in (("resistor", d_grounding["resistor_ohm"], 0.0),
                                     ("coil", 0.0, d_grounding["coil_ohm"])):
                if None not in (f_r, f_x):
                    l_expected.append((s_role, "ElmVac", " " + s_role.capitalize(), dict(
                        Unom=d_kv[s_receiving], nphase=1, itype=0, usetp=0.0, R1=f_r, X1=f_x, outserv=1)))
            l_expected.append(("neutral_earthing_element", "ElmNec", "", dict(
                Unom=d_kv[s_receiving], iintgnd=2, cgnd=1, R0=0.0, X0=0.0, outserv=1)))
            if len(d_applied["created_elements"]) != len(l_expected):
                raise RuntimeError("Unexpected number of grounding elements")
            for s_role, s_class, s_suffix, d_fields in l_expected:
                d_elements[s_role] = helper.parent_named(o_grid, s_class, s_tag + " NEC" + s_suffix)
                verify_fields(d_elements[s_role], d_fields, s_role)
            o_neutral, o_nec = d_elements["neutral_terminal"], d_elements["neutral_earthing_element"]
            for s_role, s_field, o_bus in (("neutral_earthing_element", "bus1", o_fault_bus),
                                           ("neutral_earthing_element", "bus1n", o_neutral),
                                           ("resistor", "bus1", o_neutral), ("coil", "bus1", o_neutral)):
                if s_role in d_elements:
                    verify(d_elements[s_role].GetAttribute(s_field).GetParent(), o_bus, f"{s_role} {s_field}")
            # The creator leaves the elements out of service, so the runner switches them on together.
            for s_role, o_element in d_elements.items():
                if s_role != "neutral_terminal":
                    write(o_element, outserv=0)
            d_elements["line"] = o_line
        d_report["readback_passed"] = True

        o_supply = create(o_grid, "ElmXnet", "Slack")
        write(o_supply, outserv=1, bus1=cubicle(d_buses[s_feed], "Supply"), bustp="SL", usetp=1.0, phiini=0.0)
        f_short_circuit_mva = d_source["short_circuit_mva_per_transformer_mva"] * f_mva
        f_ratio = d_source["source_r_over_x"]
        write(o_supply, snss=f_short_circuit_mva, snssmin=f_short_circuit_mva, rntxn=f_ratio, rntxnmin=f_ratio,
              z2tz1=1.0, r0tx0=f_ratio, x0tx1=1.0)
        d_factors = {s: 1.0 for s in ("c", "cfac", "cfactor", "c_factor", "cmax", "cmin")
                     if o_supply.HasAttribute(s) and "factor" in o_supply.GetAttributeDescription(s).lower()}
        if not d_factors:
            raise RuntimeError("No verified source c-factor controls")
        write(o_supply, **d_factors)
        o_load_type = create(o_equipment, "TypLod", s_tag + " load type")
        l_roots.insert(0, o_load_type)
        o_load = create(o_grid, "ElmLod", "Load")
        write(o_load, outserv=1, bus1=cubicle(o_fault_bus, "Load"), typ_id=o_load_type)
        # Delta load with constant impedance, so it has no path to earth.
        write(o_load_type, phtech=0, loddy=0, aP=0.0, bP=0.0, aQ=0.0, bQ=0.0, kpu=2.0, kqu=2.0)
        for s_field in ("cP", "cQ"):
            verify(o_load_type.GetAttribute(s_field), 1.0, "load type " + s_field)
        write(o_load, mode_inp="PQ", plini=d_source["load_p_pu"] * f_mva, qlini=d_source["load_q_pu"] * f_mva,
              scale0=1.0)
        write(o_load, i_sym=0)
        for o_element in (o_load, o_transformer, o_supply):
            write(o_element, outserv=0)

        o_flow = create(o_case, "ComLdf", s_tag)
        write(o_flow, iopt_net=1, iopt_at=0, iopt_pq=1, errlf=.0001, allowedBusErrMv=.0001, allowedBusErrLv=.0001)
        execute(o_flow, "ComLdf:three-phase")
        d_healthy = dict(zero_sequence_voltage_pu=abs(sum(phase_voltages(o_fault_bus))) / 3)
        if d_row["part"] == "A":
            d_healthy["grounding_i0_ka"] = read(o_nec, "m:I0:bus1", "kA")
        l_failed = failed_fields(d_healthy, dict.fromkeys(d_healthy, 0.0), d_limits)
        d_report["healthy_network"] = dict(success=not l_failed, actual=d_healthy, failed=l_failed)
        if l_failed:
            return

        # The balanced load flow comes last, because the Complete method starts from the last load flow settings.
        write(o_flow, iopt_net=0, iopt_pq=1)
        execute(o_flow, "ComLdf:balanced")
        s_in, s_out = "bus" + s_feed.lower(), "bus" + s_receiving.lower()
        f_in, f_out = (read(o_transformer, "m:P:" + s, "MW") for s in (s_in, s_out))
        d_actual = dict(voltage_pu=read(o_fault_bus, "m:u", "p.u."), p_feed_mw=f_in, p_receiving_mw=f_out,
                        q_feed_mvar=read(o_transformer, "m:Q:" + s_in, "Mvar"),
                        q_receiving_mvar=read(o_transformer, "m:Q:" + s_out, "Mvar"), p_loss_mw=f_in + f_out)
        l_failed = failed_fields(d_actual, d_row["load_flow"], d_limits)
        d_report["load_flow"] = dict(success=not l_failed, actual=d_actual, failed=l_failed)
        if l_failed:
            return

        o_fault = create(o_case, "ComShc", s_tag)
        write(o_fault, iopt_mde=3, iopt_cur=0, iopt_allbus=0, iopt_shc="spgf", shcobj=o_fault_bus, Rf=0.0, Xf=0.0)
        execute(o_fault, "ComShc:SLG")
        d_fault = d_report["earth_fault"] = dict(success=False)
        l_voltages = phase_voltages(o_fault_bus)
        c_current = phasor(o_fault_bus, "m:Ikss", "m:phii", "A", "kA")
        d_fault["raw_fault_bus"] = {
            f"{s_field}:{s_phase}": o_fault_bus.GetAttribute(f"{s_field}:{s_phase}")
            for s_field in ("m:u", "m:phiu", "m:Ikss", "m:phii") for s_phase in "ABC"}
        d_fault["diagnostics"] = diagnostics(dict(d_elements, fault_bus=o_fault_bus))
        # A passive network has a positive R0. This fixes the sign, whichever direction PowerFactory counts Ia in.
        c_z0 = sum(l_voltages) / 3 * d_kv[s_receiving] / math.sqrt(3) / (c_current / 3)
        c_z0 = -c_z0 if c_z0.real < 0 else c_z0
        d_actual = dict(fault_current_ka=abs(c_current), z0_r_ohm=c_z0.real, z0_x_ohm=c_z0.imag,
                        transformer_hv_i0_ka=read(o_transformer, "m:I0:bushv", "kA"),
                        transformer_lv_i0_ka=read(o_transformer, "m:I0:buslv", "kA"))
        if d_row["part"] == "A":
            d_actual["grounding_i0_ka"] = read(o_nec, "m:I0:bus1", "kA")
        d_sealed = d_row["case"]
        l_failed = failed_fields(d_actual, d_sealed["expected"], d_limits)
        d_rejected = {s_name: bool(failed_fields(d_actual, d_control, d_limits))
                      for s_name, d_control in d_sealed["controls"].items()}
        d_fault.update(success=not l_failed and all(d_rejected.values()), actual=d_actual, failed=l_failed,
                       controls_rejected=d_rejected)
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
    global helper, Agent, path, verify, write, read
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
    helper.snapshot.__globals__["FIELDS"].update(D_EXTRA_FIELDS)
    Agent = helper.DIgSILENTAgent
    if not hasattr(Agent, "create_evemtbench_grounding"):
        raise RuntimeError("Restart PowerFactory to clear the older creator module")
    path, verify, write, read = helper.path, helper.verify, helper.write, helper.read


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
                d_result = dict(id=d_row["id"], commands=[], inventory_passed=False)
                try:
                    execute_case(o_app, o_project, d_context, s_inventory, d_row, d_plan, d_result)
                except Exception:
                    d_result["failure"] = traceback.format_exc()
                b_no_new_error = helper.capture(o_output, o_kinds.Error) == l_errors
                d_result["success"] = (
                    d_result["inventory_passed"] and "failure" not in d_result and b_no_new_error
                    and d_result.get("readback_passed", False)
                    and all(d_result.get(s, {}).get("success", False)
                            for s in ("healthy_network", "load_flow", "earth_fault")))
                d_report["rows"].append(d_result)
                o_journal.write(json.dumps(d_result, allow_nan=False) + "\n")
                o_journal.flush()
                if not d_result["success"]:
                    d_report["stopped_after"] = d_row["id"]
                    break
                if len(d_report["rows"]) % 8 == 0:
                    o_app.PrintPlain(f"Grounding stage 2: {len(d_report['rows'])} cases checked")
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
        o_app.PrintPlain(f"Grounding stage 2 finished, success={d_report['success']}, "
                         f"cases={len(d_report['rows'])}")
    return d_report


if __name__ == "__main__":
    raise SystemExit("Use run_stage2.py after the launch is approved.")
