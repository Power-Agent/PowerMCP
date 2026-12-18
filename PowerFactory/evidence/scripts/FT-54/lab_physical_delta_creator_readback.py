"""Read-only FT-54 candidate baseline/verification. Never creates or calculates."""
import hashlib
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r'\<user>.IntUser\test.IntPrj'
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import lab_ynyn_creator_readback_check as reader

CONTROLS = (('C3D1',3,1.),('C3D4',3,4.),('C5D1',5,1.),('C5D4',5,4.))
MEASURE_FIELDS = tuple(k+s for s in ('hls','hlo','lho') for k in ('r0pu_','x0pu_','ur0_','uk0_'))


def hashes():
    return {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in ('lab_physical_delta_creator_readback.py','lab_ynyn_creator_readback_check.py')}


def inspect(app):
    if Path(reader.__file__).resolve() != (HERE/'lab_ynyn_creator_readback_check.py').resolve():
        raise RuntimeError('Cached helper from another folder; restart interactive PowerFactory')
    reader.PROJECT = PROJECT
    original = reader.TYPE_FIELDS
    try:
        reader.TYPE_FIELDS = tuple(dict.fromkeys(original+('nt2ph','it0mt')+MEASURE_FIELDS))
        state,objects = reader.inspect(app)
    finally:
        reader.TYPE_FIELDS = original
    project = app.GetActiveProject()
    prefix = reader.path(app.GetProjectFolder('netdat'))+'\\'
    physical = [o for o in project.GetContents('*',1) or [] if reader.path(o).startswith(prefix)]
    state['physical_inventory'] = sorted(reader.path(o) for o in physical)
    for kind,cls,fields in (('switches','StaSwitch',('on_off','aUsage')),('cubicles','StaCubic',('obj_id',))):
        objs = [o for o in physical if o.GetClassName()==cls]
        objects[kind] = objs
        state[kind] = reader.snapshot(objs,fields)
    return state,objects


def destinations(objects):
    result = {}
    for hz in (50,60):
        grid = reader.one(objects['grids'],f'MCP YNyn Creator {hz}Hz','ElmNet')
        reader.require(grid,dict(frnom=hz))
        result[hz] = dict(grid=grid)
        for side,voltage in (('HV',380),('LV',110)):
            bus = reader.one(objects['buses'],f'MCP YNyn {side} {voltage} {hz}','ElmTerm')
            reader.require(bus,dict(uknom=voltage,outserv=1))
            if reader.path(bus.GetParent()) != reader.path(grid):
                raise RuntimeError('Bus belongs to unexpected grid')
            result[hz][side] = bus
    return result


