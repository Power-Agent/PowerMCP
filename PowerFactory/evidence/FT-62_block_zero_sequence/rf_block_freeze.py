"""Freeze the FT-62 reference and runner inputs without connecting to PowerFactory."""
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
from pathlib import Path
import sys

import combined_reference as ref
import rf_block_reference as block


def sha(path):
    """Return the SHA-256 of the file bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_tolerance(expected):
    """Return the established absolute or relative current tolerance."""
    return max(ref.CURRENT_ABS_KA, ref.CURRENT_REL * abs(expected))


def freeze(checkout, directory):
    """Write the immutable matrix with independent values and input hashes."""
    l_rows = []
    for rating, hv, hz in product(block.NAMEPLATES, (110, 345), (50, 60)):
        d_row = block.block_fixture(rating, hv, hz)
        for d_case in d_row["cases"].values():
            d_new = d_case["retained_delta_load"]
            d_old = d_case["old_defaults"]
            # The tolerance bands must be disjoint for at least one measured
            # metric. Then every passing primary result must reject the control.
            d_case["control_separation"] = max(
                abs(value - d_old[key]) / (current_tolerance(value) + current_tolerance(d_old[key]))
                for key, value in d_new.items()
            )
            if d_case["control_separation"] <= 1:
                raise RuntimeError(f"Old-default control is inconclusive for {d_row['id']}")
        l_rows.append(d_row)

    i_cases = sum(len(row["cases"]) for row in l_rows)
    if (len(l_rows), i_cases) != (16, 32):
        raise RuntimeError("FT-62 requires sixteen fixtures and thirty-two fault cases")
    l_package = (
        "rf_block_freeze.py", "rf_block_reference.py", "rf_block_validation.py", "combined_reference.py",
        "yzn_loaded_fault_250_lossy_validation.py", "yzn_loaded_fault_250_lossy_reference.py",
    )
    l_checkout = [
        "PowerFactory/evemtbench.py", "PowerFactory/Agent_DIgSILENT.py",
        "PowerFactory/data/evemtbench_transformers.json",
    ]
    p_evidence = checkout / "PowerFactory/evidence"
    for folder in sorted(p_evidence.glob("FT-60*")):
        for record in sorted(folder.glob("*.json*")):
            if record.name == "provenance.json" or "native_result.json" in record.name:
                l_checkout.append(record.relative_to(checkout).as_posix())
    d_plan = dict(
        frozen_at_utc=datetime.now(timezone.utc).isoformat(),
        scope="16 fresh isolated lossy Block YNd11 fixtures, LV-fed, with SLG and bolted LLG on the grounded HV side",
        counts=dict(fixtures=16, slg=16, llg=16, load_flow_prerequisites=16, native_commands=48),
        source=dict(load_p_pu=ref.LOAD_P_PU, load_q_pu=ref.LOAD_Q_PU, retained_delta_load=True,
                    source_short_circuit_mva_per_transformer_mva=ref.SOURCE_RATIO, source_r_over_x=.1),
        control=dict(r0_pu=block.BLOCK_R0, x0_pu=block.BLOCK_X0, hv_leakage_share=block.OLD_HV_SHARE,
                     zx0hl_n=block.MAG_RATIO, rtox0_n=0.,
                     criterion="Every passing fault must reject the old-default reference on at least one metric",
                     min_tolerance_band_separation=min(case["control_separation"]
                         for row in l_rows for case in row["cases"].values())),
        tolerances=dict(voltage_abs_pu=ref.VOLTAGE_ABS_PU, current_relative=ref.CURRENT_REL,
                        current_abs_ka=ref.CURRENT_ABS_KA, power_relative=ref.POWER_REL,
                        power_abs_mva=ref.POWER_ABS_MVA, readback_relative=1e-6, readback_absolute=1e-6),
        package_sha256={name: sha(directory / name) for name in l_package},
        checkout_sha256={name: sha(checkout / name) for name in l_checkout},
        rows=l_rows,
    )
    p_target = directory / "ft62_frozen.json"
    with p_target.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(d_plan, out, indent=2, allow_nan=False)
        out.write("\n")
    (directory / "SHA256SUMS").write_text(
        "\n".join(f"{digest}  {name}" for name, digest in
                  {p_target.name: sha(p_target), **d_plan["package_sha256"]}.items()) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(f"Frozen 16 fixtures, 32 fault cases. Matrix SHA-256 {sha(p_target)}")
    print(f"Minimum separation between old and new predictions {d_plan['control']['min_tolerance_band_separation']:.2f} combined tolerances")


if __name__ == "__main__":
    freeze(Path(sys.argv[1]).resolve(), Path(__file__).resolve().parent)
