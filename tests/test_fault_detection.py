"""
Unit tests for the stuck-rudder detectors and build configuration.

These drive the detectors directly with hand-made command/measurement
sequences, no vessel simulation, so each behavior is tested in isolation
and the whole file runs in milliseconds.
"""

import math

import pytest

from sil.autopilot import BUILDS, Autopilot, AutopilotConfig
from sil.fault_detection import (
    DetectorConfig,
    FilteredLatchingDetector,
    PersistenceDetector,
    expected_movement,
)
from sil.harness import run_scenario
from sil.scenarios import SCENARIO_BY_ID

DT = 0.1
CFG = DetectorConfig(rate_limit_deg_s=10.0)


def feed(detector, samples):
    """Feed (cmd, meas) pairs; return the detector output after each one."""
    return [detector.update(cmd, meas, DT) for cmd, meas in samples]


def first_true(flags):
    return flags.index(True) if True in flags else None


# ---------------- expected_movement ----------------

def test_expected_movement_is_gap_when_small():
    assert expected_movement(10.0, 9.7, 10.0, DT) == pytest.approx(0.3)


def test_expected_movement_capped_by_actuator_rate():
    # 20 deg gap, but a 10 deg/s actuator can only move 1 deg in 0.1 s
    assert expected_movement(30.0, 10.0, 10.0, DT) == pytest.approx(1.0)
    # A slower actuator lowers the cap
    assert expected_movement(30.0, 10.0, 4.0, DT) == pytest.approx(0.4)


# ---------------- PersistenceDetector (v1.2) ----------------

def test_persistence_flags_after_persistence_time():
    det = PersistenceDetector(CFG)
    flags = feed(det, [(35.0, 0.0)] * 15)   # commanded hard over, never moves
    # Sample 0 has no history; timer then needs 10 cycles to reach 1.0 s
    assert first_true(flags) == 10


def test_persistence_resets_when_rudder_moves():
    det = PersistenceDetector(CFG)
    feed(det, [(35.0, 0.0)] * 6)            # 0.5 s stuck
    feed(det, [(35.0, 1.0)])                 # moves 1 deg -> timer resets
    assert det.stuck_time_s == 0.0
    assert not det.active


def test_persistence_ignores_rudder_already_in_position():
    det = PersistenceDetector(CFG)
    flags = feed(det, [(20.0, 20.0)] * 30)   # no demand, no movement
    assert not any(flags)


def test_persistence_noise_resets_timer():
    """FR-004 root cause, reproduced in isolation: 0.1 deg of sensor jitter
    on a stuck rudder looks like movement and keeps resetting the timer."""
    det = PersistenceDetector(CFG)
    jitter = [(35.0, 0.0 + 0.1 * (i % 2)) for i in range(40)]
    assert not any(feed(det, jitter))


# ---------------- FilteredLatchingDetector (v1.3) ----------------

def test_filtered_waits_for_full_window():
    det = FilteredLatchingDetector(CFG)
    flags = feed(det, [(35.0, 0.0)] * 30)
    # Window is full at sample 9 (10 samples), where the timer starts at
    # 0.1 s; it reaches 1.0 s nine cycles later
    assert first_true(flags) == 18


def test_filtered_detects_through_noise():
    """The same jitter that defeats v1.2 is averaged out by v1.3."""
    det = FilteredLatchingDetector(CFG)
    jitter = [(35.0, 0.0 + 0.1 * (i % 2)) for i in range(40)]
    assert any(feed(det, jitter))


def test_filtered_latches_until_recovery_confirmed():
    det = FilteredLatchingDetector(CFG)
    feed(det, [(35.0, 0.0)] * 25)
    assert det.active

    # Demand disappears (command matches position): still latched
    assert all(feed(det, [(0.0, 0.0)] * 10))

    # Rudder moves under demand: needs 3 consecutive samples to clear
    moving = [(35.0, float(i)) for i in range(1, 10)]
    flags = feed(det, moving)
    assert flags[:2] == [True, True]
    assert not flags[-1]


def test_filtered_invalid_measurement_restarts_window():
    det = FilteredLatchingDetector(CFG)
    feed(det, [(35.0, 0.0)] * 15)           # window full, timer running
    feed(det, [(35.0, math.nan)])           # bad sample
    assert det.stuck_time_s == 0.0
    # Needs a fresh full window before it can count again (same as a cold start)
    flags = feed(det, [(35.0, 0.0)] * 25)
    assert first_true(flags) == 18


def test_detector_uses_configured_rate_limit():
    """The rudder rate is configuration, not a hard-coded constant: with a
    slow 4 deg/s actuator, the expected move per cycle (0.4 deg) is below
    the 0.5 deg demand threshold, so a stationary rudder is not a fault."""
    slow = DetectorConfig(rate_limit_deg_s=4.0)
    assert not any(feed(PersistenceDetector(slow), [(35.0, 0.0)] * 30))
    assert not any(feed(FilteredLatchingDetector(slow), [(35.0, 0.0)] * 30))


# ---------------- Build configuration ----------------

def test_unknown_build_rejected():
    with pytest.raises(ValueError, match="Unknown build"):
        AutopilotConfig(build="v9.9")


@pytest.mark.parametrize("build, detector", [
    ("v1.0", None), ("v1.1", None),
    ("v1.2", PersistenceDetector), ("v1.3", FilteredLatchingDetector),
])
def test_each_build_gets_its_detector(build, detector):
    ap = Autopilot(AutopilotConfig(build=build))
    if detector is None:
        assert ap.stuck_detector is None
    else:
        assert isinstance(ap.stuck_detector, detector)


def test_harness_passes_vessel_rate_to_autopilot(monkeypatch):
    """If the simulated actuator changes speed, the detector must be told."""
    import sil.harness as harness
    from sil.vessel import VesselParams

    seen = {}

    class SpyAutopilot(Autopilot):
        def __init__(self, cfg):
            seen["rate"] = cfg.rudder_rate_limit_deg_s
            super().__init__(cfg)

    monkeypatch.setattr(harness, "Autopilot", SpyAutopilot)
    monkeypatch.setattr(harness, "VesselParams",
                        lambda: VesselParams(rudder_rate_deg_s=6.0))

    run_scenario(SCENARIO_BY_ID["S01"], build="v1.3")
    assert seen["rate"] == 6.0


def test_all_builds_defined():
    assert set(BUILDS) == {"v1.0", "v1.1", "v1.2", "v1.3"}
