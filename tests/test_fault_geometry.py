"""
Stuck-rudder fault-geometry sweep (see sil/fault_sweep.py).

The noise campaign in test_robustness_v13.py always sticks the rudder at the
same moment. These tests move the fault onset across the whole rudder travel
so REQ-FLT-004 / REQ-FLT-006 are verified at their worst case, not only at
the easiest one.
"""

from dataclasses import replace

import pytest

from sil.fault_sweep import NOISE_LEVELS_DEG, ONSETS_S, SEEDS, BASE, run_case
from sil.harness import run_scenario
from sil.requirements import stuck_rudder_recovery_time


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("sigma", NOISE_LEVELS_DEG)
@pytest.mark.parametrize("onset_s", ONSETS_S)
def test_stuck_rudder_any_onset(onset_s, sigma, seed):
    r = run_case(onset_s, sigma, seed)

    # The scenario must actually exercise the requirement
    assert r["exercised"], "no movement demand during the fault"

    assert not r["premature_alarm"]
    assert r["detect_latency_s"] <= 2.0      # REQ-FLT-004
    assert r["recovery_latency_s"] <= 1.0    # REQ-FLT-006


# Known issue FR-005 (docs/fracas_log.md): if the rudder is released when it
# is less than one control step from where the autopilot wants it, it moves
# once and stops. The detector needs 3 consecutive moving samples to confirm
# recovery, so the alarm stays latched on a healthy actuator until the next
# maneuver (11.5 s here). strict=True: when FR-005 is fixed this test starts
# passing, pytest reports XPASS as a failure, and the marker must be removed.
@pytest.mark.xfail(strict=True, reason="FR-005: recovery not confirmable "
                                       "after a release next to the stop")
def test_recovery_after_release_next_to_stop():
    sc = replace(BASE, env=replace(BASE.env,
                                   rudder_stuck_intervals=[(8.4, 18.4)]))
    df = run_scenario(sc, build="v1.3")
    value, passed = stuck_rudder_recovery_time(df, sc, thr=1.0)
    assert passed, f"alarm cleared {value:.1f} s after the rudder moved again"
