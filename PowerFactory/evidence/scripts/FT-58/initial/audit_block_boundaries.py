"""Offline source selector boundaries; no extra ratings are enabled or simulated."""
import json
import math
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'seed'))
import lab_linear_transformer_plan as author


def build():
    _,source=author.source_tables(HERE/'seed')
    rows=[]
    for boundary in (40.,200.,800.,1200.):
        for sn in (math.nextafter(boundary,0.),boundary,math.nextafter(boundary,math.inf)):
            for hv in (110.,345.):
                row=dict(rating_mva=sn,hv_kv=hv,response_validated=False)
                try:
                    rule,lv,limbs,rr,xr=author.block_rule(sn,hv)
                    row.update(selector_accepts=True,rule=rule,lv_kv=lv,limbs=limbs,r0_r1=rr,x0_x1=xr)
                except ValueError as exc:row.update(selector_accepts=False,error=str(exc))
                rows.append(row)
    return dict(source=source,rows=rows,support_changed=False,defaults_changed=False,
        scope='Selector boundary audit only; synthetic neighboring ratings are NOT sampled transformer nameplates or native response evidence')


if __name__=='__main__':
    target=HERE/'offline_results';target.mkdir(exist_ok=True)
    p=target/'block_selector_boundary_audit.json'
    if p.exists():raise RuntimeError('Audit already exists; preserve it')
    p.write_text(json.dumps(build(),indent=2,allow_nan=False)+'\n',encoding='utf-8');print(p)
