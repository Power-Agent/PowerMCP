# Reproducible simulation run manifests

`powermcp.run_manifest` provides portable provenance records for completed or
planned power-system studies. A manifest records engine identity, study
identity, event origin, solver settings, and SHA-256 hashes of input and result
artifacts.

## Design properties

- **Content-addressed:** changing a solver setting or an input hash changes the
  manifest digest.
- **Portable:** artifact names are logical identifiers; absolute local paths
  are not included.
- **Strict JSON:** non-finite numbers, non-string mapping keys, and arbitrary
  Python objects are rejected.
- **Streaming:** files are hashed in fixed-size chunks instead of being loaded
  into memory.
- **Verifiable:** manifest contents and artifact bytes can be checked after
  moving results to an archive or another machine.

## Example

```python
from powermcp.run_manifest import (
    build_run_manifest, sha256_file, verify_artifact_hashes,
    verify_run_manifest,
)

manifest = build_run_manifest(
    engine="pandapower",
    case_id="case14",
    study_type="load_flow",
    input_hashes={"network": sha256_file("case14.json")},
    settings={"algorithm": "nr", "tolerance_mva": 1e-8},
    engine_version="2.x",
)
assert verify_run_manifest(manifest)["valid"]

check = verify_artifact_hashes(
    manifest["result_hashes"],
    {"results": "results.json"},
)
```

The caller supplies the logical artifact names and the actual solver settings.
The module cannot infer hidden settings from vendor binaries or guarantee
equivalence between different network models. A valid manifest proves
integrity of the recorded metadata and hashes, not physical validity of the
simulation.
