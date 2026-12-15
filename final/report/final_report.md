# ECE 437 Final Project Report — Real-Time Tracking, and the Instrument That Does It

**NetID:** tongli5 · **Date:** December 15, 2026 · **Board:** XEM7310-A75 + CMV300 sensor board, Pmod DHB1, Shayang Ye IG220053X00085R gearmotor

Every number comes from a file in `results/`, named where it is used. Part 1 was measured on December 7, Part 2 on December 15.

| Claim | Result | Evidence |
|---|---|---|
| The camera delivers what we say | 648 × 488, packed 12-bit, **487.5 fps** for 30 s with **0 dropped frames**; K = 4.23 e⁻/DN, read noise 17.9 e⁻, DR 54 dB | `sensors.json`, `rate.json`, `ptc_report.json` |
| The tracker is as accurate as we say | RMS error **3.3 px** stationary, **25.3 px** slow, **43.3 px** fast; target lost 0 %, 0 %, 9.4 % of frames | `track_*.json` |
| What stops it being better | The actuator: stiction, which needs ≥ 22 % duty, combined with proportional control, gives a **following error of ≈ 24 px**. Latency (28.5 ms) explains only 1–4 px, and frame rate or centroid noise less than 0.1 px. | §3d, §5a |

---

## 1. What the camera is

**a. Measurements.** One exposure sweep: 15 steps from 8.1 µs to 4.72 ms, two consecutive frames (A, B) per step, then a dark pair. The statistics use the central 100 × 100 pixels, 12-bit, LVDS at 40 MHz. The target was a white laptop screen at full brightness, 5–10 cm from the lens, so its pixel grid blurs into a uniform field. Temporal noise is std(A − B − fitted quadratic surface)/√2; the surface removes source flicker (§5c). Spatial spread is the standard deviation across the region.

| Quantity | Measured | How | Datasheet | Difference |
|---|---|---|---|---|
| Linearity | R² = 0.999413; worst deviation **1.31 % of full scale** (4095 DN), at **3.43 ms** | straight-line fit of mean against exposure, below saturation | — | — |
| Peak SNR | **103 : 1 = 40.2 dB** at 2.58 ms (signal 2533 DN) | mean ÷ temporal noise, on the photon-transfer line; shot limit √(S·K) = 104 | — | — |
| Conversion gain K | **4.23 ± 0.16 e⁻/DN** (0.236 DN/e⁻) | slope of temporal variance against signal: σ² = S/K + σ_r² | 5.0 e⁻/DN | −15 % |
| Read noise, from the fit | 5.34 ± 1.28 DN = **22.6 e⁻** | intercept of the variance fit | 20 e⁻ | +13 % |
| Read noise, from dark frames | 4.23 DN = **17.9 e⁻** | dark pair, std(A − B)/√2 | 20 e⁻ | −10 % |
| Full well | **2735 ± 203 DN = 11 576 ± 857 e⁻** | where the variance leaves the shot-noise line | 20 000 e⁻ | −42 % |
| Dynamic range | **512 : 1 = 54.2 dB** (646 : 1 = 56.2 dB with the dark read noise) | full well ÷ read noise | 60 dB | −5.8 dB |
| QE, white target | **65 ± 27 %** | eight-step photometric chain, below | > 50 % (with microlenses) | consistent |

The two read-noise routes agree within 0.9 standard deviations; the dark value is measured directly rather than extrapolated, so it is the better one. **Full well:** the variance is on the shot-noise line at 2533 DN and 17 % below it at 2938 DN. The full well is their midpoint, with half the gap as its uncertainty. The 4091 DN plateau is the ADC's full scale: the converter clips before the well fills.

![Fig. 1. Mean signal against exposure, with the linear fit.](../results/ptc_linearity.png)

![Fig. 2. SNR against signal, with the read-to-shot crossover marked (121 DN).](../results/ptc_snr.png)

![Fig. 3. Temporal variance against signal, with the photon-transfer fit (slope 1/K).](../results/ptc_variance.png)

![Fig. 4. Temporal noise and spatial spread against exposure, on common axes.](../results/ptc_noise.png)

**b. Comparison with the datasheet.**

