# Restricted YNyn author-assignment equivalent

Opt in with `zero_sequence_model="ynyn_author_equivalent"`. The default
remains `unchanged`; no new automatic sampling or in-service creation.

Required: class `380/110`, 100 MVA, YNyn0, 50/60 Hz, seed=42,
`r0_r1_ratio=1`, `out_of_service=true`, `saturation_model="unchanged"`.

| Explicit x0/x1 | Limb selector | Author delta-sampling label | zx0hl_n |
| --- | --- | --- | --- |
| 7.5 | 3 | false | 6.5 |
| 2.4 | 3 | true | 1.7 |
| 55 | 5 | false | 55 |
| 3.5 | 5 | true | 1.7 |

These are only the FT-51 midpoint controls. The label selects author numeric
ranges, not a physical delta winding. All four keep `iIntDelta=0`, `rtox0_n=0`,
linear RMS/EMT settings and no hysteresis. Fresh `itrdr0=itrdl0=0.9` defaults
are checked before writes, not overridden or inferred from measured currents.
Both neutrals are connected with zero grounding impedance. The new transformer
is out of service; existing buses/equipment are not changed.

The opt-in explicitly replaces the sampled positive nameplate with the
validated diagnostic point: 100 MVA, 380/110 kV, uk=15%, Pcu=405 kW,
pfe=curmg=0. Winding resistance remains nonzero. This is not a full Table 11
sampler or the author's complete transformer/saturation generator.

FT-50 verifies native assignments; FT-51 verifies isolated source/neutral fault
controls, with 25 scenario warnings preserved in a combined console. The
integrated creator's eight out-of-service creations/readbacks passed FT-52.
Preservation covers recorded fields only. Successful objects remain out of service;
two approved grids were added to the independently queried active physical-grid set.
Integrated electrical response is not validated. Source interpretation
is pinned to EvEMTBench/evemtbench-dataset commit
`c8e08dd112ab57e5ca9c2b923c666f8b0062a7ad`, function
`generate_380_110kV_trafo_lib`, and archived in FT-50/51 provenance.

Preview and exact plan-bound confirmation are mandatory. Native defaults,
type values, derived values and element grounding are verified; the existing
rollback safeguard preserves a type referenced by a surviving transformer.
No load flow, short circuit or simulation is part of creator readback.

Unsupported: physical internal delta (`iIntDelta=1`), other ratios/seeds/ratings,
full lossy response, physical core/limb behavior, Yzn, saturation combinations
and RMS/EMT response. Successful creator readback must not broaden that scope.
