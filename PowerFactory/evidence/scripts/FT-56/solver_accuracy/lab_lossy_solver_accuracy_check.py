"""One fixed no-load case; tighter temporary solver controls, unchanged acceptance."""
import copy
import hashlib
import json
import math
import re
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import lab_lossy_linear_response_check as base
engine,common=base.engine,base.common
GATE_FILE='LOSSY_LINEAR_RESPONSE_20261206T143623Z_113d05f5.json'
GATE_SHA256='1643502905b65da70f31aaf4fe555fcf26a82413e9d2300feaabd381ca2b3fa7'
FACTORS=(.1,.01,.001)
CANDIDATES=('errlf','errlfp','errlfq','errlfs','errlfbus','errlf_bus','errlf_p','errlf_q',
            'epsl','epslf','tol_p','tol_q','tolerance','errfl','itrlx','itrlxcont')
POWER_UNITS={'VA','kVA','MVA','W','kW','MW','var','kvar','Mvar'}
RUNTIME=base.RUNTIME+('lab_lossy_solver_accuracy_check.py',GATE_FILE)


def load_gate():
    raw=(HERE/GATE_FILE).read_bytes()
    if base.sha(raw)!=GATE_SHA256:
        raise RuntimeError('Exact supplied failed-run JSON hash mismatch')
    d=json.loads(raw.decode('utf-8-sig'))
    if not (d.get('success') is False and d.get('calculation_executions')==3
            and d.get('restored') is True and d.get('cleanup_ok') is True
            and d.get('remaining_objects')==[] and d.get('existing_recorded_fields_and_inventory_unchanged') is True):
        raise RuntimeError('Prior run lacks expected safety/completion gate')
    rows=d['cases'][0]['rows']
    if len(d['cases'])!=1 or len(rows)!=3 or not all(r['passed'] for r in rows[:2]):
        raise RuntimeError('Prior run control inventory differs')
    failed={k for k,v in rows[-1]['checks'].items() if not v['passed']}
    if failed!={'LV_i_ka','LV_q_mvar'} or rows[-1]['lossless_control'] or rows[-1]['loading_mva_pu']!=0.:
        raise RuntimeError('Different failure; do not substitute another case')
    if d['tolerances']!=base.TOLERANCES:
        raise RuntimeError('Acceptance tolerances changed')
    for name,h in d['script_sha256'].items():
        if base.sha((HERE/name).read_bytes())!=h:
            raise RuntimeError('Prior runtime dependency changed: '+name)
    c=copy.deepcopy(d['cases'][0]['control'])
    if c!=base.plan.profiles(HERE)['controls'][0]:
        raise RuntimeError('Prior control differs from pinned plan')
    return c,d


def accuracy_metadata(command):
    entries=[]
    for key in CANDIDATES:
        entry=dict(attribute=key,verified_power_equation_tolerance=False)
        entries.append(entry)
        try:
            value=command.GetAttribute(key)
            entry['value']=value if isinstance(value,(str,int,float,bool,type(None))) else repr(value)
            description=str(command.GetAttributeDescription(key))
            unit=str(command.GetAttributeUnit(key)).strip()
            entry.update(description=description,unit=unit)
            text=description.casefold()
            entry['verified_power_equation_tolerance']=(isinstance(value,float) and math.isfinite(value) and value>0
                and unit in POWER_UNITS and bool(re.search(r'error|toleran|accuracy|mismatch',text))
                and bool(re.search(r'power|bus|equation|load.?flow',text))
                and not bool(re.search(r'voltage|controller|tap|iteration|damping|step size',text)))
        except Exception as exc:
            entry['error']=str(exc)
    return entries


