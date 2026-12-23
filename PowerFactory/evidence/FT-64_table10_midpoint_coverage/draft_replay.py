"""Recompute archived currents and report candidate/control separation per fault."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path

from draft_reference import HERE, YN_ROWS, currents, network_values
from ft62_post_run_analysis import measured_currents


def read(path):
    data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return json.loads(data)


def replay(evidence):
    archives = (
        ("FT-60 SLG", "FT-60_non_yzn_local_batch", "non_yzn_frozen.json", "native_result.json"),
        ("FT-60 combined", "FT-60_combined_local_batch", "combined_frozen.json.gz", "native_result.json.gz"),
        ("FT-60 Block", "FT-60_block_rf_local_batch", "rf_block_frozen.json", "native_result.json"),
        ("FT-62 Block", "FT-62_block_zero_sequence", "ft62_frozen.json", "native_result.json"),
    )
    scores = defaultdict(list)
    for label, folder, inputs, result in archives:
        rows = {r["id"]: r for r in read(evidence/folder/inputs)["rows"]}
        for observed in read(evidence/folder/result)["rows"]:
            row = rows[observed.get("fixture", observed.get("profile"))]
            family = observed["family"]
            if family not in ("Dyn5", "YNd11", "YNd11-25", "YNyn", "Block"):
                continue
            if (family == "Block") != label.endswith("Block"):
                continue
            for kind in ("SLG", "LLG"):
                if label == "FT-60 SLG":
                    if kind != "SLG" or not observed["fault"].get("checks"):
                        continue
                    case = row["expected"]
                    got = {k: v["actual"] for k, v in observed["fault"]["checks"]["retained_delta_load"].items()}
                else:
                    if not observed.get(kind, {}).get("raw_fault_bus_ka"):
                        continue
                    case = row["cases"][kind]
                    got = measured_currents(observed[kind], kind)
                p = row["parameters"]
                nominal = (row["type_readback"] if label == "FT-62 Block" else
                           row["block_readback_gate"]["type"] if label == "FT-60 Block" else
                           case["type_expected"] if label == "FT-60 SLG" else
                           row["zero_sequence"]["type_attributes"])
                if family == "YNyn" and label == "FT-60 SLG":
                    mag = {xr: mag for _, _, xr, mag in YN_ROWS}
                    nominal = dict(nominal, zx0hl_n=mag[row["options"]["x0_x1_ratio"]])
                clock = row["options"]["clock_number"]
                v = network_values(p, "YNd11" if family == "YNd11-25" else family, clock, nominal)
                feed = row.get("feed", case.get("feed"))
                kv = p["high_voltage_kv" if feed == "LV" else "low_voltage_kv"]
                rf = case.get("rf_ohm", 0.) * p["rated_power_mva"] / kv ** 2
                predicted = currents(v, feed, kind, rf)
                nonzero = {k: abs(got[k]-x)/abs(x) for k, x in predicted.items() if x}
                zero_error = max((abs(got[k]) for k, x in predicted.items() if x == 0), default=0.)
                key = (label, family)
                scores[key].append(dict(fixture=row["id"], kind=kind, relative_error=max(nonzero.values()),
                                        zero_current_error_ka=zero_error))
    assert sum(map(len, scores.values())) == 105, "Archived SLG/LLG replay coverage changed"
    assert all(e["relative_error"] < 1e-6 and e["zero_current_error_ka"] <= 1e-7
               for entries in scores.values() for e in entries), "Archived current replay changed"
    return [
        dict(archive=archive, family=family, cases=len(entries),
             max_relative_error=max(e["relative_error"] for e in entries),
             max_zero_current_error_ka=max(e["zero_current_error_ka"] for e in entries),
             worst=max(entries, key=lambda e: e["relative_error"]))
        for (archive, family), entries in scores.items()
    ]


def controls():
    entries = []
    for launch in (1, 2, 3):
        for row in read(HERE / f"launch_{launch}_sealed.json")["rows"]:
            for kind, case in row["cases"].items():
                sep = case["control_separation"]
                metric = max(sep, key=lambda key: sep[key]["combined_tolerances"])
                entries.append(dict(launch=launch, fixture=row["id"], fault=kind, metric=metric,
                                    control=case["control_model"],
                                    percent=sep[metric]["percent"],
                                    primary_tolerances=sep[metric]["primary_tolerances"],
                                    combined_tolerances=sep[metric]["combined_tolerances"],
                                    max_primary_tolerances=max(item["primary_tolerances"] for item in sep.values())))
    with (HERE/"control_separations.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=entries[0])
        writer.writeheader()
        writer.writerows(entries)
    return dict(by_launch=[dict(launch=launch, cases=len(group),
                                smallest_percent=min(e["percent"] for e in group),
                                smallest_combined_tolerances=min(e["combined_tolerances"] for e in group))
                           for launch in (1, 2, 3)
                           for group in [[e for e in entries if e["launch"] == launch]]],
                below_two_primary_tolerances=[e for e in entries if e["max_primary_tolerances"] < 2],
                below_two_combined_tolerances=[e for e in entries if e["combined_tolerances"] < 2])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    result = dict(archived_replay=replay(args.evidence), controls=controls())
    (HERE/"reference_report.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()




