# Error budget (pixels along the controlled axis)

| Term | px |
|---|---|
| stationary centroid jitter (sd) | 2.30 |
| actuator: smallest reliable step (mean |displacement|) | 10.87 |
| actuator: spread of that step (sd) | 2.01 |
| reversal: lost displacement (same - reversal, mean |px|) | -5.13 |
| reversal: extra onset delay (ms, not px) | -0.05 |
| lag slow: latency x image speed (45 px/s x 28.5 ms) | 1.28 |
| lag fast: latency x image speed (35 px/s x 28.5 ms) | 1.00 |

| Trial | RMS px | p95 px | lost % | duration s | fps processed | sensor fps | commands/s |
|---|---|---|---|---|---|---|---|
| stationary | 3.32 | 3.11 | 0.00 | 30.0 | 422.8 | 487.5 | 20.8 |
| slow | 25.26 | 51.68 | 0.00 | 30.0 | 402.1 | 487.5 | 324.3 |
| fast | 43.25 | 77.36 | 9.40 | 30.0 | 406.9 | 487.5 | 307.7 |

Stationary RMS 3.32 px vs centroid jitter 2.30 px (ratio 1.4): above ~1 means the loop itself (deadband, limit cycling around the minimum step) adds error beyond the centroid noise.
slow trial RMS 25.26 px vs predicted lag 1.28 px.
fast trial RMS 43.25 px vs predicted lag 1.00 px.
