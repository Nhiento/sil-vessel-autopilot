# Vessel Autopilot — Software-in-the-Loop (SIL) Verification

A test and verification framework for an autonomous vessel's heading and speed autopilot. The control software runs closed-loop against a simulated boat, with injected disturbances and sensor faults, and every requirement is verified automatically with a pass/fail result.

**Latest verified build: v1.3**

A noise-tolerant, stateful actuator fault detector
developed through root cause analysis, Monte Carlo
testing, engineering trade studies, and regression
verification.

## v1.3 Verification Highlights

| Metric | Result |
|---|---:|
| System requirements | 13 |
| Test scenarios | 9 |
| Functional verification | 32/32 PASS |
| Integrated noise robustness trials | 500/500 PASS |
| Fault-geometry sweep trials | 150/150 PASS |
| Automated pytest cases | 708/708 PASS (+1 known issue, FR-005) |
| Prototype equivalence samples | 9,608 |
| Worst-case detection latency | 1.8 s (limit 2.0 s) |
| Worst-case recovery latency | 0.5 s (limit 1.0 s) |
| Healthy actuator false alarms | 0 |
| Premature fault clears | 0 |

Worst-case latencies come from the fault-geometry sweep
(`python -m sil.fault_sweep`). Detection takes 1.0–1.2 s when
the rudder sticks while parked at its stop, and 1.8 s when it
sticks mid-slew, because the 9-sample movement filter has to
flush before the 1.0 s persistence timer can start. That
leaves 0.2 s of margin to REQ-FLT-004.

### Key Engineering Improvements

- Nine-sample causal moving average estimator
- Stateful fault detection and recovery confirmation
- Constant-time movement difference calculation
- Bounded measurement history
- Requirements-based automated verification
- FRACAS and evidence-based design selection
- GitHub Actions verification workflow

At 0.10-degree rudder sensor noise, observed detection
deadline compliance improved from 0% in the original
v1.2 development campaign to 100% in the v1.3
held-out integrated campaign.

Results apply to the defined SIL simulation conditions.
Physical hardware and operational qualification remain
outside the current verification scope.



![Before vs after fix](results/plots/before_after_S02.png)

---

## How SIL testing works

```
            ┌────────────────────── SIL harness (10 Hz) ──────────────────────┐
            │                                                                  │
 Scenario ─►│  Simulated sensors ─► AUTOPILOT (software under test) ─► commands │
 (faults,   │        ▲                                                  │      │
 setpoints, │        └──────────── Simulated vessel physics ◄────────────┘      │
 noise)     │                                                                  │
            └──────────────┬───────────────────────────────────────────────────┘
                           ▼
            Logged signals (SQLite) ─► Requirement checks ─► Pass/Fail report
```

The real autopilot code never knows it is talking to a simulation. That is the point: the same code can later run in hardware-in-the-loop (HIL) testing and on the boat.

| Component | File | What it does |
|---|---|---|
| Vessel model | `sil/vessel.py` | Nomoto steering dynamics, thrust vs. hull drag, rudder position/rate limits, current disturbance, compass noise and dropouts |
| Software under test | `sil/autopilot.py` | Heading PID + speed PI autopilot. Four builds (v1.0–v1.3) defined in one `BUILDS` table |
| Fault detection | `sil/fault_detection.py` | Stuck-rudder detectors as standalone classes: `PersistenceDetector` (v1.2), `FilteredLatchingDetector` (v1.3) |
| Test matrix | `sil/scenarios.py` | Nine scenarios including sensor and actuator fault injection |
| Requirements | `sil/requirements.py` | Thirteen "shall" requirements, each with an automated metric and limit |
| Fault sweep | `sil/fault_sweep.py` | Moves the stuck-rudder onset across the full rudder travel × noise × seeds and reports worst-case latency |
| Campaign runner | `run_campaign.py` | Runs everything, logs to SQLite, writes the traceability matrix, report, and plots |
| Regression suite | `tests/` | pytest: detector unit tests, one test case per requirement × scenario, plus noise robustness and fault-geometry sweeps |
| Dashboard | `app.py` | Streamlit test reporting + interactive test bench |
| FRACAS | `docs/fracas_log.md` | Failure reports, root cause, corrective action, verification |

---

## Requirements

| ID | Requirement | Verified by |
|---|---|---|
| REQ-HDG-001 | Settle within 2° of a commanded heading change within 45 s | S01, S02 |
| REQ-HDG-002 | Heading overshoot ≤ 10% of the commanded change | S01, S02 |
| REQ-HDG-003 | Steady-state heading error ≤ 1.0° under constant yaw disturbance | S03 |
| REQ-HDG-004 | RMS heading error ≤ 1.5° with 0.5° compass noise | S04 |
| REQ-ACT-001 | Rudder commands never exceed the ±35° mechanical limit | All |
| REQ-FLT-001 | Heading sensor loss flagged within 0.5 s | S05 |
| REQ-FLT-002 | No more than 15° past the commanded course during/after sensor loss | S05 |
| REQ-FLT-003 | Back within 2° of setpoint within 45 s after the sensor returns | S05 |
| REQ-SPD-001 | Reach within 0.5 kn of a 10 kn command within 60 s from rest | S06 |
| REQ-SPD-002 | Speed overshoot ≤ 5% | S06 |
| REQ-FLT-004 | Stuck rudder flagged within 2.0 s of the first commanded movement ≥ 0.5° that the actuator does not follow | S07, S08, S09 |
| REQ-FLT-005 | No stuck-rudder alarms with a healthy actuator | S01–S06 |
| REQ-FLT-006 | Stuck-rudder alarm clears within 1.0 s after the rudder moves again | S07, S08, S09 |

