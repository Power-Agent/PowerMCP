"""Materialize one gated endpoint batch from the unmodified FT-57 candidate."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE=Path(__file__).resolve().parent


def prerequisite(path):
    raw=Path(path).read_bytes();d=json.loads(raw.decode('utf-8-sig'))
    for key in ('success','diagnostic_completed','validation_passed','restored','cleanup_ok',
                'existing_recorded_fields_and_inventory_unchanged'):
        if d.get(key) is not True:raise ValueError('FT-57 gate not satisfied: '+key)
    if d.get('remaining_objects')!=[] or d.get('calculation_executions')!=1008:
        raise ValueError('FT-57 counts/cleanup differ')
    if d.get('defaults_changed') is not False or d.get('creator_support_changed') is not False:
        raise ValueError('FT-57 support/default disclosure differs')
    expected=json.loads((HERE/'seed/fault_bundle_manifest.json').read_text(encoding='utf-8'))
    frozen=json.loads((HERE/'seed/lossy_fault_validation_plan.json').read_text(encoding='utf-8'))
    if d.get('plan')!=frozen:raise ValueError('FT-57 frozen plan differs')
    runtime=d.get('script_sha256',{})
    if len(runtime)!=21 or any(n not in expected or expected[n]!=h for n,h in runtime.items()):
        raise ValueError('FT-57 exact runtime provenance differs')
    if d.get('existing_before')!=d.get('existing_after'):raise ValueError('FT-57 context/commands differ')
    cases=d.get('cases',[])
    if len(cases)!=26 or not all(c.get('measurements_completed') is True and c.get('reference_passed') is True
        and len(c.get('rows',[])) in (4,8) and all(r.get('reference_passed') is True for r in c['rows'])
        and all(r.get('passed') is True for r in c.get('loss_differentials',[])) for c in cases):
        raise ValueError('FT-57 rows/references incomplete')
    return raw,hashlib.sha256(raw).hexdigest()


def replace_once(text,before,after):
    if text.count(before)!=1:raise ValueError('Seed patch context differs: '+before[:70])
    return text.replace(before,after)


def prepare(gate,endpoint,target):
    if endpoint not in ('low','high'):raise ValueError('Unknown endpoint')
    raw,gate_hash=prerequisite(gate)
    target=Path(target)
    if target.exists():raise ValueError('Fresh standalone destination required; never overwrite')
    original=HERE/'seed'
    manifest=json.loads((original/'fault_bundle_manifest.json').read_text(encoding='utf-8'))
    for n,h in manifest.items():
        if hashlib.sha256((original/n).read_bytes()).hexdigest()!=h:raise ValueError('Seed hash mismatch: '+n)
    target.mkdir(parents=True)
    for n in manifest:shutil.copyfile(original/n,target/n)
    shutil.copyfile(original/'fault_bundle_manifest.json',target/'fault_bundle_manifest.json')
    plan_path=target/'lab_lossy_fault_plan.py'
    text=plan_path.read_text(encoding='utf-8')
    text=replace_once(text,"c['loss_sample']=='mid'","c['loss_sample']=='"+endpoint+"'")
    plan_path.write_text(text,encoding='utf-8')
    runner=target/'lab_lossy_fault_response_check.py'
    text=runner.read_text(encoding='utf-8')
    # Keep the original FT-56 hash/acceptance gate intact. Add a second exact
    # successful FT-57 gate; never substitute an unchecked later-run summary.
    before="        prior=load_gate()"
    after=(before+"\n        gate_raw=(HERE/'FT57_prerequisite.json').read_bytes()\n"
        "        if base.sha(gate_raw)!='"+gate_hash+"': raise RuntimeError('Exact successful FT-57 prerequisite changed')\n"
        "        report['FT57_prerequisite_sha256']='"+gate_hash+"'\n"
        "        report['loss_endpoint']='"+endpoint+"'")
    text=replace_once(text,before,after)
    text=replace_once(text,"'lab_lossy_fault_plan.py','lossy_fault_validation_plan.json',GATE_FILE)",
        "'lab_lossy_fault_plan.py','lossy_fault_validation_plan.json',GATE_FILE,'FT57_prerequisite.json','endpoint_source_changes.json')")
    text=text.replace('FT-57 candidate','Endpoint '+endpoint+' candidate').replace('FT-57 isolated','Endpoint '+endpoint+' isolated')
    text=text.replace("stem='LOSSY_FAULT_RESPONSE_'","stem='LOSSY_FAULT_ENDPOINT_"+endpoint.upper()+"_'")
    runner.write_text(text,encoding='utf-8')
    (target/'FT57_prerequisite.json').write_bytes(raw)
    # Materialize the exact plan in a fresh process, so no cached helper can
    # substitute another folder's endpoint selection.
    import subprocess
    subprocess.run([sys.executable,'-B','-c',
        "import json,lab_lossy_fault_plan as p; from pathlib import Path; Path('lossy_fault_validation_plan.json').write_text(json.dumps(p.make_plan('.'),indent=2)+'\\n',encoding='utf-8')"],cwd=str(target),check=True)
    (target/'endpoint_source_changes.json').write_text(json.dumps(dict(endpoint=endpoint,gate_sha256=gate_hash,
        seed_runner_sha256=manifest['lab_lossy_fault_response_check.py'],
        seed_plan_sha256=manifest['lab_lossy_fault_plan.py'],
        changes=['Only selected loss_sample changes; unchanged leakage/cases/references/acceptance',
            'Additional exact successful FT-57 gate; endpoint output prefix'],
        support_changed=False,defaults_changed=False),indent=2)+'\n',encoding='utf-8')
    files=sorted(p.name for p in target.iterdir() if p.is_file() and p.name!='fault_bundle_manifest.json')
    hashes={n:hashlib.sha256((target/n).read_bytes()).hexdigest() for n in files}
    (target/'fault_bundle_manifest.json').write_text(json.dumps(hashes,indent=2)+'\n',encoding='utf-8')
    return target


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ft57',required=True);p.add_argument('--endpoint',choices=('low','high'),required=True)
    p.add_argument('--target',required=True)
    a=p.parse_args();print(prepare(a.ft57,a.endpoint,a.target))
