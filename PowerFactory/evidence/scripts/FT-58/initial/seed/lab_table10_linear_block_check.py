"""One isolated linear diagnostic batch. No creator support or original equipment writes."""
import hashlib
import json
import math
import sys
import uuid
import zipfile
from datetime import datetime,timezone
from pathlib import Path

PROJECT=r'\<user>.IntUser\test.IntPrj'
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import lab_linear_transformer_plan as plan
import lab_transformer_zero_sequence_mapping_check as common
import lab_transformer_earth_fault_reference_check as engine

RUNTIME=('lab_table10_linear_block_check.py','lab_linear_transformer_plan.py','lab_transformer_zero_sequence_mapping_check.py',
    'lab_transformer_earth_fault_reference_check.py',plan.SOURCE_FILE,'linear_transformer_validation_plan.json')
TYPE_FIELDS=common.FIELDS+('itapch',)
REL,ABS=.005,1e-5


def write_checkpoint(path,data):
    # Serialize before touching the last valid checkpoint; replace in the same folder.
    text=json.dumps(data,indent=2,allow_nan=False)+'\n'
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex[:8]+'.tmp')
    with temporary.open('x',encoding='utf-8') as stream:
        stream.write(text)
        stream.flush()
    temporary.replace(path)


def state(app):
    p,case=app.GetActiveProject(),app.GetActiveStudyCase()
    if '<user>' in PROJECT or engine.name(p)!=PROJECT or engine.name(case)!=PROJECT+r'\Study Cases.IntPrjfolder\Case 1.IntCase':
        raise RuntimeError('Set PROJECT and manually activate existing test / Case 1')
    prefix=engine.name(app.GetProjectFolder('netdat'))+'\\'
    physical=[o for o in p.GetContents('*',1) or [] if engine.name(o).startswith(prefix)]
    result=dict(project=engine.name(p),case=engine.name(case),scenario=engine.name(app.GetActiveScenario()),
        active_physical_grids=engine.active_grids(app),physical_inventory=sorted(engine.name(o) for o in physical),
        types={engine.name(o):{k:o.GetAttribute(k) for k in TYPE_FIELDS} for o in p.GetContents('*.TypTr2',1) or []})
    for cls,fields in (('ElmTr2',('typ_id','bushv','buslv','outserv','neutConfig','cgnd_h','cgnd_l','re0tr_h','xe0tr_h','re0tr_l','xe0tr_l')),
            ('ElmTerm',('uknom','outserv')),('ElmNet',('frnom',)),('StaSwitch',('on_off','aUsage')),('StaCubic',('obj_id',)),
            ('ElmXnet',('bus1','outserv','bustp','usetp','snss','snssmin','rntxn','rntxnmin','x0tx1','r0tx0','z2tz1'))):
        result[cls]={engine.name(o):{k:engine.name(v) if hasattr(v,'GetFullName') else v for k in fields for v in [o.GetAttribute(k)]} for o in physical if o.GetClassName()==cls}
    return result


