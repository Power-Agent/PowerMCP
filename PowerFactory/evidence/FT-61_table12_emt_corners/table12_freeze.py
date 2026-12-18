"""Freeze the Table 12 corner matrix for the lab-PC EMT batch. No PowerFactory connection."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
target = Path(sys.argv[1])
SOURCE_UK_PCT = 11.278854370117188     # FT-40/FT-41 recorded uktr of "EvEMTBench Test Type 110-20"
SOURCE_XMLIN = 240.3801727294922       # FT-40/FT-41 recorded linear magnetizing reactance (pu)
SOURCE_PFE_KW = 14.55005931854248      # FT-41 recorded sampled iron losses
PSI0 = (1.20, 1.25)                    # Table 12 flux-linkage interval endpoints (pu)
XMAIR_FACTORS = (1.0, 2.0)             # Table 12 air-core reactance interval endpoints, multiples of uk/100
KSAT = 15                              # Table 12 / paper saturation sharpness
FREQUENCIES = (50.0, 60.0)
LOSS_MODES = ("lossless", "lossy")
VOLTAGES = (0.8, 1.6)
STEP_S = 5e-05

rows = []
for hz in FREQUENCIES:
    for loss in LOSS_MODES:
        for psi0 in PSI0:
            for factor in XMAIR_FACTORS:
                xmair = factor * SOURCE_UK_PCT / 100
                knee = (KSAT + 1) / KSAT * psi0
                assert 0 < xmair < SOURCE_XMLIN
                # 1.6 pu at rated frequency gives a 1.6 pu flux peak; it must clear 1.02 x knee to exercise saturation.
                assert 1.6 > 1.02 * knee, (psi0, knee)
                rows.append(dict(id=f"T12-{int(hz)}-{loss[:4]}-psi{psi0:.2f}-x{factor:g}uk",
                                 frequency_hz=hz, loss_mode=loss, psi0=psi0, ksat=KSAT,
                                 xmair_factor_of_uk=factor, xmair_pu=xmair, knee_flux_pu=knee,
                                 voltages_pu=list(VOLTAGES), time_step_s=STEP_S))
assert len(rows) == 16

harness = here/"lab_table12_emt_corner_check.py"
manifest = dict(
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    purpose=("Table 12 domain-corner check of PowerFactory's native polynomial saturation (itrmt=2) on the "
             "FT-40/FT-41 transformer: 20 MVA 110/20 kV YNd11, three-limb setting, no internal delta, no hysteresis."),
    source=dict(paper="Kordowich et al., arXiv 2608.19777, Table 12", psi0_interval_pu=[1.20, 1.25],
                xmair_interval_times_uk=[1.0, 2.0], ksat=KSAT),
    source_type=dict(name="EvEMTBench Test Type 110-20", uktr_pct=SOURCE_UK_PCT, xmlin_pu=SOURCE_XMLIN,
                     pfe_kw=SOURCE_PFE_KW, gate="Run stops before any write if the lab source type differs"),
    reference=("FT-41 characteristic check unchanged: native polynomial (technical reference eqs 134-146) with "
               "linear saturated continuation, evaluated on the FT-40 common-mode-free phase flux, plus gm*uM "
               "for lossy rows. Branch voltage is inferred from the raw-flux derivative. Characteristic "
               "consistency, not an independent time-domain solution."),
    acceptance=dict(total_current="max |error| <= 1e-5 pu + 1% of reference peak, every phase, both voltages",
                    loss_branch="lossy rows only: FT-41 rule (1e-7 pu + 2% of loss peak, >=10x better than "
                                "omitting loss, loss RMS > 1e-5 pu)",
                    saturation_exercised="1.6 pu run: >=10 samples above 1.02 x knee and below 0.8 x knee on "
                                         "every phase, nonlinear enhancement > 1e-3 pu"),
    new_relative_to_FT41=["psi0 and xmair at Table 12 interval endpoints", "50 Hz", "lossless and lossy at each corner"],
    unchanged_hypotheses=["FT-40 flux projection (cleared only for this three-limb YNd11)",
                          "branch voltage from raw-flux derivative"],
    out_of_scope=["five-limb", "YNyn", "internal delta", "other vector groups", "inrush", "remanence",
                  "hysteresis", "loaded operation", "creator changes"],
    counts=dict(types=len(rows), emt_runs=len(rows)*len(VOLTAGES)),
    base_harness=dict(path="PowerFactory/evidence/scripts/lab_transformer_emt_lossy_saturation_check.py",
                      sha256="a70c353a97a9720ea5b4a7d925521250402356745a93d9cd9e44d3660f40500d"),
    rows=rows)
with target.open("x", encoding="utf-8", newline="\n") as f:
    json.dump(manifest, f, indent=2, allow_nan=False)
    f.write("\n")
print("Frozen", len(rows), "types,", len(rows)*len(VOLTAGES), "EMT runs,", hashlib.sha256(target.read_bytes()).hexdigest())
