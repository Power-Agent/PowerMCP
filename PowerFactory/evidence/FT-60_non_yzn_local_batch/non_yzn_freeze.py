"""Freeze non-Yzn creator inputs and independent references without a native connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import non_yzn_reference as ref

repo=Path(sys.argv[1])
target=Path(sys.argv[2])
sys.path.insert(0,str(repo))
from PowerFactory.evemtbench import EvEMTBenchMixin

class OfflineCatalog(EvEMTBenchMixin):
    _evemtbench_database_file=repo/"PowerFactory/data/evemtbench_transformers.json"

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def point(family,vc,mva,group,clock,mode,**kw):
    return dict(family=family, options=dict(voltage_class=vc,rated_power_mva=mva,
                vector_group=group,clock_number=clock,seed=42,zero_sequence_model=mode,**kw))

points=[
    point("Dyn5","20/0.4",.4,"Dyn",5,"dyn5_equivalent",r0_r1_ratio=1.5,x0_x1_ratio=.975),
    point("YNd11","110/20",20.,"YNd",11,"ynd11_equivalent",r0_r1_ratio=2.15,x0_x1_ratio=.925),
    point("YNd11-25","110/20",25.,"YNd",11,"ynd11_25_equivalent",r0_r1_ratio=2.15,x0_x1_ratio=.925),
]
for x0 in (7.5,2.4,55.,3.5):
    points.append(point("YNyn","380/110",100.,"YNyn",0,"ynyn_author_equivalent",
                        r0_r1_ratio=1.,x0_x1_ratio=x0))
for control in ("C3D1","C3D4","C5D1","C5D4"):
    points.append(point("Physical delta","380/110",100.,"YNyn",0,"ynyn_physical_delta_equivalent",
                        physical_delta_control=control))
for mva in (40.,200.,800.,1200.):
    for hv in (110.,345.):
        points.append(point("Block","Block",mva,"YNd",11,"unchanged",
                            high_voltage_kv=hv,generator_rated_power_mva=mva))
rows=[]
for i,p in enumerate(points):
    for hz in (50.,60.):
        params=dict(p["options"],nominal_frequency_hz=hz)
        item=OfflineCatalog._evemtbench_transformer_plan(type_name="Frozen type",**params)
        prediction=ref.predictions(item,p["family"])
        rows.append(dict(id=f"N{i+1:02d}-{int(hz)}",family=p["family"],options=params,
                         parameters=item["parameters"],expected=prediction))
assert len(rows)==38
assert sum("fault_side" in row["expected"] for row in rows)==22
evidence=[
    "FT-45_provenance.json","FT-47_provenance.json","FT-52_provenance.json","FT-54_provenance.json",
    "FT-55_table10_linear_block_lab_pc.json","FT-57_lossy_fault_response_lab_pc.json",
    "FT-59_low_loss_fault_lab_pc.json","FT-59_high_loss_fault_lab_pc.json",
    "FT-60_yzn_local_batch/native_result.json","FT-60_yzn_creator/yzn_creator_native_result.json",
]
prior={name:sha(repo/"PowerFactory/evidence"/name) for name in evidence}
manifest=dict(frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    scope="38 new creator-built fixtures. One loaded flow each, with one grounded-side Complete-method SLG fault for the 22 restricted zero-sequence fixtures.",
    excluded="Successful Yzn matrix, prior out-of-service readbacks, previous unloaded diagnostic faults and Block fault/sizing claims.",
    tolerances=dict(voltage_abs_pu=ref.VOLTAGE_ABS_PU,power_abs=ref.POWER_ABS_MVA,
                    power_relative=ref.POWER_REL,current_abs_ka=ref.CURRENT_ABS_KA,current_relative=ref.CURRENT_REL),
    loading=dict(p_pu=ref.LOAD_P_PU,q_pu=ref.LOAD_Q_PU,model="balanced delta constant impedance",
                 fault_resistance_pu=ref.FAULT_R_PU,source_mva_over_transformer=10),
    catalog_sha256=sha(OfflineCatalog._evemtbench_database_file),
    creator_sha256=sha(repo/"PowerFactory/evemtbench.py"), reference_sha256=sha(Path(ref.__file__)),
    prior_evidence_sha256=prior,rows=rows)
with target.open("x",encoding="utf-8") as file:
    json.dump(manifest,file,indent=2)
    file.write("\n")
print("Frozen 38 fixtures and 60 commands",sha(target))

