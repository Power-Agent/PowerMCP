"""Deterministic bounded controls from pinned author tables; never execute generator."""
import math
import lab_linear_transformer_plan as author


def profiles(folder):
    mapping, _, source = author.profiles(folder)
    bases = [c for c in mapping if c['position']=='mid' and
        ((c['family']=='YNyn' and c['sn']==100.) or
         (c['family']=='Block' and c['sn'] == {'B40':40.,'B200HV110':200.,'B200HV345':200.,'B800':800.,'B1200':1200.}[c['rule_id'].split(':')[1]]))]
    # The four physical-delta controls use the same 100 MVA loss table, not a
    # claim that the author's delta-sampling label is a physical delta winding.
    source100 = next(c for c in bases if c['family']=='YNyn')
    for limb in (3,5):
        for hz in (50.,60.):
            for scale in (1.,4.):
                c = dict(source100, family='physical_delta', rule_id='physical_delta', frequency_hz=hz,
                         limbs=limb, delta_impedance_scale=scale, delta_sampling_label=None)
                c['id'] = f'physical_delta_C{limb}D{scale:g}_{hz:g}'
                bases.append(c)
    if len(bases) != 26:
        raise ValueError('Unexpected bounded base inventory')
    controls=[]
    for c in bases:
        for label, q in (('low',0.),('mid',.5),('high',1.)):
            row=c['source_nameplate']
            sample=lambda key: row[key]['min']+q*(row[key]['max']-row[key]['min'])
            v=dict(c, loss_sample=label, pfe=sample('P_l'), curmg=100*sample('I_l'))
            # Keep midpoint leakage fixed to isolate loss/current sampling.
            v['id']=c['id']+'_loss_'+label
            if v['curmg']/100 < v['pfe']/(1000*v['sn']):
                raise ValueError('Nonphysical no-load sample')
            controls.append(v)
    return dict(source=source, controls=controls, supply_sides=['HV','LV'], loading_mva_pu=[0.,.25,.75],
                reference_source=dict(title='PowerFactory 2026 Technical Reference: Two-Winding Transformer (3-Phase) (ElmTr2,TypTr2)',
                    revision='2026-02-13 Revision 2',section='1.1.1, Figure 1.1 and equations 1-15',
                    supplied_pdf_sha256='bde57c883013d2fab8803f3d0b822ed0ee99d5668c2e9e849c38e0555ca9a3c7',
                    distribution='Reference inspected, not redistributed'),
                load_power_factor=.95, lossless_controls_per_type=2,
                planned_counts=dict(types=78, lossy_rows=468, lossless_rows=156, load_flow_executions=624),
                support_changed=False, defaults_changed=False,
                unsupported=['Yzn','ground-fault/loss interactions','saturation/RMS/EMT combinations',
                    'physical core/limb behavior','unrestricted Block sizing/sampling','all loss/impedance sample combinations',
                    'thermal/tertiary ratings','clock-angle/phasor certification'])
