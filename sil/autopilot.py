"""
The software under test: a heading + speed autopilot.

This is the code a real team would ship to the boat. The SIL harness
feeds it simulated sensor readings and checks what it commands.

Four builds exist so the test campaign can show a real
fail -> root cause -> fix -> re-test loop:

  v1.0  Baseline. The heading integrator keeps accumulating while the
        rudder is saturated (integrator windup) and the controller has
        no handling for a missing heading sensor.
  v1.1  Fix. Adds anti-windup (integrator frozen while saturated) and a
        sensor-fault safe mode (rudder to midships, integrator frozen,
        fault flag raised) until the sensor comes back.
  v1.2  Adds rudder-position feedback and a stuck-rudder detector
        (expected vs. observed movement, 1.0 s persistence).
  v1.3  Noise-tolerant stuck-rudder detector: 9-sample movement filter,
        latched fault state, and 3-sample recovery confirmation.
"""


from dataclasses import dataclass
from typing import Optional, Type

from .fault_detection import (
    DetectorConfig,
    FilteredLatchingDetector,
    PersistenceDetector,
)


def wrap_180(angle_deg: float) -> float:
    """Wrap an angle error into [-180, 180) so the boat turns the short way."""
    return (angle_deg + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------------------
# Build definitions: one place that says what each build can do
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BuildFeatures:
    anti_windup: bool
    sensor_fault_handling: bool
    stuck_rudder_detector: Optional[Type] = None


BUILDS = {
    "v1.0": BuildFeatures(anti_windup=False, sensor_fault_handling=False),
    "v1.1": BuildFeatures(anti_windup=True, sensor_fault_handling=True),
    "v1.2": BuildFeatures(anti_windup=True, sensor_fault_handling=True,
                          stuck_rudder_detector=PersistenceDetector),
    "v1.3": BuildFeatures(anti_windup=True, sensor_fault_handling=True,
                          stuck_rudder_detector=FilteredLatchingDetector),
}


@dataclass
class AutopilotConfig:
    build: str = "v1.1"
    # Heading PID (rudder deg per deg of error)
    kp: float = 4.0
    ki: float = 0.03
    kd: float = 14.0
    rudder_limit_deg: float = 35.0
    # Speed PI (throttle per knot of error)
    sp_kp: float = 0.08
    sp_ki: float = 0.02

    # Rudder actuator spec: max slew rate. Must match the real actuator
    # (the SIL harness passes in the simulated vessel's value).
    rudder_rate_limit_deg_s: float = 10.0

    # Actuator fault detection parameters
    rudder_expected_min_deg: float = 0.5
    rudder_motion_tolerance_deg: float = 0.05
    rudder_persistence_s: float = 1.0
    # v1.3 detector configuration
    rudder_filter_window: int = 9
    rudder_recovery_samples: int = 3

    def __post_init__(self):
        if self.build not in BUILDS:
            raise ValueError(f"Unknown build {self.build!r}; "
                             f"expected one of {sorted(BUILDS)}")

    @property
    def features(self) -> BuildFeatures:
        return BUILDS[self.build]

    @property
    def anti_windup(self) -> bool:
        return self.features.anti_windup

    @property
    def fault_handling(self) -> bool:
        return self.features.sensor_fault_handling

    def detector_config(self) -> DetectorConfig:
        return DetectorConfig(
            rate_limit_deg_s=self.rudder_rate_limit_deg_s,
            expected_min_deg=self.rudder_expected_min_deg,
            motion_tolerance_deg=self.rudder_motion_tolerance_deg,
            persistence_s=self.rudder_persistence_s,
            filter_window=self.rudder_filter_window,
            recovery_samples=self.rudder_recovery_samples,
        )


# ---------------------------------------------------------------------------
# The autopilot
# ---------------------------------------------------------------------------

class Autopilot:
    def __init__(self, cfg: AutopilotConfig):
        self.cfg = cfg
        self.heading_integral = 0.0
        self.speed_integral = 0.0
        self.last_heading = None
        self.fault_active = False

        detector_cls = cfg.features.stuck_rudder_detector
        self.stuck_detector = (detector_cls(cfg.detector_config())
                               if detector_cls else None)

    # Detector state, exposed for test logging
    @property
    def stuck_time_s(self) -> float:
        return self.stuck_detector.stuck_time_s if self.stuck_detector else 0.0

    @property
    def stuck_rudder_active(self) -> bool:
        return bool(self.stuck_detector and self.stuck_detector.active)

    def update(self, heading_meas, yaw_rate, speed_meas,
               heading_sp, speed_sp, dt, rudder_meas=None):
        """One control cycle. Returns (rudder_cmd_deg, throttle_cmd, status)."""
        rudder = self._heading_control(heading_meas, yaw_rate, heading_sp, dt)
        throttle = self._speed_control(speed_meas, speed_sp, dt)

        stuck = (self.stuck_detector.update(rudder, rudder_meas, dt)
                 if self.stuck_detector else False)

        if self.fault_active:
            status = "FAULT_SAFE_MODE"
        elif stuck:
            status = "FAULT_STUCK_RUDDER"
        else:
            status = "NORMAL"
        return rudder, throttle, status

    def _heading_control(self, heading_meas, yaw_rate, heading_sp, dt):
        """Heading PID with sensor-fault safe mode. Returns rudder command."""
        c = self.cfg

        if heading_meas is None:
            if c.fault_handling:
                # Safe mode: rudder midships, freeze integrator, raise flag
                self.fault_active = True
                return 0.0
            # v1.0 bug: silently keeps using the last (stale) reading
            heading_meas = self.last_heading if self.last_heading is not None else 0.0
        else:
            self.fault_active = False

        err = wrap_180(heading_sp - heading_meas)
        unsat = c.kp * err + c.ki * self.heading_integral - c.kd * yaw_rate
        rudder = max(-c.rudder_limit_deg, min(c.rudder_limit_deg, unsat))

        saturated = abs(unsat) > c.rudder_limit_deg
        if not (c.anti_windup and saturated):
            self.heading_integral += err * dt
        self.last_heading = heading_meas
        return rudder

    def _speed_control(self, speed_meas, speed_sp, dt):
        """Speed PI with clamping anti-windup. Returns throttle 0..1."""
        c = self.cfg
        sp_err = speed_sp - speed_meas
        throttle_unsat = c.sp_kp * sp_err + c.sp_ki * self.speed_integral
        throttle = max(0.0, min(1.0, throttle_unsat))
        if 0.0 < throttle_unsat < 1.0:
            self.speed_integral += sp_err * dt
        return throttle
