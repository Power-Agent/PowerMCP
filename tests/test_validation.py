"""Tests for normalized cross-engine result comparison."""
from __future__ import annotations

import pytest

from powermcp.validation import (
    MetricTolerance,
    ResultSnapshot,
    compare_snapshots,
    topology_fingerprint,
)


def snapshot(engine="pandapower", values=None, **overrides):
    fields = {
        "engine": engine,
        "case_id": "ieee9",
        "study_type": "ac_power_flow",
        "base_mva": 100.0,
        "converged": True,
        "values": values
        if values is not None
        else {
            "bus:BUS-1:vm_pu": 1.02,
            "branch:LINE-1:p_from_mw": 12.5,
        },
    }
    fields.update(overrides)
    return ResultSnapshot(**fields)


def test_identical_normalized_results_pass():
    report = compare_snapshots(snapshot(), snapshot("pypsa"))

    assert report.passed
    assert report.compared == 2
    assert report.differences == ()
    assert report.missing_from_left == ()
    assert report.missing_from_right == ()


def test_empty_snapshots_do_not_pass_without_compared_metrics():
    report = compare_snapshots(snapshot(values={}), snapshot("andes", values={}))

    assert not report.passed
    assert report.compared == 0


def test_absolute_and_relative_tolerance_are_combined():
    left = snapshot(values={"bus:B1:vm_pu": 1.0})
    right = snapshot("andes", values={"bus:B1:vm_pu": 1.000009})

    assert compare_snapshots(
        left, right, default_tolerance=MetricTolerance(atol=1e-6, rtol=1e-5)
    ).passed


def test_metric_outside_tolerance_is_reported_deterministically():
    left = snapshot(values={"bus:B2:vm_pu": 0.98, "bus:B1:vm_pu": 1.0})
    right = snapshot(
        "egret", values={"bus:B1:vm_pu": 1.0, "bus:B2:vm_pu": 1.01}
    )

    report = compare_snapshots(
        left, right, default_tolerance=MetricTolerance(atol=1e-5, rtol=0.0)
    )

    assert not report.passed
    assert [difference.metric for difference in report.differences] == [
        "bus:B2:vm_pu"
    ]
    assert report.differences[0].absolute_error == pytest.approx(0.03)


def test_per_metric_tolerance_overrides_default():
    left = snapshot(values={"bus:B1:vm_pu": 1.0, "branch:L1:p_from_mw": 20.0})
    right = snapshot(
        "andes", values={"bus:B1:vm_pu": 1.0001, "branch:L1:p_from_mw": 20.01}
    )

    report = compare_snapshots(
        left,
        right,
        default_tolerance=MetricTolerance(atol=1e-6, rtol=0.0),
        tolerances={
            "bus:B1:vm_pu": MetricTolerance(atol=2e-4, rtol=0.0),
            "branch:L1:p_from_mw": MetricTolerance(atol=0.02, rtol=0.0),
        },
    )

    assert report.passed


def test_missing_metrics_are_not_silently_ignored():
    left = snapshot(values={"bus:B1:vm_pu": 1.0})
    right = snapshot("andes", values={"bus:B1:vm_pu": 1.0, "bus:B2:vm_pu": 0.99})

    report = compare_snapshots(left, right)

    assert not report.passed
    assert report.missing_from_left == ("bus:B2:vm_pu",)
    assert report.missing_from_right == ()


def test_convergence_mismatch_fails_even_if_values_match():
    report = compare_snapshots(
        snapshot(converged=True), snapshot("andes", converged=False)
    )

    assert not report.passed
    assert report.convergence_mismatch


@pytest.mark.parametrize(
    ("left_overrides", "right_overrides", "message"),
    [
        ({"case_id": "case-a"}, {"case_id": "case-b"}, "case_id"),
        ({"study_type": "ac"}, {"study_type": "dc"}, "study_type"),
        ({"base_mva": 100.0}, {"base_mva": 50.0}, "base_mva"),
    ],
)
def test_incompatible_studies_are_rejected(left_overrides, right_overrides, message):
    with pytest.raises(ValueError, match=message):
        compare_snapshots(snapshot(**left_overrides), snapshot("andes", **right_overrides))


