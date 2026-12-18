"""Temporary TYPE mapping only. No calculations/activations/creator support."""
import hashlib
import json
import math
from pathlib import Path
import sys
import uuid
import zipfile
from datetime import datetime,timezone

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'seed'))
import lab_lossy_fault_response_check as seed
from characteristics import author_table,excitation_reactance


def equal(a,b):
    if isinstance(b,(int,float)) and not isinstance(b,bool):
        return isinstance(a,(int,float)) and math.isfinite(a) and math.isclose(a,b,rel_tol=1e-5,abs_tol=1e-8)
    if isinstance(b,list):return isinstance(a,(list,tuple)) and len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    return a==b


def export_metadata(obj,fields):
    result=[]
    for field in fields:
        row=dict(attribute=field)
        result.append(row)
        try:
            row.update(value=seed.canonical(obj.GetAttribute(field)),unit=str(obj.GetAttributeUnit(field)),
                       description=str(obj.GetAttributeDescription(field)))
            json.dumps(row,allow_nan=False)
        except Exception as exc:row['error']=str(exc)
    return result


def run(app,save):
    report=dict(success=False,validation_passed=False,defaults_changed=False,creator_support_changed=False,
        calculations_run=False,mapping_rows=[],remaining_objects=[],cleanup_ok=False,
        limitations=['Type readback is not fault/RMS/EMT response validation.',
            'Author scalar saturation table is not automatically an RMS characteristic.',
            'Yzn electrical/core behavior, inrush, remanence and hysteresis remain unsupported.'])
    before=None;project=None;owned=[]
    try:
        seed.base.origins();seed.load_gate()
        config=seed.base.load_config();seed.base.batch.PROJECT=config['project']
        before=seed.state(app);report['existing_before']=before
        project=app.GetActiveProject()
        report['inventory_before']=sorted(seed.engine.name(o) for o in project.GetContents('*',1) or [])
        parent_paths={o.GetParent().GetFullName():o.GetParent() for o in project.GetContents('*.TypTr2',1) or []
            if o.GetAttribute('loc_name')=='EvEMTBench Test Type 110-20'}
        if len(parent_paths)!=1:raise RuntimeError('Known source-type parent missing or ambiguous')
        parent=next(iter(parent_paths.values()))
        plans=json.loads((HERE/'mapping_plan.json').read_text(encoding='utf-8'))
        report['plan']=plans
        for index,c in enumerate(plans['controls']):
            label='MCP Remaining Map '+uuid.uuid4().hex[:12]
            if parent.GetContents(label+'.TypTr2',0):raise RuntimeError('Temporary name collision')
            path=parent.GetFullName()+'\\'+label+'.TypTr2'
            owned.append(path)
            typ=parent.CreateObject('TypTr2',label)
            if typ is None:raise RuntimeError('Temporary type creation failed')
            if typ.GetFullName()!=path:raise RuntimeError('Unexpected created identity; never write/delete returned foreign object')
            row=dict(control=c,path=path,transitions=[],mapping_passed=False)
            report['mapping_rows'].append(row);save(report)
            values=dict(nt2ph=3,strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],
                tr2cn_h=c['high'],tr2cn_l=c['low'],nt2ag=c['clock'],iLimb=c['limbs'],itapch=0,
                itrmt=0,itrldf=0,iHyster=0,r1pu=c['r1'],x1pu=c['x1'],pfe=c['pfe'],curmg=c['curmg'],
                r0pu=c['r0'],x0pu=c['x0'],zx0hl_n=c['mag_ratio'],rtox0_n=0.)
            for key,value in values.items():
                seed.engine.set_values(typ,{key:value})
                row['transitions'].append(dict(attribute=key,requested=value,retained=typ.GetAttribute(key)))
            seed.common.verify(typ,values)
            if c['mapping_family']=='saturation_table':
                xmlin=excitation_reactance(c)
                amps,flux=author_table(xmlin,c['xmair'],c['psi0'])
                # These enum/array assignments are explicit in the pinned author
                # source; no inferred RMS or EMT mode translation is attempted.
                for key,value in dict(itrmt=3,satcur=amps,satflux=flux,iInterPol=1,smoothfac=10).items():
                    code=typ.SetAttribute(key,value)
                    if code not in (0,None):raise RuntimeError('Native write failed: '+key)
                    code=typ.WriteChangesToDb()
                    if code not in (0,None):raise RuntimeError('Native commit failed: '+key)
                    retained=typ.GetAttribute(key)
                    row['transitions'].append(dict(attribute=key,requested=value,retained=retained))
                    if not equal(retained,value):raise RuntimeError('Array/table readback mismatch: '+key)
                row['independent_xmlin']=xmlin
            row['metadata']=export_metadata(typ,tuple(values)+('itrdr0','itrdl0','xmlin','satcur','satflux',
                'iInterPol','smoothfac','psi0','ksat','xmair','iIntDelta','iHyster'))
            row['mapping_passed']=True;save(report)
            app.PrintPlain('REMAINING_MAPPING_PROGRESS: '+str(index+1)+'/'+str(len(plans['controls'])))
        report['success']=True
    except Exception as exc:report['error']=str(exc)
    finally:
        errors=[]
        if project is not None:
            for path in reversed(owned):
                try:
                    for obj in project.GetContents('*.TypTr2',1) or []:
                        if obj.GetFullName()==path:
                            if any(seed.engine.name(t.GetAttribute('typ_id'))==path for t in project.GetContents('*.ElmTr2',1) or []):
                                raise RuntimeError('Retain referenced type')
                            seed.engine.command(obj,'Delete')
                except Exception as exc:errors.append(str(exc))
            try:
                inventory=sorted(seed.engine.name(o) for o in project.GetContents('*',1) or [])
                report['remaining_objects']=[p for p in owned if p in inventory]
                report['existing_after']=seed.state(app)
                report['existing_recorded_fields_and_inventory_unchanged']=(before==report['existing_after'] and inventory==report['inventory_before'])
            except Exception as exc:errors.append(str(exc))
        report['cleanup_errors']=errors
        report['cleanup_ok']=bool(before is not None and not errors and not report['remaining_objects'] and report.get('existing_recorded_fields_and_inventory_unchanged'))
        report['success']=report['success'] and report['cleanup_ok']
    save(report);return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None:raise RuntimeError('Interactive PowerFactory required')
    manifest=json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
    for name,h in manifest.items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=h:raise RuntimeError('Hash mismatch: '+name)
    folder=HERE/'lab_results';folder.mkdir(exist_ok=True)
    stem='REMAINING_TRANSFORMER_MAPPING_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in manifest:z.write(HERE/name,name)
        z.write(HERE/'manifest.json','manifest.json')
    output=folder/(stem+'.json')
    def save(report):seed.base.batch.write_checkpoint(output,dict(report,script_sha256=manifest,
        configured_scripts_zip=archive.name,configured_scripts_zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()))
    report=run(app,save)
    app.PrintPlain('REMAINING_MAPPING_RESULT_FILE: '+str(output))
    app.PrintPlain('REMAINING_MAPPING_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','validation_passed','error','cleanup_ok','remaining_objects')}))


if __name__=='__main__':main()
