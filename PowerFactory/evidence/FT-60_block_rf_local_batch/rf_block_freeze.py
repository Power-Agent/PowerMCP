"""Freeze the Block zero-sequence fault and Rf-convention matrix without a native connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import combined_reference as ref
import rf_block_reference as rb

repo = Path(sys.argv[1])
target = Path(sys.argv[2])
sys.path.insert(0, str(repo))
from PowerFactory.evemtbench import EvEMTBenchMixin


class OfflineCatalog(EvEMTBenchMixin):
    _evemtbench_database_file = repo/"PowerFactory/data/evemtbench_transformers.json"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


here = Path(__file__).resolve().parent
combined = json.loads((here/"combined_frozen.json").read_bytes())
RF_PROFILES = ("N01-50", "N02-50", "N04-50", "N08-50")   # Dyn5, YNd11, YNyn author, physical delta
rows, sensitivity, separation = [], [], []

for c in combined["rows"]:
    if c["family"] == "Block" and c["direction"] == "reverse":
        item = OfflineCatalog._evemtbench_transformer_plan(type_name="Frozen type", **c["options"])
        assert item["parameters"] == c["parameters"]
        v = rb.block_values(item)
        cases = {"SLG": rb.fault(v, "LV", "SLG", ref.SLG_RF_PU), "LLG": rb.fault(v, "LV", "LLG", 0.)}
        # Sensitivity to the unrecorded zero-sequence split and magnetising-ratio defaults.
        worst = 0.
        for split in (rb.BLOCK_SPLIT_DEFAULTS["itrdl0"],):
            for mag in (rb.BLOCK_MIN_MAG_RATIO, 3., 10., 100., 1e6):
                vs = rb.block_values(item, split, mag)
                for kind, rf in (("SLG", ref.SLG_RF_PU), ("LLG", 0.)):
                    alt = rb.fault(vs, "LV", kind, rf)["retained_delta_load"]
                    for k, x in alt.items():
                        want = cases[kind]["retained_delta_load"][k]
                        worst = max(worst, abs(x-want)/max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(want)))
        sensitivity.append(dict(fixture=c["profile"], worst_error_over_tolerance=worst))
        gap = min(abs(cases[k]["retained_delta_load"][m]-cases[k]["omitted_incremental_load"][m]) /
                  max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(cases[k]["retained_delta_load"][m]))
                  for k in cases for m in ("transformer_hv_i0_ka",))
        rows.append(dict(id=c["profile"]+"-BLK", profile=c["profile"], family="Block", purpose="block_zero_sequence",
                         feed="LV", receiving="HV", options=c["options"], parameters=c["parameters"],
                         zero_sequence={}, powerfactory_attributes=c["powerfactory_attributes"],
                         block_readback_gate=dict(type=dict(r0pu=rb.BLOCK_R0, x0pu=rb.BLOCK_X0, **rb.BLOCK_SPLIT_DEFAULTS),
                                                  min_zx0hl_n=rb.BLOCK_MIN_MAG_RATIO,
                                                  element=rb.BLOCK_ELEMENT_DEFAULTS,
                                                  recorded_only=["zx0hl_n", "rtox0_n"]),
                         load_flow=cases["SLG"]["load_flow"], load_flow_scope="prerequisite; reverse Block LF validated",
                         cases=cases))
    if c["profile"] in RF_PROFILES and c["direction"] == "forward":
        item = OfflineCatalog._evemtbench_transformer_plan(type_name="Frozen type", **c["options"])
        assert item["parameters"] == c["parameters"]
        v = ref.values(item, c["family"])
        cases = {"LL_RF": rb.rf_candidates(v, c["feed"], "LL"), "LLG_RF": rb.rf_candidates(v, c["feed"], "LLG")}
        for k, case in cases.items():
            conv = list(case["conventions"])
            for i in range(len(conv)):
                for j in range(i+1, len(conv)):
                    a, b = case["conventions"][conv[i]], case["conventions"][conv[j]]
                    g = max(abs(a[m]-b[m])/max(ref.CURRENT_ABS_KA, ref.CURRENT_REL*abs(a[m])) for m in a)
                    separation.append(dict(fixture=c["profile"], case=k, pair=[conv[i], conv[j]], gap_over_tolerance=g))
        rows.append(dict(id=c["profile"]+"-RF", profile=c["profile"], family=c["family"], purpose="rf_convention",
                         feed=c["feed"], receiving=c["receiving"], options=c["options"], parameters=c["parameters"],
                         zero_sequence=c["zero_sequence"], powerfactory_attributes=c["powerfactory_attributes"],
                         load_flow=c["load_flow"], load_flow_scope="prerequisite; forward LF validated", cases=cases))

assert len(rows) == 20
counts = {}
for r in rows:
    for k in r["cases"]:
        counts[k] = counts.get(k, 0)+1
assert counts == {"SLG": 16, "LLG": 16, "LL_RF": 4, "LLG_RF": 4}, counts
min_sep = min(s["gap_over_tolerance"] for s in separation)
max_sens = max(s["worst_error_over_tolerance"] for s in sensitivity)
assert min_sep > 2, f"Rf conventions not separated: {min_sep}"
assert max_sens < .5, f"Block reference sensitive to unrecorded defaults: {max_sens}"

prior = dict(combined["prior_evidence_sha256"])
for n in ("FT-60_combined_local_batch/native_result.json", "FT-60_combined_local_batch/launch1_native_result.json",
          "FT-46_block_voltage_mapping_lab_pc.json", "FT-47_block_creator_readback_lab_pc.json"):
    prior[n] = sha(repo/"PowerFactory/evidence"/n)
manifest = dict(
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    scope=("20 fresh creator-built fixtures. 16 Block profiles fed from the LV side with SLG (Rf 0.02 pu) and bolted "
           "LLG faults on the earthed HV side, gated on a native readback of the PowerFactory zero-sequence defaults. "
           "4 qualified profiles (Dyn5, YNd11, YNyn author, physical delta), forward-fed, with LL and LLG at Rf 0.1 pu "
           "to identify the fault-impedance convention."),
    excluded="All previously passed cases. No Block unbalanced load flow. Load treatment for Rf cases fixed to the established retained delta load.",
    block_basis=("Creator writes no Block zero-sequence data. R0 = 0 and X0 = 0.03 pu are PowerFactory fresh-type "
                 "defaults from FT-47 (all 16 Block creations); connected HV star with zero neutral impedance from FT-46. "
                 "They are not catalogue values; a pass validates PowerFactory's response to these defaults only."),
    hypotheses=dict(block_fault_load=["retained_delta_load", "omitted_incremental_load"],
                    ll_rf=list(rb.LL_CONVENTIONS), llg_rf=list(rb.LLG_CONVENTIONS)),
    checks=dict(rf_min_separation_over_tolerance=min_sep, rf_separation=separation,
                block_max_sensitivity_over_tolerance=max_sens, block_sensitivity=sensitivity,
                sensitivity_scope="HV leakage share fixed at the verified 0.9 default; magnetising ratio zx0hl_n 1/3/10/100/1e6 (gated at >= 1)"),
    scoring="LL and LLG on m:Ikss:B and m:Ikss:C plus terminal I0; SLG on m:Ikss plus terminal I0.",
    tolerances=dict(voltage_abs_pu=ref.VOLTAGE_ABS_PU, current_relative=ref.CURRENT_REL, current_abs_ka=ref.CURRENT_ABS_KA,
                    power_relative=ref.POWER_REL, power_abs=ref.POWER_ABS_MVA),
    counts=dict(fixtures=len(rows), cases=counts, native_commands=sum(1+len(r["cases"]) for r in rows)),
    catalog_sha256=sha(OfflineCatalog._evemtbench_database_file), creator_sha256=sha(repo/"PowerFactory/evemtbench.py"),
    reference_sha256=sha(Path(rb.__file__)), base_reference_sha256=sha(Path(ref.__file__)),
    prior_evidence_sha256=prior, rows=rows)
with target.open("x", encoding="utf-8", newline="\n") as f:
    json.dump(manifest, f, indent=2, allow_nan=False)
    f.write("\n")
print("Frozen", len(rows), "fixtures", counts, "commands", manifest["counts"]["native_commands"],
      "| min Rf separation %.1fx tol | max Block sensitivity %.3fx tol" % (min_sep, max_sens), sha(target))
