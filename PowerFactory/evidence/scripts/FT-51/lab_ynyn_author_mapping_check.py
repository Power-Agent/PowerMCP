"""Temporary fresh-type source-assignment checks. No creator or fault calculations."""
import hashlib
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_ynyn_internal_delta_mapping_check as native

PROJECT = r"\<user>.IntUser\test.IntPrj"
SOURCE_COMMIT = 'c8e08dd112ab57e5ca9c2b923c666f8b0062a7ad'
SOURCE_BLOB = 'b3893c4d3161a1725464f0b6eddd63be3c468647'
SOURCE_FILE = 'evemtbench_author_generate_trafo_lib.py.txt'


def source_provenance():
    raw = (HERE/SOURCE_FILE).read_bytes()
    lf = raw.replace(b'\r\n', b'\n')
    blob = hashlib.sha1(b'blob '+str(len(lf)).encode()+b'\0'+lf).hexdigest()
    if blob != SOURCE_BLOB:
        raise RuntimeError('Author source blob mismatch; do not run the original generator')
    return dict(commit=SOURCE_COMMIT, blob=blob, supplied_sha256=hashlib.sha256(raw).hexdigest(),
        url='https://github.com/EvEMTBench/evemtbench-dataset/blob/'+SOURCE_COMMIT+'/parameter_sampling/generate_trafo_lib.py')


def controls():
    for limb in (3, 5):
        for delta_branch in (False, True):
            xr = (1.8, 3.) if limb == 3 and delta_branch else (5., 10.) if limb == 3 else (2., 5.) if delta_branch else (10., 100.)
            mr = (1., 2.4) if delta_branch else (3., 10.) if limb == 3 else (10., 100.)
            for f in (50., 60.):
                for position, q in (('low', 0.), ('mid', .5), ('high', 1.)):
                    yield dict(limbs=limb, delta_sampling_branch=delta_branch, frequency_hz=f,
                        position=position, x0_x1=xr[0]+q*(xr[1]-xr[0]), r0_r1=.95+q*.1,
                        zx0hl_n=mr[0]+q*(mr[1]-mr[0]))


def apply_inputs(obj, c, transitions):
    if obj.GetAttribute('iIntDelta') != 0:
        raise RuntimeError('Fresh-type iIntDelta is not zero; author did not explicitly set it. Stop, do not force.')
    # Intentional linear diagnostic instead of the author's RMS/EMT saturation setup.
    native.commit(obj, dict(nt2ph=3, strn=100., frnom=c['frequency_hz'], utrn_h=380., utrn_l=110.,
        tr2cn_h='YN', tr2cn_l='YN', nt2ag=0., itrmt=0, itrldf=0, iHyster=0,
        r1pu=.00405, x1pu=math.sqrt(.15**2-.00405**2), pfe=50., curmg=.405,
        itapch=0, iLimb=c['limbs']), transitions)
    # Same native targets as the pinned author code, not a shunt reinterpretation.
    r1, x1 = float(obj.GetAttribute('r1pu')), float(obj.GetAttribute('x1pu'))
    native.commit(obj, dict(x0pu=c['x0_x1']*x1, r0pu=c['r0_r1']*r1,
        zx0hl_n=c['zx0hl_n'], rtox0_n=0.), transitions)
    native.common.verify(obj, dict(iIntDelta=0, iLimb=c['limbs']))
    retained = native.snapshot(obj)
    r0, x0 = retained['r0pu'], retained['x0pu']
    native.common.verify(obj, dict(uk0tr=100*math.hypot(r0, x0), ur0tr=100*r0))
    fractions = (retained['itrdr0'], retained['itrdl0'])
    if not all(math.isfinite(v) and 0 <= v <= 1 for v in fractions):
        raise RuntimeError('Fresh native distribution outside passive diagnostic scope')
    h = complex(r0*fractions[0], x0*fractions[1])
    l = complex(r0, x0)-h
    t = complex(0, retained['zx0hl_n']*math.hypot(r0, x0))
    return dict(retained=retained, achieved_x0_x1=x0/x1, achieved_r0_r1=r0/r1,
        inferred_primary_mode_branches={k:native.pair(v) for k,v in (('hv', h), ('lv', l), ('shunt', t))},
        internal_delta_enabled=False, alternative_measurement_fields_verified=False)


