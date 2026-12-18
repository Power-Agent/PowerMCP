"""Read-only baseline/independent creator readback. Never creates, edits or calculates equipment."""
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT = r"\<user>.IntUser\test.IntPrj"
MODE = 'baseline'  # Change to 'verify' only after approved MCP creation.
BASELINE_FILE = ''  # Exact baseline JSON path printed by the first execution.
TYPE_FIELDS = ('strn', 'frnom', 'utrn_h', 'utrn_l', 'tr2cn_h', 'tr2cn_l', 'nt2ag',
    'r1pu', 'x1pu', 'r0pu', 'x0pu', 'ur0tr', 'uk0tr', 'uktr', 'pcutr', 'pfe', 'curmg',
    'itrmt', 'itrldf', 'iHyster', 'iIntDelta', 'iLimb', 'itapch', 'itrdr0', 'itrdl0',
    'itrdr0_lv', 'itrdl0_lv', 'zx0hl_n', 'rtox0_n')
ELEMENT_FIELDS = ('typ_id', 'bushv', 'buslv', 'outserv', 'neutConfig', 'cgnd_h', 'cgnd_l',
                  're0tr_h', 'xe0tr_h', 're0tr_l', 'xe0tr_l')
ROWS = (('C3N', 7.5, 3, 6.5), ('C3S', 2.4, 3, 1.7), ('C5N', 55., 5, 55.), ('C5S', 3.5, 5, 1.7))


def path(obj):
    return None if obj is None else obj.GetFullName()


def value(v):
    return path(v) if hasattr(v, 'GetFullName') else v


def snapshot(objects, fields):
    return {path(o):{f:value(o.GetAttribute(f)) for f in fields} for o in objects}


def require(obj, fields):
    for field, expected in fields.items():
        actual = value(obj.GetAttribute(field))
        if isinstance(expected, (int, float)):
            if not math.isclose(float(actual), expected, rel_tol=1e-5, abs_tol=1e-7):
                raise RuntimeError(f'{path(obj)} {field}: expected {expected}, got {actual}')
        elif actual != expected:
            raise RuntimeError(f'{path(obj)} {field}: expected {expected}, got {actual}')


def inspect(app):
    project, case = app.GetActiveProject(), app.GetActiveStudyCase()
    if '<user>' in PROJECT or path(project) != PROJECT or path(case) != PROJECT+r'\Study Cases.IntPrjfolder\Case 1.IntCase':
        raise RuntimeError('Set PROJECT and activate existing test / Case 1')
    prefix = path(app.GetProjectFolder('netdat'))+'\\'
    def objects(pattern, physical=False):
        return [o for o in project.GetContents(pattern, 1) or [] if not physical or path(o).startswith(prefix)]
    grids = objects('*.ElmNet', True)
    types = objects('*.TypTr2')
    elements = objects('*.ElmTr2', True)
    buses = objects('*.ElmTerm', True)
    state = dict(project=path(project), case=path(case), scenario=path(app.GetActiveScenario()),
        calculation_relevant_physical_grids=sorted(path(o) for o in app.GetCalcRelevantObjects('*.ElmNet') or [] if path(o).startswith(prefix)),
        types=snapshot(types, TYPE_FIELDS), elements=snapshot(elements, ELEMENT_FIELDS),
        buses=snapshot(buses, ('uknom', 'outserv')), grids=snapshot(grids, ('frnom',)))
    return state, dict(types=types, elements=elements, buses=buses, grids=grids)


def one(objects, label, cls):
    found = [o for o in objects if o.GetAttribute('loc_name') == label and o.GetClassName() == cls]
    if len(found) != 1:
        raise RuntimeError(f'Expected exactly one {label}.{cls}; found {len(found)}')
    return found[0]