REQ-FLT-004 is timed from the first movement demand, not from fault
onset. A rudder that sticks on a straight course is unobservable until
the autopilot asks it to move (see S09 and FR-005 in the FRACAS log).

## Test matrix

| ID | Scenario | Objective |
|---|---|---|
| S01 | Heading step 30° | Nominal course change |
| S02 | Heading step 90° | Large maneuver with rudder saturation |
| S03 | Heading hold, constant current | Disturbance rejection |
| S04 | Heading hold, noisy compass | Accuracy with sensor noise |
| S05 | 6 s compass dropout mid-turn | Fault detection, safe mode, recovery |
| S06 | Speed 0 → 10 kn | Speed control from rest |
| S07 | Rudder sticks at its stop during a maneuver | Actuator fault detection (easiest geometry) |
| S08 | Rudder sticks mid-slew | Worst case for the movement filter |
| S09 | Rudder sticks on a steady course, turn ordered 5 s later | Latency measured from movement demand |

## Results

| Build | Checks | Passed | Failed |
|---|---|---|---|
| v1.0 | 32 | 22 | 10 |
| v1.1 | 32 | 26 | 6 |
| v1.2 | 32 | 32 | 0 |
| v1.3 | 32 | **32** | 0 |

v1.0 and v1.1 have no rudder-position feedback, so they fail every
stuck-rudder check (REQ-FLT-004/006 on S07–S09). v1.2 also passes all
32 nominal checks, but fails the noise robustness campaign (FR-004),
which is why v1.3 exists.

**Defects found in v1.0** (full details in `docs/fracas_log.md`):

1. **Integrator windup** (S02). While the rudder was saturated, the integral term kept growing, so the boat overshot by ~13° and was still ~8° off course two minutes later. *Fix:* freeze the integrator while saturated.
2. **Stale sensor data treated as valid** (S05). During the compass dropout, v1.0 reused the last heading without raising a fault and held full rudder. *Fix:* detect missing data, enter safe mode (rudder centered, integrator frozen), and flag the fault.

![Dropout handling in v1.1](results/plots/v1.1_S05.png)

---

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python run_campaign.py      # full campaign -> results/ (report, CSV, SQLite, plots)
python -m sil.fault_sweep    # stuck-rudder worst-case sweep -> results/fault_geometry_sweep.csv
pytest -v                   # regression suite
streamlit run app.py        # dashboard + interactive test bench
```

**Database tables** (`results/sil_results.db`): `requirements`, `scenarios`, `test_runs`, `measurements` (every signal at 10 Hz), `results` (one row per requirement check). Example query:

```sql
SELECT tr.build, r.req_id, tr.scenario_id, r.measured, r.threshold, r.passed
FROM results r JOIN test_runs tr USING (run_id)
WHERE r.passed = 0;
```

---

## 3D teardown replay

`teardown/` turns the logged test runs into an interactive 3D page you can take apart: the hull, the compass/IMU on the mast, the autopilot computer, the engine and propeller, and the steering (rudder, tiller, hydraulic ram). It does no physics of its own. Every rudder angle, heading, wake, and fault light is replayed from the SIL logs, so the 3D view can never disagree with the test results.

- Pick a test (S02 turn, S05 compass dropout) and a build (v1.0, v1.1). Switching the build keeps the same moment, so the fix can be compared at the exact second it matters.
- Panels show commanded vs. actual heading, the rudder against its stops, what the compass reports vs. what the software believes, and each requirement turning PASS or FAIL when it is decided.
- Views (hero, top, stern, an underwater rudder view, mast) and display modes (x-ray hull, exploded, labels, wake, course, orbit). Left alone, it plays a guided tour.

Built with the [teardown](https://github.com/elvarofficial/teardown) kit (three.js).

```bash
# one-time: install the kit (Node 20+)
git clone https://github.com/elvarofficial/teardown ~/teardown
cd ~/teardown && npm install && npx playwright install chromium

# from this project
python teardown/export_runs.py                                 # logs -> teardown/vessel-shared/runs.json
node ~/teardown/sims/build.mjs ./teardown/vessel-live ./teardown/vessel-film
open teardown-out/dist/vessel-live.html                        # works offline

# optional: record the 50 s tour as a 1080p video
node ~/teardown/sims/capture.mjs vessel-film --size 1600x900 --dpr 1.2 --out teardown-out/asv7-tour.mp4
```

---

## Next Steps

- Telemetry data engineering and data-quality validation
- MATLAB/Simulink model cross-verification
- Embedded C/C++ implementation
- Hardware-in-the-loop testing
- Actuator-rate and timing robustness evaluation

## Engineering Documentation

- [FRACAS log](docs/fracas_log.md)
- [Engineering decision log](docs/decisions.md)
- [Verification campaign report](results/campaign_report.md)

*Educational engineering project using a simplified
vessel model. No physical-vessel qualification or
formal defense-standard compliance is claimed.*
