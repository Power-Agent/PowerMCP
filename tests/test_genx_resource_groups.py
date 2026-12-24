"""Check that capacity and hourly generation account for the same resources."""

import pytest

from GenX.tool_logic.diurnal_generation import STACK_ORDER, classify, diurnal_by_tech
from GenX.tool_logic.palette import RESOURCE_COLORS
from GenX.tool_logic.plot_capacity import (
    aggregate_capacity_by_resource,
    classify_resource,
    load_capacity_csv,
)


@pytest.mark.parametrize(
    "resource, group, label",
    [
        ("MA_natural_gas_combined_cycle", "natural_gas", "Natural Gas"),
        ("MA_cc_new", "natural_gas", "Natural Gas"),
        ("MA_CT_NEW", "natural_gas", "Natural Gas"),
        ("CT_combustion_turbine", "natural_gas", "Natural Gas"),
        ("CT_petroleum_combustion_turbine", "petroleum", "Petroleum"),
        ("NY_fuel_oil", "petroleum", "Petroleum"),
        ("MA_FuelOil_combustion_turbine", "petroleum", "Petroleum"),
        ("MA_UtilityPV1", "solar", "Solar"),
        ("MA_cc_new.1", "unclassified", "Other"),
        (
            "MA_distributed_generation",
            "distributed_generation",
            "DG",
        ),
        ("MA_distributed_generation_pv", "solar", "Solar"),
        ("NY_rooftopPV", "solar", "Solar"),
        ("MA_DR_summer", "dr", "DR"),
        ("MA_biomass", "biomass", "Biomass"),
        ("NY_hydroelectric", "hydro", "Hydro"),
        ("MA_hydrogen", "unclassified", "Other"),
        ("MA_electric_boiler", "unclassified", "Other"),
        ("MA_batt_4hr", "battery", "Battery"),
    ],
)
def test_reports_use_the_same_group(resource, group, label):
    assert classify_resource(resource) == group
    assert classify(resource) == label
    assert label in STACK_ORDER
    assert label in RESOURCE_COLORS


def test_resource_totals_survive_both_aggregations(tmp_path):
    resources = [
        "MA_dr",
        "MA_distributed_generation",
        "MA_biomass",
        "MA_oil",
        "MA_unknown",
    ]
    capacity = tmp_path / "capacity.csv"
    rows = ["Resource,StartCap,RetCap,NewCap,EndCap"]
    rows.extend(f"{name},{i},0,0,{i}" for i, name in enumerate(resources, 1))
    rows.append("Total,15,0,0,15")
    capacity.write_text("\n".join(rows))
    groups = aggregate_capacity_by_resource(load_capacity_csv(capacity)).set_index(
        "resource_group"
    )

    results = tmp_path / "results" / "results_p1"
    results.mkdir(parents=True)
    rows = [
        "Resource," + ",".join(resources) + ",Total",
        "Zone,1,1,1,1,1,",
        "AnnualSum,0,0,0,0,0,0",
    ]
    rows.extend(f"t{hour},1,2,3,4,5,15" for hour in range(24))
    (results / "power.csv").write_text("\n".join(rows))
    (results / "time_weights.csv").write_text("Weight\n" + "1\n" * 24)
    hourly = diurnal_by_tech(str(tmp_path), period=1)

    assert groups["EndCap"].sum() == 15
    assert (hourly.sum(axis=1) == 15).all()
    for resource in resources:
        capacity_mw = groups.at[classify_resource(resource), "EndCap"]
        assert (hourly[classify(resource)] == capacity_mw).all()


@pytest.mark.parametrize("prefix", ["", "\n", "\n \t\n"], ids=["ordinary", "blank", "whitespace"])
def test_repeated_resource_names_keep_their_zone_and_group(tmp_path, prefix):
    results = tmp_path / "results" / "results_p1"
    results.mkdir(parents=True)
    rows = [
        "Resource,MA_cc_new,MA_cc_new,Total",
        "Zone,1,2,",
        "AnnualSum,0,0,0",
    ]
    rows.extend(f"t{hour},10,20,30" for hour in range(24))
    (results / "power.csv").write_text(prefix + "\n".join(rows), encoding="utf-8")
    (results / "time_weights.csv").write_text("Weight\n" + "1\n" * 24)
    for zones, mw in [("all", 30), ("1", 10), ("2", 20)]:
        hourly = diurnal_by_tech(str(tmp_path), period=1, zones=zones)
        assert (hourly["Natural Gas"] == mw).all()
        assert (hourly.sum(axis=1) == mw).all()