def test_same_engine_comparison_is_allowed_for_version_regressions():
    report = compare_snapshots(snapshot(), snapshot("pandapower"))
    assert report.passed


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -float("inf"), True, "1.0"])
def test_invalid_metric_values_are_rejected(invalid):
    with pytest.raises((TypeError, ValueError)):
        compare_snapshots(
            snapshot(values={"bus:B1:vm_pu": invalid}),
            snapshot("andes", values={"bus:B1:vm_pu": 1.0}),
        )


@pytest.mark.parametrize("atol,rtol", [(-1, 0), (0, -1), (float("nan"), 0), (0, float("inf"))])
def test_invalid_tolerances_are_rejected(atol, rtol):
    with pytest.raises((TypeError, ValueError)):
        MetricTolerance(atol=atol, rtol=rtol)


def test_invalid_tolerance_mapping_is_rejected():
    with pytest.raises(TypeError, match="MetricTolerance"):
        compare_snapshots(
            snapshot(),
            snapshot("andes"),
            tolerances={"bus:BUS-1:vm_pu": 0.1},
        )


def test_two_non_converged_runs_cannot_pass():
    values = {"bus:BUS-1:vm_pu": 1.0, "bus:BUS-1:va_deg": 0.0}
    report = compare_snapshots(
        snapshot(values=values, converged=False),
        snapshot("pypsa", values=values, converged=False),
    )
    assert not report.passed
    assert not report.both_converged
    assert not report.convergence_mismatch


def test_numpy_numeric_scalars_are_accepted_when_numpy_is_available():
    np = pytest.importorskip("numpy")
    left = snapshot(base_mva=np.int64(100), values={"bus:B1:vm_pu": np.float32(1.0)})
    right = snapshot("pypsa", base_mva=np.float64(100), values={"bus:B1:vm_pu": np.float64(1.0)})
    assert compare_snapshots(left, right).passed


def test_voltage_angles_use_shortest_wrapped_difference():
    report = compare_snapshots(
        snapshot(values={"bus:B1:va_deg": 179.99}),
        snapshot("pypsa", values={"bus:B1:va_deg": -179.99}),
        default_tolerance=MetricTolerance(atol=0.03, rtol=0.0),
    )
    assert report.passed
    assert report.differences == ()


def test_quantity_level_tolerance_fallback_is_applied():
    report = compare_snapshots(
        snapshot(values={"bus:B1:vm_pu": 1.0}),
        snapshot("pypsa", values={"bus:B1:vm_pu": 1.001}),
        default_tolerance=MetricTolerance(atol=0.0, rtol=0.0),
        tolerances={"vm_pu": MetricTolerance(atol=0.002, rtol=0.0)},
    )
    assert report.passed


def test_unused_tolerance_keys_are_reported_and_cannot_pass():
    report = compare_snapshots(
        snapshot(values={"bus:B1:vm_pu": 1.0}),
        snapshot("pypsa", values={"bus:B1:vm_pu": 1.0}),
        tolerances={"typo_quantity": MetricTolerance()},
    )
    assert not report.passed
    assert report.unused_tolerances == ("typo_quantity",)


def test_same_engine_label_can_be_used_for_version_regression_comparison():
    report = compare_snapshots(snapshot("pandapower 2"), snapshot("pandapower 3"))
    assert report.passed


def test_topology_fingerprint_is_order_independent():
    from powermcp.validation import topology_fingerprint
    first = topology_fingerprint(
        buses={"B1": {"vn_kv": 110.0}, "B2": {"vn_kv": 110.0}},
        branches={"L1": {"from": "B1", "to": "B2", "kind": "line"}},
    )
    reordered = topology_fingerprint(
        buses={"B2": {"vn_kv": 110.0}, "B1": {"vn_kv": 110.0}},
        branches={"L1": {"kind": "line", "to": "B2", "from": "B1"}},
    )
    assert first == reordered


def test_topology_fingerprint_changes_when_connectivity_changes():
    from powermcp.validation import topology_fingerprint
    base = topology_fingerprint(
        buses={"B1": {}, "B2": {}, "B3": {}},
        branches={"L1": {"from": "B1", "to": "B2"}},
    )
    changed = topology_fingerprint(
        buses={"B1": {}, "B2": {}, "B3": {}},
        branches={"L1": {"from": "B1", "to": "B3"}},
    )
    assert base != changed


def test_topology_mismatch_prevents_comparison_from_passing():
    left = snapshot(topology_fingerprint="topology-A")
    right = snapshot("pypsa", topology_fingerprint="topology-B")
    report = compare_snapshots(left, right)
    assert report.topology_mismatch
    assert not report.passed


