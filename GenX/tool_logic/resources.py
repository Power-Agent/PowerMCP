"""GenX resource groups shared by the capacity and generation reports."""

import re

RESOURCE_LABELS = {
    "coal": "Coal",
    "natural_gas": "Natural Gas",
    "petroleum": "Petroleum",
    "solar": "Solar",
    "wind": "Wind",
    "battery": "Battery",
    "hydro": "Hydro",
    "nuclear": "Nuclear",
    "biomass": "Biomass",
    "distributed_generation": "DG",
    "dr": "DR",
    "unclassified": "Other",
}


def classify_resource(resource):
    """Return the capacity API key, or 'ignore' for the aggregate row."""
    name = re.sub(r"[^a-z0-9]+", "_", str(resource).lower()).strip("_")
    tokens = set(name.split("_"))
    if name == "total":
        return "ignore"
    if "dr" in tokens or "demand_response" in name:
        return "dr"
    if "batt" in name:
        return "battery"
    if "hydro" in tokens or "hydroelectric" in name or "hydropower" in name:
        return "hydro"
    if (
        "solar" in name
        or "photovoltaic" in name
        or any(t.endswith("pv") or re.fullmatch(r"utilitypv[0-9]+", t) for t in tokens)
    ):
        return "solar"
    for group in ("wind", "biomass", "nuclear", "coal"):
        if group in name:
            return group

    # A combustion turbine can burn oil. Prefer the named fuel to the machine type.
    if "petroleum" in name or tokens.intersection({"oil", "fueloil"}):
        return "petroleum"
    if (
        "natural_gas" in name
        or "naturalgas" in name
        or "combined_cycle" in name
        or "combustion_turbine" in name
        or name.endswith(("_cc_new", "_ct_new"))
    ):
        return "natural_gas"
    if "distributed_generation" in name:
        return "distributed_generation"
    return "unclassified"