def configure(typ,c,linear=False):
    fresh={k:typ.GetAttribute(k) for k in ('iIntDelta','itrdr0','itrdl0','zx0hl_n','rtox0_n')}
    if fresh['iIntDelta']!=0:
        raise RuntimeError('Unexpected fresh internal delta; do not override')
    if c['high']=='YN' and c['low']=='YN' and any(not math.isclose(fresh[k],.9,abs_tol=1e-6) for k in ('itrdr0','itrdl0')):
        raise RuntimeError('YNyn reference requires predeclared fresh 0.9 distributions; no fitting or override')
    values=dict(nt2ph=3,strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],tr2cn_h=c['high'],tr2cn_l=c['low'],
        nt2ag=c['clock'],it0mt=0,itrmt=0,itrldf=0,iHyster=0,itapch=0,iLimb=c['limbs'],
        r1pu=c['r1'],x1pu=c['x1'],pfe=0. if linear else c['pfe'],curmg=0. if linear else c['curmg'],
        r0pu=c['r0'],x0pu=c['x0'],zx0hl_n=c['mag_ratio'],rtox0_n=0.)
    transitions=[]
    for key,value in values.items():
        code=typ.SetAttribute(key,value)
        if code not in (0,None):
            raise RuntimeError('Native write failed: '+key)
        code=typ.WriteChangesToDb()
        if code not in (0,None):
            raise RuntimeError('Native commit failed: '+key)
        transitions.append(dict(field=key,requested=value,retained=typ.GetAttribute(key)))
    common.verify(typ,dict(values,iIntDelta=0,uktr=c['uk'],pcutr=c['pcu'],ur0tr=100*c['r0'],uk0tr=100*math.hypot(c['r0'],c['x0'])))
    for field in ('r1pu','x1pu','r0pu','x0pu'):
        if str(typ.GetAttributeUnit(field)).strip()!='p.u.':
            raise RuntimeError('Unexpected impedance unit: '+field)
    return dict(fresh_defaults=fresh,requested_inputs=values,write_transitions=transitions,
        retained={k:typ.GetAttribute(k) for k in TYPE_FIELDS},units={k:typ.GetAttributeUnit(k) for k in values})


def reference(c,side,source_ratio=1.,rscale=1.,xscale=1.,rh=0.,rl=0.,fractions=(.9,.9)):
    """Explicit sequence network; Yzn output is a hypothesis, never an accepted reference."""
    sn,kv=c['sn'],c['hv'] if side=='HV' else c['lv']
    z1=complex(c['r1'],c['x1'])+.1*complex(.1,1)/math.sqrt(1.01)
    z0=complex(c['r0']*rscale,c['x0']*xscale)
    ib=sn/(math.sqrt(3)*kv)
    i_other=0j
    if c['high']=='YN' and c['low']=='YN':
        h=complex(z0.real*fractions[0],z0.imag*fractions[1])+3*rh/(c['hv']**2/sn)
        l=z0-complex(z0.real*fractions[0],z0.imag*fractions[1])+3*rl/(c['lv']**2/sn)
        t=complex(0,c['mag_ratio']*abs(z0))
        source_z0=source_ratio*.1*complex(.1,1)/math.sqrt(1.01)
        fault,other=(h,l+source_z0) if side=='HV' else (l,h+source_z0)
        z0=fault+1/(1/t+1/other)
        i0=1/(2*z1+z0)
        i_other=i0*t/(t+other)
    else:
        # Star-delta: source Z0 is blocked. Yzn is exploratory only.
        z0+=3*(rh if side=='HV' else rl)/(kv**2/sn)
        i0=1/(2*z1+z0)
    currents={side:abs(i0)*ib,'LV' if side=='HV' else 'HV':abs(i_other)*sn/(math.sqrt(3)*(c['lv'] if side=='HV' else c['hv']))}
    return dict(three_phase_ka=ib/abs(z1),earth_fault_ka=3*abs(i0)*ib,hv_I0_ka=currents['HV'],lv_I0_ka=currents['LV'])


def checked_currents(actual,expected):
    return all(math.isfinite(actual[k]) and math.isclose(actual[k],v,rel_tol=REL,abs_tol=ABS) for k,v in expected.items())


