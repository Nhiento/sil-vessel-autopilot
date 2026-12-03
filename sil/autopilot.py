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
from collections import deque
import math


def wrap_180(angle_deg: float) -> float:
    """Wrap an angle error into [-180, 180) so the boat turns the short way."""
    return (angle_deg + 180.0) % 360.0 - 180.0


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

    # Actuator fault detection parameters
    rudder_expected_min_deg: float = 0.5
    rudder_motion_tolerance_deg: float = 0.05
    rudder_persistence_s: float = 1.0
    # v1.3 detector configuration
    rudder_filter_window: int = 9
    rudder_recovery_samples: int = 3

    @property
    def anti_windup(self) -> bool:
        return self.build != "v1.0"

    @property
    def fault_handling(self) -> bool:
        return self.build != "v1.0"


class Autopilot:
    def __init__(self, cfg: AutopilotConfig):
        self.cfg = cfg
        self.heading_integral = 0.0
        self.speed_integral = 0.0
        self.last_heading = None
        self.fault_active = False
        
        # NEW: Actuator fault detection state
        self.prev_rudder_cmd = None
        self.prev_rudder_meas = None
        self.stuck_time_s = 0.0
        # v1.3 detector state
        self.rudder_history = deque(
             maxlen=cfg.rudder_filter_window + 1
)

        self.recovery_count = 0
        self.stuck_rudder_active = False

    def update(self, heading_meas, yaw_rate, speed_meas,
               heading_sp, speed_sp, dt, rudder_meas=None):
        """One control cycle. Returns (rudder_cmd_deg, throttle_cmd, status)."""
        c = self.cfg

        # ---------------- Sensor fault handling ----------------
        if heading_meas is None:
            if c.fault_handling:
                # Safe mode: rudder midships, freeze integrator, raise flag
                self.fault_active = True
                rudder = 0.0
            else:
                # v1.0 bug: silently keeps using the last (stale) reading
                heading_meas = self.last_heading if self.last_heading is not None else 0.0
                rudder = None
        else:
            self.fault_active = False
            rudder = None

        # ---------------- Heading PID ----------------
        if rudder is None:
            err = wrap_180(heading_sp - heading_meas)
            unsat = c.kp * err + c.ki * self.heading_integral - c.kd * yaw_rate
            rudder = max(-c.rudder_limit_deg, min(c.rudder_limit_deg, unsat))

            saturated = abs(unsat) > c.rudder_limit_deg
            if not (c.anti_windup and saturated):
                self.heading_integral += err * dt
            self.last_heading = heading_meas

        # ---------------- Speed PI ----------------
        sp_err = speed_sp - speed_meas
        throttle_unsat = c.sp_kp * sp_err + c.sp_ki * self.speed_integral
        throttle = max(0.0, min(1.0, throttle_unsat))
        if 0.0 < throttle_unsat < 1.0:          # simple anti-windup
            self.speed_integral += sp_err * dt

        
        # ---------------- Actuator fault detection ----------------

        stuck_detected = False

        # Enable the new detector only in build v1.2
        if c.build == "v1.2":

            if (
                rudder_meas is not None
                and self.prev_rudder_meas is not None
                and self.prev_rudder_cmd is not None
            ):

                # Calculate the expected actuator movement
                expected_move = min(
                    abs(self.prev_rudder_cmd - self.prev_rudder_meas),
                    10.0 * dt
                )

                # Calculate the actual observed movement
                actual_move = abs(
                    rudder_meas - self.prev_rudder_meas
                )

                # Check whether the actuator should have moved
                # but remains nearly stationary
                if (
                   expected_move >= c.rudder_expected_min_deg
                   and actual_move <= c.rudder_motion_tolerance_deg
                ):

                    self.stuck_time_s = round(
                        self.stuck_time_s + dt, 9
                    )

                else:
                    self.stuck_time_s = 0.0

                # Raise fault after persistent nonresponse
                stuck_detected = (
                    self.stuck_time_s >= c.rudder_persistence_s
                )

            else:
                self.stuck_time_s = 0.0

            # Save measurements for the next control cycle
            self.prev_rudder_cmd = rudder
            self.prev_rudder_meas = rudder_meas


        
        # ---------------- v1.3 Fault Detection ----------------

        if c.build == "v1.3":

            expected_move = None
            observed_move = None

            # 1. Validate sensor measurement
            valid_measurement = (
                rudder_meas is not None
                and math.isfinite(rudder_meas)
            )

            if valid_measurement:

                # Store latest measurement
                self.rudder_history.append(rudder_meas)

                # 2. Calculate expected movement
                if (
                    self.prev_rudder_cmd is not None
                    and self.prev_rudder_meas is not None
                ):

                    expected_move = min(
                        abs(
                            self.prev_rudder_cmd
                            - self.prev_rudder_meas
                        ),
                        10.0 * dt
                    )

                # 3. Calculate filtered movement
                if len(self.rudder_history) == (
                    c.rudder_filter_window + 1
                ):

                    observed_move = abs(
                        self.rudder_history[-1]
                        - self.rudder_history[0]
                    ) / c.rudder_filter_window

            else:
                self.rudder_history.clear()

            # 4. Determine actuator movement demand
            movement_demand = (
                expected_move is not None
                and observed_move is not None
                and expected_move >= c.rudder_expected_min_deg
            )

            nonresponse = (
                movement_demand
                and observed_move <= c.rudder_motion_tolerance_deg
            )

            recovery_evidence = (
                movement_demand
                and observed_move > c.rudder_motion_tolerance_deg
            )

            # 5. NORMAL STATE: Detect actuator failure
            if not self.stuck_rudder_active:

                if nonresponse:

                    self.stuck_time_s = round(
                        self.stuck_time_s + dt, 9
                    )

                else:
                    self.stuck_time_s = 0.0

                if (
                    self.stuck_time_s
                    >= c.rudder_persistence_s
                ):

                    self.stuck_rudder_active = True
                    self.recovery_count = 0

            # 6. FAULT STATE: Confirm actuator recovery
            else:

                if recovery_evidence:
                    self.recovery_count += 1
                else:
                    self.recovery_count = 0

                if (
                    self.recovery_count
                    >= c.rudder_recovery_samples
                ):

                    self.stuck_rudder_active = False
                    self.stuck_time_s = 0.0
                    self.recovery_count = 0

            # 7. Update fault status
            stuck_detected = self.stuck_rudder_active

            # 8. Preserve inputs for next control cycle
            self.prev_rudder_cmd = rudder

            self.prev_rudder_meas = (
                rudder_meas if valid_measurement else None
            )


        # ---------------- System status ----------------

        if self.fault_active:
            status = "FAULT_SAFE_MODE"

        elif stuck_detected:
            status = "FAULT_STUCK_RUDDER"

        else:
            status = "NORMAL"

        return rudder, throttle, status

