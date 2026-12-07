"""Bounded mid-loss controls only; no Yzn/saturation or unrestricted creator sampling."""
import lab_lossy_linear_plan as steady


def make_plan(folder):
    prior=steady.profiles(folder)
    controls=[c for c in prior['controls'] if c['loss_sample']=='high']
    if len(controls)!=26: raise ValueError('Unexpected bounded base inventory')
    return dict(controls=controls,source=prior['source'],
        reference_source=dict(prior['reference_source'],
            section='1.1.1 Figure 1.1/equations 1-15; zero-sequence/native passive-T definitions; section 4.2 Complete Short-Circuit'),
        source_sk_multiplier=10.,source_rx=.1,source_negative_positive_ratio=1.,source_c=1.,
        source_initial_voltage_controls=[1.,.97],source_zero_ratios=[1.,4.],
        scenarios=['baseline','source_X0_x4','fault_side_neutral_R'],neutral_resistance_pu=.1,
        planned_counts=dict(types=26,source_control_rows=168,fault_pairs=168,
            load_flow_executions=504,short_circuit_executions=504,total_executions=1008,loss_differential_checks=84),
        no_load_acceptance= dict(voltage=dict(relative=1e-5,absolute=1e-5),
            current=dict(relative=.005,absolute=1e-7),power=dict(relative=.005,absolute=2e-6)),
        fault_acceptance=dict(relative=.005,absolute_ka=1e-5,origin='Unchanged FT-55 absolute fault-current comparison'),
        differential_acceptance=dict(relative=.02,absolute_ka=1e-7,conditioning_multiple=10.,
            origin='Predeclared incremental-current check; no post-result fitting'),
        success_meaning='All declared measurements completed safely, not automatically reference validation or creator support.',
        defaults_changed=False,creator_support_changed=False,
        unsupported=['Yzn','saturation/RMS/EMT combinations','physical core/limb behavior','tertiary ratings',
            'loss endpoints and arbitrary sampled combinations','loaded faults','other ratings/seeds/ratios',
            'unrestricted Block sizing/sampling','clock-angle/phasor certification'])