- **K is 15 % below the datasheet's 5.0 e⁻/DN**, so there are 1.18× more DN per electron. The gain register was set for the parallel port's slower clock and not retuned for 40 MHz. The cross-port fit (§2d) shows the same thing: LVDS DN = 6.77 × parallel DN, where 12 against 10 bits alone predicts 4.
- **Read noise** brackets the datasheet's 20 e⁻ (17.9 and 22.6 e⁻), so the two agree.
- **Full well is 42 % lower** (11.6 ke⁻ against 20 ke⁻), a consequence of the higher gain. With a 158 DN offset, the ADC can register at most (4095 − 158) × 4.23 ≈ 16.7 ke⁻, and the response already compresses at 2735 DN. So the ADC range at this gain sets the full well, not the pixel.
- **Dynamic range is 5.8 dB short** of 60 dB for the same reason.
- **QE** (65 ± 27 %) is consistent with the datasheet's "> 50 %".

**c. Temporal noise and spatial spread behave differently.**

- **Temporal noise grows as √signal**, from 5.6 DN at 47 DN to 25.8 DN at 3567 DN (SNR slope 0.54 against Poisson's 0.5). It is photon arrival statistics, plus read noise at the low end.
- **Spatial spread grows in proportion to signal**, from 24 DN to 137 DN (3.8 % of the signal). That is photo-response non-uniformity: each pixel has a slightly different gain (photodiode area, microlens, column amplifier). Its 24 DN floor is the fixed offset pattern.
- **Averaging N frames reduces only the temporal noise** (as 1/√N). The spatial pattern repeats in every frame and needs a flat-field correction.

**d. A single frame's spread instead of a frame difference** combines both: σ² = σ_s² + σ_t². At 2533 DN that is 109² + 24.7² = 12 527 DN² instead of 608 DN², so K = S/σ² would come out at 0.20 instead of 4.2 e⁻/DN, 21× too small. The variance curve would also turn quadratic in signal. A frame difference cancels everything fixed and leaves twice the temporal variance, hence the √2.

**e. The QE chain.**

| Step | Value | Assumption (relative uncertainty) |
|---|---|---|
| 1. Illuminance at the screen | 240 lx | phone light meter held flat against the screen (±25 %) |
| 2. Screen luminance, E/π | 76.4 cd/m² | screen treated as Lambertian; an LCD is brighter straight on (±25 %) |
| 3. Illuminance at the image plane, πLT/(4N²) | 13.5 lx | lens f/2.0 (±10 % on N²), lens transmission T = 0.90 (±6 %) |
| 4. Irradiance | 0.045 W/m² | luminous efficacy 300 lm/W (±17 %) |
| 5. Photon energy | 3.61 × 10⁻¹⁹ J | mean wavelength 550 nm (±5 %) |
| 6. Photons per pixel per second | 6.82 × 10⁶ | pixel 7.4 µm square (datasheet) |
| 7. Photons in 0.861 ms / electrons (signal × K) | 5876 / 3832 | K from the fit (±4 %) |
| 8. QE | **65 ± 27 %** | the uncertainties above, combined in quadrature (±41 %) |

QE is most sensitive to the **illuminance reading** (±25 %): it is inversely proportional to it, and the phone meter is uncalibrated and was used on an emitting screen. **To tighten it,** light a matte white card (close to Lambertian, which also fixes step 2) and measure with a calibrated lux meter. Both terms drop to about ±5 %, and the total from ±41 % to about ±20 %.

---

## 2. The pipeline, stage by stage

**a. Data rate at each stage.** One frame is 648 × 488 = 316 224 pixels, which is 474 336 bytes packed at 12 bits (1.5 bytes per pixel).

| Stage | Rate at 487.5 fps | Ceiling | How the ceiling was found |
|---|---|---|---|
| Sensor output: 4 LVDS lanes × 480 Mb/s (CLK_IN 40 MHz × 12) | 154 Mpx/s = 231 MB/s on average; 160 Mpx/s (240 MB/s) while a row is read | **readout takes 1.98 ms per frame; measured period 2.051 ms → 487.5 fps** | sensor, measured from the frame trailers |
| Pixel FIFO (49 bits wide, 4096 deep) | written at one 4-pixel entry per 40 MHz clock = 160 Mpx/s | read at one entry per two 100 MHz `ui_clk` cycles = 200 Mpx/s = **300 MB/s** (632 fps) | `INTERFACE.md` |
| DDR3 frame ring (three 1 MiB slots) | 231 MB/s written + 231 MB/s read | 128-bit AXI at 100 MHz ≈ **1.6 GB/s**, shared | MIG configuration |
| USB 3 BTPipe | 231.7 MB/s sustained, every frame | **309.4 MB/s** measured (one frame per read: 1.536 ms) → 651 fps | `bandwidth.json` |
| Host (numpy) | streaming: 487.6 fps, 0 drops; tracking loop: 402–423 fps evaluated | streaming ≫ 487 fps; tracking about 2.4 ms per frame | `bandwidth.json`, `track_*.json` |

**The sensor binds:** every later stage has at least 25 % headroom, and the stream delivered every frame the sensor made.

**b. Frame rate, drops and pixel format.**
- **Part 2, 1 ms exposure:** 30.06 s at **487.53 fps**, 14 656 frames, **0 sequence gaps**, 0 ring drops (`sensors.json`).
- **Part 1, 2.3 ms exposure:** 12 672 frames in 30.02 s. The period was 2405 µs on every frame (0.1 ms overhead plus the exposure, which is longer than the readout), so 415.8 fps, with 0 gaps, 0 ring drops and 0 lane unlocks (`rate.json`, Fig. 5).
- **Drops are counted** from the trailer sequence numbers and from the ring's own drop counter.

**Format: packed 12-bit.** 16-bit words need 221 MB/s at 350 fps (72 % of the measured 309 MB/s link) and 303 MB/s (**98 %**) at full rate, leaving no headroom. Packed 12-bit needs 166 MB/s (54 %) and 227 MB/s (73 %) and keeps every ADC bit. 10-bit and 8-bit fit more easily but discard the low bits, where the 4.2 DN read noise lives.

![Fig. 5. 30-second acquisition (Part 1): delivered frames per second and cumulative drops (none).](../results/rate.png)

**c. The eye.** At 480 Mb/s one unit interval (UI) is 2083 ps = 26.7 IDELAY taps of 78.125 ps. Each lane was swept over all 32 taps with word alignment frozen, counting exact training-word matches (255 reads per tap); past a bit edge the count drops to 0.

| Lane | Edge (tap) | Eye | Operating tap | Margin left / right |
|---|---|---|---|---|
| Out1 / Out2 / Out3 / Out4 | 10 / 11 / 9 / 10 | 25.7 taps = **2005 ps** | 23 / 24 / 22 / 23 | 12.0 / 12.7 taps = **938 / 990 ps** |
| Control | 9–10 (transition 2 taps wide) | 24.7 taps = 1927 ps | 23 | 938 / 911 ps |

The 2.5 ns sweep shows one edge per lane; the other is one UI later. Each lane runs at the **centre** of its eye, with its own tap, because the edges differ by up to 156 ps between lanes. **What would consume the ~940 ps margin:** temperature and supply drift in the sensor's output timing, sensor-clock jitter, and inter-symbol interference on a longer or lossier flex, which closes the eye from both sides.

![Fig. 6. Eye scan: exact training-word hits per tap, per lane, with the operating taps.](../results/eye_scan.png)

**d. Cross-port check.** The same static, detailed scene (text on a screen), 32 frames averaged per port, through the parallel port and through LVDS: **r = 0.99964**. The wrong decodings score lower: row pairs swapped 0.99184, one column shifted 0.99168, Out2 ↔ Out3 0.70154, halves swapped 0.39860. The fit is LVDS = 6.77 × parallel + 96 DN, 22 DN RMS residual. No single-port test shows this: a wrong lane layout or a one-column shift still gives a plausible image with correct statistics. Only an independent path to the same pixels proves that each pixel lands where it belongs. This comparison is also how the 36-row loss in early LVDS frames was found and fixed.

![Fig. 7. Parallel vs LVDS image of the same static scene.](../results/xport.png)

---

## 3. Tracking performance and error budget

**Rig and loop.**
- **Drive:** the gearmotor on DHB1 channel 1, with EN = PWM at **200 Hz** and a 6.0 V / 1.5 A supply. At 20 kHz the DHB1 passed almost no current (0.029 A against 0.44–0.49 A at 50 % duty).
- **Detector:** 1 ms exposure, an 8-bit image of every other row, a threshold of 167/255 with 4–8000 pixels above it. The position is the centroid weighted by brightness minus the threshold.
- **Controller:** drive = 0 if |e| ≤ 6 px, else min(0.45, 0.22 + 0.002 (|e| − 6)), with the sign choosing DIR.
- **FPGA (`Motor_PWM.v`):** EN is low for 0.5 ms each side of a DIR change. A 150 ms watchdog stops stale commands, and every applied command is timestamped.

**a. Actuator characterisation.** The bursts were 18, 22 and 27 % duty, 20 and 40 ms long, at 200 Hz. Each condition ran 3 times in the same direction plus 1 reversal (the first push after a change of direction), in both directions. The measurement is the settled displacement of a fixed light, 0.6 s after the burst (detection threshold 1 px; pre-burst jitter 0.007 px median).

| Duty / burst | + same | + reversal | − same | − reversal | Onset (ms) |
|---|---|---|---|---|---|
| 0.18 / 20 ms | 0.42 ± 0.05 (n = 4) | — | −0.06 ± 0.03 | −0.24 | 24.8–29.2 (+ only) |
| **0.22 / 20 ms** | **10.87 ± 3.54** | 6.96 | **−4.27 ± 4.51** | −5.92 | 15.9–23.2 |
| 0.27 / 20 ms | 16.63 ± 0.45 | 18.81 | −12.53 ± 5.34 | −16.98 | 13.8–22.7 |
| 0.18 / 40 ms | 5.41 ± 5.41 | 20.47 | −4.87 ± 1.44 | −12.92 | 17.7–35.0 |
| 0.22 / 40 ms | 17.32 ± 0.89 | 19.32 | −15.90 ± 3.37 | −22.22 | 24.0–29.5 |
| 0.27 / 40 ms | 25.00 ± 3.54 | 34.87 | −30.17 ± 9.39 | −29.22 | 17.6–23.6 |

Displacements are in px, as mean ± sd over 3 trials; each reversal is a single trial.

- **Stiction:** 22 %/20 ms is the smallest tested command that moved the arm every time in both directions. Below it the arm barely moves. A separate run at 12–18 % (`actuator_low_duty.json`) gave under 0.7 px for every 10 ms burst and for anything at 12 or 15 %. 18 %/20 ms moved 0.4–7.8 px in + and never in −.
- **Asymmetry and spread:** 10.9 px in + against 4.3 px in − at 22 %/20 ms. The coefficient of variation is 33 % and 105 %, against 3 % at 27 %/20 ms.
- **Reversal:** over the 10 conditions that moved, the reversal trial went **4.5 px further** than the same-direction mean (range −3.9 to +15.1 px), with its onset 0.3 ± 4.0 ms later, which is not significant. Lost motion (backlash) would make reversal trials shorter, so **no backlash was detected.** The extra distance fits a restoring torque that grows as the arm works outward, probably from the camera cable.
- **Degrees per pixel:** the arm turns about a vertical axis, so the accelerometer cannot see the rotation (fit 0.0004 ± 0.0004 °/px, zero within error). Errors are therefore reported in pixels. The lens gives an estimate of 7.4 µm / 6.3 mm = 0.067 °/px.

![Fig. 8. Settled displacement of the fixed light for each burst (mean ± sd; R marks a reversal).](../results/actuator.png)

**b. Tracking trials.** One stationary trial and two moving trials, 30 s each, with a flashlight as the target.

| Trial | RMS \|e\| | p95 \|e\| | Mean e | Lost frames | Duration | Camera delivered | Loop evaluated | Commands applied |
|---|---|---|---|---|---|---|---|---|
| Stationary | **3.32 px** | 3.11 px | +3.15 px | **0.00 %** | 30.0 s | 487.5 fps | 422.8 fps | 20.8 /s |
| Slow | **25.26 px** | 51.68 px | +5.19 px | **0.00 %** | 30.0 s | 487.5 fps | 402.1 fps | 324.3 /s |
| Fast | **43.25 px** | 77.36 px | +5.58 px | **9.40 %** | 30.0 s | 487.5 fps | 406.9 fps | 307.7 /s |

- **Update rate:** the controller computes on every evaluated frame (402–423 Hz). It sends a command when the drive changes, and at least every 50 ms. That is why the stationary trial, inside the deadband, shows only 21 commands per second.
- **Stationary:** the trial starts 28 px off centre and reaches the deadband 0.7 s after the first frame. It then holds at **+3.09 ± 0.009 px** for 28 s, so the RMS is that constant bias inside the deadband.
- **Moving:** the light was swept by hand, at about 5 s per pass in the slow trial and under 1 s in the fast one (from the drive reversals). The fast trial's 9.4 % losses are three exits from the field of view (Fig. 11).
- **Traversal times were not recorded:** the mark key was read only from the console, which lost keyboard focus to the live picture window, so the marks were empty.
- **Detections (Fig. 12):** the centroid sits on the light in 7 of 8 sampled frames. In the eighth (seq 6154) a reflection also crossed the threshold and pulled the centroid between the two spots. That is the detector's failure mode.

![Fig. 9. Stationary trial: signed error along x against time, and the applied drive.](../results/track_stationary.png)

![Fig. 10. Slow trial.](../results/track_slow.png)

![Fig. 11. Fast trial; red marks are frames without a valid detection.](../results/track_fast.png)

![Fig. 12. Recorded frames from the slow trial with their detections (red +) and the centre line (cyan).](../results/track_slow_frames.png)

**c. Latency.** A target change is taken as a motor start after at least 0.4 s at rest, in a 60 s run of abrupt sideways moves of the light (20 events; 0 % lost).

| Interval | Mean ± sd | Range | n |
|---|---|---|---|
| First frame showing the change → applied motor command | **5.91 ± 0.83 ms** | 4.26–8.03 ms | 20 |
| Applied command → first detectable camera motion | **22.6 ± 4.1 ms** | 13.8–35.0 ms | 44 bursts |
| **Sum** | **28.5 ± 4.2 ms** | | |

**Alignment.** Everything is on one 32-bit okClk counter (9.92 ns per count).
- **T1** is the frame-end marker of the frame the command was computed from: each command carries that frame's trailer sequence number.
- **T2** is the motor record: the clock edge at which the new EN/DIR reached the output flip-flops.
- **T3** is the end of the first frame in which a fixed light had moved more than 1 px.
- **Resolution:** T1 and T3 are known to one frame, 2.05 ms. The exposure ended about one readout before T1, so photon to command is 2–3 ms longer than row 1.
- **Source of T2 → T3:** the latency run had a single light, which moves with the hand. So T2 → T3 comes from the actuator bursts, where a light stood still.
- **What row 1 contains:** the 1.54 ms USB transfer of the frame, plus host processing and scheduling.

**d. Error budget.**

| Term | Value | Source |
|---|---|---|
| Centroid jitter, stationary light | **0.009 px** sd (0.007 px median before the bursts) | settled stationary trial, 12 112 frames; actuator pre-burst |
| Smallest reliable step, 22 %/20 ms | **10.9 ± 3.5 px** (+), **4.3 ± 4.5 px** (−) | actuator |
| Low-command (stiction) dead zone | < 0.7 px at ≤ 15 % (any burst) and for all 10 ms bursts; 18 %/20 ms: 0.4–7.8 px in +, none in − | actuator, `actuator_low_duty.json` |
| Reversal | +4.5 px further than same-direction; +0.3 ms onset (not significant) | actuator |
| Latency × image speed (camera fixed), slow | 28.5 ms × 45 px/s = **1.3 px** (3.6 px at the p95 speed of 126 px/s) | `speed_slow.json` |
| Latency × image speed (camera fixed), fast | 28.5 ms × 35 px/s = 1.0 px (2.6 px at p95) | `speed_fast.json`* |
| Following error (proportional + stiction), slow / fast | 24.5 / 23.2 px RMS (0.5 s moving average of e) | `track_*.npz` |
| Fast chatter / overshoot, slow / fast | 6.0 / 26.1 px RMS (e minus that average) | `track_*.npz` |
| **Measured RMS:** stationary / slow / fast | **3.3 / 25.3 / 43.3 px** | |

\* The fast camera-fixed run covered a shorter path (70 px against 131 px) and came out slower than the slow one, so its lag term is underestimated. Even five times higher it would be about 5 px.

**What the terms show.**
- **Jitter (0.009 px) is negligible.** An earlier 2.30 px jitter run is not used: that light was hand-held.
- **Latency × speed is 1–4 px**, against 25–43 px measured.
- **The slow trial is following error.** The drive sits at 25–32 % for seconds while the error ramps to 40–70 px (Fig. 10). Above the 22 % stiction duty, a proportional loop can only command the duty d needed to keep pace by holding an error of 6 + (d − 0.22)/0.002 px. For d = 0.25–0.30 that is 21–46 px.
- **The fast trial adds chatter:** each correction starts 22.6 ms late, then moves 10–17 px at once, so it overshoots a fast target.
- **The dominant limit is the actuator:** stiction plus the coarse minimum step. The reversal data do not support backlash.

> **What did the frame rate buy?** Of the 28.5 ms loop latency, 22.6 ms is the motor. One frame interval (2.05 ms) is 0.09 px of lag at 45 px/s, so doubling the frame rate would save under 0.05 px. What 487 fps did buy is 2 ms resolution on the latency events and a controller that never waits for a frame. A faster camera would matter only if latency × speed dominated, which would take target speeds of about 1000 px/s.

---

## 4. The system on one clock

**a. Six sensors at once.** All six were polled at their maximum rates while the camera streamed at 487.5 fps, for 30.06 s: 37 553 records, **0 NACKs, 0 sequence gaps, 0 dropped records, 0 missed polls**, I²C at 400 kHz (`sensors.json`).

| Sensor | Target | Measured | Deviation | Interval mean | Jitter (sd) |
|---|---|---|---|---|---|
| ADT7420 temperature | 4.1667 Hz | 4.1667 Hz | −0.0000 % | 240.000 ms | 0.00 µs |
| HTS221 humidity | 12.5 Hz | 12.5000 Hz | +0.0000 % | 80.000 ms | 0.00 µs |
| LPS35HW pressure | 75 Hz | 75.0000 Hz | +0.0000 % | 13.333 ms | 0.00 µs |
| AD7156 capacitance | 50 Hz | 50.0000 Hz | +0.0000 % | 20.000 ms | 131.94 µs |
| LSM303 magnetometer | 220 Hz | 219.9999 Hz | −0.0000 % | 4.5455 ms | **86.46 µs** |
| LSM303 accelerometer | 400 Hz | 400.0000 Hz | +0.0000 % | 2.5000 ms | **0.00 µs** |

**Scheduler.** Each sensor has its own down-counter, loaded with its period in okClk cycles (252 000 for 400 Hz, 458 182 for 220 Hz). It reloads on schedule, not when its read finishes, so the mean interval is exact. On each bus the fastest sensor is served first, so the **accelerometer has zero jitter**. The **magnetometer** (Fig. 13) shows a spike at 4.5455 ms with side lobes at ±0.21 ms. When it falls due during an accelerometer read, it waits for that read (about 90 bits at 400 kHz = 0.225 ms), and its next interval is short by the same amount. The AD7156 shares bus 1 and waits behind both.

![Fig. 13. Interval histograms: accelerometer (left) and magnetometer (right).](../results/sensors_jitter.png)

**b. The temperature sensor at 100 Hz.** The poll ran at 99.997 Hz (1004 records), but **96.0 %** of the readings repeated the previous value: new values arrived at only **4.08 Hz**. The ADT7420 converts once every 240 ms and holds the result in its register, so a 100 Hz poll reads each conversion about 24 times, and each repeat looks like a fresh measurement. The conversion period sets the rate, not the poll. Even at the nominal 4.17 Hz, 11 % repeat (14 of 125). The FPGA's 240 ms and the sensor's oscillator are not synchronised, and a stable temperature can give the same 0.0078 °C code twice.

**c. One timeline.** A single free-running 32-bit counter in the top level (okClk, 100.8 MHz, 9.92 ns, wrapping every 42.6 s; the host unwraps it with signed deltas) feeds three record sources:

| Record | Timestamp marks |
|---|---|
| Sensor record | the **start** of that sensor's I²C transaction |
| Frame marker | the **end** of each frame, with the frame's trailer sequence number |
| Motor record | the clock edge at which a new EN/DIR command reached the output flip-flops, tagged with the sequence number of the frame it was computed from |

Each frame's trailer carries the same sequence number, so a centroid, its frame end, the command it produced and the nearest accelerometer reading all sit on one clock, with no host timing in the chain.

**d. I²C timing.** The midterm measured 10–90 % rise times over 120 edges per bus: **1010.6 ± 25.0 ns** on bus 0 (46.0 pF) and **949.1 ± 9.2 ns** on bus 1 (43.2 pF), with 10 kΩ pull-ups (τ ≈ 0.45 µs). **That is out of specification:** fast mode allows 300 ns, and SCL is low for 1.25 µs against a 1.3 µs minimum.

**Why it works anyway:**
- SDA changes a quarter-bit (0.625 µs) before SCL is released. When SCL crosses V_IH (0.7 V_DD, 1.2τ ≈ 0.55 µs later), SDA has risen for 1.2 µs and is at about 92 %.
- SCL then stays above V_IH for about 0.70 µs, which meets t_HIGH ≥ 0.6 µs.
- The result: **0 NACKs in 37 553 reads.**

**What would break it:** more capacitance (above about 55 pF, τ ≈ 0.54 µs, t_HIGH falls below 0.6 µs), for example a longer wire or a probe on one line; a faster clock; or a slave that stretches the clock, which this master does not support. **The fix:** 2.2 kΩ pull-ups give τ ≈ 0.10 µs, a rise time of 0.22 µs, within specification.

---

## 5. What limits it

**a. The dominant tracking limit is the actuator: stiction, which a proportional controller can only overcome by holding an error.**
- **Stationary:** 3.3 px RMS, almost all a constant bias inside the ±6 px deadband.
- **Slow:** 25.3 px RMS, of which the 0.5 s average alone is **24.5 px**. That is the following error needed to command any duty above the 22 % stiction threshold.
- **Fast:** 43.3 px. The chatter term grows from 6.0 to 26.1 px: overshoot from the 11 px minimum step, arriving 22.6 ms after each command.
- **Everything else is small:** latency × speed 1–4 px, centroid jitter 0.009 px, frame interval under 0.1 px.

**b. The frame rate is limited by the sensor's readout**, 4 LVDS lanes × 480 Mb/s at the maximum 40 MHz CLK_IN. A 12-bit 648 × 488 frame is 3.80 Mbit, which takes 1.98 ms on 1.92 Gb/s; the measured period is 2.051 ms, **487.5 fps**, and every frame was delivered. Every later stage has headroom (FIFO/DMA 632 fps, USB 651 fps). An exposure longer than the readout sets the period instead: 2.3 ms gives 2405 µs, 415.8 fps.

**c. Three kinds of imperfection.**

| Kind | Example from this project | What was done about it |
|---|---|---|
| **Random noise** | Temporal pixel noise: read noise 4.23 DN = 17.9 e⁻, plus shot noise up to 26 DN | Measured as std(A − B)/√2, with a dark pair as a second route. The centroid averages hundreds of bright pixels, so position noise is 0.009 px. |
| **Interference** | Source flicker between frames A and B: +9.99 % at 8 µs, from the backlight or room lights, inflating the noise from 5.58 to 8.29 DN | A quadratic surface fitted to A − B is removed. The dark frames (no source) are unchanged by it (4.23 DN both ways), so it removes only the interference. |
| **Bias** | Fixed pattern (3.8 % PRNU, 24 DN offset pattern) and the 158 DN black offset; the +3.1 px deadband bias in stationary tracking; stale ADT7420 values at 100 Hz | Frame differencing cancels the pattern; the dark level is subtracted; the deadband bias is reported; the temperature poll runs at the 240 ms conversion period. |

**d. The one change: integral action, or feed-forward of the stiction duty (about 0.22) while the target moves.** This removes the following error that a proportional loop must hold just to exceed stiction.
- **Estimate from the budget:** it removes the 0.5 s trend term and leaves the chatter. The slow trial falls from 25.3 px to about **6 px** RMS (about 4×). The fast trial falls from 43.3 to about **26 px**.
- **The next limit** would be the 11 px minimum step and the 22.6 ms motor response. A higher frame rate or lower centroid noise would not help.

---

## Appendix — Code

All Verilog in the design, then the host Python. The files written for this project come first. The top level and the camera subsystem were supplied and then extended: LVDS receiver, frame trailer, sensor sequencer, motor driver and common timestamp. The last four Verilog files were supplied by the course and are included for completeness.

<!--CODE-->
