from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")

from powermcp.dc_sensitivity import compute_dc_lodf, compute_dc_ptdf


def triangle():
    return [
        {"branch_id": "01", "from_bus": 0, "to_bus": 1, "x_pu": 0.1},
        {"branch_id": "12", "from_bus": 1, "to_bus": 2, "x_pu": 0.1},
        {"branch_id": "02", "from_bus": 0, "to_bus": 2, "x_pu": 0.2},
    ]


def test_triangle_ptdf_matches_parallel_path_flow_sharing():
    result = compute_dc_ptdf([0, 1, 2], triangle(), slack_bus=0, base_mva=100)
    # +1 MW at bus 1 is balanced by -1 MW at slack bus 0.
    # The 0.1 pu direct path and 0.3 pu alternate path share the transfer.
    # Branch 02 is oriented 0 -> 2, opposite to its actual transfer direction.
    assert result["ptdf"]["01"]["1"] == pytest.approx(-0.75)
    assert result["ptdf"]["12"]["1"] == pytest.approx(0.25)
    assert result["ptdf"]["02"]["1"] == pytest.approx(-0.25)
    assert result["ptdf"]["01"]["0"] == 0.0


def test_ptdf_uses_transformer_tap_ratio():
    branches = [
        {"branch_id": "tr", "from_bus": "a", "to_bus": "b", "x_pu": 0.1, "tap_ratio": 1.1},
        {"branch_id": "line", "from_bus": "b", "to_bus": "c", "x_pu": 0.2},
        {"branch_id": "tie", "from_bus": "a", "to_bus": "c", "x_pu": 0.3},
    ]
    result = compute_dc_ptdf(["a", "b", "c"], branches, slack_bus="a")
    assert all(abs(value) <= 1.0 + 1e-9 for row in result["ptdf"].values() for value in row.values())
    assert result["ptdf"]["tr"]["b"] < 0


def test_lodf_marks_radial_branch_outage_as_islanding():
    ptdf = compute_dc_ptdf(
        [0, 1],
        [{"branch_id": "radial", "from_bus": 0, "to_bus": 1, "x_pu": 0.1}],
        slack_bus=0,
    )
    result = compute_dc_lodf(ptdf)
    assert result["islanding_outages"] == ["radial"]
    assert result["lodf"]["radial"]["radial"] == -1.0


def test_triangle_lodf_is_finite_and_self_outage_is_minus_one():
    ptdf = compute_dc_ptdf([0, 1, 2], triangle(), slack_bus=0)
    result = compute_dc_lodf(ptdf)
    assert result["islanding_outages"] == []
    for outage, factors in result["lodf"].items():
        assert factors[outage] == -1.0
        assert all(value is None or abs(value) < 1e6 for value in factors.values())


def test_disconnected_network_is_rejected_before_matrix_solve():
    branches = [
        {"branch_id": "01", "from_bus": 0, "to_bus": 1, "x_pu": 0.1},
        {"branch_id": "23", "from_bus": 2, "to_bus": 3, "x_pu": 0.1},
    ]
    with pytest.raises(ValueError, match="connected network"):
        compute_dc_ptdf([0, 1, 2, 3], branches, slack_bus=0)


@pytest.mark.parametrize("branch", [
    {"branch_id": "bad", "from_bus": 0, "to_bus": 1, "x_pu": 0},
    {"branch_id": "bad", "from_bus": 0, "to_bus": 1, "x_pu": -0.1},
    {"branch_id": "bad", "from_bus": 0, "to_bus": 1, "x_pu": 0.1, "tap_ratio": 0},
    {"branch_id": "bad", "from_bus": 0, "to_bus": 2, "x_pu": 0.1},
])
def test_invalid_branch_data_is_rejected(branch):
    with pytest.raises((ValueError, TypeError)):
        compute_dc_ptdf([0, 1], [branch], slack_bus=0)


def test_out_of_service_branches_are_excluded():
    branches = triangle() + [
        {"branch_id": "oos", "from_bus": 0, "to_bus": 1, "x_pu": 0.01, "in_service": False}
    ]
    result = compute_dc_ptdf([0, 1, 2], branches, slack_bus=0)
    assert "oos" not in result["branch_order"]