def run(app,save):
    report=dict(success=False,test='FT-55 Table 10 and linear Block candidate',creator_support_changed=False,defaults_changed=False,
        mapping_rows=[],fault_cases=[],calculation_executions=0,restored=False,cleanup_ok=False,remaining_objects=[],
        success_meaning='All declared mapping/safety checks and non-Yzn reference checks passed; Yzn electrical hypotheses remain unvalidated.',
        limitations=['No new creator support. Successful diagnostic cases do not enable untested configurations.',
            'YNd controls use clock 11 only; full clock-5/11 phase-angle/phasor coverage is not validated by current-magnitude comparisons.',
            'Linear fault tests disable no-load losses/current and retain winding resistance; not full sampled lossy, core/limb, saturation or RMS/EMT validation.',
            'Yzn electrical results are exploratory measurements/hypotheses, NOT validated zigzag reference mapping even if a hypothesis matches.',
            'Deterministic endpoint/cross controls are not all combinations, continuous-range certification or source RNG/dataset reproduction.',
            'Block voltage selection here follows pinned author transformer-MVA code, not the existing API generator-MVA/HV engineering policy; existing behavior stays unchanged.',
            'Only temporary equipment is written/calculated. Existing recorded fields/inventories are checked, not every native attribute. Cached results may be invalidated.'])
    roots=[]
    before=None
    project=original_case=template=None
    tag='MCP Linear '+uuid.uuid4().hex[:8]
    active_tr=None
    try:
        for module,file in ((plan,'lab_linear_transformer_plan.py'),(common,'lab_transformer_zero_sequence_mapping_check.py'),(engine,'lab_transformer_earth_fault_reference_check.py')):
            if Path(module.__file__).resolve()!=(HERE/file).resolve():
                raise RuntimeError('Cached helper from another folder; restart interactive PowerFactory')
        mapping,faults,source=plan.profiles(HERE)
        frozen=json.loads((HERE/'linear_transformer_validation_plan.json').read_text(encoding='utf-8'))
        if frozen['mapping_profiles']!=mapping or frozen['fault_profiles']!=faults:
            raise RuntimeError('Frozen plan mismatch; do not edit cases or bypass')
        report.update(source=source,planned_mapping_count=len(mapping),planned_fault_count=len(faults),planned_counts=frozen['planned_counts'],policy_differences=frozen['policy_differences'])
        before=state(app)
        report['existing_before']=before
        project,original_case=app.GetActiveProject(),app.GetActiveStudyCase()
        templates=original_case.GetContents(engine.METHOD_TEMPLATE+'.ComShc',0) or []
        if len(templates)!=1 or engine.name(templates[0])!=engine.name(original_case)+'\\'+engine.METHOD_TEMPLATE+'.ComShc' or templates[0].GetAttribute('iopt_mde')!=3:
            raise RuntimeError('Existing Complete Method template with verified code 3 required; no guessing or modifying it')
        template=templates[0]
        source_path=PROJECT+r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\EvEMTBench Test Type 110-20.TypTr2'
        sources=[o for o in project.GetContents('*.TypTr2',1) or [] if engine.name(o)==source_path]
        if len(sources)!=1:
            raise RuntimeError('Existing type-library parent absent or ambiguous')
        parent=sources[0].GetParent()
        def create(parent,cls,label,root=False):
            expected=engine.name(parent)+'\\'+label+'.'+cls
            if parent.GetContents(label+'.'+cls,0):
                raise RuntimeError('Temporary name collision; never overwrite')
            if root:
                roots.append(expected)
            obj=parent.CreateObject(cls,label)
            if obj is None or engine.name(obj)!=expected:
                raise RuntimeError('Unexpected created object identity')
            return obj
        save(report)
        # Mapping/type retention is complete before any calculation is allowed.
        for index,c in enumerate(mapping):
            typ=create(parent,'TypTr2',tag+' Map '+str(index),True)
            row=dict(control=c,temporary_type=engine.name(typ),passed=False)
            report['mapping_rows'].append(row)
            row['mapping']=configure(typ,c)
            engine.command(typ,'Delete')
            if any(engine.name(o)==row['temporary_type'] for o in project.GetContents('*.TypTr2',1) or []):
                raise RuntimeError('Mapping type survived deletion')
            row['passed']=True
            save(report)
        if state(app)!=before:
            raise RuntimeError('Mapping phase changed original recorded state/inventory; no faults allowed')
        case=create(app.GetProjectFolder('study'),'IntCase',tag,True)
        engine.command(case,'Activate')
        for grid0 in engine.network_grids(app):
            engine.command(grid0,'Deactivate')
        grid=create(app.GetProjectFolder('netdat'),'ElmNet',tag,True)
        engine.command(grid,'Activate')
        buses={s:create(grid,'ElmTerm',tag+' '+s) for s in ('HV','LV')}
        ldf=create(case,'ComLdf','Prefault')
        engine.set_values(ldf,dict(iopt_net=0,iopt_at=0))
        shc=create(case,'ComShc','Fault')
        engine.set_values(shc,dict(iopt_mde=3,iopt_allbus=0,Rf=0.,Xf=0.))
        report['temporary_commands']=dict(load_flow=dict(path=engine.name(ldf),**{k:ldf.GetAttribute(k) for k in ('iopt_net','iopt_at')}),
            short_circuit=dict(path=engine.name(shc),**{k:shc.GetAttribute(k) for k in ('iopt_mde','iopt_allbus','Rf','Xf')}))
        def isolated():
            if engine.name(app.GetActiveStudyCase())!=engine.name(case) or app.GetActiveScenario() is not None or engine.active_grids(app)!=[engine.name(grid)]:
                raise RuntimeError('Isolation lost; original networks must never be calculated')
        def execute(command):
            isolated()
            report['calculation_executions']+=1
            engine.command(command,'Execute')
        def cub(bus,label):
            obj=create(bus,'StaCubic',label)
            switch=create(obj,'StaSwitch','Switch')
            engine.set_values(switch,dict(aUsage='cbk',on_off=1))
            return obj
        old_supplies=[]
        isolated()
        for index,c in enumerate(faults):
            if active_tr is not None:
                engine.set_values(active_tr,dict(outserv=1))
            for old_supply in old_supplies:
                engine.set_values(old_supply,dict(outserv=1))
            engine.set_values(grid,dict(frnom=c['frequency_hz']))
            for side,kv in (('HV',c['hv']),('LV',c['lv'])):
                if str(buses[side].GetAttributeUnit('uknom')).strip()!='kV':
                    raise RuntimeError('Unexpected voltage unit')
                engine.set_values(buses[side],dict(uknom=kv,outserv=0))
            typ=create(parent,'TypTr2',tag+' Fault '+str(index),True)
            mapped=configure(typ,c,linear=True)
            result=dict(control=c,type_inputs=mapped,rows=[],source_controls=[],passed=False,
                reference_classification='exploratory_Yzn_not_validated' if c['low']=='ZN' else 'linear_sequence_reference')
            report['fault_cases'].append(result)
            tr=create(grid,'ElmTr2','Tr '+str(index))
            active_tr=tr
            grounds=dict(neutConfig=0,cgnd_h=0 if c['high']=='YN' else 1,cgnd_l=0 if c['low'] in ('YN','ZN') else 1,
                re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.)
            for key in ('re0tr_h','xe0tr_h','re0tr_l','xe0tr_l'):
                if str(tr.GetAttributeUnit(key)).strip().casefold()!='ohm':
                    raise RuntimeError('Unknown grounding units')
            engine.set_values(tr,dict(grounds,typ_id=typ,bushv=cub(buses['HV'],'Tr H '+str(index)),buslv=cub(buses['LV'],'Tr L '+str(index)),outserv=1,nntap=typ.GetAttribute('nntap0')))
            supplies={}
            for side in ('HV','LV'):
                supply=create(grid,'ElmXnet','Supply '+side+' '+str(index))
                if str(supply.GetAttributeUnit('snss')).strip()!='MVA':
                    raise RuntimeError('Unexpected source short-circuit-power unit')
                engine.set_values(supply,dict(bus1=cub(buses[side],'Source '+side+' '+str(index)),bustp='SL',usetp=1.,outserv=1,snss=1000.,rntxn=.1,x0tx1=1.,r0tx0=.1))
                factors=engine.configure_reference_source(supply)
                engine.set_values(supply,dict(snss=10*c['sn'],snssmin=10*c['sn']))
                supplies[side]=supply
                result.setdefault('source_inputs',{})[side]=dict(c_factors=factors,**{k:supply.GetAttribute(k) for k in ('snss','snssmin','rntxn','rntxnmin','x0tx1','r0tx0','z2tz1','usetp')})
            old_supplies=list(supplies.values())
            sides=('HV','LV') if c['high']=='YN' and c['low']=='YN' else ('LV',) if c['low'] in ('YN','ZN') else ('HV',)
            for side in sides:
                other='LV' if side=='HV' else 'HV'
                kv=c['hv'] if other=='HV' else c['lv']
                for key,supply in supplies.items():
                    engine.set_values(supply,dict(outserv=0 if key==other else 1))
                engine.set_values(tr,dict(outserv=1))
                engine.set_values(shc,dict(shcobj=buses[other]))
                for ratio in (1.,4.):
                    engine.set_values(supplies[other],dict(x0tx1=ratio))
                    for kind in ('3psc','spgf'):
                        engine.set_values(shc,dict(iopt_shc=kind))
                        execute(ldf)
                        execute(shc)
                        measured=engine.read_ka(buses[other],'m:Ikss')
                        expected=10*c['sn']/(math.sqrt(3)*kv)*(1 if kind=='3psc' else 3/(2+ratio))
                        ok=math.isclose(measured,expected,rel_tol=REL,abs_tol=ABS)
                        result['source_controls'].append(dict(side=other,kind=kind,x0_ratio=ratio,measured_ka=measured,expected_ka=expected,passed=ok))
                        if not ok:
                            raise RuntimeError('Source-only control failed; do not fit inputs')
                engine.set_values(tr,dict(outserv=0))
                engine.set_values(shc,dict(shcobj=buses[side]))
                zh,zl=c['hv']**2/c['sn'],c['lv']**2/c['sn']
                cases=[('baseline',1.,1.,1.,0.,0.),('source_X0_x4',4.,1.,1.,0.,0.)]
                if len(sides)==2:
                    cases += [('HV_neutral_R',1.,1.,1.,.1*zh,0.),('LV_neutral_R',1.,1.,1.,0.,.1*zl)]
                else:
                    cases += [('higher_R0',1.,10.,1.,0.,0.),('higher_X0',1.,1.,2.,0.,0.),('neutral_R',1.,1.,1.,.1*zh if side=='HV' else 0.,.1*zl if side=='LV' else 0.)]
                for label,ratio,rs,xs,rh,rl in cases:
                    engine.set_values(supplies[other],dict(x0tx1=ratio))
                    engine.set_values(typ,dict(r0pu=c['r0']*rs,x0pu=c['x0']*xs))
                    engine.set_values(tr,dict(re0tr_h=rh,re0tr_l=rl))
                    execute(ldf)
                    if str(buses[side].GetAttributeUnit('m:u')).strip()!='p.u.':
                        raise RuntimeError('Unexpected voltage-result unit')
                    prefault=float(buses[side].GetAttribute('m:u'))
                    engine.require_close(prefault,1.,'Unloaded voltage',rel=1e-5,absolute=1e-5)
                    engine.set_values(shc,dict(iopt_shc='3psc'))
                    execute(shc)
                    three=engine.read_ka(buses[side],'m:Ikss')
                    engine.set_values(shc,dict(iopt_shc='spgf'))
                    execute(ldf)
                    execute(shc)
                    actual=dict(three_phase_ka=three,earth_fault_ka=engine.read_ka(buses[side],'m:Ikss'),
                        hv_I0_ka=engine.read_ka(tr,'m:I0:bushv'),lv_I0_ka=engine.read_ka(tr,'m:I0:buslv'))
                    fractions=(float(typ.GetAttribute('itrdr0')),float(typ.GetAttribute('itrdl0')))
                    if len(sides)==2 and any(not math.isclose(v,.9,abs_tol=1e-6) for v in fractions):
                        raise RuntimeError('YNyn distribution changed from predeclared 0.9; no fitting')
                    expected=reference(c,side,ratio,rs,xs,rh,rl)
                    matches=checked_currents(actual,expected)
                    row=dict(label=label,fault_side=side,source_x0_ratio=ratio,rscale=rs,xscale=xs,neutral_h_ohm=rh,neutral_l_ohm=rl,
                        native_distribution_fractions=fractions,prefault_pu=prefault,actual=actual,reference=expected,reference_matches=matches,
                        validated_reference=c['low']!='ZN',retained_type={k:typ.GetAttribute(k) for k in TYPE_FIELDS})
                    result['rows'].append(row)
                    engine.require_close(actual['three_phase_ka'],expected['three_phase_ka'],'Positive-sequence control',rel=REL,absolute=ABS)
                    engine.require_close(3*actual['hv_I0_ka' if side=='HV' else 'lv_I0_ka'],actual['earth_fault_ka'],'Fault-port 3I0',rel=REL,absolute=ABS)
                    if c['low']!='ZN' and not matches:
                        raise RuntimeError('Independent current mismatch; retain capture, no parameter fitting')
                    save(report)
            result.update(passed=True,safety_checks_passed=True,reference_validated=c['low']!='ZN')
            save(report)
        report['success']=True
    except Exception as exc:
        report['error']=str(exc)
    finally:
        errors=[]
        if before is not None:
            try:
                if engine.name(app.GetActiveStudyCase())!=before['case']:
                    engine.command(original_case,'Activate')
                if engine.name(app.GetActiveStudyCase())!=before['case'] or engine.name(app.GetActiveScenario())!=before['scenario'] or engine.active_grids(app)!=before['active_physical_grids']:
                    raise RuntimeError('Original context/grid set not restored; retain owned objects')
                if template is not None and template.GetAttribute('iopt_mde')!=3:
                    raise RuntimeError('Original template changed')
                report['restored']=True
            except Exception as exc:
                errors.append('Restoration: '+str(exc))
            if report['restored']:
                # Grid before types; preserve any type referenced by a surviving element.
                order=sorted(set(roots),key=lambda p:0 if p.endswith('.ElmNet') else 1 if p.endswith('.IntCase') else 2)
                for path in order:
                    try:
                        found=[o for o in project.GetContents('*',1) or [] if engine.name(o)==path]
                        for obj in found:
                            if path.endswith('.TypTr2') and any(engine.name(o.GetAttribute('typ_id'))==path for o in project.GetContents('*.ElmTr2',1) or []):
                                raise RuntimeError('Retain type referenced by surviving transformer')
                            engine.command(obj,'Delete')
                    except Exception as exc:
                        errors.append(path+': '+str(exc))
            try:
                remaining={engine.name(o) for o in project.GetContents('*',1) or []}
                report['remaining_objects']=[p for p in roots if p in remaining]
                after=state(app)
                report['existing_after']=after
                report['existing_recorded_fields_and_inventory_unchanged']=after==before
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
        raise RuntimeError('Run interactively with MCP stopped')
    folder=HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    stem='TABLE10_LINEAR_BLOCK_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    hashes={n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in RUNTIME}
    scripts=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(scripts,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for name in RUNTIME:
            z.write(HERE/name,name)
        z.writestr('runtime_manifest.json',json.dumps(hashes,indent=2))
    zip_hash=hashlib.sha256(scripts.read_bytes()).hexdigest()
    output=folder/(stem+'.json')
    with output.open('x',encoding='utf-8') as stream:
        stream.write('{"success": false, "status": "Started; incomplete until final result"}\n')
    def save(data):
        data=common.sanitize(dict(data,script_sha256=hashes,configured_scripts_zip=scripts.name,configured_scripts_zip_sha256=zip_hash))
        write_checkpoint(output,data)
    save(dict(success=False,status='Started; incomplete until final result'))
    report=run(app,save)
    app.PrintPlain('TABLE10_LINEAR_BLOCK_RESULT_FILE: '+str(output))
    app.PrintPlain('TABLE10_LINEAR_BLOCK_SCRIPTS_ZIP: '+str(scripts))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','error','restored','cleanup_ok','remaining_objects','existing_recorded_fields_and_inventory_unchanged')}))


if __name__=='__main__':
    main()
