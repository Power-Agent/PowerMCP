"""Revised FT-56: unchanged cases/reference/tolerances; verified temporary solver limits."""
import copy
import json
import math
import re
import sys
import uuid
import zipfile
from datetime import datetime,timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import lab_lossy_linear_response_check as base

GATE_FILE='LOSSY_SOLVER_ACCURACY_20261206T145242Z_b662abc0.json'
GATE_SHA256='a183e7c81985f704e2df2fd6c50c031a61369ec89ca8f139fb7e1ba4b3c490b5'
TARGET_KVA=.001
SCALE_TO_KVA={'VA':.001,'kVA':1.,'MVA':1000.}
CANDIDATES=('errlf','allowedBusErrMv','allowedBusErrLv','erreq','errlf1','errlf2','errlf3','errlf_hv','errlf_mv','errlf_lv',
    'errlf_h','errlf_m','errlf_l','errlfhv','errlfmv','errlflv',
    'errlfbus','errlf_bus','errlfbus_hv','errlfbus_mv','errlfbus_lv',
    'errlfp','errlfq','epslf','itrlx')
LEVELS={'HV':r'\bHV\b|\bhigh[- ]voltage\b','MV':r'\bMV\b|\bmedium[- ]voltage\b',
        'LV':r'\bLV\b|\blow[- ]voltage\b'}
RUNTIME=base.RUNTIME+('lab_lossy_linear_accurate_batch.py',GATE_FILE,
    'original_lab_lossy_linear_response_check.py.txt','lossy_accuracy_core_changes.patch')


def load_gate():
    raw=(HERE/GATE_FILE).read_bytes()
    if base.sha(raw)!=GATE_SHA256:
        raise RuntimeError('Exact successful solver-diagnostic JSON hash mismatch')
    d=json.loads(raw.decode('utf-8-sig'))
    if not (d.get('success') is True and d.get('diagnostic_completed') is True
            and d.get('classification')=='accuracy_sensitive_residual' and d.get('calculation_executions')==11
            and d.get('tightest_reference_passed') is True and d.get('restored') is True
            and d.get('cleanup_ok') is True and d.get('remaining_objects')==[]
            and d.get('existing_recorded_fields_and_inventory_unchanged') is True):
        raise RuntimeError('Solver-accuracy diagnostic lacks expected verified outcome/safety')
    if d['tolerances']!=base.TOLERANCES or d['control']!=base.plan.profiles(HERE)['controls'][0]:
        raise RuntimeError('Acceptance or first control changed')
    for name,h in d['prior_run']['script_sha256'].items():
        filename='original_lab_lossy_linear_response_check.py.txt' if name=='lab_lossy_linear_response_check.py' else name
        if base.sha((HERE/filename).read_bytes())!=h:
            raise RuntimeError('Original reference/plan/helper hash differs: '+name)
    hv=[e for e in d['verified_accuracy_controls'] if e['attribute']=='errlf']
    if len(hv)!=1 or hv[0]['unit']!='kVA' or hv[0]['value']!=1.:
        raise RuntimeError('Prior verified HV control differs')
    successful=[r for r in d['rows'] if r.get('accuracy_factor')==.001]
    if len(successful)!=2 or not all(r['passed'] for r in successful):
        raise RuntimeError('Prior tightest repeats incomplete')
    return d


def discover(command):
    entries=[]
    for key in CANDIDATES:
        entry=dict(attribute=key,verified=False,level=None)
        entries.append(entry)
        try:
            value=command.GetAttribute(key)
            entry['value']=value if isinstance(value,(str,int,float,bool,type(None))) else repr(value)
            description=str(command.GetAttributeDescription(key))
            unit=str(command.GetAttributeUnit(key)).strip()
            entry.update(description=description,unit=unit)
            levels=[level for level,pattern in LEVELS.items() if re.search(pattern,description,re.I)]
            text=description.casefold()
            if (key!='erreq' and isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0
                    and unit in SCALE_TO_KVA and len(levels)==1 and 'bus' in text
                    and bool(re.search(r'equation|power',text))
                    and bool(re.search(r'error|toleran|accuracy|mismatch',text))
                    and not bool(re.search(r'controller|iteration|damping|tap control',text))):
                entry.update(verified=True,level=levels[0],value_kva=value*SCALE_TO_KVA[unit])
        except Exception as exc:
            entry['error']=str(exc)
    return entries


