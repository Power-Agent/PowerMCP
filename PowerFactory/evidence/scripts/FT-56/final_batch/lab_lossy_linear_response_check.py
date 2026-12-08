"""FT-56 candidate: isolated balanced load flow only; no creator/default changes."""
import hashlib
import json
import math
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_lossy_linear_plan as plan
import lab_lossy_linear_reference as analytical
import lab_table10_linear_block_check as batch
import lab_ynyn_physical_delta_check as physical

engine, common = batch.engine, batch.common
RUNTIME = ('lab_lossy_linear_response_check.py','lab_lossy_linear_plan.py','lab_lossy_linear_reference.py',
    'lab_table10_linear_block_check.py','lab_linear_transformer_plan.py',
    'lab_transformer_zero_sequence_mapping_check.py','lab_transformer_earth_fault_reference_check.py',
    'lab_ynyn_physical_delta_check.py','lab_ynyn_internal_delta_mapping_check.py',
    'evemtbench_author_generate_trafo_lib.py.txt','lossy_linear_validation_plan.json','lab_lossy_config.json')
TYPE_FIELDS = tuple(dict.fromkeys(batch.TYPE_FIELDS + physical.native.EXTRA_FIELDS + ('nntap0',)))
TOLERANCES = dict(voltage=dict(relative=1e-5,absolute=1e-5), current=dict(relative=.005,absolute=1e-7),
                  power=dict(relative=.005,absolute=2e-6))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_config():
    return json.loads((HERE/'lab_lossy_config.json').read_text(encoding='utf-8'))


def origins():
    modules = ((plan,'lab_lossy_linear_plan.py'),(analytical,'lab_lossy_linear_reference.py'),
        (batch,'lab_table10_linear_block_check.py'),(batch.plan,'lab_linear_transformer_plan.py'),
        (common,'lab_transformer_zero_sequence_mapping_check.py'),(engine,'lab_transformer_earth_fault_reference_check.py'),
        (physical,'lab_ynyn_physical_delta_check.py'),(physical.native,'lab_ynyn_internal_delta_mapping_check.py'))
    for module, name in modules:
        if Path(module.__file__).resolve() != (HERE/name).resolve():
            raise RuntimeError('Cached helper from another folder; save work and restart interactive PowerFactory')
    if physical.native.common is not common or plan.author is not batch.plan:
        raise RuntimeError('Mixed helper instances')


def state(app):
    d = batch.state(app)
    project = app.GetActiveProject()
    d['types'] = {engine.name(o):{k:o.GetAttribute(k) for k in TYPE_FIELDS}
                  for o in project.GetContents('*.TypTr2',1) or []}
    prefix = engine.name(app.GetProjectFolder('netdat'))+'\\'
    d['ElmLod'] = {engine.name(o):{k:engine.name(v) if hasattr(v,'GetFullName') else v
        for k in ('bus1','typ_id','outserv','plini','qlini','scale0') for v in [o.GetAttribute(k)]}
        for o in project.GetContents('*.ElmLod',1) or [] if engine.name(o).startswith(prefix)}
    return d


def configure(typ, c):
    transitions=[]
    if c['family']=='physical_delta':
        x1=math.sqrt(.15**2-.00405**2)
        control=dict(limbs=c['limbs'],frequency_hz=c['frequency_hz'],
            hv=complex(.0015,.35*x1),lv=complex(.00255,.65*x1),
            tertiary=c['delta_impedance_scale']*complex(.0009,.18))
        detail=physical.configure_copy(typ,control,transitions)
        if not math.isclose(c['r1'],.00405,abs_tol=1e-12) or not math.isclose(c['x1'],x1,abs_tol=1e-12):
            raise RuntimeError('Physical-delta positive-sequence control changed')
    else:
        detail=batch.configure(typ,c,linear=True)
    # Explicit, fixed leakage split; not fitted to output. Lossless first control.
    engine.set_values(typ, dict(itrdr=.5,itrdl=.5,pfe=0.,curmg=0.))
    units={key:str(typ.GetAttributeUnit(key)).strip() for key in ('strn','pfe','curmg','utrn_h','utrn_l','frnom','r1pu','x1pu')}
    expected_units=dict(strn='MVA',pfe='kW',curmg='%',utrn_h='kV',utrn_l='kV',frnom='Hz',r1pu='p.u.',x1pu='p.u.')
    if units!=expected_units:
        raise RuntimeError('Unexpected type-input units: '+str(units))
    detail.update(physical_write_transitions=transitions,
                  retained={k:typ.GetAttribute(k) for k in TYPE_FIELDS},input_units=units)
    return detail


