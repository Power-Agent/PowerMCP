"""Adapters that normalize solved pandapower and PyPSA AC power-flow results.

These functions do not run solvers or infer base-MVA/unit conversions. Callers
must solve both networks first and provide a common study base and snapshot.
Stable bus/branch names are preferred; indices are used only when names are empty.
Out-of-service elements (pandapower ``in_service`` / PyPSA ``active`` False) are
omitted, so their placeholder or NaN results are never compared.

Cross-engine transformer caveats:

* PyPSA has no three-winding transformer component, so a case that contains
  one cannot be compared directly between pandapower and PyPSA.
* pandapower's transformer "from" terminal is always the HV side, whereas
  PyPSA's is ``bus0``. Define PyPSA transformers with the HV bus as ``bus0``
  when building cases for comparison, or the from/to keys will not line up.
"""
from __future__ import annotations

import math
from typing import Any

from .validation import ResultSnapshot


def _element_id(name: Any, fallback: Any) -> str:
    """Return a stable ID, treating null-like names as missing."""
    if name is None or str(name) in {"<NA>", "NaT"}:
        return str(fallback)
    try:
        unequal_to_self = name != name
        if isinstance(unequal_to_self, bool) and unequal_to_self:
            return str(fallback)
        if type(unequal_to_self).__name__ == "bool_" and bool(unequal_to_self):
            return str(fallback)
    except (TypeError, ValueError):
        pass
    text = str(name).strip()
    return text if text else str(fallback)


def _is_in_service(table: Any, index: Any, column: str) -> bool:
    """Treat elements as in service unless the table flags them otherwise."""
    if column not in table.columns:
        return True
    return bool(table.at[index, column])


def _put_metric(values: dict[str, float], key: str, value: Any) -> None:
    """Never silently overwrite an element when two source names collide."""
    if key in values:
        raise ValueError(
            f"duplicate normalized metric key {key!r}; source element names must be unique"
        )
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"non-finite result for normalized metric {key!r}")
    values[key] = numeric


def _table_element_id(table: Any, index: Any) -> str:
    name = table.at[index, "name"] if "name" in table.columns else None
    return _element_id(name, index)


def _add_branch_results(
    values: dict[str, float],
    *,
    result_table: Any,
    element_table: Any,
    terminal_columns: tuple[str, str],
    element_type: str,
) -> None:
    """Normalize two-terminal active-power results for an element class."""
    available = set(result_table.columns)
    if not set(terminal_columns).issubset(available):
        return
    for index, row in result_table.iterrows():
        if not _is_in_service(element_table, index, "in_service"):
            continue
        name = _table_element_id(element_table, index)
        _put_metric(values, f"branch:{element_type}:{name}:p_from_mw", row[terminal_columns[0]])
        _put_metric(values, f"branch:{element_type}:{name}:p_to_mw", row[terminal_columns[1]])


