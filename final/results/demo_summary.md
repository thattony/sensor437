# Part 2 demo summary

## 2a

**Check 1** - 30.1 s, camera **487.5 fps** (sequence gaps 0), 37554 records, FIFO drops 0, missed polls 0: **PASS**

| Sensor | Rate Hz | Target Hz | Dev % | NACK | Gaps | Interval mean ms | Jitter sd us | Repeated % |
|---|---|---|---|---|---|---|---|---|
| ADT7420 temperature | 4.1667 | 4.1667 | -0.0000 | 0 | 0 | 240.0000 | 0.00 | 16.1 |
| HTS221 humidity | 12.5000 | 12.5000 | +0.0000 | 0 | 0 | 80.0000 | 0.00 | 26.4 |
| LPS35HW pressure | 75.0000 | 75.0000 | +0.0000 | 0 | 0 | 13.3333 | 0.00 | 0.4 |
| AD7156 capacitance | 50.0000 | 50.0000 | +0.0000 | 0 | 0 | 20.0000 | 131.94 | 7.1 |
| LSM303 magnetometer | 219.9999 | 220.0000 | -0.0000 | 0 | 0 | 4.5455 | 86.46 | 0.5 |
| LSM303 accelerometer | 400.0000 | 400.0000 | +0.0000 | 0 | 0 | 2.5000 | 0.00 | 1.8 |

**Check 3** - frame markers 487.529 Hz vs camera 487.531 fps, marker gaps 0 (same okClk counter as every sensor record)

**Check 2** - temperature polled at 100.0 Hz: 96.0 % repeated readings, distinct values at 4.08 Hz (ADT7420: one conversion per 240 ms = 4.17 Hz; the register holds the last result)

## 2b

**Check 4** - actuator: 48 trials, detection threshold 1.00 px, PWM 200 Hz; smallest reliable: duty 0.22, 20 ms

| Duty | Burst ms | Dir | Reversal | n | Mean px | SD px | Onset ms |
|---|---|---|---|---|---|---|---|
| 0.18 | 20 | + | no | 4 | 0.42 | 0.05 | 26.0 |
| 0.18 | 20 | - | no | 3 | -0.06 | 0.03 | - |
| 0.18 | 20 | - | yes | 1 | -0.24 | 0.00 | - |
| 0.22 | 20 | + | no | 3 | 10.87 | 3.54 | 20.2 |
| 0.22 | 20 | + | yes | 1 | 6.96 | 0.00 | 22.9 |
| 0.22 | 20 | - | no | 3 | -4.27 | 4.51 | 19.8 |
| 0.22 | 20 | - | yes | 1 | -5.92 | 0.00 | 21.5 |
| 0.27 | 20 | + | no | 3 | 16.63 | 0.45 | 19.8 |
| 0.27 | 20 | + | yes | 1 | 18.81 | 0.00 | 19.0 |
| 0.27 | 20 | - | no | 3 | -12.53 | 5.34 | 21.2 |
| 0.27 | 20 | - | yes | 1 | -16.98 | 0.00 | 13.8 |
| 0.18 | 40 | + | no | 3 | 5.41 | 5.41 | 21.8 |
| 0.18 | 40 | + | yes | 1 | 20.47 | 0.00 | 24.0 |
| 0.18 | 40 | - | no | 3 | -4.87 | 1.44 | 23.7 |
| 0.18 | 40 | - | yes | 1 | -12.92 | 0.00 | 30.4 |
| 0.22 | 40 | + | no | 3 | 17.32 | 0.89 | 26.1 |
| 0.22 | 40 | + | yes | 1 | 19.32 | 0.00 | 29.5 |
| 0.22 | 40 | - | no | 3 | -15.90 | 3.37 | 26.0 |
| 0.22 | 40 | - | yes | 1 | -22.22 | 0.00 | 24.0 |
| 0.27 | 40 | + | no | 3 | 25.00 | 3.54 | 22.1 |
| 0.27 | 40 | + | yes | 1 | 34.87 | 0.00 | 22.2 |
| 0.27 | 40 | - | no | 3 | -30.17 | 9.39 | 21.2 |
| 0.27 | 40 | - | yes | 1 | -29.22 | 0.00 | 17.6 |

Degrees per pixel: 0.0004 +- 0.0004 (accelerometer vs image, 39 trials)

Repeat command: + +17.90 px; - -9.38 px

Stationary centroid jitter: 2.301 px sd (2129 valid of 2129 frames)

**Check 5** - tracking

| Trial | RMS px | p95 px | Lost % | Duration s | Frames/s processed | Sensor fps | Commands/s | Traversal s |
|---|---|---|---|---|---|---|---|---|
| stationary | 3.32 | 3.11 | 0.00 | 30.0 | 422.8 | 487.5 | 20.8 | - |
| slow | 25.26 | 51.68 | 0.00 | 30.0 | 402.1 | 487.5 | 324.3 | - |
| fast | 43.25 | 77.36 | 9.40 | 30.0 | 406.9 | 487.5 | 307.7 | - |

**Check 6** - latency over 20 target changes: frame -> command 5.91 +- 0.83 ms, command -> first motion 22.59 +- 4.10 ms, total 28.50 ms; timestamp resolution 9.92 ns, frame period 2.051 ms, motion threshold 1.0 px

**Check 7** - error budget

### (pixels along the controlled axis)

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