def run(app, save=lambda _: None):
    report = dict(success=False, rows=[], calculations_run=False, creator_support_changed=False,
        baseline_captured=False, existing_types_unchanged=None, type_inventory_unchanged=None,
        context_unchanged=None, cleanup_ok=False, remaining_objects=[],
        scope='Author-code native assignments on fresh 100 MVA types; deterministic boundary controls, not RNG reproduction',
        limitations=['No physical internal-delta activation; delta_sampling_branch is only a source sampling label.',
            'No fault, loss, core/limb, saturation or RMS/EMT response validation.',
            'Author source is PowerFactory 2025 SP4; this diagnostic checks the Lab version without claiming cross-version equivalence.',
            'Only midpoint positive nameplate, 24 correlated low/mid/high controls; not all ratings or range combinations.'])
    project = None
    before = {}
    owned = []
    common = native.common
    tag = 'MCP YNyn Author '+uuid.uuid4().hex[:8]
    try:
        report['source'] = source_provenance()
        project, case = app.GetActiveProject(), app.GetActiveStudyCase()
        context = dict(project=common.path(project), case=common.path(case), scenario=common.path(app.GetActiveScenario()))
        report['original_context'] = context
        if '<user>' in PROJECT or context['project'] != PROJECT or context['case'] != PROJECT+r'\Study Cases.IntPrjfolder\Case 1.IntCase':
            raise RuntimeError('Set PROJECT and activate existing test / Case 1')
        before = {common.path(o):native.snapshot(o) for o in project.GetContents('*.TypTr2', 1) or []}
        if not before:
            raise RuntimeError('No existing transformer type baseline')
        report.update(baseline_captured=True, existing_types_before=before)
        source_path = PROJECT+r'\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder\Trf Grid 1400 MVA 345/300 kV (EMT).TypTr2'
        sources = [o for o in project.GetContents('*.TypTr2', 1) or [] if common.path(o) == source_path]
        if len(sources) != 1:
            raise RuntimeError('Existing type-library destination absent or ambiguous')
        parent = sources[0].GetParent()
        for index, c in enumerate(controls(), 1):
            label = tag+' '+str(index)
            path = common.path(parent)+'\\'+label+'.TypTr2'
            if project.GetContents(label+'.TypTr2', 1):
                raise RuntimeError('Temporary name collision')
            owned.append(path)
            obj = parent.CreateObject('TypTr2', label)
            if obj is None or common.path(obj) != path:
                raise RuntimeError('Creation identity mismatch; no type writes attempted')
            row = dict(control=c, temporary_type=path, fresh_defaults=native.snapshot(obj), transitions=[], passed=False)
            report['rows'].append(row)
            for field, unit in (('r1pu', 'p.u.'), ('x1pu', 'p.u.'), ('r0pu', 'p.u.'), ('x0pu', 'p.u.'), ('strn', 'MVA')):
                if str(obj.GetAttributeUnit(field)).strip() != unit:
                    raise RuntimeError('Unverified unit: '+field)
            row.update(apply_inputs(obj, c, row['transitions']), passed=True)
            save(common.sanitize(report))
    except Exception as exc:
        report['error'] = str(exc)
    finally:
        errors = []
        if project is not None:
            for path in reversed(owned):
                try:
                    for obj in project.GetContents('*.TypTr2', 1) or []:
                        if common.path(obj) == path and obj.Delete() not in (0, None):
                            raise RuntimeError('Delete failed')
                except Exception as exc:
                    errors.append(path+': '+str(exc))
            try:
                after = {common.path(o):native.snapshot(o) for o in project.GetContents('*.TypTr2', 1) or []}
                report['remaining_objects'] = [p for p in owned if p in after]
                if before:
                    report['existing_types_after'] = {p:v for p,v in after.items() if p in before}
                    report['existing_types_unchanged'] = report['existing_types_after'] == before
                    report['type_inventory_unchanged'] = set(after) == set(before)
                    now = dict(project=common.path(app.GetActiveProject()), case=common.path(app.GetActiveStudyCase()), scenario=common.path(app.GetActiveScenario()))
                    report['context_unchanged'] = now == report['original_context']
            except Exception as exc:
                errors.append('Preservation inventory: '+str(exc))
                report['remaining_objects'] = owned
        report['cleanup_errors'] = errors
        report['cleanup_ok'] = not errors and not report['remaining_objects']
    report['success'] = ('error' not in report and len(report['rows']) == 24 and all(r['passed'] for r in report['rows'])
        and all(report[k] is True for k in ('cleanup_ok', 'existing_types_unchanged', 'type_inventory_unchanged', 'context_unchanged')))
    return common.sanitize(report)


def main():
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError('Use interactive ComPython, with MCP stopped')
    folder = HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    output = folder/('YNYN_AUTHOR_MAPPING_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]+'.json')
    names = (Path(__file__).name, 'lab_ynyn_internal_delta_mapping_check.py', 'lab_transformer_zero_sequence_mapping_check.py', SOURCE_FILE)
    hashes = {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in names}
    with output.open('x+', encoding='utf-8') as stream:
        def save(data):
            text = json.dumps(dict(data, script_sha256=hashes), indent=2, allow_nan=False)+'\n'
            stream.seek(0)
            stream.write(text)
            stream.truncate()
            stream.flush()
        save(dict(success=False, status='Started; incomplete until final result'))
        report = run(app, save)
        save(report)
    app.PrintPlain('YNYN_AUTHOR_MAPPING_RESULT_FILE: '+str(output))
    app.PrintPlain(json.dumps({k:report.get(k) for k in ('success', 'error', 'existing_types_unchanged', 'cleanup_ok', 'remaining_objects')}))


if __name__ == '__main__':
    main()