def snapshot_from_pandapower(
    net: Any,
    *,
    case_id: str,
    study_type: str = "ac_power_flow",
) -> ResultSnapshot:
    """Build a snapshot from a solved pandapower network (angles in degrees).

    Captures bus voltage, line terminal powers, and two-/three-winding
    transformer terminal powers when their result tables are present. Element
    class is included in branch keys to prevent same-name collisions across
    equipment classes. Two-winding transformers use ``p_from_mw``/``p_to_mw``
    for the HV/LV terminals; three-winding transformers use
    ``p_hv_mw``/``p_mv_mw``/``p_lv_mw`` and have no PyPSA counterpart.
    Elements with ``in_service`` False are skipped.
    """
    values: dict[str, float] = {}
    bus_table = net.bus
    for index, row in net.res_bus.iterrows():
        if not _is_in_service(bus_table, index, "in_service"):
            continue
        name = _element_id(bus_table.at[index, "name"], index)
        _put_metric(values, f"bus:{name}:vm_pu", row["vm_pu"])
        _put_metric(values, f"bus:{name}:va_deg", row["va_degree"])

    branch_specs = (
        ("line", "line", "res_line", ("p_from_mw", "p_to_mw")),
        ("transformer", "trafo", "res_trafo", ("p_hv_mw", "p_lv_mw")),
    )
    for element_type, element_attr, result_attr, columns in branch_specs:
        element_table = getattr(net, element_attr, None)
        result_table = getattr(net, result_attr, None)
        if element_table is not None and result_table is not None:
            _add_branch_results(
                values,
                result_table=result_table,
                element_table=element_table,
                terminal_columns=columns,
                element_type=element_type,
            )

    if hasattr(net, "res_trafo3w") and hasattr(net, "trafo3w"):
        result_table = net.res_trafo3w
        element_table = net.trafo3w
        columns = ("p_hv_mw", "p_mv_mw", "p_lv_mw")
        if set(columns).issubset(set(result_table.columns)):
            for index, row in result_table.iterrows():
                if not _is_in_service(element_table, index, "in_service"):
                    continue
                name = _table_element_id(element_table, index)
                for terminal, column in zip(("hv", "mv", "lv"), columns):
                    _put_metric(values, f"branch:trafo3w:{name}:p_{terminal}_mw", row[column])

    return ResultSnapshot(
        engine="pandapower",
        case_id=case_id,
        study_type=study_type,
        base_mva=float(net.sn_mva),
        converged=bool(net.get("converged", False)),
        values=values,
    )


def snapshot_from_pypsa(
    network: Any,
    *,
    case_id: str,
    base_mva: float,
    converged: bool,
    snapshot: Any = None,
    study_type: str = "ac_power_flow",
    angle_unit: str = "rad",
) -> ResultSnapshot:
    """Build a snapshot from solved PyPSA results.

    PyPSA bus voltage angles are normally radians; pass angle_unit="deg"
    only if the supplied result table has already been converted to degrees.
    base_mva and converged are explicit because PyPSA networks do not expose a
    universally equivalent pandapower sn_mva/converged pair.

    Transformer ``p_from_mw``/``p_to_mw`` come from ``bus0``/``bus1``; define
    transformers HV-first to match pandapower's HV/LV orientation. Lines and
    transformers with ``active`` False are skipped.
    """
    if angle_unit not in {"rad", "deg"}:
        raise ValueError("angle_unit must be 'rad' or 'deg'")
    if snapshot is None:
        snapshots = network.snapshots
        if len(snapshots) != 1:
            raise ValueError("snapshot must be specified unless there is exactly one snapshot")
        snapshot = snapshots[0]

    values: dict[str, float] = {}
    vm = network.buses_t.v_mag_pu.loc[snapshot]
    va = network.buses_t.v_ang.loc[snapshot]
    for bus_id in network.buses.index:
        name = _table_element_id(network.buses, bus_id)
        _put_metric(values, f"bus:{name}:vm_pu", vm[bus_id])
        angle = float(va[bus_id])
        if angle_unit == "rad":
            angle = math.degrees(angle)
        _put_metric(values, f"bus:{name}:va_deg", angle)

    branch_specs = (
        ("line", "lines", "lines_t", "p0", "p1"),
        ("transformer", "transformers", "transformers_t", "p0", "p1"),
    )
    for element_type, table_attr, results_attr, from_attr, to_attr in branch_specs:
        table = getattr(network, table_attr, None)
        results = getattr(network, results_attr, None)
        if table is None or results is None:
            continue
        from_table = getattr(results, from_attr, None)
        to_table = getattr(results, to_attr, None)
        if from_table is None or to_table is None:
            continue
        from_values = from_table.loc[snapshot]
        to_values = to_table.loc[snapshot]
        for element_id in table.index:
            if not _is_in_service(table, element_id, "active"):
                continue
            name = _table_element_id(table, element_id)
            _put_metric(values, f"branch:{element_type}:{name}:p_from_mw", from_values[element_id])
            _put_metric(values, f"branch:{element_type}:{name}:p_to_mw", to_values[element_id])

    return ResultSnapshot(
        engine="pypsa",
        case_id=case_id,
        study_type=study_type,
        base_mva=float(base_mva),
        converged=bool(converged),
        values=values,
    )
