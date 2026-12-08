# Restricted physical internal-delta diagnostic creator

Restricted opt-in: `zero_sequence_model="ynyn_physical_delta_equivalent"`.
Defaults stay `unchanged`; `physical_delta_control` defaults to null and must
remain null for every other mode. Separate from `ynyn_author_equivalent`.

Required: 100 MVA, class `380/110`, YNyn0, 50/60 Hz, seed 42,
`out_of_service=true`, `saturation_model="unchanged"`. Omit both ratio inputs.

| Control | Native limb selector | Delta-branch multiplier |
| --- | --- | --- |
| C3D1 | 3 | 1 |
| C3D4 | 3 | 4 |
| C5D1 | 5 | 1 |
| C5D4 | 5 | 4 |

On 100 MVA base, `x1=sqrt(0.15^2-0.00405^2)`; declared branches are HV
`0.0015+j*0.35*x1`, LV `0.00255+j*0.65*x1`, delta `multiplier*(0.0009+j*0.18)`.
Engineering controls, NOT Table 10 samples. Fixed uk=15%, Pcu=405 kW,
pfe=curmg=0; winding resistance retained. Linear magnetization, no hysteresis
or tap changer, both neutrals solidly connected.

Initialization checks the fresh delta flag, units, per-field committed writes,
retained measurement inputs, derived series impedance, grounding and nameplate.
Order: delta off, declared initialization, delta on, six measurement inputs.
Alternative split fields are not treated as aliases or fitted to fault currents.
Full preview/confirmation is mandatory and binds the selected control.
Rollback retains types referenced by surviving transformers.

FT-53 covers copied-type mapping and isolated faults. FT-54 verifies eight fresh
integrated out-of-service creations/readbacks with recorded-field/inventory
preservation, including actual cubicle ownership and switch states. No
calculations were run during creator readback; integrated response is unvalidated. Preserve nine scenario warnings and initial launcher
failure. Five dependency reconstructions match; exact configured Lab files were
not supplied and the fault-launcher reconstruction remains unmatched.

Unsupported: arbitrary branches/ratios/ratings/seeds; source-author physical-delta
equivalence or complete Table 10; physical core/limb behavior; full sampled losses;
tertiary thermal/current rating; Yzn; saturation/inrush/remanence/hysteresis and
RMS/EMT response. Successful creator readback must not broaden these limits.
