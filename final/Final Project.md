# Final Project

**Due** No Due Date · **Points** 0 · **Submitting** a file upload · **Available** after Nov 16 at 2pm

## Final Project: Real-Time Tracking, and the Instrument That Does It

You have spent the semester building the pieces. This project puts every one of them into a single system that has to work in real time, and then asks you to characterise it well enough to say what limits it.

The tracking task is close to the one previous classes were given. Everything around it is not. You will be graded far less on getting a centroid algorithm running, which is now a small piece of work, and far more on **measuring what you built**: the sensor's conversion gain and read noise, the timing of every stage in the loop, and an error budget in which each term is a number you took off your own bench.

> **Three claims you will have to defend with data**
>
> That your camera delivers what you say it delivers, that your tracker is as accurate as you say it is, and that you know which single thing is stopping it from being better.
>
> None of those is a coding problem. All three are measurement problems, and they are where the marks are.

### Schedule

This project runs for about a month, with the Thanksgiving break in the middle. **Nothing is due during the break, and nothing is due in the first days after it.** Plan around that rather than assuming you will work through it.

| | Item | Points | Date |
|---|---|---|---|
| **Assigned** | The project is released | | **November 16** |
| | *Thanksgiving break — nothing due, nothing expected* | | *November 23* |
| **Milestone 1** | **Part 1 – The Camera**: code, data and plots uploaded | 85 | **Dec. 8 and 9** |
| **Milestone 2** | **Part 2 – The System**: code uploaded | 75 | **Tuesday, December 15**, before the demonstration |
| **Demonstration** | Both parts, live, in one session | | **Tuesday, December 15, 2026**<br>1:30–4:30 p.m. Central time |
| **Report** | One PDF | 40 | **Tuesday, December 15**, by midnight |

**Total: 200 points.** There is **one live demonstration**, during the final exam period, covering both parts.

**Late work costs 10% per every 5 hours**, and applies the same way to Milestone 1, Milestone 2 and the report.

> **Why Milestone 1 has its own deadline**
>
> The camera has to work before anything else can be measured, and the tracking loop cannot be built against a camera that is not delivering frames. A Part 1 that slips takes Part 2 down with it.
>
> So Part 1 is uploaded and graded on its own date, roughly a week before the exam. The live demonstration of everything still happens once, on exam day.

### The Headline Specifications

| Requirement | Target |
|---|---|
| Frame rate, full 648 × 488 resolution, delivered to the host | **≥ 350 fps**, with drops counted |
| Sensor clock | LVDS, **40 MHz** CLK_IN |
| All six I²C sensors | at their individual maximum rates, **simultaneously** with the video |
| Common timebase | every sensor reading and every frame hardware-timestamped on one clock |
| Tracking | closed loop, camera physically rotates to follow the target |
| Tracking accuracy | target displacement from the image center along the controlled axis, in pixels, with target losses reported |

> **350 fps is not a round number chosen for comfort**
>
> Work out the data rate at 648 × 488 and 350 fps before you start. Compare it with the sustained pipe bandwidth you measured. You will find that the obvious pixel format does not fit, and that a different one does.
>
> The requirement is set exactly where a design decision has to be made rather than assumed.

### What Is Given

| Piece | Status |
|---|---|
| The DDR3 ring, both DMAs, the pixel FIFO and the BTPipe endpoint | given, working, unchanged from Lab 10 |
| MIG and the SelectIO / ISERDES primitives | given, pre-generated. You configure them; you do not write them. |
| The sensor sequencer skeleton and the telemetry FIFO | given — the scheduler table is yours to fill |
| Your own modules from Labs 9 and 10 | yours. Reference versions are provided if you need them. |
| The LVDS receiver | **you build it** — alignment, delay calibration, deserialisation |
| The tracking loop | **you build it** — all of it |

There is no lab behind the LVDS receiver. You have the datasheet, the primitives, the parallel port as a reference implementation of the same sensor, and everything you learned about link training from measuring rise times and bus capacitance. That is deliberate: this is the point in the course where you are handed a subsystem you have not been walked through.

### The Tracking Rig

The camera rides on a rotating arm driven by a **Shayang Ye IG220053X00085R**, a 6 V brushed DC gearmotor with approximately 53:1 reduction. Use one channel of the **Digilent Pmod DHB1**. Set direction on `DIR` and apply pulse-width modulation (PWM) to `EN`. Set `EN` low before changing direction and when tracking stops or target updates go stale. Use the supply settings, current limit and travel range specified by the TA. Conduct tests within that range and keep the arm clear of the mechanical stops.

Use the camera image for feedback during tracking. For stationary angle measurements, use the accelerometer after the arm settles, with the rig oriented so rotation changes the measured gravity components. If you report degrees as well as pixels, measure the degrees-per-pixel scale near the image center and give its uncertainty.

[Shayang Ye motor datasheet](https://store.comet.bg/download-file.php?id=15999) · [Digilent Pmod DHB1 reference manual](https://digilent.com/reference/_media/pmod%3Apmod%3ApmodDHB1_rm.pdf)

### Part 2b. Closed-loop tracking (50 points)

1. **Characterize the actuator (15 points).** Apply repeatable PWM bursts at several settings in both directions. Record the duty cycle and burst duration. Measure displacement after the arm settles, using the image shift of a fixed reference. Report the spread across repetitions and the smallest command that reliably produces detectable motion. Compare matched same-direction and reversal trials.
2. **Demonstrate and measure tracking (15 points).** Rotate the camera to center a bright target. Use one stationary-target trial and two moving trials at different speeds along the same path. On the controlled axis, report root-mean-square (RMS) error and the 95th percentile of absolute error in pixels for valid detections. Also report the fraction of evaluated frames in which the target was lost.
3. **Measure latency (10 points).** Time the interval from the first frame showing a target change to the applied motor command, then from that command to the first detectable camera motion. Use aligned timestamps and a fixed reference in the image to identify camera motion.
4. **Explain the measured error (10 points).** Compare centroid jitter, motor response variability, reversal or low-command effects, and latency. Estimate the lag in pixels from the measured latency and the target image speed with the camera held fixed. Support any conclusions about backlash or stiction with your observations.

In the individual report, include the tracking errors and target losses from all three trials, the latency measurements and the error budget. Compare the delivered frame rate, controller update rate and motor response time to explain what limits tracking on your rig.

### What You Upload

| Assignment | What goes there | When |
|---|---|---|
| **Final – Part 1** | all Verilog and Python for the camera, as separate files | before the demonstration |
| **Final – Part 2** | all Verilog and Python for the system and the tracker | before your final demonstration |
| **Final – Report** | `final_report.pdf` | midnight, exam day |

> **Code is uploaded before each demonstration, not after.**
>
> The same rule as every lab this semester. A demonstration with no code submitted scores zero for that part, whatever the bench did.

### Next

**Part 1** is the camera: the fast link, and the characterisation nobody has asked you for until now. **Part 2** is the system and the tracking loop. The **Report** is where you say what limits it.
