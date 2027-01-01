"""Native runner for the separately approved, sealed launch of transformers created in service.

Every case creates one transformer in service and, in a second network with equal names, the same transformer out of
service that is then switched on by hand. Both are read back, calculated and compared. The hash, Git, approval,
one-shot, isolation, inventory and cleanup gates follow the launches of FT-66 and FT-67.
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


I_CASES = 12
S_PLANTED = "Planted error after switching on"
S_GATE_POLICY = ("Pass/fail inventory comparison excludes only SetTabgroup objects whose parent is "
                 "<original study case>\\Graphics Board.SetDesktop; excluded entries are recorded.")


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


def positive_sequence_deg(o_bus):
    """
    Read the positive-sequence voltage angle of a busbar after a three-phase load flow.

    Inputs:
        - o_bus (object): ElmTerm with calculated phase voltages.

    Outputs:
        - float: Angle in degrees.

    Raises:
        RuntimeError: If a phase voltage is missing, not finite or not positive.

    Formula:
        V1 = (Va + a * Vb + a^2 * Vc) / 3
    """
    c_sum, c_a = 0j, cmath.rect(1, math.radians(120))
    for i, s_phase in enumerate("ABC"):
        f_pu, f_deg = o_bus.GetAttribute("m:u:" + s_phase), o_bus.GetAttribute("m:phiu:" + s_phase)
        if not (math.isfinite(f_pu) and f_pu > 0 and math.isfinite(f_deg)):
            raise RuntimeError(f"Invalid phase voltage {s_phase}")
        c_sum += c_a ** i * cmath.rect(f_pu, math.radians(f_deg)) / 3
    return math.degrees(cmath.phase(c_sum))


def failed_results(d_actual, d_expected, d_limit):
    """
    List the results outside their limit.

    Inputs:
        - d_actual (dict), d_expected (dict): Values with the same keys.
        - d_limit (callable): Limit for a key and an expected value.

    Outputs:
        - list: Names of the failed values. The angle is compared modulo 360 degrees.
    """
    l_failed = []
    for s_key, f_want in d_expected.items():
        f_error = d_actual[s_key] - f_want
        if s_key == "lv_minus_hv_deg":
            f_error = (f_error + 180) % 360 - 180
        if not abs(f_error) <= d_limit(s_key, f_want):
            l_failed.append(s_key)
    return l_failed


def planted_failure(o_app, o_project, o_grid, s_case, d_options, d_report):
    """
    Let the creator fail right after it switched the transformer on and check that nothing is left.

    Inputs:
        - o_app (object), o_project (object), o_grid (object), s_case (str): Application, project, grid and name of
          the original study case.
        - d_options (dict): Creator inputs.
        - d_report (dict): Filled with the result of the planted error.

    Raises:
        RuntimeError: If the creator does not fail or leaves something behind.

    Notes:
        - The error comes after the native write, so PowerFactory really holds the transformer in service.
    """
    d_before, _ = gated(helper.snapshot(o_project), s_case)
    o_original = Agent.__dict__["_verify_attributes"]
    l_seen = []

    def fail(o_element, d_expected, s_label, *t_stage):
        """Raise an error in the last readback of the creator."""
        d_actual = o_original.__func__(o_element, d_expected, s_label, *t_stage)
        if t_stage == ("after switching on",):
            l_seen.append([path(o_element), o_element.GetAttribute("outserv")])
            raise RuntimeError(S_PLANTED)
        return d_actual

    s_message = ""
    try:
        Agent._verify_attributes = staticmethod(fail)
        create_with_confirmation(o_app, "transformer", d_options)
    except RuntimeError as exc:
        s_message = str(exc)
    finally:
        Agent._verify_attributes = o_original
    d_after, _ = gated(helper.snapshot(o_project), s_case)
    d_report["planted_error"] = dict(message=s_message, state_when_raised=l_seen, objects_before=len(d_before),
                                     objects_after=len(d_after), unchanged=d_after == d_before)
    if (S_PLANTED not in s_message or "rolled_back=True" not in s_message or [v for _, v in l_seen] != [0]
            or d_after != d_before or o_grid.GetContents("*.ElmTr2", 1)):
        raise RuntimeError(f"The planted error was not removed completely: {d_report['planted_error']}")


def run_way(o_app, o_project, d_context, s_inventory, d_row, d_plan, s_way, s_tag, d_report):
    """
    Build one supplied network, create the transformer in one of two ways, calculate and remove everything.

    Inputs:
        - o_app (object), o_project (object): Application and approved project.
        - d_context (dict), s_inventory (str): Context and inventory hash before the launch.
        - d_row (dict), d_plan (dict): Sealed case and matrix.
        - s_way (str), s_tag (str): "creator" or "by_hand" and the name of all objects.
        - d_report (dict): Filled with read values and the cleanup result.

    Raises:
        RuntimeError: If a readback, an isolation gate or a PowerFactory call fails.
    """
    o_network, o_study, o_equipment = (o_app.GetProjectFolder(s) for s in ("netdat", "study", "equip"))
    o_old_case, o_old_scenario = o_app.GetActiveStudyCase(), o_app.GetActiveScenario()
    if active_context(o_app, o_network) != d_context:
        raise RuntimeError("Original study context changed before opening the case")
    o_type_folder = helper.parent_named(o_equipment, "IntPrjfolder", "Transformer Types")
    d_params, d_source, d_limits = d_row["parameters"], d_plan["source"], d_plan["tolerances"]
    f_mva = d_params["rated_power_mva"]
    l_roots = []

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

    try:
        o_case = create(o_study, "IntCase", s_tag, True)
        native_call(o_case.Activate)
        for o_inherited in helper.active_grids(o_app, o_network).values():
            native_call(o_inherited.Deactivate)
        o_grid = create(o_network, "ElmNet", s_tag, True)
        write(o_grid, frnom=d_params["nominal_frequency_hz"])
        native_call(o_grid.Activate)
        isolated()
        d_buses = {s_side: create(o_grid, "ElmTerm", s_side) for s_side in ("HV", "LV")}
        for s_side, s_field in (("HV", "high_voltage_kv"), ("LV", "low_voltage_kv")):
            write(d_buses[s_side], uknom=d_params[s_field], outserv=0)

        # Supply and load are in service before the transformer exists, as in a network that is already in use.
        o_supply = create(o_grid, "ElmXnet", "Supply")
        write(o_supply, outserv=1, bus1=cubicle(d_buses[d_row["feed"]], "Supply"), bustp="SL", usetp=1.0, phiini=0.0)
        f_short_circuit_mva = d_source["short_circuit_mva_per_transformer_mva"] * f_mva
        f_ratio = d_source["source_r_over_x"]
        write(o_supply, snss=f_short_circuit_mva, snssmin=f_short_circuit_mva, rntxn=f_ratio, rntxnmin=f_ratio,
              z2tz1=1.0, r0tx0=f_ratio, x0tx1=1.0)
        o_load_type = create(o_equipment, "TypLod", s_tag + " load type")
        l_roots.insert(0, o_load_type)
        o_load = create(o_grid, "ElmLod", "Load")
        write(o_load, outserv=1, bus1=cubicle(d_buses[d_row["receiving"]], "Load"), typ_id=o_load_type)
        # Constant impedance, as in FT-65.
        write(o_load_type, phtech=0, loddy=0, aP=0.0, bP=0.0, aQ=0.0, bQ=0.0, kpu=2.0, kqu=2.0)
        for s_field in ("cP", "cQ"):
            verify(o_load_type.GetAttribute(s_field), 1.0, "load type " + s_field)
        write(o_load, mode_inp="PQ", plini=d_source["load_p_pu"] * f_mva, qlini=d_source["load_q_pu"] * f_mva,
              scale0=1.0)
        write(o_load, i_sym=0)
        for o_element in (o_load, o_supply):
            write(o_element, outserv=0)

        b_creator = s_way == "creator"
        d_options = dict(
            d_row["options"], out_of_service=not b_creator, open_digsilent=False, transformer_name=s_tag,
            type_name=s_tag + " type", high_voltage_bus_name="HV", low_voltage_bus_name="LV", grid_name=s_tag)
        if b_creator and d_row["omit_out_of_service"]:
            del d_options["out_of_service"]
        if b_creator and d_row["planted_error"]:
            planted_failure(o_app, o_project, o_grid, d_context["case"], d_options, d_report)
        d_preview, d_applied = create_with_confirmation(o_app, "transformer", d_options)
        l_types = [o for o in o_type_folder.GetContents("*.TypTr2", 1)
                   if o.GetAttribute("loc_name") == s_tag + " type"]
        l_roots[:0] = l_types
        if d_preview["item"]["parameters"] != d_params or len(l_types) != 1:
            raise RuntimeError("Creator inputs changed since the freeze")
        d_report["warnings"] = d_preview.get("warnings", [])
        if ((bool(d_report["warnings"]), d_applied["target"]["out_of_service"]) != (b_creator, not b_creator)
                or f"out_of_service={int(not b_creator)}" not in d_preview["confirmation_required"]):
            raise RuntimeError("Warnings, target or confirmation text do not fit the service state")
        o_type, = l_types
        o_transformer = helper.parent_named(o_grid, "ElmTr2", s_tag)
        # First reading, before this script writes anything to the transformer.
        d_report["outserv_after_creation"] = o_transformer.GetAttribute("outserv")
        verify(d_report["outserv_after_creation"], int(not b_creator), "service state after creation")
        if not b_creator:
            write(o_transformer, outserv=0)
        verify(o_transformer.GetAttribute("typ_id"), o_type, "creator type link")
        for s_field, s_side in (("bushv", "HV"), ("buslv", "LV")):
            o_cubicle = o_transformer.GetAttribute(s_field)
            verify(o_cubicle.GetParent(), d_buses[s_side], s_field + " cubicle parent")
            verify(o_cubicle.GetAttribute("obj_id"), o_transformer, s_field + " cubicle element")
        d_report["readback"] = {}
        for s_record, o_item, d_fields in (("transformer", o_transformer, d_row["element_readback"]),
                                           ("transformer_type", o_type, d_row["type_readback"])):
            d_actual = d_report["readback"][s_record] = {
                s_field: list(value) if isinstance(value, (list, tuple)) else value
                for s_field, value in ((s, o_item.GetAttribute(s)) for s in d_fields)}
            for s_field, value in d_fields.items():
                if isinstance(value, list):
                    verify_table(d_actual[s_field], value, d_limits, s_field)
                else:
                    verify(d_actual[s_field], value, f"{s_record} {s_field}")
        d_report["grid_inventory"] = helper.snapshot(o_grid)

        o_flow = create(o_case, "ComLdf", s_tag)
        write(o_flow, iopt_net=1, iopt_at=0, iopt_pq=1, errlf=.0001, allowedBusErrMv=.0001, allowedBusErrLv=.0001)
        execute(o_flow, "ComLdf:three-phase")
        f_angle = positive_sequence_deg(d_buses["LV"]) - positive_sequence_deg(d_buses["HV"])
        write(o_flow, iopt_net=0)
        execute(o_flow, "ComLdf:balanced")
        s_in, s_out = "bus" + d_row["feed"].lower(), "bus" + d_row["receiving"].lower()
        f_in, f_out = (read(o_transformer, "m:P:" + s, "MW") for s in (s_in, s_out))
        d_actual = d_report["load_flow"] = dict(
            voltage_pu=read(d_buses[d_row["receiving"]], "m:u", "p.u."), p_feed_mw=f_in,
            q_feed_mvar=read(o_transformer, "m:Q:" + s_in, "Mvar"), p_receiving_mw=f_out,
            q_receiving_mvar=read(o_transformer, "m:Q:" + s_out, "Mvar"), p_loss_mw=f_in + f_out,
            lv_minus_hv_deg=(f_angle + 180) % 360 - 180)
        d_report["failed"] = failed_results(
            d_actual, dict(d_row["load_flow"], lv_minus_hv_deg=d_row["angle"]["lv_minus_hv_deg"]),
            lambda s_key, f_want: d_limits["voltage_abs_pu"] if s_key == "voltage_pu" else
            d_limits["angle_abs_deg"] if s_key == "lv_minus_hv_deg" else
            max(d_limits["power_abs_mva"], d_limits["power_relative"] * abs(f_want)))
        if d_report["failed"]:
            raise RuntimeError(f"Load flow outside the limits: {d_report['failed']}")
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
        # A creation that failed halfway may have left its type.
        l_known = {path(o) for o in l_roots}
        l_roots[:0] = [o for o in o_type_folder.GetContents("*.TypTr2", 1)
                       if o.GetAttribute("loc_name") == s_tag + " type" and path(o) not in l_known]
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


def execute_case(o_app, o_project, d_context, s_inventory, d_row, d_plan, d_report):
    """
    Create one transformer in service and once more by hand and compare both.

    Inputs:
        - o_app (object), o_project (object): Application and approved project.
        - d_context (dict), s_inventory (str): Context and inventory hash before the launch.
        - d_row (dict), d_plan (dict): Sealed case and matrix.
        - d_report (dict): Filled with both ways and their comparison.

    Raises:
        RuntimeError: If one way fails or both ways differ.
    """
    # Equal names in both ways, so that nothing but the way of switching on can differ.
    s_tag = "IS1 " + uuid4().hex[:8]
    d_ways = d_report["ways"] = {}
    for s_way in ("creator", "by_hand"):
        d_way = d_ways[s_way] = dict(commands=[])
        run_way(o_app, o_project, d_context, s_inventory, d_row, d_plan, s_way, s_tag, d_way)
        if not d_way["inventory_passed"]:
            raise RuntimeError(f"The project changed: {d_way['cleanup_errors']}")
    d_first, d_second = d_ways["creator"], d_ways["by_hand"]
    d_pair, f_mva = d_plan["pair_limits"], d_row["parameters"]["rated_power_mva"]
    d_report["pair"] = dict(
        readback_equal=d_first["readback"] == d_second["readback"],
        grid_equal=d_first["grid_inventory"] == d_second["grid_inventory"],
        difference={s: d_first["load_flow"][s] - d_second["load_flow"][s] for s in d_first["load_flow"]},
        failed=failed_results(
            d_first["load_flow"], d_second["load_flow"],
            lambda s_key, f_want: d_pair["voltage_pu"] if s_key == "voltage_pu" else
            d_pair["angle_deg"] if s_key == "lv_minus_hv_deg" else d_pair["power_per_rating"] * f_mva))
    if not (d_report["pair"]["readback_equal"] and d_report["pair"]["grid_equal"]) or d_report["pair"]["failed"]:
        raise RuntimeError(f"Both ways differ: {d_report['pair']}")
    d_report["inventory_passed"] = d_report["passed"] = True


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
    if (d_plan["status"], len(d_plan["rows"])) != ("sealed", I_CASES):
        raise RuntimeError("Sealed matrix identity mismatch")
    for s_scope, p_root in (("package", p_package), ("checkout", p_checkout)):
        for s_name, s_expected in d_plan[f"{s_scope}_sha256"].items():
            if sha256(p_root / s_name) != s_expected:
                raise RuntimeError(f"{s_scope} file hash mismatch: {s_name}")

    def git(*t_args):
        return subprocess.check_output(["git", "-C", str(p_checkout), *t_args], text=True,
                                       env=dict(os.environ, GIT_OPTIONAL_LOCKS="0")).strip()

    if git("rev-parse", "HEAD") != d_plan["creator_commit"] or git("status", "--porcelain"):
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
    Agent = helper.DIgSILENTAgent
    if "switch_on" not in Agent._create_connected_element.__func__.__code__.co_varnames:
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
    if (d_approval["matrix_sha256"], d_approval["creator_commit"]) != (s_matrix_sha256, d_plan["creator_commit"]):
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
    d_report = dict(success=False, creator_commit=d_plan["creator_commit"], matrix_sha256=s_matrix_sha256,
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
                    and d_result.get("passed", False))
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
        o_app.PrintPlain(f"Creation in service finished, success={d_report['success']}, "
                         f"cases={len(d_report['rows'])}")
    return d_report


if __name__ == "__main__":
    raise SystemExit("Use run_in_service.py after the launch is approved.")