def read(obj, key, unit, captures):
    entry=dict(object=engine.name(obj), attribute=key, expected_unit=unit)
    captures.append(entry)
    try:
        entry['unit']=str(obj.GetAttributeUnit(key)).strip()
        try:
            entry['description']=obj.GetAttributeDescription(key)
        except Exception:
            entry['description']=None
        value=float(obj.GetAttribute(key))
        entry['value']=value
        if entry['unit']!=unit or not math.isfinite(value):
            raise RuntimeError('Wrong unit or non-finite result')
        return value
    except Exception as exc:
        entry['error']=str(exc)
        raise RuntimeError('Required result channel unavailable/invalid: '+key+' on '+engine.name(obj)) from exc


def compare(actual, expected):
    checks={}
    for key, wanted in expected.items():
        group='voltage' if key.endswith('_u_pu') else 'current' if key.endswith('_i_ka') else 'power'
        tolerance=TOLERANCES[group]
        passed=math.isclose(actual[key],wanted,rel_tol=tolerance['relative'],abs_tol=tolerance['absolute'])
        checks[key]=dict(actual=actual[key],reference=wanted,absolute_error=abs(actual[key]-wanted),
                        relative_error=None if wanted==0 else abs((actual[key]-wanted)/wanted),passed=passed)
    return checks


