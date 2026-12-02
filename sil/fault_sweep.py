"""
Fault-geometry sweep for the stuck-rudder detector.

The noise campaign (tests/test_robustness_v13.py) always sticks the rudder
at the same moment, while it is parked at its +35 deg stop. That is the
easiest case: the detector's movement filter has already settled.

This sweep moves the fault onset across a 90 deg turn so the rudder freezes
at every point of its travel (start of slew, mid-slew, just before the stop,
parked at the stop), and repeats each onset across sensor-noise levels and
random seeds. It reports the WORST-CASE detection latency, which is the
number that has to stay inside REQ-FLT-004.

Usage:
    python -m sil.fault_sweep                # print summary, write CSV
"""

from dataclasses import replace
from pathlib import Path

import pandas as pd

from .harness import run_scenario
from .requirements import (
    movement_demand_time,
    stuck_rudder_detect_latency,
    stuck_rudder_recovery_time,
)
from .scenarios import SCENARIO_BY_ID

BASE = SCENARIO_BY_ID["S08"]          # 90 deg turn ordered at t = 5 s
FAULT_DURATION_S = 30.0   # long enough that every onset sees a movement demand

# The rudder slews 0 -> 35 deg at 10 deg/s from t = 5.0 s to t = 8.5 s,
# then sits on the stop.
ONSETS_S = [5.2, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.4, 9.0, 12.0]
NOISE_LEVELS_DEG = [0.0, 0.05, 0.10]
SEEDS = range(100, 105)


def rudder_phase(onset_s):
    return "slewing" if onset_s < 8.5 else "at stop"


def run_case(onset_s, sigma, seed, build="v1.3"):
    sc = replace(
        BASE,
        env=replace(
            BASE.env,
            rudder_stuck_intervals=[(onset_s, onset_s + FAULT_DURATION_S)],
            rudder_noise_std_deg=sigma,
            seed=seed,
        ),
    )
    df = run_scenario(sc, build=build)
    demand_t = movement_demand_time(df, sc)
    detect_s, _ = stuck_rudder_detect_latency(df, sc, thr=2.0)
    recover_s, _ = stuck_rudder_recovery_time(df, sc, thr=1.0)
    premature = bool((df[df.t < onset_s].status == "FAULT_STUCK_RUDDER").any())
    return dict(
        onset_s=onset_s,
        rudder_phase=rudder_phase(onset_s),
        noise_std_deg=sigma,
        seed=seed,
        exercised=demand_t is not None,
        demand_t_s=demand_t,
        detect_latency_s=detect_s,
        recovery_latency_s=recover_s,
        premature_alarm=premature,
    )


def sweep(build="v1.3"):
    return pd.DataFrame([
        run_case(onset, sigma, seed, build)
        for onset in ONSETS_S
        for sigma in NOISE_LEVELS_DEG
        for seed in SEEDS
    ])


def main():
    res = sweep()
    out = Path("results") / "fault_geometry_sweep.csv"
    out.parent.mkdir(exist_ok=True)
    res.to_csv(out, index=False)

    by_phase = res.groupby("rudder_phase").agg(
        trials=("detect_latency_s", "size"),
        worst_detect_s=("detect_latency_s", "max"),
        worst_recovery_s=("recovery_latency_s", "max"),
        premature_alarms=("premature_alarm", "sum"),
    )
    passed = ((res.detect_latency_s <= 2.0)
              & (res.recovery_latency_s <= 1.0)
              & ~res.premature_alarm).sum()

    print(by_phase.to_string())
    print(f"\n{passed}/{len(res)} trials meet REQ-FLT-004 and REQ-FLT-006")
    print(f"Worst-case detection latency: {res.detect_latency_s.max():.1f} s "
          f"(limit 2.0 s)")
    print(f"Written: {out}")


if __name__ == "__main__":
    main()
