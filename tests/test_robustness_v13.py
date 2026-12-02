from dataclasses import replace

import numpy as np
import pytest

from sil.harness import run_scenario
from sil.scenarios import SCENARIO_BY_ID


NOISE_LEVELS = [0.0, 0.01, 0.025, 0.05, 0.10]

FAULT_SCENARIO = SCENARIO_BY_ID["S07"]

HEALTHY_SCENARIOS = {
    f"S0{i}": SCENARIO_BY_ID[f"S0{i}"]
    for i in range(1, 7)
}

HEALTHY_SCENARIOS["S07-H"] = replace(
    FAULT_SCENARIO,
    env=replace(
        FAULT_SCENARIO.env,
        rudder_stuck_intervals=[]
    )
)


@pytest.mark.parametrize("sigma", NOISE_LEVELS)
@pytest.mark.parametrize("seed", range(100, 130))
def test_fault_detection_and_recovery(sigma, seed):

    scenario = replace(
        FAULT_SCENARIO,
        env=replace(
            FAULT_SCENARIO.env,
            rudder_noise_std_deg=sigma,
            seed=seed
        )
    )

    df = run_scenario(scenario, build="v1.3")

    time = df["t"].to_numpy()
    alarms = df["v13_stuck_active"].to_numpy(dtype=bool)

    start, end = scenario.env.rudder_stuck_intervals[0]

    # No premature alarms
    assert not alarms[time < start].any()

    # Detection within 2 seconds
    detections = np.flatnonzero(
        (time >= start) & (time < end) & alarms
    )

    assert len(detections) > 0

    first = detections[0]

    assert round(time[first] - start, 6) <= 2.0

    # Identify physical recovery
    movement = df["rudder_actual"].diff().abs().to_numpy()

    restored = np.flatnonzero(
        (time >= end) & (movement > 1e-9)
    )

    assert len(restored) > 0

    r = restored[0]

    # Verify sustained movement demand
    expected = np.minimum(
        abs(
            df["rudder_cmd"].shift(1)
            - df["rudder_meas"].shift(1)
        ),
        1.0
    ).to_numpy()

    assert len(expected[r:r + 11]) == 11
    assert np.all(expected[r:r + 11] >= 0.5)

    # No premature fault clearing
    assert alarms[first:r].all()

    # Recovery within 1 second
    clears = np.flatnonzero(
        (time >= time[r]) & ~alarms
    )

    assert len(clears) > 0

    c = clears[0]

    assert round(time[c] - time[r], 6) <= 1.0

    # No post-recovery reassertions
    assert not alarms[c:].any()


@pytest.mark.parametrize("scenario_id", HEALTHY_SCENARIOS)
@pytest.mark.parametrize("sigma", NOISE_LEVELS)
@pytest.mark.parametrize("seed", range(100, 110))
def test_healthy_actuator(scenario_id, sigma, seed):

    base = HEALTHY_SCENARIOS[scenario_id]

    scenario = replace(
        base,
        env=replace(
            base.env,
            rudder_noise_std_deg=sigma,
            seed=seed
        )
    )

    df = run_scenario(scenario, build="v1.3")

    assert not df["v13_stuck_active"].any()