def test_duplicate_ids_slack_and_input_sequence_are_validated():
    with pytest.raises(ValueError, match="unique"):
        compute_dc_ptdf([0, "0"], triangle(), slack_bus=0)
    with pytest.raises(ValueError, match="slack_bus"):
        compute_dc_ptdf([0, 1, 2], triangle(), slack_bus=9)
    with pytest.raises(ValueError, match="duplicate branch"):
        compute_dc_ptdf([0, 1, 2], triangle() + [triangle()[0]], slack_bus=0)


def test_invalid_lodf_tolerance_is_rejected():
    ptdf = compute_dc_ptdf([0, 1], [{"branch_id": "x", "from_bus": 0, "to_bus": 1, "x_pu": 0.1}], slack_bus=0)
    with pytest.raises(ValueError):
        compute_dc_lodf(ptdf, islanding_tolerance=0)


def test_radial_tapped_branch_carries_full_transfer_and_islands():
    ptdf = compute_dc_ptdf(
        [0, 1],
        [{"branch_id": "tr", "from_bus": 0, "to_bus": 1, "x_pu": 0.1, "tap_ratio": 1.1}],
        slack_bus=1,
    )
    assert ptdf["ptdf"]["tr"]["0"] == pytest.approx(1.0, abs=1e-12)
    assert compute_dc_lodf(ptdf)["islanding_outages"] == ["tr"]


def test_tap_ratio_scales_effective_reactance_symmetrically():
    # DC model: a tap t on reactance x behaves like an untapped x * t.
    tapped = [dict(item) for item in triangle()]
    tapped[0]["tap_ratio"] = 2.0
    scaled = [dict(item) for item in triangle()]
    scaled[0]["x_pu"] = 0.2
    left = compute_dc_ptdf([0, 1, 2], tapped, slack_bus=0)["ptdf"]
    right = compute_dc_ptdf([0, 1, 2], scaled, slack_bus=0)["ptdf"]
    for branch, row in left.items():
        for bus, value in row.items():
            assert value == pytest.approx(right[branch][bus], abs=1e-12)


def test_tapped_meshed_ptdf_matches_pandapower_make_ptdf():
    pytest.importorskip("pandapower")
    from pandapower.pypower.idx_brch import BR_STATUS, BR_X, F_BUS, T_BUS, TAP, branch_cols
    from pandapower.pypower.idx_bus import BUS_I, BUS_TYPE, PQ, REF
    from pandapower.pypower.makePTDF import makePTDF

    data = [(0, 1, 0.1, 1.1), (1, 2, 0.2, 1.0), (0, 2, 0.3, 0.95), (2, 3, 0.15, 1.05), (1, 3, 0.25, 1.0)]
    bus = np.zeros((4, 13))
    bus[:, BUS_I] = range(4)
    bus[:, BUS_TYPE] = PQ
    bus[0, BUS_TYPE] = REF
    branch = np.zeros((len(data), branch_cols))
    for row, (source, target, x, tap) in enumerate(data):
        branch[row, [F_BUS, T_BUS, BR_X, TAP, BR_STATUS]] = [source, target, x, tap, 1]
    expected = makePTDF(100.0, bus, branch, 0)

    result = compute_dc_ptdf(
        range(4),
        [
            {"branch_id": str(row), "from_bus": source, "to_bus": target, "x_pu": x, "tap_ratio": tap}
            for row, (source, target, x, tap) in enumerate(data)
        ],
        slack_bus=0,
    )
    actual = np.array([[result["ptdf"][str(row)][str(b)] for b in range(4)] for row in range(len(data))])
    np.testing.assert_allclose(actual, expected, atol=1e-12)


def test_numpy_scalar_inputs_are_accepted():
    result = compute_dc_ptdf(
        [0, 1],
        [{"branch_id": "x", "from_bus": 0, "to_bus": 1, "x_pu": np.float32(0.1), "tap_ratio": np.int64(1)}],
        slack_bus=0,
        base_mva=np.float64(100.0),
    )
    assert result["ptdf"]["x"]["1"] == pytest.approx(-1.0)
    with pytest.raises(TypeError):
        compute_dc_ptdf(
            [0, 1],
            [{"branch_id": "x", "from_bus": 0, "to_bus": 1, "x_pu": True}],
            slack_bus=0,
        )
