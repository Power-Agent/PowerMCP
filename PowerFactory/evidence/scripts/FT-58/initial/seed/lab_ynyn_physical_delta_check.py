"""FT-53 candidate: native iIntDelta=1 passive-T checks, NOT creator support.

Default entry point performs temporary-copy mapping only. The separate fault
launcher requires the successful mapping JSON and matching dependency hashes.
"""
import hashlib
import importlib.util
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

PROJECT = r'\<user>.IntUser\test.IntPrj'
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_ynyn_internal_delta_mapping_check as native
import lab_transformer_earth_fault_reference_check as engine

DEPENDENCIES = ('lab_ynyn_physical_delta_check.py', 'lab_ynyn_internal_delta_mapping_check.py',
    'lab_ynyn_fault_response_check.py', 'lab_transformer_zero_sequence_mapping_check.py',
    'lab_transformer_earth_fault_reference_check.py')
LIMITATIONS = [
    'Engineering native iIntDelta=1 equivalent-circuit probes, not author Table 10 assignments or a physical core model.',
    'Only 100 MVA 380/110 kV YNyn0, linear 3/5-limb selectors, 50/60 Hz and the eight declared passive-T controls.',
    'No-load losses/current disabled for faults; winding resistance retained. Not sampled lossy, saturation, RMS/EMT or tertiary thermal/current-rating validation.',
    'No creator/catalog/default changes. All unvalidated configurations, including production physical internal delta, remain unsupported.',
    'Existing recorded fields/inventories are compared, not every native attribute. Cached calculation results can be invalidated.',
    'Temporary case/grid activation is restored and only owned objects are deleted; failed restoration/cleanup must be reviewed, not silently retried.',
]


def hashes():
    return {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in DEPENDENCIES}


def check_module_origins():
    for module, filename in ((native, 'lab_ynyn_internal_delta_mapping_check.py'),
            (native.common, 'lab_transformer_zero_sequence_mapping_check.py'),
            (engine, 'lab_transformer_earth_fault_reference_check.py')):
        if Path(module.__file__).resolve() != (HERE/filename).resolve():
            raise RuntimeError('Cached helper from another folder; save work and restart interactive PowerFactory before retrying')


