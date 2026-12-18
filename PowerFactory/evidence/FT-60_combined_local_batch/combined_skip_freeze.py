"""Freeze which launch-1 cases passed and are skipped in launch 2. No native connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

work = Path(sys.argv[1])
target = Path(sys.argv[2])
here = Path(__file__).resolve().parent
LAUNCH1 = "combined_batch_20261208T112404Z_e81c370c"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


result_path = work/f"{LAUNCH1}_result.json"
result = json.loads(result_path.read_bytes())
assert result["success"] is False and result["stopped_after"] == "N05-60-F"
assert result["matrix_sha256"] == sha(here/"combined_frozen.json")
skips = []
for row in result["rows"]:
    for kind in ("UNB", "SLG"):
        rec = row.get(kind)
        if rec and rec.get("success") is True and row["inventory_passed"]:
            skips.append(dict(fixture=row["fixture"], case=kind,
                              evidence=f"{LAUNCH1}_result.json", passed_under=(rec.get("matching_hypotheses")
                                                                              or rec.get("matching_fault_models"))))
assert len(skips) == 12, len(skips)
manifest = dict(
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    matrix_sha256=sha(here/"combined_frozen.json"),
    launch1=dict(name=LAUNCH1, result_sha256=sha(result_path),
                 journal_sha256=sha(work/f"{LAUNCH1}_journal.ndjson"),
                 runner_sha256=result["runner_sha256"], verdict=False,
                 stop="Native licence error during N05-60-F unbalanced LF; 19 of 84 fixtures recorded."),
    policy=("Skip only cases whose launch-1 verdict passed (UNB and reverse SLG). LL and LLG failed under the "
            "frozen fault-bus m:Ikss channel and are rerun in full; launch-1 verdicts stay false."),
    scoring_change=("Launch 2 scores LL and LLG on m:Ikss:B and m:Ikss:C plus terminal I0, against the unchanged "
                    "frozen predictions (LL: fault_current_ka for both faulted phases; LLG: phase_b_ka and "
                    "phase_c_ka). Chosen after launch 1 showed fault-bus m:Ikss = 0.0 for 2psc and 2pgf; no "
                    "predicted value is changed."),
    skipped=skips)
with target.open("x", encoding="utf-8", newline="\n") as f:
    json.dump(manifest, f, indent=2)
    f.write("\n")
print("Skip manifest", len(skips), sha(target))
