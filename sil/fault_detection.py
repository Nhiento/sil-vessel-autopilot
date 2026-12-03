"""
Stuck-rudder fault detectors.

Both detectors compare how far the rudder SHOULD have moved last cycle
(from the command/position gap and the actuator's rate limit) with how far
it DID move. If it should have moved but didn't, for long enough, the
rudder is declared stuck.

  PersistenceDetector        (v1.2) raw one-step movement, 1.0 s persistence.
                             Simple, but sensor noise looks like movement and
                             keeps resetting the timer (FR-004).
  FilteredLatchingDetector   (v1.3) movement averaged over a window, a latched
                             fault state, and N-sample recovery confirmation.

Each detector owns its own state and exposes one method:
    update(rudder_cmd, rudder_meas, dt) -> bool   (True = stuck)
"""

from collections import deque
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class DetectorConfig:
    rate_limit_deg_s: float          # actuator slew-rate limit (from the actuator spec)
    expected_min_deg: float = 0.5    # smallest expected move that counts as "should move"
    motion_tolerance_deg: float = 0.05
    persistence_s: float = 1.0
    filter_window: int = 9           # v1.3 only
    recovery_samples: int = 3        # v1.3 only


def expected_movement(prev_cmd, prev_meas, rate_limit_deg_s, dt):
    """How far the rudder should have moved during the last cycle: the gap
    between command and position, capped by what the actuator can do in dt."""
    return min(abs(prev_cmd - prev_meas), rate_limit_deg_s * dt)


class PersistenceDetector:
    """v1.2: flag when the rudder fails to follow for `persistence_s`."""

    def __init__(self, cfg: DetectorConfig):
        self.cfg = cfg
        self.stuck_time_s = 0.0
        self._prev_cmd = None
        self._prev_meas = None

    @property
    def active(self) -> bool:
        return self.stuck_time_s >= self.cfg.persistence_s

    def update(self, rudder_cmd, rudder_meas, dt) -> bool:
        c = self.cfg
        stuck = False

        if (rudder_meas is not None
                and self._prev_meas is not None
                and self._prev_cmd is not None):
            expected = expected_movement(self._prev_cmd, self._prev_meas,
                                         c.rate_limit_deg_s, dt)
            actual = abs(rudder_meas - self._prev_meas)

            if expected >= c.expected_min_deg and actual <= c.motion_tolerance_deg:
                self.stuck_time_s = round(self.stuck_time_s + dt, 9)
            else:
                self.stuck_time_s = 0.0
            stuck = self.active
        else:
            self.stuck_time_s = 0.0

        self._prev_cmd = rudder_cmd
        self._prev_meas = rudder_meas
        return stuck


class FilteredLatchingDetector:
    """v1.3: noise-tolerant detector.

    NORMAL  -> STUCK   after `persistence_s` of demanded-but-absent movement
    STUCK   -> NORMAL  after `recovery_samples` consecutive cycles of movement
    """

    def __init__(self, cfg: DetectorConfig):
        self.cfg = cfg
        self.stuck_time_s = 0.0
        self.recovery_count = 0
        self.active = False
        # window + 1 samples give `window` successive differences
        self._history = deque(maxlen=cfg.filter_window + 1)
        self._prev_cmd = None
        self._prev_meas = None

    def _observed_movement(self):
        """Average per-sample movement over the window. The sum of successive
        differences telescopes to (newest - oldest), so this is O(1)."""
        if len(self._history) < self.cfg.filter_window + 1:
            return None
        return abs(self._history[-1] - self._history[0]) / self.cfg.filter_window

    def update(self, rudder_cmd, rudder_meas, dt) -> bool:
        c = self.cfg
        expected = observed = None

        valid = rudder_meas is not None and math.isfinite(rudder_meas)
        if valid:
            self._history.append(rudder_meas)
            if self._prev_cmd is not None and self._prev_meas is not None:
                expected = expected_movement(self._prev_cmd, self._prev_meas,
                                             c.rate_limit_deg_s, dt)
            observed = self._observed_movement()
        else:
            # A gap in the data breaks the window; start filling it again
            self._history.clear()

        demand = (expected is not None and observed is not None
                  and expected >= c.expected_min_deg)
        nonresponse = demand and observed <= c.motion_tolerance_deg
        recovering = demand and observed > c.motion_tolerance_deg

        if not self.active:
            self.stuck_time_s = (round(self.stuck_time_s + dt, 9)
                                 if nonresponse else 0.0)
            if self.stuck_time_s >= c.persistence_s:
                self.active = True
                self.recovery_count = 0
        else:
            self.recovery_count = self.recovery_count + 1 if recovering else 0
            if self.recovery_count >= c.recovery_samples:
                self.active = False
                self.stuck_time_s = 0.0
                self.recovery_count = 0

        self._prev_cmd = rudder_cmd
        self._prev_meas = rudder_meas if valid else None
        return self.active
