# Report

**Due** Dec 15 by 11:59pm · **Points** 40 · **Submitting** a file upload · **Available** after Nov 16 at 2pm

## Final Project: Report

**Individual.** You and your partner share a bench and will report the same measured numbers. The analysis, the explanations and the writing must be your own. **40 points.**

**Five pages**, excluding figures, tables and code. Append your Verilog and Python at the end; the code does not count toward the limit.

**Due by midnight on the day of the final exam**, the date on the project brief. Late reports cost 10% per every 5 hours, the same as the milestones.

> **What this report is for**
>
> Not to describe what you built. The demonstration already showed that. This report answers three questions with numbers: **what is your camera**, **how accurate is your tracker**, and **what is stopping it from being better**.
>
> Marks follow evidence. A claim with a measurement behind it is worth more than a correct claim without one.

### 1. What your camera is (10 points)

All of this comes from the single exposure sweep and the 100 × 100 central region. One table, four plots, then the analysis.

| Report | With |
|---|---|
| Linearity: R² of the fit, and worst deviation as a % of full scale | the exposure at which the worst deviation occurs |
| Peak SNR, as a ratio and in dB | the signal level at which it occurs |
| Conversion gain, e-/DN | how it came off the variance-against-signal fit |
| Read noise, in DN and in electrons | both routes: the fit intercept and the dark frames, and whether they agree |
| Full well, in electrons | and how you decided where saturation began |
| Dynamic range, as a ratio and in dB | full well over read noise |
| Quantum efficiency for a white target, as a % | every assumption in the chain, each with an uncertainty |

a. Include four plots: mean against exposure with the fit; SNR against signal with the read-to-shot crossover marked; temporal variance against signal with the fit; and temporal noise and spatial spread against exposure on common axes.

b. Compare every quantity against the datasheet. Where you disagree, say by how much and propose why. A disagreement you can explain is worth more than an agreement you cannot.

c. Your temporal noise and your spatial spread behave differently as exposure rises. Describe the difference, say what physically causes it, and state which of the two would be reduced by averaging many frames.

d. You measured the noise from the difference of two frames. Explain what a single frame's spread would have given you instead, and estimate the error that would have introduced into your conversion gain.

e. The quantum efficiency chain has eight steps and six assumptions. Identify the single assumption your estimate is most sensitive to, and say how you would tighten it.

### 2. The pipeline, stage by stage (8 points)

a. Give the data rate at each stage from photons to numpy array: sensor output, FIFO, memory ring, USB link, host. State the ceiling of each and which one binds.

b. Report the frame rate you achieved, the drops, and the pixel format you chose. Show the bandwidth arithmetic that forced that format.

c. Report the eye width in taps and picoseconds and where you placed the operating point. State the margin and what would consume it.

d. Report the cross-port correlation between your LVDS and parallel images of the same scene. Say what a value near one rules out that no single-port test could.

### 3. Tracking performance and error budget (10 points)

Use the measurements collected for [Part 2 – The System](https://canvas.illinois.edu/courses/74846/assignments/1763231). Present the actuator measurements, three tracking trials and latency measurements specified there, and use them to explain the tracking performance.

a. Summarize the actuator characterization. Record PWM frequency, duty cycle, burst duration, starting position and direction. For repeated commands from comparable starting positions, give the mean and standard deviation of the fixed reference's image displacement after the arm settles. Identify the smallest tested command that consistently produced detectable motion. Compare matched same-direction and reversal trials and quantify any additional delay or displacement difference. If reporting tracking error in degrees as well as pixels, give the degrees-per-pixel calibration near the image center and its uncertainty. Use accelerometer angle measurements after the arm settles, with the rig oriented so rotation changes the measured gravity components.

b. Present one stationary-target trial and two moving-target trials at different speeds along the same marked path, as specified in Part 2. For each trial, plot signed target displacement from the image center along the controlled axis against time. Report root-mean-square (RMS) error and the 95th percentile of absolute error in pixels on frames with a valid detection. Report the fraction of evaluated frames without a valid detection, the trial duration, traversal time between marks, delivered frame rate and controller update rate. Verify representative detections from the recorded frames.

c. Report the same two latency intervals measured in Part 2. First, time from the first frame showing a target change to the first corresponding applied motor command. Second, time from that command to the first detectable camera motion, identified using a fixed reference in view. Give both delays, their sum and the spread across repeated target changes. State how you aligned timestamps and report the motion detection threshold and timing resolution.

d. Build an error budget in pixels using stationary centroid jitter, the spread across repeated actuator commands, observed reversal or low-command effects and measured latency. Estimate the lag contribution from latency times the target image speed measured with the camera held fixed for an equivalent traversal. Compare the size of these terms with the stationary and moving trial errors. Support conclusions about backlash or stiction with your measurements and explain what limits tracking on your rig.

> **What did the frame rate buy?**
>
> Compare the measured frame interval, controller update interval and motor response time. Use the tracking trials and error budget to explain where increasing the frame rate could improve tracking and which measured term would set the remaining limit.

### 4. The system on one clock (6 points)

a. Report all six sensor rates measured simultaneously with the video, with the deviation from target, and the interval jitter for one sensor.

b. Report what polling the temperature sensor at 100 Hz produced, and explain it in terms of what sets that sensor's rate.

c. Explain how you aligned sensor readings, frame events and applied motor commands on a common timeline. State which event each timestamp represents and how that timing supports the latency measurements in Part 2.

d. State whether your I²C buses met the timing specification at the speed you ran them. Use your own rise time and capacitance measurements. If they did not, explain why the buses worked anyway and what would break that.

### 5. What limits it (6 points)

a. Identify the dominant limitation in the tracking trials and use your measured error budget and a comparison between trials to support the conclusion.

b. Name the single thing that limits your frame rate, with the same standard of proof.

c. You have measured three kinds of imperfection this semester: random noise, interference, and bias. Give one example of each from this project, and say what you did about each.

d. Propose the one change that would most improve tracking accuracy, and estimate the improvement from your own error budget rather than from intuition.

### Submission

Upload one PDF, `final_report.pdf`. Five pages of text, plus figures, tables and the appended code.

The working prototype is demonstrated once, during the final exam period, covering both parts.

> **If something did not work, report it properly**
>
> The last step that worked, the step that did not, what you measured, and what you concluded. A well-characterised failure, with the evidence that narrowed it down, earns most of the marks for that section.
>
> A claim that something worked, without a measurement behind it, earns none.