def run(app, save, command_preflight=None):
    report=dict(test='FT-56 lossy linear-response candidate',success=False,phase='preflight',
        environment=dict(python_version=sys.version,python_executable=sys.executable,
                         declared_target='Lab PowerFactory 2026; other versions not validated'),
        creator_support_changed=False,defaults_changed=False,cases=[],calculation_executions=0,
        restored=False,cleanup_ok=False,remaining_objects=[],tolerances=TOLERANCES,
        limitations=['Balanced fundamental-frequency load flow only; no new supported creator configuration.',
            'Yzn, ground-fault/loss interactions, physical core effects, saturation, RMS/EMT, inrush, remanence and hysteresis remain unvalidated/unsupported.',
            'Native 3/5-limb selectors and physical-delta passive equivalents do not establish physical magnetic-core or tertiary-rating behavior.',
            'Loss endpoints hold midpoint leakage fixed; not all sampled loss/impedance combinations or source RNG reproduction.',
            'Block voltage selection follows author transformer-MVA rules, not a change to the API generator-MVA/HV selection policy.',
            'Current magnitudes and complex powers do not certify vector-group clock-angle or phase waveforms.',
            'Original recorded fields/context/inventories are checked, not every native attribute. Native result caches may be invalidated.',
            'Stop on any unit/channel/reference failure; retain partial JSON and cleanup results. Never fit inputs/tolerances to measurements.'])
    roots=[]
    accuracy_guard=None
    before=original_case=project=None
    try:
        origins()
        try:
            report['environment']['powerfactory_version']=str(app.GetVersion())
        except Exception as exc:
            report['environment']['powerfactory_version_query_error']=str(exc)
        config=load_config()
        batch.PROJECT=config['project']
        if config['study_case']!='Case 1':
            raise RuntimeError('Only existing Case 1 allowed')
        declared=plan.profiles(HERE)
        frozen=json.loads((HERE/'lossy_linear_validation_plan.json').read_text(encoding='utf-8'))
        if frozen!=declared:
            raise RuntimeError('Frozen plan mismatch; do not bypass')
        report['plan']=declared
        before=state(app)
        report['existing_before']=before
        project,original_case=app.GetActiveProject(),app.GetActiveStudyCase()
        source_path=batch.PROJECT+r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\EvEMTBench Test Type 110-20.TypTr2'
        source=[o for o in project.GetContents('*.TypTr2',1) or [] if engine.name(o)==source_path]
        if len(source)!=1:
            raise RuntimeError('Existing type-library parent absent or ambiguous; never create a substitute')
        parent=source[0].GetParent()
        tag='MCP Lossy '+uuid.uuid4().hex[:8]
        def create(owner, cls, label, root=False):
            path=engine.name(owner)+'\\'+label+'.'+cls
            if owner.GetContents(label+'.'+cls,0):
                raise RuntimeError('Temporary name collision')
            if root:
                roots.append(path)
            obj=owner.CreateObject(cls,label)
            if obj is None or engine.name(obj)!=path:
                raise RuntimeError('Unexpected created object identity')
            return obj
        save(report)
        case=create(app.GetProjectFolder('study'),'IntCase',tag,True)
        engine.command(case,'Activate')
        for grid0 in engine.network_grids(app):
            engine.command(grid0,'Deactivate')
        grid=create(app.GetProjectFolder('netdat'),'ElmNet',tag,True)
        engine.command(grid,'Activate')
        def isolated():
            if (engine.name(app.GetActiveStudyCase())!=engine.name(case) or app.GetActiveScenario() is not None
                    or engine.active_grids(app)!=[engine.name(grid)]):
                raise RuntimeError('Isolation lost; do not calculate original networks')
            if accuracy_guard is not None:
                accuracy_guard()
        isolated()
        buses={side:create(grid,'ElmTerm',side) for side in ('HV','LV')}
        def cub(bus,label):
            c=create(bus,'StaCubic',label)
            sw=create(c,'StaSwitch','Switch')
            engine.set_values(sw,dict(aUsage='cbk',on_off=1))
            return c
        tr=create(grid,'ElmTr2','Temporary transformer')
        engine.set_values(tr,dict(outserv=1,bushv=cub(buses['HV'],'Transformer'),buslv=cub(buses['LV'],'Transformer'),
            neutConfig=0,re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.))
        supplies={}
        loads={}
        for side in ('HV','LV'):
            supplies[side]=create(grid,'ElmXnet','Slack '+side)
            engine.set_values(supplies[side],dict(bus1=cub(buses[side],'Slack'),outserv=1,bustp='SL',usetp=1.))
            loads[side]=create(grid,'ElmLod','PQ '+side)
            engine.set_values(loads[side],dict(bus1=cub(buses[side],'Load'),outserv=1,typ_id=None,plini=0.,qlini=0.,scale0=1.))
        ldf=create(case,'ComLdf','Balanced lossy reference')
        engine.set_values(ldf,dict(iopt_net=0,iopt_at=0,iopt_pq=0))
        report['temporary_command']=dict(path=engine.name(ldf),inputs={k:ldf.GetAttribute(k) for k in ('iopt_net','iopt_at','iopt_pq')})
        if command_preflight is not None:
            report['phase']='solver_accuracy_preflight'
            accuracy_guard=command_preflight(ldf,report,save)
        for index,c in enumerate(declared['controls']):
            report['phase']='configure_'+c['id']
            engine.set_values(tr,dict(outserv=1))
            engine.set_values(grid,dict(frnom=c['frequency_hz']))
            for side,kv in (('HV',c['hv']),('LV',c['lv'])):
                engine.set_values(buses[side],dict(uknom=kv,outserv=0))
            typ=create(parent,'TypTr2',tag+' Type '+str(index),True)
            case_result=dict(control=c,rows=[],passed=False)
            report['cases'].append(case_result)
            case_result['configuration']=configure(typ,c)
            engine.set_values(tr,dict(typ_id=typ,nntap=typ.GetAttribute('nntap0'),outserv=0,
                cgnd_h=0 if c['high']=='YN' else 1,cgnd_l=0 if c['low']=='YN' else 1))
            # Retain exact connections/settings, not just inferred labels.
            case_result['connections']={k:engine.name(tr.GetAttribute(k)) for k in ('typ_id','bushv','buslv')}
            case_result['supply_inputs']={s:{k:supplies[s].GetAttribute(k) for k in ('bustp','usetp')} for s in supplies}
            for lossless,loadings in ((True,(.25,)),(False,tuple(declared['loading_mva_pu']))):
                engine.set_values(typ,dict(pfe=0. if lossless else c['pfe'],curmg=0. if lossless else c['curmg']))
                common.verify(typ,dict(pfe=0. if lossless else c['pfe'],curmg=0. if lossless else c['curmg'],
                    r1pu=c['r1'],x1pu=c['x1'],itrdr=.5,itrdl=.5,itrmt=0,itrldf=0,iHyster=0,itapch=0,
                    iIntDelta=1 if c['family']=='physical_delta' else 0))
                for side in declared['supply_sides']:
                    other='LV' if side=='HV' else 'HV'
                    for s in supplies:
                        engine.set_values(supplies[s],dict(outserv=0 if s==side else 1))
                        engine.set_values(loads[s],dict(outserv=1))
                    for loading in loadings:
                        reference_control=dict(c,pfe=0.,curmg=0.) if lossless else c
                        expected,details=analytical.reference(reference_control,side,loading)
                        demand=details['load_p_mw'],details['load_q_mvar']
                        engine.set_values(loads[other],dict(plini=demand[0],qlini=demand[1],outserv=1 if loading==0 else 0))
                        row=dict(lossless_control=lossless,supply_side=side,loading_mva_pu=loading,reference=expected,
                            reference_details=details,channels=[],passed=False,
                            retained_type={k:typ.GetAttribute(k) for k in TYPE_FIELDS},
                            load_inputs={k:loads[other].GetAttribute(k) for k in ('plini','qlini','scale0','outserv')})
                        case_result['rows'].append(row)
                        for key,unit in (('plini','MW'),('qlini','Mvar')):
                            if str(loads[other].GetAttributeUnit(key)).strip()!=unit:
                                raise RuntimeError('Unexpected load-input unit: '+key)
                        report['phase']='load_flow_'+c['id']
                        save(report)
                        isolated()
                        report['calculation_executions']+=1
                        engine.command(ldf,'Execute')
                        actual={}
                        for s,port in (('HV','bushv'),('LV','buslv')):
                            actual[s+'_u_pu']=read(buses[s],'m:u','p.u.',row['channels'])
                            actual[s+'_i_ka']=read(tr,'m:I:'+port,'kA',row['channels'])
                            actual[s+'_p_mw']=read(tr,'m:P:'+port,'MW',row['channels'])
                            actual[s+'_q_mvar']=read(tr,'m:Q:'+port,'Mvar',row['channels'])
                        actual['p_loss_mw']=actual['HV_p_mw']+actual['LV_p_mw']
                        actual['q_loss_mvar']=actual['HV_q_mvar']+actual['LV_q_mvar']
                        row['actual']=actual
                        if loading:
                            actual_load=(read(loads[other],'m:P:bus1','MW',row['channels']),read(loads[other],'m:Q:bus1','Mvar',row['channels']))
                            row['actual_load_pq']=actual_load
                            for measured,wanted in zip(actual_load,demand):
                                engine.require_close(measured,wanted,'Constant-PQ load gate',rel=1e-5,absolute=2e-6)
                        row['checks']=compare(actual,expected)
                        row['passed']=all(v['passed'] for v in row['checks'].values())
                        save(report)
                        if not row['passed']:
                            raise RuntimeError('Independent T-circuit mismatch; preserve result, do not fit parameters')
            case_result['passed']=True
            # Each type remains owned until final grid-first cleanup; never delete a referenced type.
            save(report)
        lossy=sum(not r['lossless_control'] for c in report['cases'] for r in c['rows'])
        lossless=sum(r['lossless_control'] for c in report['cases'] for r in c['rows'])
        actual_counts=dict(types=len(report['cases']),lossy_rows=lossy,lossless_rows=lossless,
                           load_flow_executions=report['calculation_executions'])
        report['actual_counts']=actual_counts
        if actual_counts!=declared['planned_counts']:
            raise RuntimeError('Incomplete declared coverage')
        report.update(success=True,phase='completed')
    except Exception as exc:
        report['error']=str(exc)
    finally:
        errors=[]
        if before is not None:
            try:
                if engine.name(app.GetActiveStudyCase())!=before['case']:
                    engine.command(original_case,'Activate')
                if (engine.name(app.GetActiveStudyCase())!=before['case'] or engine.name(app.GetActiveScenario())!=before['scenario']
                        or engine.active_grids(app)!=before['active_physical_grids']):
                    raise RuntimeError('Original context/grid set not restored; retain owned objects')
                report['restored']=True
            except Exception as exc:
                errors.append('Restoration: '+str(exc))
            if report['restored']:
                for path in sorted(set(roots),key=lambda p:0 if p.endswith('.ElmNet') else 1 if p.endswith('.IntCase') else 2):
                    try:
                        for obj in [o for o in project.GetContents('*',1) or [] if engine.name(o)==path]:
                            if path.endswith('.TypTr2') and any(engine.name(o.GetAttribute('typ_id'))==path for o in project.GetContents('*.ElmTr2',1) or []):
                                raise RuntimeError('Retain type referenced by surviving transformer')
                            engine.command(obj,'Delete')
                    except Exception as exc:
                        errors.append(path+': '+str(exc))
            try:
                inventory={engine.name(o) for o in project.GetContents('*',1) or []}
                report['remaining_objects']=[p for p in roots if p in inventory]
                report['existing_after']=state(app)
                report['existing_recorded_fields_and_inventory_unchanged']=report['existing_after']==before
            except Exception as exc:
                errors.append('Preservation: '+str(exc))
            report['cleanup_ok']=report['restored'] and not errors and not report['remaining_objects']
            report['success']=report['success'] and report['cleanup_ok'] and report.get('existing_recorded_fields_and_inventory_unchanged',False)
        report['cleanup_errors']=errors
    save(report)
    return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None:
        raise RuntimeError('Run inside interactive ComPython with MCP stopped')
    # Integrity check precedes all project access and object creation.
    manifest=json.loads((HERE/'bundle_manifest.json').read_text(encoding='utf-8'))
    for filename,expected in manifest.items():
        if sha((HERE/filename).read_bytes())!=expected:
            raise RuntimeError('Bundle hash mismatch: '+filename+'; do not edit runtime files')
    folder=HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    stem='LOSSY_LINEAR_RESPONSE_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    hashes={n:sha((HERE/n).read_bytes()) for n in RUNTIME}
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in RUNTIME:
            z.write(HERE/name,name)
        z.write(HERE/'bundle_manifest.json','bundle_manifest.json')
        z.writestr('runtime_manifest.json',json.dumps(hashes,indent=2))
    archive_hash=sha(archive.read_bytes())
    output=folder/(stem+'.json')
    with output.open('x',encoding='utf-8') as f:
        f.write('{"success":false,"status":"Started; incomplete until final result"}\n')
    def save(data):
        payload=common.sanitize(dict(data,script_sha256=hashes,configured_scripts_zip=archive.name,
                                    configured_scripts_zip_sha256=archive_hash))
        batch.write_checkpoint(output,payload)
    report=run(app,save)
    app.PrintPlain('LOSSY_LINEAR_RESPONSE_RESULT_FILE: '+str(output))
    app.PrintPlain('LOSSY_LINEAR_RESPONSE_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','error','phase','calculation_executions','restored','cleanup_ok','remaining_objects','existing_recorded_fields_and_inventory_unchanged')}))


if __name__=='__main__':
    main()