def preflight(command,report,save):
    report.update(test='FT-56 revised lossy linear-response batch',solver_accuracy_preflight_passed=False,
                  solver_accuracy_target_kva=TARGET_KVA,solver_accuracy_guard_checks=0,
                  user_reported_attribute_names=dict(HV='errlf',MV='allowedBusErrMv',LV='allowedBusErrLv',
                      model_equations_read_only='erreq',source='User-reported dialog attribute tooltips; native metadata must still verify bus controls'))
    if (command.GetClassName()!='ComLdf' or command.GetParent().GetClassName()!='IntCase'
            or not re.search(r'\\MCP Lossy [0-9a-f]{8}\.IntCase$',base.engine.name(command.GetParent()))
            or base.engine.name(command)!=report['temporary_command']['path']):
        raise RuntimeError('Refuse accuracy writes outside the newly owned temporary command')
    if Path(base.__file__).resolve()!=(HERE/'lab_lossy_linear_response_check.py').resolve():
        raise RuntimeError('Cached batch helper from another folder; restart PowerFactory')
    prior=load_gate()
    report['solver_accuracy_basis']=dict(json_sha256=GATE_SHA256,classification=prior['classification'],
        prior_verified_hv_metadata=prior['verified_accuracy_controls'],
        limitation='0.001 kVA passed the prior fixed HV case. MV/LV settings are metadata-verified here, not claimed previously tested.')
    report['solver_accuracy_discovery']=discover(command)
    save(report)
    chosen={}
    for level in LEVELS:
        matches=[e for e in report['solver_accuracy_discovery'] if e['verified'] and e['level']==level]
        if len(matches)!=1:
            raise RuntimeError('Need exactly one metadata-verified '+level+' bus-equation control; found '+str(len(matches))+'; no calculations allowed')
        chosen[level]=matches[0]
    # All three levels must be unambiguous before any solver-control write.
    writes=[]
    report['solver_accuracy_writes']=writes
    for level,e in chosen.items():
        native_target=min(e['value'],TARGET_KVA/SCALE_TO_KVA[e['unit']])
        audit=dict(level=level,attribute=e['attribute'],unit=e['unit'],description=e['description'],
                   original=e['value'],requested=native_target,retained=None,
                   action='retain_stricter_native_default' if native_target==e['value'] else 'tighten_temporary_command')
        writes.append(audit)
        save(report)
        if native_target<e['value']:
            code=command.SetAttribute(e['attribute'],native_target)
            audit['native_write_return']=code
            if code not in (0,None): raise RuntimeError('Accuracy write rejected: '+e['attribute'])
            code=command.WriteChangesToDb()
            audit['native_commit_return']=code
            if code not in (0,None): raise RuntimeError('Accuracy commit rejected: '+e['attribute'])
        audit['retained']=float(command.GetAttribute(e['attribute']))
        audit['retained_kva']=audit['retained']*SCALE_TO_KVA[e['unit']]
        if not (0<audit['retained']<=e['value'] and math.isclose(audit['retained'],native_target,rel_tol=1e-6,abs_tol=0.)
                and audit['retained_kva']<=TARGET_KVA*(1+1e-6)):
            raise RuntimeError('Accuracy target rejected/clamped; do not fit or loosen: '+e['attribute'])
        save(report)
    expected_tolerances=copy.deepcopy(base.TOLERANCES)
    def guard():
        if base.TOLERANCES!=expected_tolerances or report['tolerances']!=prior['tolerances']:
            raise RuntimeError('Acceptance tolerances changed; no calculation allowed')
        observed={}
        report['solver_accuracy_last_check']=observed
        if report['cases'] and report['cases'][-1]['rows']:
            report['cases'][-1]['rows'][-1]['solver_accuracy_readbacks']=observed
        for e in writes:
            native=dict(attribute=e['attribute'],unit=str(command.GetAttributeUnit(e['attribute'])).strip(),
                description=str(command.GetAttributeDescription(e['attribute'])),value=float(command.GetAttribute(e['attribute'])))
            observed[e['level']]=native
            if (native['unit']!=e['unit'] or native['description']!=e['description']
                    or not math.isclose(native['value'],e['retained'],rel_tol=1e-6,abs_tol=0.)):
                raise RuntimeError('Verified solver accuracy changed; no calculation allowed')
        report['solver_accuracy_guard_checks']+=1
    report['solver_accuracy_preflight_passed']=True
    report['temporary_command']['verified_accuracy_readbacks']={e['level']:dict(attribute=e['attribute'],unit=e['unit'],value=e['retained']) for e in writes}
    save(report)
    return guard


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None: raise RuntimeError('Run interactively with MCP stopped')
    manifest=json.loads((HERE/'accurate_batch_manifest.json').read_text(encoding='utf-8'))
    for name,h in manifest.items():
        if base.sha((HERE/name).read_bytes())!=h: raise RuntimeError('Bundle hash mismatch: '+name)
    folder=HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    stem='LOSSY_LINEAR_ACCURATE_BATCH_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    hashes={n:base.sha((HERE/n).read_bytes()) for n in RUNTIME}
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in RUNTIME: z.write(HERE/name,name)
        z.write(HERE/'accurate_batch_manifest.json','accurate_batch_manifest.json')
        z.writestr('runtime_manifest.json',json.dumps(hashes,indent=2))
    archive_hash=base.sha(archive.read_bytes())
    output=folder/(stem+'.json')
    with output.open('x',encoding='utf-8') as f: f.write('{"success":false,"status":"Started; incomplete until final result"}\n')
    def save(data):
        base.batch.write_checkpoint(output,base.common.sanitize(dict(data,script_sha256=hashes,
            configured_scripts_zip=archive.name,configured_scripts_zip_sha256=archive_hash)))
    report=base.run(app,save,command_preflight=preflight)
    app.PrintPlain('LOSSY_LINEAR_ACCURATE_BATCH_RESULT_FILE: '+str(output))
    app.PrintPlain('LOSSY_LINEAR_ACCURATE_BATCH_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','error','phase','solver_accuracy_preflight_passed',
        'calculation_executions','restored','cleanup_ok','remaining_objects','existing_recorded_fields_and_inventory_unchanged')}))


if __name__=='__main__': main()
