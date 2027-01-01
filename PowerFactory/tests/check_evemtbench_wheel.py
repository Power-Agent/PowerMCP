"""Smoke-test EvEMTBench catalog files from an installed PowerMCP wheel.

Run this script from outside the source checkout after installing the wheel.
It intentionally avoids importing or launching licensed PowerFactory software.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

CATALOGS = {
    "evemtbench_transformers.json": {10, 11, 12},
    "evemtbench_overhead_lines.json": {3, 7, 9},
    "evemtbench_underground_cables.json": {3, 6},
    "evemtbench_external_grids.json": {4},
    "evemtbench_loads.json": {5},
    "evemtbench_synchronous_machines.json": {13},
    "evemtbench_grounding.json": {16},
}

spec = importlib.util.find_spec("powermcp")
if spec is None or not spec.submodule_search_locations:
    raise SystemExit("powermcp is not importable from the installed wheel")
package_root = Path(next(iter(spec.submodule_search_locations)))
catalog_root = package_root / "_servers" / "PowerFactory" / "data"

# README reference links must resolve from the installed package, not the checkout.
for filename in ("tool_guide.md", "evemtbench.md", "evemtbench_component_catalog.md"):
    path = catalog_root.parent / "references" / filename
    if not path.is_file() or not path.read_text(encoding="utf-8").strip():
        raise SystemExit(f"wheel is missing reference documentation: {path}")

identifiers = set()
for filename, expected_tables in CATALOGS.items():
    path = catalog_root / filename
    if not path.is_file():
        raise SystemExit(f"wheel is missing catalog: {path}")
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"cannot load {filename}: {exc}") from exc
    if catalog.get("schema_version") != 1:
        raise SystemExit(f"{filename}: unsupported schema_version")
    catalog_id = catalog.get("catalog_id")
    if not isinstance(catalog_id, str) or not catalog_id:
        raise SystemExit(f"{filename}: missing catalog_id")
    if catalog_id in identifiers:
        raise SystemExit(f"duplicate catalog_id: {catalog_id}")
    identifiers.add(catalog_id)
    source = catalog.get("source", {})
    if not expected_tables.issubset(set(source.get("tables", []))):
        raise SystemExit(f"{filename}: source table metadata is incomplete")
    if not isinstance(catalog.get("classes"), dict) or not catalog["classes"]:
        raise SystemExit(f"{filename}: missing component classes")

# Import the packaged implementation from its installed-wheel path and exercise
# each read-only catalog API. These methods must not require a live PowerFactory
# application or a licensed vendor installation.
agent_path = package_root / "_servers" / "PowerFactory" / "Agent_DIgSILENT.py"
agent_spec = importlib.util.spec_from_file_location("Agent_DIgSILENT", agent_path)
if agent_spec is None or agent_spec.loader is None:
    raise SystemExit(f"cannot import packaged PowerFactory agent: {agent_path}")
agent_module = importlib.util.module_from_spec(agent_spec)
agent_spec.loader.exec_module(agent_module)
agent = agent_module.DIgSILENTAgent
component_types = (
    "transformer", "overhead_line", "underground_cable",
    "external_grid", "load", "synchronous_machine", "grounding",
)
for label in component_types:
    result = agent.list_evemtbench_components(label)
    if not result.get("success"):
        raise SystemExit(f"installed-wheel {label} listing failed: {result.get('message')}")
    if result.get("returned_count", 0) < 1:
        raise SystemExit(f"installed-wheel {label} listing returned no catalog entries")
    if not result.get("creation_parameters") or "available_filters" not in result:
        raise SystemExit(f"installed-wheel {label} listing omitted parameter discovery")
    if label == "load":
        inputs = result["creation_parameters"]
        if inputs["load_model"].get("default") != "constant_power" or inputs["type_name"].get("default") != "":
            raise SystemExit("installed-wheel load listing omitted optional ZIP creation inputs")
        mapping = result.get("powerfactory", {})
        if "zip_rms" not in mapping.get("supported_load_models", []):
            raise SystemExit("installed-wheel load listing omitted restricted RMS ZIP mode")
        if mapping.get("rms_zip_model", {}).get("type_attributes", {}).get("loddy") != 100:
            raise SystemExit("installed-wheel RMS ZIP mapping omitted explicit RMS settings")
        rms = mapping["rms_zip_model"]
        if not all(record in rms.get("validation", "") for record in ("FT-37", "FT-38")):
            raise SystemExit("installed-wheel RMS ZIP validation status is outdated")
        if "full sampled domain" not in rms.get("limitations", ""):
            raise SystemExit("installed-wheel RMS ZIP status omitted sampled-domain limits")
    if label == "transformer":
        inputs = result["creation_parameters"]
        if inputs["saturation_model"].get("default") != "unchanged":
            raise SystemExit("installed-wheel transformer listing changed the saturation default")
        if result.get("partial_table_12_mapping", {}).get("seed") != 42:
            raise SystemExit("installed-wheel transformer listing omitted fixed saturation scope")
        if "FT-42" not in result["partial_table_12_mapping"].get("validation", ""):
            raise SystemExit("installed-wheel transformer saturation status omitted integrated readback")
        if inputs["zero_sequence_model"].get("default") != "unchanged":
            raise SystemExit("installed-wheel transformer listing changed the default zero-sequence mode")
        yzn = result.get("restricted_yzn_creation", {})
        if yzn.get("option") != "zero_sequence_model=yzn_ft60" or len(yzn.get("profiles", {})) != 56:
            raise SystemExit("installed-wheel listing omitted the 56 FT-60 Yzn profiles")
        if inputs["yzn_profile"].get("default") is not None or not inputs["yzn_profile"].get("nullable"):
            raise SystemExit("installed-wheel listing omitted the optional Yzn profile input")
        ynyn = result.get("restricted_ynyn_author_creation", {})
        delta = result.get("restricted_ynyn_physical_delta_creation", {})
        if delta.get("physical_internal_delta") is not True or set(delta.get("controls", {})) != {"C3D1", "C3D4", "C5D1", "C5D4"}:
            raise SystemExit("installed-wheel listing omitted physical-delta diagnostic controls")
        if inputs["physical_delta_control"].get("default") is not None or not inputs["physical_delta_control"].get("nullable"):
            raise SystemExit("installed-wheel listing changed physical-delta default")
        if "FT-54" not in delta.get("validation", ""):
            raise SystemExit("installed-wheel physical-delta scope omitted bounded FT-54 readback")
        if ynyn.get("physical_internal_delta") is not False or len(ynyn.get("midpoint_rows", [])) != 4:
            raise SystemExit("installed-wheel transformer listing omitted restricted YNyn scope")
        if not inputs["r0_r1_ratio"].get("nullable") or not result.get("partial_table_10_mapping"):
            raise SystemExit("installed-wheel transformer listing omitted partial zero-sequence discovery")
        if result["partial_table_10_mapping"].get("nominal_frequencies_hz") != [50.0, 60.0]:
            raise SystemExit("installed-wheel transformer listing omitted 50/60 Hz equivalent support")
        if result["partial_table_10_mapping"].get("nominal_frequency_hz") != 60.0:
            raise SystemExit("installed-wheel transformer listing omitted the legacy 60 Hz scalar")
        broader = result["partial_table_10_mapping"].get("additional_restricted_modes", [])
        if {p["model"] for p in broader} != {"dyn5_equivalent", "ynd11_25_equivalent"}:
            raise SystemExit("installed-wheel transformer listing omitted bounded FT-44 modes")
        status = result["partial_table_10_mapping"].get("additional_mode_constraints", "")
        if "FT-45 compiled pasted evidence" not in status or "not supplied" not in status:
            raise SystemExit("installed-wheel transformer listing omitted bounded FT-45 status/capture gaps")
        midpoint = result.get("table10_midpoint_creation", {})
        if midpoint.get("model") != "table10_midpoint" or not inputs["delta_sampling_branch"].get("nullable"):
            raise SystemExit("installed-wheel listing omitted the Table 10 midpoint opt-in")
        extension = result.get("table10_table12_extension", {})
        if extension.get("saturation_model") != "table12_polynomial" or "FT-65" not in extension.get("validation", ""):
            raise SystemExit("installed-wheel listing omitted the Table 10 to 12 extension status")
        if "FT-69 and FT-70" not in extension.get("service_state", ""):
            raise SystemExit("installed-wheel listing omitted the status of creation in service")
        author_table = result["saturation"].get("author_table", {})
        if (author_table.get("saturation_model") != "table12_author_table"
                or any(s not in author_table.get("validation", "") for s in ("FT-67", "FT-68"))):
            raise SystemExit("installed-wheel listing omitted the saturation table of the author script")
        star_point = result.get("star_point_resistance", {})
        if star_point.get("option") not in inputs or "FT-66" not in star_point.get("validation", ""):
            raise SystemExit("installed-wheel listing omitted the star point resistance option")
        block = result.get("restricted_block_creation", {})
        if block.get("high_voltage_choices_kv") != [110, 345] or len(block.get("ratings", [])) != 18:
            raise SystemExit("installed-wheel listing omitted restricted block voltage/nameplate scope")
        if any(s not in block.get("validation", "") for s in ("FT-46", "FT-47", "unavailable")):
            raise SystemExit("installed-wheel block status omitted FT-46/FT-47 and capture gaps")
        if not inputs["generator_rated_power_mva"].get("nullable") or not inputs["high_voltage_kv"].get("nullable"):
            raise SystemExit("installed-wheel listing omitted optional explicit block inputs")
    if label == "grounding":
        if result["creation_parameters"]["out_of_service"].get("default") is not True:
            raise SystemExit("installed-wheel grounding listing changed the out-of-service default")
        if "FT-66" not in result.get("powerfactory", {}).get("status", ""):
            raise SystemExit("installed-wheel grounding listing omitted the validation status")
    if label == "synchronous_machine":
        status = result.get("powerfactory", {}).get("status", "")
        if "FT-39" not in status or "no dynamic simulation" not in status:
            raise SystemExit("installed-wheel machine status omitted the bounded FT-39 retest")

print(
    f"Wheel catalog smoke test passed: {len(CATALOGS)} JSON catalogs loaded "
    f"and {len(component_types)} unified catalog listings succeeded from {catalog_root}"
)
