"""Endpoint high candidate: isolated unloaded lossy faults; no creator/default changes."""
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
import lab_lossy_linear_accurate_batch as accuracy
import lab_lossy_fault_plan as plan
import lab_lossy_fault_reference as analytical
base=accuracy.base
engine,common=base.engine,base.common
GATE_FILE='LOSSY_LINEAR_ACCURATE_BATCH_20261206T151832Z_f8f216a2.json'
GATE_SHA256='51c637e1f8f111f0e5a0f5220f515a43fd3db503726d83caf2892f23c491d265'
RUNTIME=accuracy.RUNTIME+('lab_lossy_fault_response_check.py','lab_lossy_fault_reference.py',
    'lab_lossy_fault_plan.py','lossy_fault_validation_plan.json',GATE_FILE,'FT57_prerequisite.json','endpoint_source_changes.json','LOW_prerequisite.json')


def canonical(v):
    if hasattr(v,'GetFullName'): return engine.name(v)
    if isinstance(v,(list,tuple)): return [canonical(x) for x in v]
    return v


def state(app):
    result=base.state(app)
    project=app.GetActiveProject()
    result['existing_command_settings']={}
    for cls,keys in (('ComLdf',('iopt_net','iopt_at','iopt_pq','errlf','allowedBusErrMv','allowedBusErrLv','erreq')),
                     ('ComShc',('iopt_mde','iopt_allbus','iopt_shc','Rf','Xf','shcobj'))):
        result['existing_command_settings'][cls]={engine.name(o):{k:canonical(o.GetAttribute(k)) for k in keys}
            for o in project.GetContents('*.'+cls,1) or []}
    json.dumps(result,allow_nan=False)
    return result


def load_gate():
    raw=(HERE/GATE_FILE).read_bytes()
    if base.sha(raw)!=GATE_SHA256: raise RuntimeError('Exact successful FT-56 final JSON hash mismatch')
    d=json.loads(raw.decode('utf-8-sig'))
    for key in ('success','restored','cleanup_ok','existing_recorded_fields_and_inventory_unchanged','solver_accuracy_preflight_passed'):
        if d.get(key) is not True: raise RuntimeError('Successful FT-56 gate missing: '+key)
    if (d.get('calculation_executions')!=624 or d.get('solver_accuracy_guard_checks')!=624
            or d.get('remaining_objects')!=[] or d['existing_before']!=d['existing_after']):
        raise RuntimeError('FT-56 gate incomplete or preservation differs')
    for name,h in d['script_sha256'].items():
        if base.sha((HERE/name).read_bytes())!=h: raise RuntimeError('FT-56 runtime dependency changed: '+name)
    if d['tolerances']!=base.TOLERANCES or not all(c['passed'] and all(r['passed'] for r in c['rows']) for c in d['cases']):
        raise RuntimeError('FT-56 reference gate not satisfied')
    return d


def comparisons(actual,expected,tolerance):
    return {k:dict(actual=actual[k],reference=v,absolute_error=abs(actual[k]-v),
        passed=math.isclose(actual[k],v,rel_tol=tolerance['relative'],abs_tol=tolerance['absolute_ka'])) for k,v in expected.items()}


def command_metadata(command):
    items=[]
    for key in ('iopt_mde','iopt_cur','iopt_init','iopt_inig','iopt_allbus','iopt_shc','Rf','Xf'):
        row=dict(attribute=key)
        items.append(row)
        try:
            row['value']=canonical(command.GetAttribute(key))
            try: row['description']=str(command.GetAttributeDescription(key))
            except Exception as exc: row['description_error']=str(exc)
            try: row['unit']=str(command.GetAttributeUnit(key))
            except Exception as exc: row['unit_error']=str(exc)
        except Exception as exc: row['error']=str(exc)
    return items