def tighten(command, verified, factor, writes=None):
    if factor not in FACTORS:
        raise RuntimeError('Undeclared accuracy factor; never loosen tolerances')
    writes=[] if writes is None else writes
    for entry in verified:
        key=entry['attribute']
        current=command.GetAttribute(key)
        if str(command.GetAttributeUnit(key)).strip()!=entry['unit'] or str(command.GetAttributeDescription(key))!=entry['description']:
            raise RuntimeError('Fresh command accuracy metadata changed: '+key)
        if not math.isclose(current,entry['value'],rel_tol=1e-12,abs_tol=0.):
            raise RuntimeError('Fresh command accuracy default changed: '+key)
        target=entry['value']*factor
        if target<=0 or target>=current:
            raise RuntimeError('Accuracy change is not strictly tighter')
        audit=dict(attribute=key,unit=entry['unit'],original=current,requested=target,retained=None)
        writes.append(audit)
        code=command.SetAttribute(key,target)
        audit['native_write_return']=code
        if code not in (0,None):
            raise RuntimeError('Native accuracy write rejected: '+key)
        code=command.WriteChangesToDb()
        audit['native_commit_return']=code
        if code not in (0,None):
            raise RuntimeError('Native accuracy commit rejected: '+key)
        retained=float(command.GetAttribute(key))
        audit['retained']=retained
        if not math.isclose(retained,target,rel_tol=1e-6,abs_tol=0.) or not 0<retained<current:
            raise RuntimeError('Native accuracy target not retained; do not clamp or fit')
    return writes


def classification(default,tightest):
    if all(r['passed'] for r in default):
        return 'mismatch_not_reproduced'
    if any(r['passed'] for r in default):
        return 'default_repeat_sensitive_residual'
    if all(r['passed'] for r in tightest):
        return 'accuracy_sensitive_residual'
    return 'persistent_residual_requires_review'


def measure(tr,buses,c,command,side,loading,lossless,label,report,save,isolated):
    control=dict(c,pfe=0.,curmg=0.) if lossless else c
    expected,details=base.analytical.reference(control,side,loading)
    row=dict(label=label,lossless_control=lossless,supply_side=side,loading_mva_pu=loading,
             reference=expected,reference_details=details,channels=[],passed=False,
             command_path=engine.name(command),accuracy_metadata=accuracy_metadata(command),
             retained_type={k:tr.GetAttribute('typ_id').GetAttribute(k) for k in base.TYPE_FIELDS})
    report['rows'].append(row)
    save(report)
    isolated()
    report['calculation_executions']+=1
    engine.command(command,'Execute')
    actual={}
    for s,port in (('HV','bushv'),('LV','buslv')):
        actual[s+'_u_pu']=base.read(buses[s],'m:u','p.u.',row['channels'])
        for key,suffix,unit in (('I','i_ka','kA'),('P','p_mw','MW'),('Q','q_mvar','Mvar')):
            actual[s+'_'+suffix]=base.read(tr,'m:'+key+':'+port,unit,row['channels'])
    actual['p_loss_mw']=actual['HV_p_mw']+actual['LV_p_mw']
    actual['q_loss_mvar']=actual['HV_q_mvar']+actual['LV_q_mvar']
    row.update(actual=actual,checks=base.compare(actual,expected))
    row['passed']=all(x['passed'] for x in row['checks'].values())
    if not lossless:
        apparent=math.hypot(actual['LV_p_mw'],actual['LV_q_mvar'])
        from_current=math.sqrt(3)*c['lv']*actual['LV_u_pu']*actual['LV_i_ka']
        row['open_terminal_residual']=dict(current_mA=actual['LV_i_ka']*1e6,
            active_W=actual['LV_p_mw']*1e6,reactive_var=actual['LV_q_mvar']*1e6,
            apparent_MVA=apparent,from_UI_MVA=from_current,
            interpretation='Observed open-port residual; exact circuit reference remains zero. Not fitted away.')
    save(report)
    return row