FINGERPRINT = topology_fingerprint(buses={"B1": {}}, branches={})


def test_matching_topology_fingerprints_allow_comparison():
    left = snapshot(topology_fingerprint=FINGERPRINT)
    right = snapshot("pypsa", topology_fingerprint=FINGERPRINT)
    report = compare_snapshots(left, right)
    assert not report.topology_mismatch
    assert report.passed


def test_legacy_snapshots_without_fingerprint_remain_comparable():
    report = compare_snapshots(snapshot(), snapshot("pypsa"))
    assert not report.topology_mismatch
    assert report.passed


def test_invalid_topology_fingerprint_is_rejected():
    with pytest.raises(ValueError, match="topology_fingerprint"):
        compare_snapshots(
            snapshot(topology_fingerprint=" "),
            snapshot("pypsa", topology_fingerprint=FINGERPRINT),
        )


@pytest.mark.parametrize("bad", [float("nan"), object()])
def test_topology_fingerprint_rejects_non_json_values(bad):
    from powermcp.validation import topology_fingerprint
    with pytest.raises(ValueError, match="JSON-compatible"):
        topology_fingerprint(buses={"B1": {"vn_kv": bad}}, branches={})


@pytest.mark.parametrize(
    ("left_fingerprint", "right_fingerprint"),
    [
        (FINGERPRINT, None),
        (None, FINGERPRINT),
    ],
)
def test_asymmetric_topology_fingerprint_availability_prevents_comparison_from_passing(
    left_fingerprint, right_fingerprint
):
    report = compare_snapshots(
        snapshot(topology_fingerprint=left_fingerprint),
        snapshot("pypsa", topology_fingerprint=right_fingerprint),
    )
    assert report.topology_mismatch
    assert not report.passed


def test_topology_fingerprint_returns_sha256_hex_digest():
    assert len(FINGERPRINT) == 64
    assert int(FINGERPRINT, 16) >= 0


def test_non_string_topology_fingerprint_is_type_error():
    with pytest.raises(TypeError, match="topology_fingerprint"):
        compare_snapshots(
            snapshot(topology_fingerprint=123),
            snapshot("pypsa", topology_fingerprint=FINGERPRINT),
        )


def test_topology_fingerprint_canonicalizes_integral_floats():
    assert topology_fingerprint(
        buses={"B1": {"vn_kv": 110}}, branches={"L1": {"parallel": [1, 2.5]}}
    ) == topology_fingerprint(
        buses={"B1": {"vn_kv": 110.0}}, branches={"L1": {"parallel": [1.0, 2.5]}}
    )
    assert topology_fingerprint(
        buses={"B1": {"vn_kv": 110.5}}, branches={}
    ) != topology_fingerprint(buses={"B1": {"vn_kv": 110}}, branches={})


def test_topology_fingerprint_accepts_numpy_scalars():
    np = pytest.importorskip("numpy")
    native = topology_fingerprint(
        buses={"B1": {"vn_kv": 110.0, "in_service": True}},
        branches={"L1": {"from": 0, "to": 1, "in_service": True}},
    )
    from_numpy = topology_fingerprint(
        buses={"B1": {"vn_kv": np.float64(110.0), "in_service": np.bool_(True)}},
        branches={"L1": {"from": np.uint32(0), "to": np.int64(1), "in_service": np.bool_(True)}},
    )
    assert from_numpy == native


def test_topology_fingerprint_accepts_pandapower_table_values():
    pp = pytest.importorskip("pandapower")
    net = pp.create_empty_network()
    b0 = pp.create_bus(net, vn_kv=110.0, name="B0")
    b1 = pp.create_bus(net, vn_kv=110.0, name="B1")
    pp.create_line_from_parameters(
        net, b0, b1, length_km=1.0, r_ohm_per_km=0.1, x_ohm_per_km=0.4,
        c_nf_per_km=0.0, max_i_ka=1.0, name="L0",
    )
    fingerprint = topology_fingerprint(
        buses={str(row["name"]): {"vn_kv": row["vn_kv"]} for _, row in net.bus.iterrows()},
        branches={
            str(net.line.at[index, "name"]): {
                "from": net.line.at[index, "from_bus"],
                "to": net.line.at[index, "to_bus"],
                "in_service": net.line.at[index, "in_service"],
            }
            for index in net.line.index
        },
    )
    assert len(fingerprint) == 64
