"""Read the FT-61 source type once from PowerFactory's Python script interface."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path


TYPE_NAME = "EvEMTBench Test Type 110-20"
SOURCE_SUFFIX = r"\Library.IntPrjfolder\Equipment Type Library.IntPrjfolder\Transformer Types.IntPrjfolder"
FT61_RESULT_SHA256 = "d7605b7d18f63cbf4e4d76e749d964a02b07ce9e04cc9a06664eeb7853a9aca3"
# Original source snapshot, before FT-61 copied it and changed the corner fields.
FT61_SOURCE = {
    "loc_name": "EvEMTBench Test Type 110-20",
    "strn": 20.0,
    "frnom": 60.0,
    "utrn_h": 110.0,
    "utrn_l": 20.0,
    "tr2cn_h": "YN",
    "tr2cn_l": "D",
    "nt2ag": 11.0,
    "uktr": 11.278854370117188,
    "pcutr": 95.12505340576172,
    "pfe": 14.55005931854248,
    "curmg": 0.42232099175453186,
    "r1pu": 0.004756252747029066,
    "x1pu": 0.11268821358680725,
    "r0pu": 0.0,
    "x0pu": 0.029999999329447746,
    "itrldf": 0,
    "itrmt": 0,
    "iLimb": 3,
    "iIntDelta": 0,
    "iHyster": 0,
    "psi0": 1.100000023841858,
    "ksat": 3,
    "xmlin": 240.3801727294922,
    "xmair": 0.0,
    "itrdr": 0.5,
    "itrdl": 0.5,
    "nntap0": 0,
    "gm1": 0.0007275029784068465
}
EARLIER_READBACK = {"nt2ph": 3, "it0mt": 0}
# Nominal creator values. Allow native floating-point storage at the split.
CREATOR_SPLIT = {"itrdr0": 0.9, "itrdl0": 0.9, "itrdr0_lv": 0.1, "itrdl0_lv": 0.1}
SPLIT_ABS_TOL = 1e-7
OUTPUT = "FT61_lab_source_type_readback.json"


def inspect_source(app):
    """Read the unique source and compare recorded fields without changing the model."""
    d_report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "ft61_native_result_sha256": FT61_RESULT_SHA256,
        "type": TYPE_NAME,
        "success": False,
    }
    o_project = app.GetActiveProject() if app is not None else None
    if o_project is None or o_project.GetAttribute("loc_name") != "test":
        return dict(d_report, status="expected_active_project_test")
    s_expected_path = o_project.GetFullName() + SOURCE_SUFFIX + "\\" + TYPE_NAME + ".TypTr2"
    l_matches = [
        obj for obj in (o_project.GetContents("*.TypTr2", 1) or [])
        if obj.GetFullName() == s_expected_path
    ]
    if len(l_matches) != 1:
        return dict(d_report, status="source_absent_or_ambiguous")

    d_readings = {}
    l_unreadable = []
    for field in FT61_SOURCE | EARLIER_READBACK | CREATOR_SPLIT:
        try:
            value = l_matches[0].GetAttribute(field)
            if field == "loc_name":
                if value != TYPE_NAME:
                    raise ValueError()
            elif field in ("tr2cn_h", "tr2cn_l"):
                if value not in ("Y", "YN", "D", "Z", "ZN", "yn", "d", "zn"):
                    raise ValueError()
            elif type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError()
            d_readings[field] = value
        except Exception:
            # Exception messages can carry project paths and user names.
            l_unreadable.append(field)

    def compare(expected, abs_tol=None):
        d_checks = {}
        for field, value in expected.items():
            actual = d_readings.get(field)
            b_match = actual == value if abs_tol is None else (
                actual is not None and math.isclose(actual, value, rel_tol=0.0, abs_tol=abs_tol)
            )
            d_checks[field] = {"expected": value, "actual": actual, "matches": b_match}
        return d_checks

    d_ft61 = compare(FT61_SOURCE)
    d_prior = compare(EARLIER_READBACK)
    d_split = compare(CREATOR_SPLIT, SPLIT_ABS_TOL)
    b_match = not l_unreadable and all(c["matches"] for c in (d_ft61 | d_prior | d_split).values())
    return dict(d_report, success=b_match, status="matched" if b_match else "difference_or_unreadable",
                ft61_source=d_ft61, earlier_readback=d_prior, creator_split=d_split,
                split_absolute_tolerance=SPLIT_ABS_TOL, unreadable_fields=l_unreadable)


def main():
    """Save one new local JSON file without changing the project."""
    import powerfactory

    p_output = Path(__file__).resolve().with_name(OUTPUT)
    with p_output.open("x", encoding="utf-8", newline="\n") as out:
        try:
            d_result = inspect_source(powerfactory.GetApplication())
        except Exception:
            d_result = {"success": False, "status": "powerfactory_read_error",
                        "ft61_native_result_sha256": FT61_RESULT_SHA256}
        json.dump(d_result, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