def run(app,save):
    report=dict(test='FT-56 isolated solver-accuracy diagnostic',success=False,diagnostic_completed=False,
        environment=dict(python_version=sys.version,python_executable=sys.executable),
        success_meaning='Diagnostic completed with preservation/cleanup; NOT necessarily reference acceptance or validated lossy support.',
        creator_support_changed=False,defaults_changed=False,tolerances=copy.deepcopy(base.TOLERANCES),
        rows=[],calculation_executions=0,accuracy_factors=list(FACTORS),restored=False,cleanup_ok=False,
        remaining_objects=[],phase='preflight',
        limitations=['Same fixed 100 MVA 380/110 YNyn0 50 Hz low-loss no-load case only.',
            'No acceptance-tolerance changes, parameter fitting, production-default changes or support promotion.',
            'Fresh command versus repeated command is recorded; fresh command does NOT prove cold-start initialisation.',
            'Metadata-verified positive absolute power-equation error limits only; no guessed enums or iteration/damping changes.',
            'Unsupported/ambiguous native controls cause a discovery stop; retain metadata rather than bypass.',
            'Yzn, lossy faults, physical core effects, saturation, RMS/EMT and all other unvalidated configurations remain unsupported.',
            'Existing recorded fields/inventories/context are compared, not every native attribute. Cached results may be invalidated.'])
    before=project=original_case=None
    roots=[]
    try:
        base.origins()
        if Path(base.__file__).resolve()!=(HERE/'lab_lossy_linear_response_check.py').resolve():
            raise RuntimeError('Cached base helper from another folder; restart PowerFactory')
        c,prior=load_gate()
        report.update(control=c,prior_run=dict(json_sha256=GATE_SHA256,error=prior['error'],
            script_sha256=prior['script_sha256'],failed_row=prior['cases'][0]['rows'][-1]))
        config=base.load_config()
        if config['study_case']!='Case 1':
            raise RuntimeError('Only existing Case 1 allowed')
        base.batch.PROJECT=config['project']
        before=base.state(app)
        report['existing_before']=before
        project,original_case=app.GetActiveProject(),app.GetActiveStudyCase()
        source_path=base.batch.PROJECT+r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\EvEMTBench Test Type 110-20.TypTr2'
        sources=[o for o in project.GetContents('*.TypTr2',1) or [] if engine.name(o)==source_path]
        if len(sources)!=1:
            raise RuntimeError('Type-library parent missing/ambiguous')
        parent=sources[0].GetParent()
        tag='MCP Accuracy '+uuid.uuid4().hex[:8]
        def create(owner,cls,label,root=False):
            path=engine.name(owner)+'\\'+label+'.'+cls
            if owner.GetContents(label+'.'+cls,0): raise RuntimeError('Temporary name collision')
            if root: roots.append(path)
            obj=owner.CreateObject(cls,label)
            if obj is None or engine.name(obj)!=path: raise RuntimeError('Unexpected created object identity')
            return obj
        save(report)
        case=create(app.GetProjectFolder('study'),'IntCase',tag,True)
        engine.command(case,'Activate')
        for original_grid in engine.network_grids(app): engine.command(original_grid,'Deactivate')
        grid=create(app.GetProjectFolder('netdat'),'ElmNet',tag,True)
        engine.command(grid,'Activate')
        engine.set_values(grid,dict(frnom=c['frequency_hz']))
        def isolated():
            if (engine.name(app.GetActiveStudyCase())!=engine.name(case) or app.GetActiveScenario() is not None
                    or engine.active_grids(app)!=[engine.name(grid)]):
                raise RuntimeError('Isolation lost; do not calculate original networks')
        isolated()
        commands=[]
        def new_command(label):
            cmd=create(case,'ComLdf',label)
            engine.set_values(cmd,dict(iopt_net=0,iopt_at=0,iopt_pq=0))
            commands.append(cmd)
            report.setdefault('temporary_commands',[]).append(dict(path=engine.name(cmd),
                inputs={k:cmd.GetAttribute(k) for k in ('iopt_net','iopt_at','iopt_pq')}))
            return cmd
        baseline=new_command('Default accuracy')
        metadata=accuracy_metadata(baseline)
        report['accuracy_discovery']=metadata
        verified=[e for e in metadata if e['verified_power_equation_tolerance']]
        report['verified_accuracy_controls']=verified
        save(report)
        if not verified:
            raise RuntimeError('No metadata-verified power-equation accuracy control; inspect JSON, do not guess or bypass')
        buses={}
        for side,kv in (('HV',c['hv']),('LV',c['lv'])):
            buses[side]=create(grid,'ElmTerm',side)
            engine.set_values(buses[side],dict(uknom=kv,outserv=0))
        def cub(bus,label):
            obj=create(bus,'StaCubic',label)
            sw=create(obj,'StaSwitch','Switch')
            engine.set_values(sw,dict(aUsage='cbk',on_off=1))
            return obj
        typ=create(parent,'TypTr2',tag+' Type',True)
        report['configuration']=base.configure(typ,c)
        tr=create(grid,'ElmTr2','Temporary transformer')
        engine.set_values(tr,dict(typ_id=typ,bushv=cub(buses['HV'],'Transformer'),buslv=cub(buses['LV'],'Transformer'),
            outserv=0,nntap=typ.GetAttribute('nntap0'),neutConfig=0,cgnd_h=0,cgnd_l=0,
            re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.))
        supplies={}
        loads={}
        for side in ('HV','LV'):
            supplies[side]=create(grid,'ElmXnet','Slack '+side)
            engine.set_values(supplies[side],dict(bus1=cub(buses[side],'Slack'),outserv=1,bustp='SL',usetp=1.))
            loads[side]=create(grid,'ElmLod','PQ '+side)
            engine.set_values(loads[side],dict(bus1=cub(buses[side],'Load'),outserv=1,typ_id=None,plini=0.,qlini=0.,scale0=1.))
        # Match the failed run's two lossless controls and direction-change order.
        report['phase']='lossless_controls'
        for side in ('HV','LV'):
            other='LV' if side=='HV' else 'HV'
            for s in supplies:
                engine.set_values(supplies[s],dict(outserv=0 if s==side else 1))
                engine.set_values(loads[s],dict(outserv=1))
            _,details=base.analytical.reference(dict(c,pfe=0.,curmg=0.),side,.25)
            engine.set_values(loads[other],dict(plini=details['load_p_mw'],qlini=details['load_q_mvar'],outserv=0))
            row=measure(tr,buses,c,baseline,side,.25,True,'lossless_'+side,report,save,isolated)
            row['actual_load_pq']=[base.read(loads[other],'m:P:bus1','MW',row['channels']),base.read(loads[other],'m:Q:bus1','Mvar',row['channels'])]
            for measured,wanted in zip(row['actual_load_pq'],(details['load_p_mw'],details['load_q_mvar'])):
                engine.require_close(measured,wanted,'Constant-PQ load gate',rel=1e-5,absolute=2e-6)
            if not row['passed']: raise RuntimeError('Lossless control failed; no no-load sweep allowed')
        engine.set_values(typ,dict(pfe=c['pfe'],curmg=c['curmg']))
        common.verify(typ,dict(pfe=c['pfe'],curmg=c['curmg'],r1pu=c['r1'],x1pu=c['x1'],itrdr=.5,itrdl=.5,
                              itrmt=0,itrldf=0,iHyster=0,itapch=0,iIntDelta=0))
        for side in supplies:
            engine.set_values(supplies[side],dict(outserv=0 if side=='HV' else 1))
            engine.set_values(loads[side],dict(outserv=1,plini=0.,qlini=0.))
        report['no_load_equipment_inputs']=dict(loads={s:{k:loads[s].GetAttribute(k) for k in ('outserv','plini','qlini','scale0')} for s in loads},
            supplies={s:{k:supplies[s].GetAttribute(k) for k in ('outserv','bustp','usetp')} for s in supplies},
            connections={k:engine.name(tr.GetAttribute(k)) for k in ('typ_id','bushv','buslv')})
        report['phase']='default_no_load_repeats'
        for repeat in range(3):
            row=measure(tr,buses,c,baseline,'HV',0.,False,'default_repeat_'+str(repeat+1),report,save,isolated)
            row.update(accuracy_factor=1.,repeat=repeat+1,accuracy_writes=[])
        report['phase']='tighter_accuracy_sweep'
        for factor in FACTORS:
            command=new_command('Accuracy x'+str(factor))
            audit=dict(command=engine.name(command),factor=factor,writes=[])
            report.setdefault('accuracy_writes',[]).append(audit)
            save(report)
            writes=tighten(command,verified,factor,audit['writes'])
            save(report)
            for repeat in range(2):
                row=measure(tr,buses,c,command,'HV',0.,False,'factor_'+str(factor)+'_repeat_'+str(repeat+1),report,save,isolated)
                row.update(accuracy_factor=factor,repeat=repeat+1,accuracy_writes=writes)
        no_load=[r for r in report['rows'] if not r['lossless_control']]
        default=[r for r in no_load if r['accuracy_factor']==1.]
        tight=[r for r in no_load if r['accuracy_factor']<1.]
        report['default_reference_passed']=all(r['passed'] for r in default)
        report['tightest_reference_passed']=all(r['passed'] for r in tight if r['accuracy_factor']==FACTORS[-1])
        report['all_rows_reference_passed']=all(r['passed'] for r in report['rows'])
        report['classification']=classification(default,[r for r in tight if r['accuracy_factor']==FACTORS[-1]])
        if len(report['rows'])!=11 or report['calculation_executions']!=11:
            raise RuntimeError('Incomplete diagnostic inventory')
        report.update(diagnostic_completed=True,success=True,phase='completed')
    except Exception as exc:
        report['error']=str(exc)
    finally:
        errors=[]
        if before is not None:
            try:
                if engine.name(app.GetActiveStudyCase())!=before['case']: engine.command(original_case,'Activate')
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
                    except Exception as exc: errors.append(path+': '+str(exc))
            try:
                inventory={engine.name(o) for o in project.GetContents('*',1) or []}
                report['remaining_objects']=[p for p in roots if p in inventory]
                report['existing_after']=base.state(app)
                report['existing_recorded_fields_and_inventory_unchanged']=report['existing_after']==before
            except Exception as exc: errors.append('Preservation: '+str(exc))
            report['cleanup_ok']=report['restored'] and not errors and not report['remaining_objects']
            report['success']=report['success'] and report['cleanup_ok'] and report.get('existing_recorded_fields_and_inventory_unchanged',False)
        report['cleanup_errors']=errors
    save(report)
    return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None: raise RuntimeError('Run in interactive ComPython with MCP stopped')
    manifest=json.loads((HERE/'accuracy_bundle_manifest.json').read_text(encoding='utf-8'))
    for name,h in manifest.items():
        if base.sha((HERE/name).read_bytes())!=h: raise RuntimeError('Bundle hash mismatch: '+name)
    folder=HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    stem='LOSSY_SOLVER_ACCURACY_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    hashes={n:base.sha((HERE/n).read_bytes()) for n in RUNTIME}
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in RUNTIME: z.write(HERE/name,name)
        z.write(HERE/'accuracy_bundle_manifest.json','accuracy_bundle_manifest.json')
        z.writestr('runtime_manifest.json',json.dumps(hashes,indent=2))
    archive_hash=base.sha(archive.read_bytes())
    output=folder/(stem+'.json')
    with output.open('x',encoding='utf-8') as f: f.write('{"success":false,"status":"Started; incomplete until final result"}\n')
    def save(data):
        base.batch.write_checkpoint(output,common.sanitize(dict(data,script_sha256=hashes,
            configured_scripts_zip=archive.name,configured_scripts_zip_sha256=archive_hash)))
    report=run(app,save)
    app.PrintPlain('LOSSY_SOLVER_ACCURACY_RESULT_FILE: '+str(output))
    app.PrintPlain('LOSSY_SOLVER_ACCURACY_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','diagnostic_completed','classification','error','calculation_executions',
        'tightest_reference_passed','restored','cleanup_ok','remaining_objects','existing_recorded_fields_and_inventory_unchanged')}))


if __name__=='__main__':
    main()
