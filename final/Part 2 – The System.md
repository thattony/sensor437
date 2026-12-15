# Part 2 – The System

**Due** Dec 15 by 1:30pm · **Points** 75 · **Submitting** a file upload · **Available** after Nov 16 at 2pm

## Final Project, Part 2: The System

The camera works and you know what it is. Now put everything on one clock and close the loop. **75 points.** Uploaded and demonstrated on exam day. See the schedule on the project brief.

> **Upload your code before you demonstrate.**
>
> Everything for Part 2 goes to **this assignment** before the demonstration starts on exam day. Late work costs 10% per every 5 hours. A demonstration with no code submitted scores zero for Part 2.

### 2a. Six sensors, one timeline (25 points)

Every I²C sensor on the board, at its own maximum rate, while the camera streams at full speed.

| Sensor | Bus | Target rate | Set by |
|---|---|---|---|
| ADT7420 temperature | 0 | ~4.2 Hz | one conversion per 240 ms |
| HTS221 humidity | 0 | 12.5 Hz | maximum output data rate |
| LPS35HW pressure | 0 | 75 Hz | maximum output data rate |
| AD7156 capacitance | 1 | ~50 Hz | conversion time |
| LSM303 magnetometer | 1 | 220 Hz | maximum output data rate |
| LSM303 accelerometer | 1 | 400 Hz | the rate you configure |

> **This is a scheduling problem, not a bandwidth problem**
>
> Add it up: the six together are a few tens of kilobytes per second against a video stream two hundred times larger. Bus utilisation is comfortable once the bus runs fast enough.
>
> What is hard is that the six periods are 240, 80, 20, 13.3, 4.5 and 2.5 ms and **none divides any other**. There is no common tick, so a scheduler cannot be a chain of dividers. Poll faster than a sensor produces data and you get the same value repeatedly, which looks exactly like real data.

#### What you build

- A hardware sequencer with a per-sensor period table, driving your own I²C master — the one you wrote by hand and then generated — once per bus.
- Fixed-size telemetry records carrying a **sensor id, a sequence number, an error flag from the I²C acknowledgment, a hardware timestamp and the payload**.
- A **frame marker** record emitted on every frame boundary, carrying the frame sequence number and a timestamp from the same counter.
- A live display showing every sensor value with its measured rate.

> **Use the common clock to line up frames and commands**
>
> For Part 2b, keep the frame sequence number with each centroid. Use the common FPGA counter or synchronized bench measurements to relate the input frame, applied motor command and first frame showing movement. Document the event each timestamp represents.

#### Acceptance

- All six rates within **0.5%** of target, measured over at least 30 seconds, **while** the camera delivers ≥ 350 fps.
- Zero acknowledgment errors, zero dropped records, and frame markers at the frame rate.
- A histogram of the interval between consecutive readings of one sensor: report the mean and the jitter.
- Set the temperature sensor to poll at 100 Hz and show what you get. Explain the result.
- Your bus runs faster than it did in the I²C lab. Using the rise time and capacitance you measured for each bus, state whether it is within specification, and if not, why it works anyway.

### 2b. Closed-loop tracking (50 points)

Track a bright target and rotate the arm to keep it centered along the axis the motor controls. Log target positions and motor commands on a common timeline.

> **Motor control at the bench**
>
> The **Shayang Ye IG220053X00085R** is a 6 V brushed DC gearmotor. Use one **Digilent Pmod DHB1** channel. Set direction on `DIR` and apply pulse-width modulation (PWM) to `EN`. Start with `EN` low. Bring it low before changing direction and when tracking stops or target updates go stale.
>
> Use the bench supply settings, current limit and travel range specified by the TA. Start near mid-travel, keep the arm clear of the mechanical stops, and end a command if the arm stops responding.
>
> [Shayang Ye motor datasheet](https://store.comet.bg/download-file.php?id=15999) · [Digilent Pmod DHB1 reference manual](https://digilent.com/reference/_media/pmod%3Apmod%3ApmodDHB1_rm.pdf)

#### Characterize the actuator (15 points)

- Apply short, repeatable PWM bursts at several settings in both directions. Record PWM frequency, duty cycle, burst duration, starting position and direction. Repeat each condition from a comparable starting position.
- After the arm settles, measure the image displacement of a fixed reference. Report the mean and standard deviation for each command and identify the smallest tested command that consistently produces detectable motion. Compare matched same-direction and reversal trials and quantify any additional delay or displacement difference.
- For a stationary angle reference, use the accelerometer after the arm settles if the rig is oriented so rotation changes the measured gravity components. If you report tracking error in degrees, calibrate degrees per pixel near the image center using several settled positions and report the calibration uncertainty.

#### Demonstrate and measure tracking (15 points)

- Use the signed target displacement from the image center to choose motor direction and drive. Show the target and center line on the live display. Explain how your detector handles background motion as the camera turns.
- Collect one stationary-target trial and two moving-target trials at different speeds. Use the same marked endpoints and path for both moving trials. Record the trial duration and the traversal time between marks.
- For each trial, report root-mean-square (RMS) error and the 95th percentile of absolute error in pixels along the controlled axis on frames with a valid detection. Report the fraction of evaluated frames without a valid detection, the delivered frame rate and the controller update rate. Verify representative detections from the recorded frames.

#### Measure loop latency (10 points)

- For repeated target changes, time the interval from the first frame showing the change to the first corresponding applied motor command. Then time the interval from that command to the first detectable camera motion. Use a fixed reference in view to identify camera motion.
- Report both delays, their sum and the spread across trials. State how you aligned the timestamps and report the motion detection threshold and timing resolution.

#### Explain the measured error (10 points)

Build an error budget in pixels using stationary centroid jitter, the spread across repeated actuator commands, observed reversal or low-command effects and measured latency. Estimate the lag contribution from latency times the target image speed with the camera held fixed for an equivalent traversal. Compare with the stationary and moving trials. Support any conclusions about backlash or stiction with your measurements.

### Demo & Submission

Upload all Verilog and Python for Part 2 to this assignment as separate files, before your demonstration.

#### What the TA Checks

| # | The TA does this | This must happen |
|---|---|---|
| **0** | **Opens this assignment in Canvas before starting** | **the code is submitted.** |
| 1 | Watches a 30-second run | all six sensor rates within 0.5%, camera ≥ 350 fps, zero errors, both at once |
| 2 | Asks what happens at 100 Hz on the temperature sensor | the repeated-value result, and why |
| 3 | Asks for the frame-marker rate | equal to the frame rate, on the same counter as the sensor timestamps |
| 4 | Checks the actuator measurements and asks for a repeat command | Displacement and repeatability in both directions, plus the command at which motion became reliably detectable. |
| 5 | Moves a bright target and checks the trial logs | The camera follows live. The logs show pixel error and detection losses for all three trials. |
| 6 | Checks the latency measurements | Identified frame, applied command and first motion events, with delay estimates and repeatability. |
| 7 | Asks what limits tracking | A measured error budget and an explanation supported by the stationary and moving trials. |
