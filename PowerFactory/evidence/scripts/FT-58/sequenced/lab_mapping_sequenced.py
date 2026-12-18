"""Fresh temporary type readback with staged table writes and native error gating."""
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


def equal(actual,expected):
    if isinstance(expected,(int,float)):
        return isinstance(actual,(int,float)) and math.isfinite(actual) and math.isclose(actual,expected,rel_tol=1e-5,abs_tol=1e-8)
    if isinstance(expected,list):
        return isinstance(actual,(list,tuple)) and len(actual)==len(expected) and all(equal(a,b) for a,b in zip(actual,expected))
    return actual==expected


def table_write(typ,amps,flux,audit,guard):
    if (len(amps)!=len(flux) or len(amps)<3 or not all(math.isfinite(x) for x in amps+flux)
        or not all(b>a for values in (amps,flux) for a,b in zip(values,values[1:]))):
        raise RuntimeError('Invalid table; no native writes allowed')
    if typ.GetAttribute('itrmt')!=0:raise RuntimeError('Populate table only while owned type remains linear')
    # Keep both arrays inactive until the complete pair and interpolation settings
    # have been retained. Do not change global write-cache/user options.
    for key,value in (('satcur',amps),('satflux',flux),('iInterPol',1),('smoothfac',10)):
        code=typ.SetAttribute(key,value)
        audit.append(dict(attribute=key,requested=value,write_return=code,mode_during_write=typ.GetAttribute('itrmt')))
        if code not in (0,None):raise RuntimeError('Native table write rejected: '+key)
        guard('set_'+key)
        if typ.GetAttribute('itrmt')!=0:raise RuntimeError('Linear population mode changed unexpectedly')
    code=typ.WriteChangesToDb();audit.append(dict(operation='commit_complete_inactive_table',return_code=code))
    if code not in (0,None):raise RuntimeError('Inactive paired table commit rejected')
    guard('commit_complete_inactive_table')
    for key,value in dict(satcur=amps,satflux=flux,iInterPol=1,smoothfac=10).items():
        if not equal(typ.GetAttribute(key),value):raise RuntimeError('Inactive paired table readback mismatch: '+key)
    code=typ.SetAttribute('itrmt',3);audit.append(dict(attribute='itrmt',requested=3,write_return=code))
    if code not in (0,None):raise RuntimeError('Native mode selection rejected')
    guard('select_table_mode')
    code=typ.WriteChangesToDb();audit.append(dict(operation='commit_table_mode',return_code=code))
    if code not in (0,None):raise RuntimeError('Final table mode commit rejected')
    guard('commit_table_mode')
    for key,value in dict(satcur=amps,satflux=flux,iInterPol=1,smoothfac=10,itrmt=3).items():
        if not equal(typ.GetAttribute(key),value):raise RuntimeError('Final table readback mismatch: '+key)


def native_reader(app):
    import powerfactory
    output=app.GetOutputWindow()
    category=powerfactory.OutputWindow.MessageType.Error
    def read():
        output.Flush()
        messages=output.GetContent(category)
        if not isinstance(messages,(list,tuple)) or not all(isinstance(s,str) for s in messages):
            raise RuntimeError('Native output error-list API returned an unknown shape')
        return list(messages)
    return read


