"""Determine the shape of the smoothed corners from the raw pilot traces. Exploratory, made after the pilot."""

import json
from pathlib import Path

import numpy as np

import table_reference as table
import table_score


def main():
    """Print the rise at the corners against flux and compare simple shapes and ranges."""
    p_rows, = Path("lab_results/pilot").glob("*rows.ndjson")
    l_plan = json.loads(Path("sealed/pilot_sealed.json").read_bytes())["rows"]
    for d_row, s_line in zip(l_plan, p_rows.read_text("utf-8").splitlines()):
        d_type = json.loads(s_line)["type_readback"]
        if not d_type["smoothfac"]:
            continue
        a_flux, a_current, a_voltage = table.samples(np.array(json.loads(s_line)["trace"]), d_type)
        (s_rule,), _ = table.ref.rules(d_type)
        a_want = table.predicted_current("table", s_rule, a_flux, a_voltage, d_type, d_row["curve_parameters"])
        a_x, a_rise = np.abs(a_flux).ravel(), ((a_current - a_want) * np.sign(a_flux)).ravel()
        a_sat, a_cur = np.array(d_type["satflux"]), np.array(d_type["satcur"])
        a_width, a_slope = np.diff(a_sat), np.diff(a_cur) / np.diff(a_sat)
        print("\n" + d_row["id"])
        f_noise = np.abs(a_rise[(a_x > .5) & (a_x < 1.09)]).max()
        for k in range(1, len(a_sat) - 1):
            f_min = min(a_width[k - 1], a_width[k])
            f_jump = a_slope[k] - a_slope[k - 1]
            a_near = np.abs(a_x - a_sat[k]) < min(.5 * a_width[k - 1], .5 * a_width[k])
            if a_near.sum() < 6 or abs(f_jump) * f_min * .01 < 3 * f_noise:
                continue
            a_d, a_n = a_x[a_near] - a_sat[k], a_rise[a_near]
            a_in = np.abs(a_n) > max(3 * f_noise, .02 * np.abs(a_n).max())
            if a_in.sum() < 3:
                continue
            print(f" corner {a_sat[k]:.4f} segments {a_width[k-1]:.4f} {a_width[k]:.4f} samples {a_near.sum()}"
                  f" rise seen from {a_d[a_in].min():+.5f} to {a_d[a_in].max():+.5f}, max {np.abs(a_n).max():.3e}")
            l_fit = []
            for f_range in np.arange(.02, .1501, .0005) * f_min:
                a_t = np.clip(a_d / f_range, -1, 1)
                d_shape = dict(
                    cosine_slope=(1 + a_t) / 2 - np.cos(np.pi * a_t / 2) / np.pi - np.maximum(a_t, 0),
                    parabola=(1 + a_t) ** 2 / 4 - np.maximum(a_t, 0),
                    cosine_blend=np.where(np.abs(a_t) < 1, a_t * (1 + np.sin(np.pi * a_t / 2)) / 2, 0)
                    - np.where(np.abs(a_t) < 1, np.maximum(a_t, 0), 0))
                for s_shape, a_shape in d_shape.items():
                    l_fit.append((np.abs(a_n - f_jump * f_range * a_shape).max(), s_shape, f_range / f_min))
            for s_shape in ("cosine_slope", "parabola", "cosine_blend"):
                f_err, _, f_part = min(t for t in l_fit if t[1] == s_shape)
                print(f"    {s_shape:13} range +-{100 * f_part:.2f} % of the shorter segment, error {f_err:.2e} pu")
        # The whole curve with each rule for the range, as largest and root mean square error.
        for s_rule_range in ("none", "shorter", "left", "right", "shorter, +-10 %"):
            a_model = np.zeros(a_x.shape)
            for k in range(1, len(a_sat) - 1):
                f_length = dict(left=a_width[k - 1], right=a_width[k]).get(
                    s_rule_range, min(a_width[k - 1], a_width[k]))
                f_range = f_length * (.1 if "+-10" in s_rule_range else .05)
                a_t = np.clip((a_x - a_sat[k]) / f_range, -1, 1)
                if s_rule_range != "none":
                    a_model += (a_slope[k] - a_slope[k - 1]) * f_range * (
                        (1 + a_t) / 2 - np.cos(np.pi * a_t / 2) / np.pi - np.maximum(a_t, 0))
            a_error = np.abs(a_rise - a_model)
            for s_zone, a_zone in (("around 1.11", np.abs(a_x - 1.11) < .02),
                                   ("1.19 to 1.5", (a_x > 1.19) & (a_x < 1.5))):
                if a_zone.any():
                    print(f"    range from {s_rule_range:16} {s_zone:12} largest {a_error[a_zone].max():.2e}"
                          f" rms {np.sqrt((a_error[a_zone] ** 2).mean()):.2e} pu, samples {a_zone.sum()}")
        # Half the smoothing factor on each side of a corner, which is version 2 of the reference.
        a_trace = np.array(json.loads(s_line)["trace"])
        f_half = table.analyse(a_trace, d_type, d_row["curve_parameters"])["error_over_limit"]["rounded"]
        print(f"    half range, error over limit {f_half:.3g}, waveform"
              f" {100 * table_score.time_domain(a_trace, d_row, d_type, 'rounded'):.2g} %")

if __name__ == "__main__":
    main()
