"""Freeze the combined unbalanced/LL/LLG/reverse-feed matrix without a native connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import combined_reference as ref

repo = Path(sys.argv[1])
target = Path(sys.argv[2])
sys.path.insert(0, str(repo))
from PowerFactory.evemtbench import EvEMTBenchMixin


class OfflineCatalog(EvEMTBenchMixin):
    _evemtbench_database_file = repo/"PowerFactory/data/evemtbench_transformers.json"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def encode(value):
    if isinstance(value, complex):
        return [value.real, value.imag]
    raise TypeError(type(value).__name__)


here = Path(__file__).resolve().parent
previous = json.loads((here/"non_yzn_frozen.json").read_bytes())
FORWARD_FEED = {"Dyn5": "HV", "YNd11": "LV", "YNd11-25": "LV", "YNyn": "HV",
                "Physical delta": "HV", "Block": "HV", "Yzn5": "HV"}
OTHER = {"HV": "LV", "LV": "HV"}
YZN_PROFILES = ("Yzn5_0.16_50_mid", "Yzn5_0.16_60_mid", "Yzn5_0.25_50_mid", "Yzn5_0.25_60_mid")

profiles = [(r["id"], r["family"], r["options"]) for r in previous["rows"]]
for pid in YZN_PROFILES:
    _, mva, hz, _ = pid.split("_")
    profiles.append((pid, "Yzn5", dict(voltage_class="20/0.4", rated_power_mva=float(mva), vector_group="Yzn",
                     clock_number=5, seed=0, zero_sequence_model="yzn_ft60", yzn_profile=pid,
                     nominal_frequency_hz=float(hz))))

rows = []
for pid, family, options in profiles:
    item = OfflineCatalog._evemtbench_transformer_plan(type_name="Frozen type", **options)
    v = ref.values(item, family)
    for direction in ("forward", "reverse"):
        feed = FORWARD_FEED[family] if direction == "forward" else OTHER[FORWARD_FEED[family]]
        receiving = OTHER[feed]
        grounded = v["hv_grounded"] if receiving == "HV" else v["lv_grounded"]
        zero_ok = grounded and family != "Block"
        _, lf = ref.prefault(v)
        cases = {}
        if direction == "forward" and zero_ok and family != "Yzn5":
            cases["UNB"] = {h: ref.unbalanced(v, feed, h) for h in ("ideal_slack", "source_impedance")}
        cases["LL"] = ref.fault(v, feed, "LL")
        if zero_ok:
            cases["LLG"] = ref.fault(v, feed, "LLG")
            if direction == "reverse":
                cases["SLG"] = ref.fault(v, feed, "SLG")
        rows.append(dict(id=f"{pid}-{direction[0].upper()}", profile=pid, family=family, direction=direction,
                         feed=feed, receiving=receiving, options=options, parameters=item["parameters"],
                         zero_sequence=item.get("zero_sequence", {}),
                         powerfactory_attributes={k: item["powerfactory_attributes"][k]
                                                  for k in ("tr2cn_h", "tr2cn_l", "nt2ag", "itrmt")},
                         load_flow=lf, load_flow_scope=("prerequisite; forward balanced loaded LF already validated"
                                                        if direction == "forward" and family != "Yzn5" else "new"),
                         cases=cases))

counts = {}
for r in rows:
    for k in r["cases"]:
        counts[k] = counts.get(k, 0)+1
commands = sum(1 + len(r["cases"]) for r in rows)
assert len(rows) == 84 and counts == {"UNB": 22, "LL": 84, "LLG": 42, "SLG": 16}, counts

prior = dict(previous["prior_evidence_sha256"])
prior.update({"FT-60_non_yzn_local_batch/native_result.json":
              sha(repo/"PowerFactory/evidence/FT-60_non_yzn_local_batch/native_result.json"),
              "FT-60_non_yzn_local_batch/v1_native_result.json":
              sha(repo/"PowerFactory/evidence/FT-60_non_yzn_local_batch/v1_native_result.json")})
manifest = dict(
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    scope=("84 fresh creator-built fixtures (38 non-Yzn profiles and 4 Yzn5 profiles, each forward- and "
           "reverse-fed). Forward: single-phase constant-Z unbalanced LF on grounded receiving sides, bolted LL "
           "and LLG. Reverse: loaded LF, bolted LL, and SLG (Rf 0.02 pu) plus bolted LLG where the receiving "
           "side is grounded. Block zero-sequence cases stay excluded."),
    excluded=("All previously successful forward SLG and balanced loaded LF cases are not re-scored as new "
              "evidence; the forward balanced LF runs only as the Complete-method prefault prerequisite. "
              "Yzn5 unbalanced LF is already covered."),
    hypotheses=dict(
        unbalanced_slack=["ideal_slack", "source_impedance"],
        fault_load=["retained_delta_load", "omitted_incremental_load"],
        llg_ikss="m:Ikss semantics for 2pgf are unqualified; candidates phase_b_ka, phase_c_ka, earth_current_ka"),
    unqualified_native_inputs=dict(iopt_shc={"LL": "2psc", "LLG": "2pgf"},
                                   per_phase_fault_fields=["m:Ikss:A", "m:Ikss:B", "m:Ikss:C"]),
    tolerances=dict(voltage_abs_pu=ref.VOLTAGE_ABS_PU, current_relative=ref.CURRENT_REL,
                    current_abs_ka=ref.CURRENT_ABS_KA, power_relative=ref.POWER_REL, power_abs=ref.POWER_ABS_MVA),
    loading=dict(delta_load_pu=[ref.LOAD_P_PU, ref.LOAD_Q_PU], one_phase_load_pu=[ref.ONE_PHASE_P_PU, ref.ONE_PHASE_Q_PU],
                 one_phase_model="phase-A to neutral constant impedance (kpu=kqu=2)",
                 source_mva_over_transformer=ref.SOURCE_RATIO, slg_rf_pu=ref.SLG_RF_PU, ll_llg_fault_impedance="bolted"),
    counts=dict(fixtures=len(rows), cases=counts, native_commands=commands),
    catalog_sha256=sha(OfflineCatalog._evemtbench_database_file),
    creator_sha256=sha(repo/"PowerFactory/evemtbench.py"),
    reference_sha256=sha(Path(ref.__file__)),
    prior_evidence_sha256=prior, rows=rows)
with target.open("x", encoding="utf-8", newline="\n") as file:
    json.dump(manifest, file, indent=2, default=encode, allow_nan=False)
    file.write("\n")
print("Frozen", len(rows), "fixtures", counts, "commands", commands, sha(target))
