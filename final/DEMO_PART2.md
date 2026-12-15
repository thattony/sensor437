# Final Project Part 2: the demo, step by step

**One command runs everything:** double-click `U:\ece437\final\demo.bat`, or run it from a terminal.
It goes through every step below in order. Before each step it says what you need to do and waits for you:
- **Enter** runs the step.
- **s** skips it.
- **q** quits.
- **Ctrl+C** stops a running step and moves on. The motor power goes off when you do this.

At the end it writes `results/demo_summary.md`, which holds every number the TA asks for.

- **Emergency stop for the motor:** `supply_off.bat` switches the bench supply off. The script also switches it off at the end of every step and whenever the script exits.
- **Re-run only some steps:** `demo.bat --steps track_slow,track_fast`.

---

## 0. Before you start (once)

| What | Check |
|---|---|
| Bit file | `bitfile/SensorBoard_Top_lvds.bit` is the Part 2 build (design ID **0xEC437008**). It is already built and installed. The Part 1 bit file is kept as `SensorBoard_Top_lvds_part1.bit`. |
| USB | The XEM7310 is on a **USB 3.0** port. |
| Bench supply | HP E3631A, switched on, RS-232 cable connected (found as `ASRL4`). Its **+6V output** goes to the Pmod DHB1's **VM/GND**. **Leave the output OFF.** The script turns it on only while the motor is used. |
| Pmod DHB1 | In header **J1** or **J2**, with the motor on **M1**. |
| Arm | At mid-travel, clear of both stops. |
| Light | **One flashlight** (a phone works) is enough. Whenever the target is held **still** (setup, jitter, actuator, repeat), its image shift *is* the camera turning. A 2nd light taped to the bench (fixed reference, at a different height in the image) is optional. |
| Path | Two tape marks for the moving target. |
| Upload | Part 2 code uploaded to Canvas **before** the demo starts (file list at the bottom). |

---

## 1. `setup`: about 2 minutes, before the TA arrives

**You:** flashlight on, **resting still** in the camera view (propped up, not hand-held), nothing moving.

**Script:**
1. Asks for the **motor supply voltage and current limit**. Press **Enter** to accept **6.0 V / 1.5 A**: the Lab 8 settings for this same motor, DHB1 and E3631A. The hard caps are 6 V and 1.5 A, and the values are remembered.
2. Opens a **live preview** window. Aim both lights until the console line shows `peak` near 255 and `bright px` above 0. Use **+ / −** in the console to change the exposure, then press **Enter**.
3. Looks at the camera, finds the bright objects, sets the brightness threshold, and lists them:
   ```
   object 1: rows 20..60, x 330 ...
   object 2: rows 280..320, x 310 ...
   ```
   It then asks which object is the **fixed reference** and which is the **target**.
4. Switches the supply on and fires 40 ms bursts at rising duty until the reference moves. That gives the **motor direction** and the **smallest duty that moves the arm**. It moves the arm back, then switches the supply off.

Everything goes into `results/rig_config.json`, so later steps need no options. `results/setup.png` shows the image with the two row bands.

If it says *"did not move even at 90 %"*, check:
- the supply settings
- that the motor is on M1
- J1 vs J2
- channel 2 (`demo.bat --pmod-ch2`)

---

## 2. `sensors`: TA checks 1 and 3 (30 s)

**You:** nothing. Show the TA the live table: each sensor's **value** and **measured rate**, the camera fps, and the frame-marker rate, updated every second.

**Expected,** as measured on this bench on 2026-12-15:
- camera **492.7 fps**
- all six rates within **0.0000 %** of target
- 0 NACKs, 0 sequence gaps, 0 dropped records, 0 missed polls
- frame markers at **492.69 Hz** = the camera frame rate

Talking points:
- **Check 3:** frame markers and sensor readings are stamped by the **same FPGA counter** (okClk, 9.92 ns).
- **Jitter** (`results/sensors_jitter.png`): the accelerometer has 0 µs (first priority on bus 1). The magnetometer has 86 µs and the AD7156 132 µs, because they wait behind higher-priority reads on the same bus.
- **Scheduler:** every sensor has its own down-counter in okClk cycles (400 Hz = 252,000 cycles, 220 Hz = 458,182). No common tick is needed.

