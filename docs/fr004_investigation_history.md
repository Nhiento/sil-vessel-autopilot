### FR-004 — Noise-Induced Stuck-Rudder Detection Failure

Status: OPEN — Root cause confirmed
Affected build: v1.2
Affected requirement: REQ-FLT-004
Discovery method: Monte Carlo robustness testing

Root Cause:
Noise-sensitive consecutive-sample movement estimation
and strict persistence reset logic.

Supporting Evidence:
- FR004_Diagnostic_Telemetry.csv
- FR004_Root_Cause_Summary.csv
- FR004_Root_Cause_Analysis.png

Corrective Action:
Pending engineering trade study.

Closure Criteria:
- Demonstrate improved detection deadline compliance
  across the defined simulated noise envelope.
- Verify acceptable false-alarm performance.
- Pass existing functional regression checks.
- Verify performance using independent random seeds.
- Document remaining limitations.