def run(app):
    report = dict(success=False, mode=MODE, calculations_run=False, model_writes=False,
        limitations=['Readback only, not response/simulation validation or cleanup of successful integration objects.',
            'Existing-equipment preservation covers the recorded fields, not every possible native attribute.',
            'Grid activation may change the calculation-relevant set; before/after sets are independently queried, not inferred.'])
    try:
        state, objs = inspect(app)
        report['state'] = state
        proposed_types = {f'MCP YNyn Type {row[0]} {hz}' for row in ROWS for hz in (50, 60)}
        proposed_elements = {f'MCP YNyn {row[0]} {hz}' for row in ROWS for hz in (50, 60)}
        proposed_grids = {f'MCP YNyn Creator {hz}Hz' for hz in (50, 60)}
        proposed_buses = {f'MCP YNyn {side} {voltage} {hz}' for side, voltage in (('HV', 380), ('LV', 110)) for hz in (50, 60)}
        if MODE == 'baseline':
            for kind, names in (('types', proposed_types), ('elements', proposed_elements), ('grids', proposed_grids), ('buses', proposed_buses)):
                if any(o.GetAttribute('loc_name') in names for o in objs[kind]):
                    raise RuntimeError('Proposed name collision; do not overwrite or recreate')
            if not state['types']:
                raise RuntimeError('Existing type baseline is empty')
        elif MODE == 'verify':
            raw = Path(BASELINE_FILE).read_bytes()
            before = json.loads(raw.decode('utf-8-sig'))
            if before.get('success') is not True or before.get('mode') != 'baseline':
                raise RuntimeError('Expected successful baseline JSON')
            report['baseline_sha256'] = hashlib.sha256(raw).hexdigest()
            old = before['state']
            for k in ('project', 'case', 'scenario'):
                if state[k] != old[k]:
                    raise RuntimeError('Original context identity changed: '+k)
            report['existing_recorded_fields_unchanged'] = False
            for kind in ('types', 'elements', 'buses', 'grids'):
                if {p:state[kind].get(p) for p in old[kind]} != old[kind]:
                    raise RuntimeError('Existing recorded fields changed: '+kind)
            report['existing_recorded_fields_unchanged'] = True
            rows, added = [], dict(types=set(), elements=set(), buses=set(), grids=set())
            report['rows'] = rows
            for hz in (50, 60):
                grid = one(objs['grids'], f'MCP YNyn Creator {hz}Hz', 'ElmNet')
                require(grid, dict(frnom=hz))
                added['grids'].add(path(grid))
                buses = {}
                for side, voltage in (('HV', 380), ('LV', 110)):
                    bus = one(objs['buses'], f'MCP YNyn {side} {voltage} {hz}', 'ElmTerm')
                    require(bus, dict(uknom=voltage, outserv=1))
                    if path(bus.GetParent()) != path(grid):
                        raise RuntimeError('Bus belongs to unexpected grid')
                    added['buses'].add(path(bus))
                    buses[side] = bus
                for label, ratio, limb, mag in ROWS:
                    typ = one(objs['types'], f'MCP YNyn Type {label} {hz}', 'TypTr2')
                    tr = one(objs['elements'], f'MCP YNyn {label} {hz}', 'ElmTr2')
                    x1 = math.sqrt(.15**2-.00405**2)
                    r0, x0 = .00405, ratio*x1
                    require(typ, dict(strn=100., frnom=hz, utrn_h=380., utrn_l=110., tr2cn_h='YN', tr2cn_l='YN', nt2ag=0,
                        uktr=15., pcutr=405., pfe=0., curmg=0., r1pu=.00405, x1pu=x1, r0pu=r0, x0pu=x0,
                        ur0tr=100*r0, uk0tr=100*math.hypot(r0, x0), itrmt=0, itrldf=0, iHyster=0,
                        iIntDelta=0, iLimb=limb, itapch=0, itrdr0=.9, itrdl0=.9, itrdr0_lv=.1, itrdl0_lv=.1, zx0hl_n=mag, rtox0_n=0.))
                    require(tr, dict(typ_id=path(typ), outserv=1, neutConfig=0, cgnd_h=0, cgnd_l=0,
                        re0tr_h=0., xe0tr_h=0., re0tr_l=0., xe0tr_l=0.))
                    if path(tr.GetParent()) != path(grid):
                        raise RuntimeError('Transformer belongs to unexpected grid')
                    for field, side in (('bushv', 'HV'), ('buslv', 'LV')):
                        if path(tr.GetAttribute(field).GetParent()) != path(buses[side]):
                            raise RuntimeError('Transformer endpoint mismatch')
                    added['types'].add(path(typ))
                    added['elements'].add(path(tr))
                    rows.append(dict(type=path(typ), transformer=path(tr), frequency_hz=hz, label=label, passed=True))
            for kind in added:
                if set(state[kind]) != set(old[kind]) | added[kind]:
                    raise RuntimeError('Unexpected inventory change: '+kind)
            report['added_paths'] = {k:sorted(v) for k,v in added.items()}
        else:
            raise RuntimeError('MODE must be baseline or verify')
        report['success'] = True
    except Exception as exc:
        report['error'] = str(exc)
    return report


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError('Run interactively with MCP stopped')
    folder = Path(__file__).resolve().parent/'lab_results'
    folder.mkdir(exist_ok=True)
    output = folder/('YNYN_CREATOR_'+MODE.upper()+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]+'.json')
    with output.open('x+', encoding='utf-8') as stream:
        stream.write('{"success": false, "status": "Inspection started"}\n')
        stream.flush()
        report = run(app)
        report['script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        stream.seek(0)
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.truncate()
    app.PrintPlain('YNYN_CREATOR_RESULT_FILE: '+str(output))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success', 'mode', 'error')}))


if __name__ == '__main__':
    main()