def compare(state,objects,before):
    if before.get('success') is not True or before.get('mode') != 'baseline' or before.get('script_sha256') != hashes():
        raise RuntimeError('Successful unchanged-script baseline required')
    old = before['state']
    for key in ('project','case','scenario','calculation_relevant_physical_grids'):
        if state[key] != old[key]:
            raise RuntimeError('Original context/grid activation changed: '+key)
    for kind in ('types','elements','buses','grids','switches','cubicles'):
        if {p:state[kind].get(p) for p in old[kind]} != old[kind]:
            raise RuntimeError('Existing recorded fields changed: '+kind)
    targets = destinations(objects)
    added = {k:set() for k in ('types','elements','cubicles','switches')}
    rows = []
    x1 = math.sqrt(.15**2-.00405**2)
    for hz in (50,60):
        for label,limb,scale in CONTROLS:
            typ = reader.one(objects['types'],f'MCP PD Type {label} {hz}','TypTr2')
            tr = reader.one(objects['elements'],f'MCP PD {label} {hz}','ElmTr2')
            h,l,t = complex(.0015,.35*x1),complex(.00255,.65*x1),scale*complex(.0009,.18)
            expected = dict(nt2ph=3,it0mt=0,strn=100.,frnom=hz,utrn_h=380.,utrn_l=110.,tr2cn_h='YN',tr2cn_l='YN',nt2ag=0,
                uktr=15.,pcutr=405.,pfe=0.,curmg=0.,r1pu=.00405,x1pu=x1,r0pu=(h+l).real,x0pu=(h+l).imag,
                ur0tr=100*(h+l).real,uk0tr=100*abs(h+l),iIntDelta=1,iLimb=limb,itrmt=0,itrldf=0,iHyster=0,itapch=0,
                zx0hl_n=abs(t)/abs(h+l),rtox0_n=t.real/t.imag)
            for suffix,z in dict(hls=h+l-l*l/(l+t),hlo=h+t,lho=l+t).items():
                expected.update({'r0pu_'+suffix:z.real,'x0pu_'+suffix:z.imag,'ur0_'+suffix:100*z.real,'uk0_'+suffix:100*abs(z)})
                for kind in ('r','x'):
                    if str(typ.GetAttributeUnit(kind+'0pu_'+suffix)).strip()!='p.u.':
                        raise RuntimeError('Unexpected measurement unit')
            reader.require(typ,expected)
            reader.require(tr,dict(typ_id=reader.path(typ),outserv=1,neutConfig=0,cgnd_h=0,cgnd_l=0,re0tr_h=0.,xe0tr_h=0.,re0tr_l=0.,xe0tr_l=0.))
            if reader.path(tr.GetParent()) != reader.path(targets[hz]['grid']):
                raise RuntimeError('Transformer belongs to unexpected grid')
            for field,side in (('bushv','HV'),('buslv','LV')):
                cub = tr.GetAttribute(field)
                if reader.path(cub.GetParent()) != reader.path(targets[hz][side]) or reader.path(cub.GetAttribute('obj_id')) != reader.path(tr):
                    raise RuntimeError('Endpoint or cubicle owner mismatch')
                switches = cub.GetContents('*.StaSwitch',0) or []
                if len(switches)!=1:
                    raise RuntimeError('Expected exactly one new switch per cubicle')
                reader.require(switches[0],dict(on_off=1,aUsage='cbk'))
                added['cubicles'].add(reader.path(cub))
                added['switches'].add(reader.path(switches[0]))
            added['types'].add(reader.path(typ))
            added['elements'].add(reader.path(tr))
            rows.append(dict(label=label,frequency_hz=hz,type=reader.path(typ),transformer=reader.path(tr),expected_type=expected,passed=True))
    for kind in ('types','elements','buses','grids','cubicles','switches'):
        if set(state[kind]) != set(old[kind]) | added.get(kind,set()):
            raise RuntimeError('Unexpected inventory change: '+kind)
    physical_added = added['elements']|added['cubicles']|added['switches']
    if set(state['physical_inventory']) != set(old['physical_inventory'])|physical_added:
        raise RuntimeError('Unexpected physical-object inventory change')
    return rows,{k:sorted(v) for k,v in added.items()}


def run(app,baseline_file=None):
    report = dict(test='FT-54 physical-delta creator candidate',mode='verify' if baseline_file else 'baseline',success=False,
        calculations_run=False,model_writes=False,script_sha256=hashes(),
        limitations=['Readback only, not integrated fault/RMS/EMT or physical core validation.',
            'Existing recorded fields and inventories only; approved successful new objects remain out of service, not cleaned up.',
            'Reuses two existing grids/four OOS buses; grid activation must not change. FT-53 warnings/provenance gap remain disclosed.'])
    try:
        state,objects = inspect(app)
        report['state'] = state
        destinations(objects)
        if baseline_file:
            raw = Path(baseline_file).read_bytes()
            before = json.loads(raw.decode('utf-8-sig'))
            report['baseline_sha256'] = hashlib.sha256(raw).hexdigest()
            report['rows'],report['added_paths'] = compare(state,objects,before)
            report['existing_recorded_fields_and_inventory_unchanged'] = True
        else:
            for hz in (50,60):
                for label,_,_ in CONTROLS:
                    for kind,name in (('types',f'MCP PD Type {label} {hz}'),('elements',f'MCP PD {label} {hz}')):
                        if any(o.GetAttribute('loc_name')==name for o in objects[kind]):
                            raise RuntimeError('Name collision; do not overwrite or recreate')
            if not state['types']:
                raise RuntimeError('Existing type baseline empty')
        report['success'] = True
    except Exception as exc:
        report['error'] = str(exc)
    return report


def main(baseline_file=None,launcher_file=None):
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError('Use interactive ComPython with MCP stopped')
    folder = HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    mode = 'VERIFY' if baseline_file else 'BASELINE'
    path = folder/('PHYSICAL_DELTA_CREATOR_'+mode+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]+'.json')
    result = run(app,baseline_file)
    if launcher_file:
        result['launcher_sha256'] = hashlib.sha256(Path(launcher_file).read_bytes()).hexdigest()
    with path.open('x',encoding='utf-8') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')
    app.PrintPlain('PHYSICAL_DELTA_CREATOR_RESULT_FILE: '+str(path))
    app.PrintPlain(json.dumps({k:result.get(k) for k in ('success','mode','error')}))


if __name__ == '__main__':
    main()