def private_module(filename, label):
    spec = importlib.util.spec_from_file_location(label, HERE/filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def controls():
    x1 = math.sqrt(.15**2-.00405**2)
    for limb in (3, 5):
        for hz in (50., 60.):
            for scale in (1., 4.):
                # Deliberately unequal R/X and unequal R/X split fractions.
                yield dict(limbs=limb, internal_delta=True, frequency_hz=hz,
                    delta_impedance_scale=scale, hv=complex(.0015, .35*x1),
                    lv=complex(.00255, .65*x1), tertiary=scale*complex(.0009, .18),
                    role='Declared passive delta-branch equivalent, not a sampled author delta label')


def check_native(obj, control):
    h, l, t = (control[k] for k in ('hv', 'lv', 'tertiary'))
    measurements = native.terminal_measurements(h, l, t)
    expected = dict(iIntDelta=1, r0pu=(h+l).real, x0pu=(h+l).imag,
        uk0tr=100*abs(h+l), ur0tr=100*(h+l).real,
        zx0hl_n=abs(t)/abs(h+l), rtox0_n=t.real/t.imag)
    for suffix, value in measurements.items():
        expected.update({'r0pu_'+suffix:value.real, 'x0pu_'+suffix:value.imag,
                         'uk0_'+suffix:100*abs(value), 'ur0_'+suffix:100*value.real})
    native.common.verify(obj, expected)
    retained = {s:complex(obj.GetAttribute('r0pu_'+s), obj.GetAttribute('x0pu_'+s)) for s in measurements}
    recovered = native.recover_passive_t(retained)
    for actual, wanted in zip(recovered, (h, l, t)):
        if abs(actual-wanted) > 1e-5*max(1., abs(wanted)):
            raise RuntimeError('Recovered branch differs from declared passive impedance')
    # These alternative splits are captured, not treated as aliases or fitted.
    return dict(expected_native=expected,
        expected_measurements={s:native.pair(v) for s,v in measurements.items()},
        recovered_branches={k:native.pair(z) for k,z in zip(('hv','lv','tertiary'), recovered)},
        unverified_split_fields={k:obj.GetAttribute(k) for k in ('zx0hl_h','zx0hl_l','itrdr0','itrdl0','itrdr0_lv','itrdl0_lv')})


def configure_copy(obj, control, transitions):
    x1 = math.sqrt(.15**2-.00405**2)
    z = control['hv']+control['lv']
    native.commit(obj, dict(nt2ph=3, frnom=control['frequency_hz'], strn=100., utrn_h=380., utrn_l=110.,
        tr2cn_h='YN', tr2cn_l='YN', nt2ag=0, it0mt=0, itrmt=0, itrldf=0, iHyster=0,
        iIntDelta=0, iLimb=control['limbs'], itapch=0, r1pu=.00405, x1pu=x1,
        pfe=0., curmg=0., itrdr=.5, itrdl=.5, r0pu=z.real, x0pu=z.imag,
        itrdr0=.0015/.00405, itrdl0=.35, zx0hl_n=abs(control['tertiary'])/abs(z),
        rtox0_n=control['tertiary'].real/control['tertiary'].imag), transitions)
    native.commit(obj, dict(iIntDelta=1), transitions)
    measurements = native.terminal_measurements(control['hv'], control['lv'], control['tertiary'])
    native.commit(obj, {field:value for suffix,m in measurements.items()
        for field,value in (('r0pu_'+suffix,m.real), ('x0pu_'+suffix,m.imag))}, transitions)
    native.common.verify(obj, dict(iIntDelta=1, iLimb=control['limbs'], frnom=control['frequency_hz'],
        strn=100., utrn_h=380., utrn_l=110., tr2cn_h='YN', tr2cn_l='YN', nt2ag=0,
        uktr=15., pcutr=405., pfe=0., curmg=0., itrmt=0, itrldf=0, iHyster=0, itapch=0))
    return check_native(obj, control)


def equipment_state(app):
    project, case = app.GetActiveProject(), app.GetActiveStudyCase()
    if '<user>' in PROJECT or engine.name(project) != PROJECT or engine.name(case) != PROJECT+r'\Study Cases.IntPrjfolder\Case 1.IntCase':
        raise RuntimeError('Set PROJECT and manually activate existing test / Case 1')
    prefix = engine.name(app.GetProjectFolder('netdat'))+'\\'
    fields = {
        '*.ElmTr2': ('typ_id','bushv','buslv','outserv','neutConfig','cgnd_h','cgnd_l','re0tr_h','xe0tr_h','re0tr_l','xe0tr_l'),
        '*.ElmTerm': ('uknom','outserv'), '*.ElmNet': ('frnom',),
        '*.ElmXnet': ('bus1','outserv','bustp','usetp','snss','snssmin','rntxn','rntxnmin','x0tx1','r0tx0','z2tz1'),
        '*.StaSwitch': ('on_off',),
    }
    report = dict(project=engine.name(project), case=engine.name(case), scenario=engine.name(app.GetActiveScenario()),
        calculation_relevant_physical_grids=engine.active_grids(app),
        types={engine.name(o):dict(native.snapshot(o), itapch=o.GetAttribute('itapch')) for o in project.GetContents('*.TypTr2',1) or []})
    for pattern, keys in fields.items():
        report[pattern] = {engine.name(o):{k:engine.name(v) if hasattr(v,'GetFullName') else v for k in keys for v in [o.GetAttribute(k)]}
            for o in project.GetContents(pattern,1) or [] if engine.name(o).startswith(prefix)}
    report['physical_inventory'] = sorted(engine.name(o) for o in project.GetContents('*',1) or [] if engine.name(o).startswith(prefix))
    return report


def verify_gate(filename):
    raw = Path(filename).read_bytes()
    prior = json.loads(raw.decode('utf-8-sig'))
    if prior.get('test') != 'FT-53 physical-delta candidate' or prior.get('mode') != 'mapping' or prior.get('success') is not True:
        raise RuntimeError('A successful FT-53 mapping JSON is required; do not run faults')
    mapped = prior.get('mapping', {})
    if (mapped.get('success') is not True or mapped.get('cleanup_ok') is not True
            or mapped.get('remaining_objects') != [] or len(mapped.get('rows', [])) != 8
            or not all(r.get('passed') is True for r in mapped['rows'])
            or prior.get('existing_recorded_fields_and_inventory_unchanged') is not True):
        raise RuntimeError('Mapping lacks complete passing rows, preservation or cleanup')
    if prior.get('script_sha256') != hashes() or prior.get('control_definitions') != native.common.sanitize(serial_controls()):
        raise RuntimeError('Mapping dependency hashes/controls changed; stop, do not bypass gate')
    return hashlib.sha256(raw).hexdigest()


def serial_controls():
    return [{k:native.pair(v) if isinstance(v,complex) else v for k,v in c.items()} for c in controls()]


def run(app, save, mapping_file=None):
    report = dict(test='FT-53 physical-delta candidate', mode='fault' if mapping_file else 'mapping',
        success=False, creator_support_changed=False, limitations=LIMITATIONS,
        script_sha256=hashes(), control_definitions=serial_controls(), runs=[])
    before = None
    try:
        check_module_origins()
        if mapping_file:
            report['mapping_input_sha256'] = verify_gate(mapping_file)
        before = equipment_state(app)
        report['existing_equipment_before'] = before
        save(report)
        if not mapping_file:
            mapping = private_module('lab_ynyn_internal_delta_mapping_check.py', 'ft53_private_mapping')
            mapping.PROJECT, mapping.controls, mapping.configure_copy = PROJECT, controls, configure_copy
            report['mapping'] = mapping.run(app)
            if not report['mapping']['success']:
                raise RuntimeError('Mapping failed; inspect mapping.error/cleanup, do not proceed to faults')
        else:
            harness = private_module('lab_ynyn_fault_response_check.py', 'ft53_private_fault')
            harness.PROJECT = PROJECT
            harness.native = SimpleNamespace(pair=native.pair, common=native.common, snapshot=native.snapshot,
                configure_copy=configure_copy, check_native=check_native)
            for control in controls():
                def progress(partial):
                    save(dict(report, current_run=partial))
                result = harness.run_case(app, control, progress)
                report['runs'].append(result)
                save(report)
                if not result['success']:
                    raise RuntimeError('Isolated case failed; inspect its error/restoration/cleanup; no fitting or retry')
            if len(report['runs']) != 8:
                raise RuntimeError('Incomplete eight-case fault batch')
        report['success'] = True
    except Exception as exc:
        report['error'] = str(exc)
    finally:
        if before is not None:
            try:
                after = equipment_state(app)
                report['existing_equipment_after'] = after
                report['existing_recorded_fields_and_inventory_unchanged'] = after == before
                report['success'] = report['success'] and after == before
                if after != before:
                    report.setdefault('error','Existing recorded fields, inventory or context changed; inspect before/after')
            except Exception as exc:
                report['success'] = False
                report['preservation_error'] = str(exc)
    save(report)
    return report


def main(mapping_file=None, launcher_file=None):
    import powerfactory
    app = powerfactory.GetApplication()
    if app is None:
        raise RuntimeError('Use interactive ComPython with MCP stopped')
    folder = HERE/'lab_results'
    folder.mkdir(exist_ok=True)
    mode = 'FAULT' if mapping_file else 'MAPPING'
    output = folder/('YNYN_PHYSICAL_DELTA_'+mode+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]+'.json')
    with output.open('x+', encoding='utf-8') as stream:
        def save(data):
            data = native.common.sanitize(data)
            if launcher_file:
                data = dict(data, launcher_sha256=hashlib.sha256(Path(launcher_file).read_bytes()).hexdigest())
            text = json.dumps(data, indent=2, allow_nan=False)+'\n'
            stream.seek(0)
            stream.write(text)
            stream.truncate()
            stream.flush()
        save(dict(success=False, status='Started; incomplete until final result', script_sha256=hashes()))
        result = run(app, save, mapping_file)
    app.PrintPlain('YNYN_PHYSICAL_DELTA_RESULT_FILE: '+str(output))
    app.PrintPlain(json.dumps({k:result.get(k) for k in ('success','mode','error','existing_recorded_fields_and_inventory_unchanged')}))


if __name__ == '__main__':
    main()
