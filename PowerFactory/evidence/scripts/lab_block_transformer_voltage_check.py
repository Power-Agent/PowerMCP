"""Temporary block nameplate copies only: no element creation or calculation."""
import hashlib
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_block_voltage_mapping_helpers as mapping


def generator_voltage(generator_rated_power_mva):
    """Paper generator-MVA bands, inclusive upper bounds; no extrapolation."""
    value = generator_rated_power_mva
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 1200:
        raise ValueError("Explicit generator rating must be finite and in (0, 1200] MVA")
    return next(voltage for upper, voltage in ((40., 6.3), (200., 10.5), (800., 21.), (1200., 27.)) if value <= upper)


def profiles():
    # Explicit engineering controls, not inferred transformer/generator sizing.
    # Table 11 block-row midpoints; no seeded sampling or Table 10 mapping.
    controls = ((40., 40., 12.5, 157.5, 25., .375),
                (200., 200., 15., 630., 100., .315),
                (800., 800., 18., 1760., 400., .22),
                (1200., 1200., 18., 2160., 600., .18))
    return tuple(dict(label=f"Block {rating:g} MVA HV {hv:g} LV {generator_voltage(generator):g}",
        source="YNd", rating=rating, generator_rated_power_mva=generator, hv=hv,
        lv=generator_voltage(generator), high="YN", low="D", clock=11,
        uk=uk, pcu=pcu, pfe=pfe, curmg=curmg, limbs=3, rr=1., xr=1., mag=100.,
        interpretation="Voltage/nameplate readback control only; HV and clock are explicit engineering choices; limb/zero-sequence settings are diagnostic controls, not accepted block mappings")
        for rating, generator, uk, pcu, pfe, curmg in controls for hv in (110., 345.))


def run(app):
    old_project = mapping.PROJECT
    try:
        mapping.PROJECT = PROJECT
        report = mapping.run(app, profiles=profiles())
    finally:
        mapping.PROJECT = old_project
    report.update(scope="Sixteen temporary block TypTr2 voltage/nameplate round trips only",
        voltage_rule_basis="Paper transformer modeling paragraph: generator MVA, not transformer MVA; inclusive upper bounds 40/200/800/1200",
        high_voltage_selection="Explicit diagnostic engineering choices 110/345 kV; no automatic project voltage inference",
        calculations_run=False, creator_support_changed=False,
        limitations=["No transformer element, cubicle, source or network created; no calculation or simulation.",
                     "Only copied native types changed; all existing monitored type values/inventory/context must remain unchanged.",
                     "Transformer and generator ratings are separate explicit controls; no sizing relationship is inferred or validated.",
                     "YNd11 is an explicit engineering choice. Table 10 block ratios, physical limb/core, saturation and grounding/fault response are not validated.",
                     "Four Table 11 midpoint nameplates at eight HV/LV pairs, each at 50/60 Hz; not all ratings/seeds or voltage configurations."])
    report["success_meaning"] = "Native type voltage/nameplate retention only; not integrated creator or electrical response validation"
    return report


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError("Run in interactive ComPython with MCP stopped")
    folder = HERE / "lab_results"
    folder.mkdir(exist_ok=True)
    output = folder / ("BLOCK_VOLTAGE_MAPPING_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8] + ".json")
    with output.open("x", encoding="utf-8") as stream:
        result = run(app)
        result["script_sha256"] = {name: hashlib.sha256((HERE/name).read_bytes()).hexdigest()
            for name in (Path(__file__).name, "lab_block_voltage_mapping_helpers.py")}
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    app.PrintPlain("BLOCK_VOLTAGE_MAPPING_RESULT_FILE: " + str(output))
    app.PrintPlain(json.dumps({key:result.get(key) for key in ("success", "error", "existing_types_unchanged", "cleanup_ok", "remaining_objects")}))


if __name__ == "__main__":
    main()