def run(app,save,error_reader=None):
    report=dict(success=False,validation_passed=False,defaults_changed=False,creator_support_changed=False,
        calculations_run=False,mapping_rows=[],remaining_objects=[],cleanup_ok=False,
        native_error_monitor_verified=False,native_conversion_error_free=False,
        limitations=['Mapping/readback and error-free writes only, not fault/RMS/EMT response validation.',
            'Existing output-window errors are preserved, not cleared; only new errors cause this gate to fail.',
            'Source scalar saturation recipe remains distinct from RMS integration; unvalidated configurations unsupported.'])
    before=project=None;owned=[];reader=None;baseline=None
    def guard(stage):
        current=reader()
        report['native_error_checks']=report.get('native_error_checks',0)+1
        if current[:len(baseline)]!=baseline:raise RuntimeError('Native output error history changed/cleared; stop')
        added=current[len(baseline):]
        report['new_native_errors']=added
        report['last_native_error_check']=stage
        if added:raise RuntimeError('New native conversion/error messages; do not accept readback-only success')
    try:
        seed.base.origins();seed.load_gate()
        config=seed.base.load_config();seed.base.batch.PROJECT=config['project']
        before=seed.state(app);report['existing_before']=before;project=app.GetActiveProject()
        report['inventory_before']=sorted(o.GetFullName() for o in project.GetContents('*',1) or [])
        prior=(HERE/'previous_mapping_result.json').read_bytes()
        if hashlib.sha256(prior).hexdigest()!='244f77af3229e76cad9a4368c6aa31bdec7247b0aa4d9be5dbb3680d36ad5e24':
            raise RuntimeError('Original attempt changed; preserve it')
        report['previous_attempt']=dict(json_sha256=hashlib.sha256(prior).hexdigest(),
            native_console_error_count=324,classification='Completed readback/cleanup with conversion errors; not native validation')
        reader=error_reader if error_reader is not None else native_reader(app)
        baseline=reader()
        report.update(native_error_monitor_verified=True,initial_native_error_count=len(baseline),new_native_errors=[])
        guard('preflight')
        sources=[o for o in project.GetContents('*.TypTr2',1) or [] if o.GetFullName()==config['project']+
            r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\EvEMTBench Test Type 110-20.TypTr2']
        if len(sources)!=1:raise RuntimeError('Exact known source-type parent missing or ambiguous')
        parent=sources[0].GetParent()
        plans=json.loads((HERE/'mapping_plan.json').read_text(encoding='utf-8'));report['plan']=plans
        for index,c in enumerate(plans['controls']):
            guard('before_type')
            label='MCP Map Sequenced '+uuid.uuid4().hex[:12]
            if parent.GetContents(label+'.TypTr2',0):raise RuntimeError('Temporary collision')
            path=parent.GetFullName()+'\\'+label+'.TypTr2';owned.append(path)
            typ=parent.CreateObject('TypTr2',label)
            if typ is None or typ.GetFullName()!=path:raise RuntimeError('Foreign/unknown create identity; never write returned object')
            row=dict(control=c,path=path,transitions=[],mapping_passed=False)
            report['mapping_rows'].append(row);save(report)
            values=dict(nt2ph=3,strn=c['sn'],frnom=c['frequency_hz'],utrn_h=c['hv'],utrn_l=c['lv'],
                tr2cn_h=c['high'],tr2cn_l=c['low'],nt2ag=c['clock'],iLimb=c['limbs'],itapch=0,
                itrmt=0,itrldf=0,iHyster=0,r1pu=c['r1'],x1pu=c['x1'],pfe=c['pfe'],curmg=c['curmg'],
                r0pu=c['r0'],x0pu=c['x0'],zx0hl_n=c['mag_ratio'],rtox0_n=0.)
            for key,value in values.items():
                seed.engine.set_values(typ,{key:value});guard('configure_'+key)
            seed.common.verify(typ,values)
            if c['mapping_family']=='saturation_table':
                row['independent_xmlin']=excitation_reactance(c)
                amps,flux=author_table(row['independent_xmlin'],c['xmair'],c['psi0'])
                table_write(typ,amps,flux,row['transitions'],guard)
            row['metadata']=[]
            for key in tuple(values)+('satcur','satflux','iInterPol','smoothfac','xmlin'):
                item=dict(attribute=key)
                try:item.update(value=seed.canonical(typ.GetAttribute(key)),unit=str(typ.GetAttributeUnit(key)),description=str(typ.GetAttributeDescription(key)))
                except Exception as exc:item['error']=str(exc)
                row['metadata'].append(item)
            guard('final_readback');row['mapping_passed']=True;save(report)
            app.PrintPlain('SEQUENCED_MAPPING_PROGRESS: '+str(index+1)+'/'+str(len(plans['controls'])))
        guard('completed');report['success']=True
    except Exception as exc:report['error']=str(exc)
    finally:
        errors=[]
        if project is not None:
            for path in reversed(owned):
                try:
                    for typ in project.GetContents('*.TypTr2',1) or []:
                        if typ.GetFullName()==path:
                            if any(seed.engine.name(t.GetAttribute('typ_id'))==path for t in project.GetContents('*.ElmTr2',1) or []):
                                raise RuntimeError('Retain referenced type')
                            seed.engine.command(typ,'Delete')
                except Exception as exc:errors.append(str(exc))
            try:
                inventory=sorted(o.GetFullName() for o in project.GetContents('*',1) or [])
                report['remaining_objects']=[p for p in owned if p in inventory]
                report['existing_after']=seed.state(app)
                report['existing_recorded_fields_and_inventory_unchanged']=(before==report['existing_after'] and inventory==report['inventory_before'])
            except Exception as exc:errors.append(str(exc))
        if baseline is not None:
            try:guard('after_cleanup');report['native_conversion_error_free']=True
            except Exception as exc:report.setdefault('error',str(exc))
        report['cleanup_errors']=errors
        report['cleanup_ok']=bool(before is not None and not errors and not report['remaining_objects'] and report.get('existing_recorded_fields_and_inventory_unchanged'))
        report['success']=bool(report['success'] and report['cleanup_ok'] and report['native_conversion_error_free'] and 'error' not in report)
    save(report);return report


def main():
    import powerfactory
    app=powerfactory.GetApplication()
    if app is None:raise RuntimeError('Interactive PowerFactory required')
    manifest=json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
    for name,h in manifest.items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=h:raise RuntimeError('Hash mismatch: '+name)
    folder=HERE/'lab_results';folder.mkdir(exist_ok=True)
    stem='MAPPING_SEQUENCED_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]
    archive=folder/(stem+'_scripts.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in manifest:z.write(HERE/name,name)
        z.write(HERE/'manifest.json','manifest.json')
    output=folder/(stem+'.json')
    def save(report):seed.base.batch.write_checkpoint(output,dict(report,script_sha256=manifest,
        configured_scripts_zip=archive.name,configured_scripts_zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()))
    report=run(app,save)
    app.PrintPlain('SEQUENCED_MAPPING_RESULT_FILE: '+str(output))
    app.PrintPlain('SEQUENCED_MAPPING_SCRIPTS_ZIP: '+str(archive))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success','validation_passed','error','native_conversion_error_free','cleanup_ok','remaining_objects')}))


if __name__=='__main__':main()