## 3. `temp100`: TA check 2 (10 s)

**Expected:** **96 %** of the readings repeat the previous one. Distinct values come at about **3.8–4.2 Hz**.

**Why:** the ADT7420 converts once every 240 ms (4.17 Hz) and its register holds the last result in between. Polling at 100 Hz reads the same number 24 times, and that looks exactly like real data.

Also note: even at 4.17 Hz, 12 % of readings repeat. The FPGA's 240 ms is not the sensor's own oscillator, so the two clocks beat against each other.

**I²C question:** "your bus runs faster than in the I²C lab. Is it in spec?" Use your midterm measurements:
- **The numbers:** bus 0 is 46.0 pF and bus 1 is 43.2 pF on 10 kΩ pull-ups, so τ ≈ 0.45 µs and the 10–90 % rise is about 0.93 µs.
- **Out of spec:** fast mode (400 kHz) allows **300 ns**.
- **Why it works anyway:** SDA and SCL have about the same RC, so the slave sees both edges delayed equally. Data still settles a full quarter-bit (0.625 µs) before SCL. The SCL high time above V_IH is about 0.7 µs, which meets t_HIGH ≥ 0.6 µs.
- **What would break it:** more capacitance on one line than the other (a scope probe on one line only, a long wire), a faster clock, or a slave that stretches the clock (this master doesn't support clock stretching).
- **Also say:** the SCL low time is 1.25 µs, just under the 1.3 µs minimum.

## 4. `jitter` (5 s)

**You:** target and arm still. The motor is off.

This measures the stationary centroid jitter in px, the first term of the error budget.

## 5. `actuator`: TA check 4 (about 5 minutes)

**You:** hands off. If it says *"re-centre the arm"*, the motor power is already off. Move the arm back to the middle by hand and press Enter.

It fires 3 duties × 2 burst lengths (20 and 40 ms), 4× **+** then 4× **−**, so every condition has same-direction and **reversal** trials from comparable positions. The PWM is 200 Hz, as in Lab 8. The bench test showed the DHB1 does not follow 20 kHz: 0.03 A at 20 kHz against 0.44–0.49 A at 200 Hz, both at 50 % duty.

The table shows, per condition:
- the mean ± sd of the fixed reference's **settled displacement**
- the **onset delay**: the frame-end timestamp minus the burst's applied timestamp, both on the FPGA clock
- same-direction vs reversal

It also reports:
- the **smallest command that moved every time**
- **degrees per pixel** from the accelerometer, with its uncertainty

Plot: `results/actuator.png`.

## 6. `repeat`: the TA's repeat request (10 s)

One burst + and one burst − at the smallest reliable duty, with the displacement printed. Run it again whenever the TA asks: `demo.bat --steps repeat`.

## 7–8. `speed_slow`, `speed_fast` (15 s each)

**You:** the motor is off and the camera fixed. Move the target along the marked path, first **slowly**, then **fast** on the same path.

This gives the target's **image speed** (px/s) for the lag term: latency × speed.

## 9–11. `track_stationary`, `track_slow`, `track_fast`: TA check 5 (30 s each)

**You:**
- **Stationary:** hold the target still.
- **Slow / fast:** move it between the marks and press **M** in the console each time it passes a mark. That gives the traversal times. **Q** ends a trial early.

A live window shows the image, the **target (red +)**, the **centre line (cyan)** and the **reference (yellow x)**.

Each trial reports:
- **RMS** and **95th percentile |error|** in px, on frames with a valid detection
- the **fraction of frames lost**
- the duration and the traversal times
- the **delivered fps** and the **controller update rate**

Files: `track_<name>.png` (error against time, with the motor drive underneath) and `track_<name>_frames.png` (8 recorded frames with their detections, to *verify representative detections*).

**Safety:**
- **Lost target:** if it's lost for 10 frames the motor stops.
- **Watchdog:** the FPGA stops the motor on its own if Python stops sending commands (150 ms).
- **Travel limit:** if the reference has moved 200 px from where it started, the drive outward is blocked.

**"How does the detector handle background motion?"** It uses a fixed brightness threshold on a short exposure (1 ms), not frame differencing. The background moving across the image as the camera turns never crosses the threshold, and a detection needs 4–8000 bright pixels inside the target's row band.

## 12. `latency`: TA check 6 (60 s)

**You:** let the loop settle. Then **jump** the flashlight about 3 cm sideways in one quick move and **hold it dead still** for 2 s. Repeat about 10 times, alternating left and right.

For each change, all three events are on the **FPGA clock**:
- **T1:** the frame end of the first frame showing the jump. This comes from the frame marker, matched to the frame's trailer sequence number.
- **T2:** the first applied motor command after T1. This is the motor record's timestamp: the clock edge at which EN/DIR reached the Pmod pins. Its tag is the frame the command was computed from.
- **T3:** the first frame after T2 in which the image has moved by more than 1 px. With one light, that is the target itself: you are holding it still, so any shift after T2 is the camera turning. With a fixed reference light, it is the reference.

It reports T2 − T1, T3 − T2, the sum, and the spread. The timestamp resolution is 9.92 ns, and frame events are resolved to one frame period (about 2.0–2.4 ms).

## 13. `budget`: TA check 7

The error budget in px:
- stationary jitter
- the actuator spread at the smallest step
- the reversal loss and extra delay
- the lag (latency × image speed) for slow and fast

These are set against the RMS of the three trials. **"What limits tracking?"** Answer with the largest term in this table, and use the slow vs fast trials as the evidence: if the error grows with speed, it's lag or latency; if it's flat, it's jitter or the minimum step.

## 14. `summary`

`results/demo_summary.md` is every TA check with its numbers in one page. Have it open for the TA.

---

## Upload to "Final – Part 2" before the demo (separate files)

**Verilog:**
- `hdl/Sensor_Sequencer.v`
- `hdl/Motor_PWM.v`
- `hdl/I2C_Transmit.v`
- `hdl/SensorBoard_Top.v`
- `hdl/CMV300_Subsystem.v`
- `hdl/CMV300_LvdsCapture.v`
- `sim/tb_part2.v`

**Python:**
- `python/final_part2.py`
- `python/final_part1.py`
- `python/cmv300.py`
- `python/sensor_board.py`
- `python/fp_api.py`

Include the rest of `hdl/` too if the TA wants the complete design.

## What's new in the design (for questions)

| File | What |
|---|---|
| `hdl/Sensor_Sequencer.v` | Per-sensor period table: exact okClk cycle counts, with a WireIn override in 0.1 ms units. One I²C master per bus at 400 kHz, fastest sensor first. 16-byte records: id, sequence number, flags (NACK, FSM error, late, drop), 32-bit timestamp, 8 payload bytes. A frame marker at every frame end and a record for every applied motor command. 4096-word FIFO into PipeOut 0xA2. |
| `hdl/Motor_PWM.v` | DHB1 EN = PWM (200 Hz by default; the rate is set over a WireIn), DIR. A command that arrives while the motor is already driving keeps the running PWM period, so commands faster than one period cannot hold EN high. EN is low until armed. A reversal holds EN low for 0.5 ms before and after the DIR change. Hardware watchdog, hardware-timed bursts, and every applied command logged with its tag. |
| `hdl/I2C_Transmit.v` | Reads up to 8 bytes (the accelerometer and magnetometer need 6). |
| `python/final_part2.py` | Everything above, including E3631A control (pyvisa). |

Simulation: `sim/tb_part2.v` gives **RESULT: ALL PASS** (31 checks), and the Part 1 LVDS testbench still passes all checks. The build met timing: WNS +0.208 ns, WHS +0.018 ns.

---

# TA questions and answers (numbers from today's runs, 2026-12-15)

All numbers are in `results/demo_summary.md`. Open it before the TA arrives.

## 0. "Is the code on Canvas?"
Yes. It was uploaded before the demo (the file list is in the upload section above).

## 1. "Show me a 30-second run." (six sensors + camera)
**Run:** `.\demo.bat --steps sensors`

**Say:** "All six rates are within 0.0000 % of target over 30.1 s. The camera delivers **487.5 fps** at the same time. There were 0 NACKs, 0 sequence gaps, 0 dropped records, 0 missed polls and 0 camera frame gaps, across 37,554 records."

| Sensor | Target | Measured | Interval mean | Jitter (sd) |
|---|---|---|---|---|
| ADT7420 temperature | 4.1667 Hz | 4.1667 Hz | 240.000 ms | 0 µs |
| HTS221 humidity | 12.5 Hz | 12.5000 Hz | 80.000 ms | 0 µs |
| LPS35HW pressure | 75 Hz | 75.0000 Hz | 13.333 ms | 0 µs |
| AD7156 capacitance | 50 Hz | 50.0000 Hz | 20.000 ms | 132 µs |
| LSM303 magnetometer | 220 Hz | 219.9999 Hz | 4.5455 ms | 86 µs |
| LSM303 accelerometer | 400 Hz | 400.0000 Hz | 2.5000 ms | 0 µs |

**"How do you schedule periods that don't divide each other?"**
- "There is no common tick. Every sensor has its own down-counter loaded with its exact period in okClk cycles: 400 Hz = 252,000 cycles, 220 Hz = 458,182 cycles. When a counter expires, that sensor is due."
- "Each bus has one I²C master. When several sensors are due at once, the fastest goes first."

**"Where does the jitter come from?" (histogram: `results/sensors_jitter.png`)**
- "The accelerometer has 0 µs because it has first priority on bus 1. The magnetometer (86 µs) and the AD7156 (132 µs) sometimes wait for an accelerometer read that is already on the bus."
- "The **mean** interval is still exact, because each counter reloads on its own schedule, not after the read finishes."

**"What is in a record?"**
- "16 bytes, in this order: sensor id; flags (NACK, FSM error, late, drop); a sequence number; a 32-bit hardware timestamp (okClk, 9.92 ns); up to 8 payload bytes."
- "Records go through a 4096-word FIFO to PipeOut 0xA2."

## 2. "What happens if you poll the temperature sensor at 100 Hz?"
**Run (optional):** `.\demo.bat --steps temp100`

**Say:**
- "At 100 Hz, **96.0 %** of the readings are the same as the previous one. New values arrive at only **4.08 Hz**."
- "The ADT7420 converts once every 240 ms (4.17 Hz). Its register keeps the last result in between, so polling faster just reads the same number about 24 times. It looks exactly like real data."
- "Even at the nominal 4.17 Hz, **16 %** of readings repeat. The FPGA's 240 ms isn't synchronised with the sensor's own oscillator, so the two drift against each other."

## 2a. "Your bus runs faster than in the I²C lab. Is it in spec?"
Measured in the midterm (`midterm/midterm_report2.md`):
- **Bus 0:** 46.0 pF, rise time (10–90 %) **1010.6 ± 25.0 ns**
- **Bus 1:** 43.2 pF, rise time **949.1 ± 9.2 ns**
- Both use 10 kΩ pull-ups.

**Say:**
- "**No.** At 400 kHz, fast mode allows a rise time of at most **300 ns**. Ours is about 1 µs, more than three times over. The SCL low time (1.25 µs) is also just under the 1.3 µs minimum."
- "**Why it works anyway:** SDA and SCL have about the same RC, so the slave sees both edges delayed by the same amount."
  - "Data changes a quarter of a bit (0.625 µs) before SCL rises, so it has settled by the time SCL goes high."
  - "SCL stays high above V_IH for about 0.7 µs, which meets t_HIGH ≥ 0.6 µs."
  - "The result is **0 NACKs in 37,554 reads**."
- "**What would break it:** more capacitance on one line than the other (a scope probe on one line only, a longer wire), a faster clock, or a slave that stretches the clock (our master doesn't support stretching)."
- "**The fix:** smaller pull-ups. 2.2 kΩ gives τ ≈ 0.1 µs, which meets the 300 ns limit."

## 3. "What is the frame-marker rate?"
**Say:** "**487.529 Hz** against a camera rate of **487.531 fps**, with 0 marker gaps. A marker is emitted at every frame end. It carries the frame's trailer sequence number and a timestamp from the **same okClk counter** as every sensor record, so frames and sensor readings line up on one clock."

## 4. "Show me the actuator measurements, and do a repeat command."
**Run the repeat:** `.\demo.bat --steps repeat`. It does one push of 22 % for 20 ms in each direction. Today's repeat: **+17.9 px**, then **−9.4 px** on the reversal.

**Say:**
- "The setup: 200 Hz PWM on EN, direction on DIR, a 6.0 V supply with a 1.5 A limit."
- "I tested 18, 22 and 27 % duty, with 20 ms and 40 ms pushes, in both directions. Each condition has same-direction and reversal trials. The displacement is measured on a light standing still in the image, after the arm settles (`results/actuator.png`)."
- "**The smallest command that moves the arm every time, in both directions: 22 % for 20 ms.** That gives **+10.9 ± 3.5 px** and **−4.3 ± 4.5 px**."
- "Below that, **stiction** wins. At 18 % for 20 ms the arm moves 0.4 px one way and −0.1 px the other: no real motion. From an earlier run at 12–15 %: nothing (`results/actuator_low_duty.json`)."
- "The motor turns more easily one way than the other. At 22 % for 20 ms, + moves 10.9 px and − moves 4.3 px."
- "**Reversal vs same direction:** after a direction change, the first push often moves *more*. For example, at 27 % for 40 ms: +34.9 px against +25.0 px. So there's no displacement lost to backlash at reversal. The onset delays are the same, about 20–26 ms either way."
- "**Why 200 Hz PWM:** at 20 kHz the DHB1 passed almost no current: 0.029 A against 0.44–0.49 A at 200 Hz, with the same 50 % duty."
- "Degrees per pixel: the rig is flat, so the accelerometer barely sees the rotation (0.0004 ± 0.0004 °/px). I use the lens estimate instead: 7.4 µm pixel ÷ 6.3 mm focal length = **0.067 °/px**."

## 5. "Move the target." (live tracking + the three trial logs)
**Run:** `.\demo.bat --steps track_slow` (or `track_stationary`). The TA moves the flashlight, and the camera follows. The window shows the target (red +) and the centre line (cyan).

| Trial | RMS | p95 \|error\| | Lost frames | Duration | Frames processed / camera | Commands/s |
|---|---|---|---|---|---|---|---|
| stationary | **3.3 px** | 3.1 px | 0 % | 30 s | 423 / 487.5 fps | 21 |
| slow | **25.3 px** | 51.7 px | 0 % | 30 s | 402 / 487.5 fps | 324 |
| fast | **43.3 px** | 77.4 px | 9.4 % | 30 s | 407 / 487.5 fps | 308 |

**"How does the controller work?"**
- "Error = target x minus the image centre. Inside **±6 px** the motor is off (the deadband)."
- "Outside it, the drive is 22 % + 0.002 per px of error, capped at 45 %. The sign of the error picks DIR."
- "A command goes out on every change and at least every 50 ms. The FPGA stops the motor if commands stop for 150 ms (watchdog)."
- "If the target is lost for 10 frames, the motor stops."

**"How does the detector handle background motion as the camera turns?"**
- "It's a **brightness threshold**, not frame differencing. With a 1 ms exposure, only the flashlight is above the threshold (167 out of 255); the room background peaks around 60–80."
- "When the camera turns, the background moves through the picture but never crosses the threshold."
- "A detection needs 4 to 8000 bright pixels. The position is the brightness-weighted centroid."

**"Show me representative detections."** Open `results/track_slow_frames.png` or `track_fast_frames.png`: 8 recorded frames, each with its detection marked.

(Missing: the traversal times between marks. No **M** presses were recorded.)

## 6. "Show me the latency measurements."
**Say:**
- "**Frame → applied command: 5.91 ± 0.83 ms** (20 target changes, range 4.3–8.0 ms). **Command → first camera motion: 22.6 ± 4.1 ms** (44 bursts). **Total ≈ 28.5 ms.**"
- "**How the timestamps line up:** everything is on the FPGA's okClk counter (9.92 ns per tick)."
  - "T1 is the frame-end marker of the frame the command was computed from. Every motor command carries that frame's sequence number as its tag."
  - "T2 is the motor record's timestamp: the clock edge at which the new EN/DIR reached the output pins."
  - "T3 is the end of the first frame in which the light has moved more than **1 px**."
  - "So the timestamp resolution is 9.92 ns, but frame events are only known to one frame period: 2.05 ms."
- "**An event** is each time the motor starts after at least 0.4 s at rest."
- "With a single light, the light moves in my hand during the latency trial, so it can't separate camera motion from hand motion. The command → motion delay therefore comes from the actuator pushes, where the same light stood still, using the same FPGA records."

## 7. "What limits tracking?" (error budget: `results/error_budget.md`)

| Term | px |
|---|---|
| Stationary centroid jitter (sd) | 2.3 |
| Smallest reliable step (22 %, 20 ms) | 10.9 |
| Spread of that step (sd) | 2.0 |
| Lag = latency × image speed, slow (28.5 ms × 45 px/s) | 1.3 |
| Lag = latency × image speed, fast (28.5 ms × 35 px/s) | 1.0 |
| **Measured RMS:** stationary / slow / fast | **3.3 / 25.3 / 43.3** |

**Say:**
- "**Latency is not the limit.** 28.5 ms × the target speed predicts about 1 px of lag, but the moving trials are 25–43 px."
- "**The actuator is.** The motor doesn't move below 22 %, because of stiction, and at 22 % it jumps about 11 px. So the camera moves in coarse steps."
- "Inside the ±6 px deadband the motor is off. Once the target leaves it, the motor first has to overcome stiction, which takes about 23 ms before anything moves, and then it overshoots by a step. So the error grows with target speed: 3 → 25 → 43 px."
- "When stationary, the error (3.3 px) is close to the centroid jitter (2.3 px). The loop holds inside the deadband."
- "**Evidence for stiction:** no motion at all at 12–18 % for 20 ms, then reliable motion at 22 %."
- "**Evidence against backlash** (lost motion when reversing): reversal pushes moved as far as, or farther than, same-direction pushes."
- (Caveat: my 'fast' speed run came out slower than the 'slow' one, so the fast lag term is underestimated. Even at 5× the speed it would be about 5 px, still far below 43 px.)

---

# Command lines (run from `U:\ece437\final` in PowerShell)

```
.\demo.bat                                    # everything, step by step (Enter = run, s = skip, q = quit)
.\demo.bat --steps sensors                    # TA check 1 + 3: live 30 s six-sensor run
.\demo.bat --steps temp100                    # TA check 2: temperature at 100 Hz
.\demo.bat --steps repeat                     # TA check 4: repeat command on request
.\demo.bat --steps track_stationary           # TA check 5: live tracking, target held still
.\demo.bat --steps track_slow                 # TA check 5: live tracking, TA moves the light
.\demo.bat --steps latency,budget,summary     # re-measure latency and rebuild the summary
.\demo.bat --steps summary                    # rebuild results\demo_summary.md
.\motortest.bat                               # motor check: 4 pushes, supply current measured
.\supply_off.bat                              # EMERGENCY: bench supply output OFF
```

- **Keys during a step:** **M** = mark an endpoint, **Q** = stop the trial early, **Ctrl+C** = stop the step (the motor power goes off). They work in the console or in the picture window.
- **If a step complains that the light isn't in view:** prop the flashlight near the middle of the picture, then `.\demo.bat --steps setup`.