def run(app,save):
    report=dict(test='Endpoint high isolated lossy fault-response candidate',success=False,diagnostic_completed=False,validation_passed=False,
        success_meaning='All declared measurements completed safely, NOT necessarily reference acceptance or creator support.',
        creator_support_changed=False,defaults_changed=False,tolerances=copy.deepcopy(base.TOLERANCES),
        cases=[],calculation_executions=0,command_counts=dict(ComLdf=0,ComShc=0),restored=False,cleanup_ok=False,
        remaining_objects=[],phase='preflight',
        limitations=['Only unloaded midpoint controls in the frozen plan; not all sampled losses, loaded faults or creator integration.',
            'No measured voltage/current is substituted into the independent fault reference.',
            'Only native Complete method with full linear positive/negative shunt model; no IEC/ANSI equivalence claim.',
            'Zero-shunt R/X remains zero in author controls; physical-delta branches remain the predefined passive equivalents.',
            'Lossy reference/differential mismatches are retained, never fitted away. Diagnostic completion is not validation.',
            'Yzn, saturation/RMS/EMT, physical core/limb behavior, tertiary ratings, phase-angle certification and unrestricted sampling remain unsupported.',
            'Existing recorded fields/inventories/command settings/context are checked, not every native attribute. Cached results may invalidate.'])
    before=project=original_case=None
    roots=[]
    guard=None
    try:
        base.origins()
        for module,name in ((accuracy,'lab_lossy_linear_accurate_batch.py'),(plan,'lab_lossy_fault_plan.py'),(analytical,'lab_lossy_fault_reference.py')):
            if Path(module.__file__).resolve()!=(HERE/name).resolve():
                raise RuntimeError('Cached helper from another folder; restart interactive PowerFactory')
        prior=load_gate()
        gate_raw=(HERE/'FT57_prerequisite.json').read_bytes()
        if base.sha(gate_raw)!='d23a099b3c193b321e577001506d4bb09218aa5c07039806c946a3ba05adc9ff': raise RuntimeError('Exact successful FT-57 prerequisite changed')
        report['FT57_prerequisite_sha256']='d23a099b3c193b321e577001506d4bb09218aa5c07039806c946a3ba05adc9ff'
        report['loss_endpoint']='high'
        low_raw=(HERE/'LOW_prerequisite.json').read_bytes()
        if base.sha(low_raw)!='e8b110b59a29b1a7bbda6e09316932da87503cf6ad511e1919f098f2f81d85c3': raise RuntimeError('Exact successful LOW prerequisite changed')
        report['LOW_prerequisite_sha256']='e8b110b59a29b1a7bbda6e09316932da87503cf6ad511e1919f098f2f81d85c3'
        report['FT56_gate']=dict(json_sha256=GATE_SHA256,counts=prior['actual_counts'],runtime_sha256=prior['script_sha256'])
        declared=plan.make_plan(HERE)
        if declared!=json.loads((HERE/'lossy_fault_validation_plan.json').read_text(encoding='utf-8')):
            raise RuntimeError('Frozen fault plan differs; do not edit or bypass')
        report['plan']=declared
        config=base.load_config()
        if config['study_case']!='Case 1': raise RuntimeError('Only existing Case 1 allowed')
        base.batch.PROJECT=config['project']
        before=state(app)
        report['existing_before']=before
        project,original_case=app.GetActiveProject(),app.GetActiveStudyCase()
        template=original_case.GetContents(engine.METHOD_TEMPLATE+'.ComShc',0) or []
        if len(template)!=1 or template[0].GetAttribute('iopt_mde')!=3:
            raise RuntimeError('Existing verified MCP Complete Method Template with code 3 required; never create/change it to bypass')
        report['read_only_method_template']=dict(path=engine.name(template[0]),iopt_mde=3)
        source_path=base.batch.PROJECT+r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\EvEMTBench Test Type 110-20.TypTr2'
        sources=[o for o in project.GetContents('*.TypTr2',1) or [] if engine.name(o)==source_path]
        if len(sources)!=1: raise RuntimeError('Known type-library parent missing/ambiguous')
        parent=sources[0].GetParent()
        tag='MCP Lossy '+uuid.uuid4().hex[:8]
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
        for old in engine.network_grids(app): engine.command(old,'Deactivate')
        grid=create(app.GetProjectFolder('netdat'),'ElmNet',tag,True)
        engine.command(grid,'Activate')
        def isolated():
            if (engine.name(app.GetActiveStudyCase())!=engine.name(case) or app.GetActiveScenario() is not None
                    or engine.active_grids(app)!=[engine.name(grid)]):
                raise RuntimeError('Isolation lost; original equipment must never be calculated')
            if guard is not None: guard()
        isolated()
        ldf=create(case,'ComLdf','Accurate no-load reference')
        engine.set_values(ldf,dict(iopt_net=0,iopt_at=0,iopt_pq=0))
        report['temporary_command']=dict(path=engine.name(ldf),inputs={k:ldf.GetAttribute(k) for k in ('iopt_net','iopt_at','iopt_pq')})
        guard=accuracy.preflight(ldf,report,save)
        report['test']='Endpoint high isolated lossy fault-response candidate'
        shc=create(case,'ComShc','Complete lossy fault reference')
        for key in ('Rf','Xf'):
            if str(shc.GetAttributeUnit(key)).strip().casefold()!='ohm': raise RuntimeError('Unknown fault impedance unit: '+key)
        engine.set_values(shc,dict(iopt_mde=3,iopt_allbus=0,Rf=0.,Xf=0.))
        report['short_circuit_command']=dict(path=engine.name(shc),metadata=command_metadata(shc))
        def execute(cmd):
            isolated()
            if shc.GetAttribute('iopt_mde')!=3 or shc.GetAttribute('Rf')!=0. or shc.GetAttribute('Xf')!=0.:
                raise RuntimeError('Verified Complete/fault settings changed')
            report['calculation_executions']+=1
            report['command_counts'][cmd.GetClassName()]+=1
            engine.command(cmd,'Execute')
        buses={side:create(grid,'ElmTerm',side) for side in ('HV','LV')}
        def cub(bus,label):
            obj=create(bus,'StaCubic',label)
            sw=create(obj,'StaSwitch','Switch')
            engine.set_values(sw,dict(aUsage='cbk',on_off=1))
            return obj
        tr=create(grid,'ElmTr2','Temporary transformer')
        engine.set_values(tr,dict(outserv=1,bushv=cub(buses['HV'],'Transformer'),buslv=cub(buses['LV'],'Transformer'),
            neutConfig=0,re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.))
        supplies={}
        for side in ('HV','LV'):
            supply=create(grid,'ElmXnet','Slack '+side)
            engine.set_values(supply,dict(bus1=cub(buses[side],'Source'),outserv=1,bustp='SL',usetp=1.))
            supplies[side]=supply
        def select_supply(side,voltage=1.):
            for key,supply in supplies.items(): engine.set_values(supply,dict(outserv=0 if key==side else 1,usetp=voltage,x0tx1=1.))
        def no_load(c,supply_side,lossless,channels):
            expected,detail=base.analytical.reference(dict(c,pfe=0.,curmg=0.) if lossless else c,supply_side,0.)
            execute(ldf)
            measured={}
            for side,port in (('HV','bushv'),('LV','buslv')):
                measured[side+'_u_pu']=base.read(buses[side],'m:u','p.u.',channels)
                for key,suffix,unit in (('I','i_ka','kA'),('P','p_mw','MW'),('Q','q_mvar','Mvar')):
                    measured[side+'_'+suffix]=base.read(tr,'m:'+key+':'+port,unit,channels)
            measured['p_loss_mw']=measured['HV_p_mw']+measured['LV_p_mw']
            measured['q_loss_mvar']=measured['HV_q_mvar']+measured['LV_q_mvar']
            checks=base.compare(measured,expected)
            data=dict(actual=measured,reference=expected,reference_details=detail,checks=checks)
            if not all(v['passed'] for v in checks.values()):
                report['failed_no_load_gate']=data
                raise RuntimeError('Independent no-load gate failed; no further faults allowed')
            return data
        for index,c in enumerate(declared['controls']):
            report['phase']='configure_'+c['id']
            engine.set_values(tr,dict(outserv=1,re0tr_h=0.,re0tr_l=0.))
            engine.set_values(grid,dict(frnom=c['frequency_hz']))
            for side,kv in (('HV',c['hv']),('LV',c['lv'])): engine.set_values(buses[side],dict(uknom=kv,outserv=0))
            typ=create(parent,'TypTr2',tag+' Type '+str(index),True)
            result=dict(control=c,configuration=base.configure(typ,c),source_controls=[],rows=[],loss_differentials=[],
                        measurements_completed=False,reference_passed=False)
            report['cases'].append(result)
            engine.set_values(tr,dict(typ_id=typ,nntap=typ.GetAttribute('nntap0'),cgnd_h=0,cgnd_l=0 if c['low']=='YN' else 1))
            for side,supply in supplies.items():
                if str(supply.GetAttributeUnit('snss')).strip()!='MVA': raise RuntimeError('Source Sk unit is not MVA')
                factors=engine.configure_reference_source(supply)
                engine.set_values(supply,dict(snss=10*c['sn'],snssmin=10*c['sn'],r0tx0=.1,x0tx1=1.))
                result.setdefault('source_inputs',{})[side]=dict(c_factors=factors,**{k:supply.GetAttribute(k) for k in ('snss','snssmin','rntxn','rntxnmin','x0tx1','r0tx0','z2tz1')})
            sides=('HV','LV') if c['low']=='YN' else ('HV',)
            report['phase']='source_controls_'+c['id']
            for fault_side in sides:
                supply_side='LV' if fault_side=='HV' else 'HV'
                kv=c['hv'] if supply_side=='HV' else c['lv']
                engine.set_values(shc,dict(shcobj=buses[supply_side]))
                for voltage in declared['source_initial_voltage_controls']:
                    select_supply(supply_side,voltage)
                    for kind in ('3psc','spgf'):
                        control=dict(supply_side=supply_side,kind=kind,source_voltage_pu=voltage,channels=[],passed=False)
                        result['source_controls'].append(control)
                        save(report)
                        execute(ldf)
                        actual_u=base.read(buses[supply_side],'m:u','p.u.',control['channels'])
                        engine.require_close(actual_u,voltage,'Source-only voltage gate',rel=1e-5,absolute=1e-5)
                        engine.set_values(shc,dict(iopt_shc=kind))
                        execute(shc)
                        expected=voltage*10*c['sn']/(math.sqrt(3)*kv)
                        actual=base.read(buses[supply_side],'m:Ikss','kA',control['channels'])
                        control.update(expected_ka=expected,actual_ka=actual,prefault_u_pu=actual_u,
                            solver_accuracy_readbacks=copy.deepcopy(report['solver_accuracy_last_check']),
                            passed=math.isclose(actual,expected,rel_tol=.005,abs_tol=1e-5))
                        save(report)
                        if not control['passed']: raise RuntimeError('Source/Complete initial-voltage control failed; do not guess an initialisation enum or fit inputs')
            for lossless in (True,False):
                engine.set_values(typ,dict(pfe=0. if lossless else c['pfe'],curmg=0. if lossless else c['curmg']))
                common.verify(typ,dict(pfe=0. if lossless else c['pfe'],curmg=0. if lossless else c['curmg'],
                    r1pu=c['r1'],x1pu=c['x1'],itrmt=0,itrldf=0,iHyster=0,itapch=0,iIntDelta=1 if c['family']=='physical_delta' else 0))
                engine.set_values(tr,dict(outserv=0))
                for fault_side in sides:
                    supply_side='LV' if fault_side=='HV' else 'HV'
                    select_supply(supply_side)
                    engine.set_values(shc,dict(shcobj=buses[fault_side]))
                    scenarios=('baseline',) if lossless else declared['scenarios']
                    for scenario in scenarios:
                        ratio=4. if scenario=='source_X0_x4' else 1.
                        rh=.1*c['hv']**2/c['sn'] if scenario=='fault_side_neutral_R' and fault_side=='HV' else 0.
                        rl=.1*c['lv']**2/c['sn'] if scenario=='fault_side_neutral_R' and fault_side=='LV' else 0.
                        engine.set_values(supplies[supply_side],dict(x0tx1=ratio))
                        engine.set_values(tr,dict(re0tr_h=rh,re0tr_l=rl))
                        expected,details=analytical.reference(c,fault_side,lossless,ratio,rh,rl)
                        row=dict(lossless_control=lossless,fault_side=fault_side,scenario=scenario,source_x0_ratio=ratio,
                            neutral_h_ohm=rh,neutral_l_ohm=rl,reference=expected,reference_details=details,channels=[],
                            retained_type={k:typ.GetAttribute(k) for k in base.TYPE_FIELDS},reference_passed=False)
                        row['retained_element']={k:tr.GetAttribute(k) for k in ('outserv','nntap','neutConfig','cgnd_h','cgnd_l',
                            're0tr_h','xe0tr_h','re0tr_l','xe0tr_l')}
                        row['retained_supply']={k:supplies[supply_side].GetAttribute(k) for k in ('outserv','usetp','snss','snssmin','x0tx1','r0tx0','rntxn','rntxnmin','z2tz1')}
                        result['rows'].append(row)
                        report['phase']='fault_'+c['id']+'_'+scenario
                        save(report)
                        row['no_load_before_3psc']=no_load(c,supply_side,lossless,row['channels'])
                        engine.set_values(shc,dict(iopt_shc='3psc'))
                        execute(shc)
                        three=base.read(buses[fault_side],'m:Ikss','kA',row['channels'])
                        row['no_load_before_spgf']=no_load(c,supply_side,lossless,row['channels'])
                        engine.set_values(shc,dict(iopt_shc='spgf'))
                        execute(shc)
                        actual=dict(three_phase_ka=three,earth_fault_ka=base.read(buses[fault_side],'m:Ikss','kA',row['channels']),
                            hv_I0_ka=base.read(tr,'m:I0:bushv','kA',row['channels']),lv_I0_ka=base.read(tr,'m:I0:buslv','kA',row['channels']))
                        row['actual']=actual
                        engine.require_close(3*actual['hv_I0_ka' if fault_side=='HV' else 'lv_I0_ka'],actual['earth_fault_ka'],
                            'Fault-port 3I0 identity',rel=.005,absolute=1e-5)
                        row['checks']=comparisons(actual,expected,declared['fault_acceptance'])
                        row['reference_passed']=all(x['passed'] for x in row['checks'].values())
                        save(report)
                        if lossless and not row['reference_passed']:
                            raise RuntimeError('Lossless fault control failed; no lossy interpretation allowed')
            for side in sides:
                zero=next(r for r in result['rows'] if r['lossless_control'] and r['fault_side']==side)
                lossy=next(r for r in result['rows'] if not r['lossless_control'] and r['fault_side']==side and r['scenario']=='baseline')
                tolerance=declared['differential_acceptance']
                for channel in ('three_phase_ka','earth_fault_ka'):
                    expected=lossy['reference'][channel]-zero['reference'][channel]
                    measured=lossy['actual'][channel]-zero['actual'][channel]
                    conditioned=abs(expected)>=tolerance['conditioning_multiple']*tolerance['absolute_ka']
                    result['loss_differentials'].append(dict(fault_side=side,channel=channel,reference_change_ka=expected,
                        measured_change_ka=measured,conditioned=conditioned,
                        passed=conditioned and math.isclose(measured,expected,rel_tol=tolerance['relative'],abs_tol=tolerance['absolute_ka'])))
            result['reference_passed']=all(r['reference_passed'] for r in result['rows']) and all(r['passed'] for r in result['loss_differentials'])
            result['measurements_completed']=True
            save(report)
            try: app.PrintPlain('LOSSY_FAULT_PROGRESS: '+str(index+1)+'/26 profiles, '+str(report['calculation_executions'])+'/1008 command executions')
            except AttributeError: pass
        actual_counts=dict(types=len(report['cases']),source_control_rows=sum(len(c['source_controls']) for c in report['cases']),
            fault_pairs=sum(len(c['rows']) for c in report['cases']),load_flow_executions=report['command_counts']['ComLdf'],
            short_circuit_executions=report['command_counts']['ComShc'],total_executions=report['calculation_executions'],
            loss_differential_checks=sum(len(c['loss_differentials']) for c in report['cases']))
        report['actual_counts']=actual_counts
        if actual_counts!=declared['planned_counts']: raise RuntimeError('Incomplete declared measurements')
        report.update(diagnostic_completed=True,success=True,validation_passed=all(c['reference_passed'] for c in report['cases']),phase='completed')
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
            except Exception as exc: errors.append('Restoration: '+str(exc))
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
                report['existing_after']=state(app)
                report['existing_recorded_fields_and_inventory_unchanged']=report['existing_after']==before
            except Exception as exc: errors.append('Preservation: '+str(exc))
            report['cleanup_ok']=report['restored'] and not errors and not report['remaining_objects']
            safe=report['cleanup_ok'] and report.get('existing_recorded_fields_and_inventory_unchanged',False)
            report['success']=report['success'] and safe
            report['validation_passed']=report['validation_passed'] and safe
        report['cleanup_errors']=errors
    save(report)
    return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None: raise RuntimeError('Run interactively with MCP stopped')
    manifest=json.loads((HERE/'fault_bundle_manifest.json').read_text(encoding='utf-8'))
    for name,h in manifest.items():
        if base.sha((HERE/name).read_bytes())!=h: raise RuntimeError('Bundle hash mismatch: '+name)
    folder=HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    stem='LOSSY_FAULT_ENDPOINT_HIGH_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    hashes={n:base.sha((HERE/n).read_bytes()) for n in RUNTIME}
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in RUNTIME:z.write(HERE/name,name)
        z.write(HERE/'fault_bundle_manifest.json','fault_bundle_manifest.json')
        z.writestr('runtime_manifest.json',json.dumps(hashes,indent=2))
    archive_hash=base.sha(archive.read_bytes())
    output=folder/(stem+'.json')
    with output.open('x',encoding='utf-8') as f:f.write('{"success":false,"status":"Started; incomplete until final result"}\n')
    def save(data):
        base.batch.write_checkpoint(output,common.sanitize(dict(data,script_sha256=hashes,
            configured_scripts_zip=archive.name,configured_scripts_zip_sha256=archive_hash)))
    report=run(app,save)
    app.PrintPlain('LOSSY_FAULT_RESPONSE_RESULT_FILE: '+str(output))
    app.PrintPlain('LOSSY_FAULT_RESPONSE_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','diagnostic_completed','validation_passed','error','phase',
        'calculation_executions','restored','cleanup_ok','remaining_objects','existing_recorded_fields_and_inventory_unchanged')}))


if __name__=='__main__':main()
