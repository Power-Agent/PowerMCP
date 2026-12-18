"""Build the frozen Yzn5 matrix and exclude already covered case identities."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import yzn_local_batch_reference as ref


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_reference(actual, expected, tolerance):
    if abs(actual-expected)>tolerance:
        raise ValueError(f"Archived anchor failed: read {actual}, expected {expected}")


def build(repo, evidence):
    path = repo/"PowerFactory/data/evemtbench_transformers.json"
    profiles = json.loads(path.read_bytes())["powerfactory"]["restricted_yzn_creation"]["profiles"]
    assert len(profiles)==56
    archived_names = (
        "yzn_unbalanced_validation_result.json", "yzn_split_validation_result.json",
        "yzn_loaded_fault_result.json", "yzn_loaded_fault_250_result.json",
        "yzn_loaded_fault_250_lossy_result.json",
    )
    docs = {name: json.loads((evidence/name).read_bytes()) for name in archived_names}
    creator = repo/"PowerFactory/evidence/FT-60_yzn_creator/yzn_creator_native_result.json"
    original_creator = json.loads(creator.read_bytes())
    original_unbalanced = docs[archived_names[0]]["attempts"][-1]
    result_160 = docs[archived_names[2]]
    assert original_creator["success"] is False
    assert original_unbalanced["success"] is False
    assert result_160["original_native_result"]["success"] is False
    assert result_160["offline_reassessment"]["success"] is True

    anchor = "Yzn5_0.16_50_low"
    corrected = ref.unbalanced(profiles[anchor])
    for key, wanted in corrected.items():
        expected = wanted if isinstance(wanted,tuple) else (wanted,)
        for value, check in zip(expected,original_unbalanced["checks"][key],strict=True):
            actual=check["actual"]
            if isinstance(actual,list):
                actual=complex(*actual)
            tol=ref.VOLTAGE_TOL_PU if "voltage" in key else max(ref.CURRENT_ABS_TOL_KA,ref.CURRENT_REL_TOL*abs(value))
            assert_reference(actual,value,tol)

    skip = {anchor: {"unbalanced": dict(evidence=archived_names[0], rerun=False,
                   reason="Full-R0/X0 offline comparison of the archived solve passes; original verdict remains false."),
                     "fault": dict(evidence=archived_names[2], rerun=False,
                   reason="Prior separate offline reassessment passes; original verdict remains false.")}}
    for name in archived_names[3:]:
        data=docs[name]
        assert data["success"] and data["matching_fault_models"]==["retained_delta_load"]
        expected=ref.fault(profiles[data["profile"]])
        for kind in ("retained_delta_load","omitted_incremental_load"):
            for key, check in data["fault_checks"][kind].items():
                assert_reference(check["expected"],expected[kind][key],1e-12)
        skip.setdefault(data["profile"],{})["fault"]=dict(evidence=name, rerun=False,
                                                            reason="Native case passed.")
    rows=[]
    for profile,c in profiles.items():
        u, f = ref.unbalanced(c), ref.fault(c)
        fa,fb=(f[k]["fault_current_ka"] for k in ("retained_delta_load","omitted_incremental_load"))
        assert abs(fa-fb)>ref.CURRENT_REL_TOL*(fa+fb)
        skipped=skip.get(profile,{})
        rows.append(dict(profile=profile,control=c,skipped=skipped,
                         modes=[m for m in ("unbalanced","fault") if m not in skipped],
                         expected=dict(unbalanced=u,fault=f)))
    assert sum(len(row["modes"]) for row in rows)==108
    return dict(frozen_at_utc=datetime.now(timezone.utc).isoformat(),
                scope="All 56 existing Yzn5 profiles. One HV-fed single-phase PQ load case and one HV-fed loaded LV SLG case per profile, with archived anchors excluded.",
                tolerances=dict(voltage_pu=ref.VOLTAGE_TOL_PU, current_relative=ref.CURRENT_REL_TOL,
                                current_absolute_ka=ref.CURRENT_ABS_TOL_KA, power_mw_mvar=1e-5),
                catalog_sha256=sha(path), reference_sha256=sha(Path(ref.__file__)),
                prior_report_hashes={name:sha(evidence/name) for name in archived_names},
                original_creator_result_sha256=sha(creator),
                prior_failed_verdicts=dict(creator_inventory=False, unbalanced_160=False, loaded_fault_160=False),
                rows=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    matrix=build(args.checkout,args.output.parent)
    with args.output.open("x",encoding="utf-8") as file:
        json.dump(matrix,file,default=ref.encode_phasor,indent=2)
        file.write("\n")

