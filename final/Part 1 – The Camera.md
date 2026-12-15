# Part 1 – The Camera

**Due** Dec 8 by 5pm · **Points** 85 · **Submitting** a file upload

## Final Project, Part 1: The Camera

Two halves. First make the camera fast, then find out what it actually is. **85 points.** Code, data and plots are uploaded on the Milestone 1 date; the live demonstration is on exam day. See the schedule on the project brief.

> **Upload your code before you demonstrate.**
>
> Everything for Part 1 goes to **this assignment** by the Milestone 1 deadline on the project brief. A demonstration with no code submitted scores zero for Part 1.

### 1a. The fast link (40 points)

Build the LVDS receiver and deliver full-resolution frames at 40 MHz CLK_IN.

#### What you build

- Differential input buffers, an input delay on each lane, and a deserialiser. The primitives are given; the configuration and the logic around them are yours.
- A **word aligner**. The serial stream has no framing of its own, so you must find the word boundary using the sensor's training pattern, then hold it.
- A delay calibration that finds the centre of the data eye rather than an edge of it.
- A front end that emits **exactly the same FIFO entry format** as your parallel capture module, so nothing downstream changes.

> **The alignment problem, stated plainly**
>
> The sensor sends bits. It does not send bit boundaries and it does not send word boundaries. Your receiver samples somewhere in the stream and has no idea where a word starts, and there are as many candidate positions as there are bits in a word.
>
> The sensor will send a known training word if you ask it to. Finding the one rotation that turns that stream into the expected constant is the whole of alignment, and it is a known-answer test by construction.

#### The eye scan

Sweep the input delay across its range and record, at each tap, whether the training pattern decodes correctly. The width of the passing region is your **eye**.

- Convert taps to picoseconds and report the eye width in both.
- Place your operating point at the **centre** of the eye, not at the first tap that works.
- Report the margin you have on each side, and say what would consume it: temperature, a different board, a longer flex.

#### Acceptance

| Check | Target |
|---|---|
| Delivered frame rate, 648 × 488 | **≥ 350 fps** sustained for at least 30 seconds |
| Drops | counted and reported; sequence numbers show gaps, never damage |
| Eye width | measured in taps and in ps, with the operating point at its centre |
| Cross-port referee | capture the *same static scene* through the parallel port and through LVDS, and report the correlation between the two images |
| Pixel format | state which you used and justify it from your measured pipe bandwidth |

> **The cross-port check is the strongest evidence you will produce all semester**
>
> The parallel port and the LVDS port read the same silicon through completely different electronics. If both produce the same image of the same scene, the odds that both are wrong in the same way are negligible.
>
> A correlation near 1 says your receiver is right. A correlation that is high but not near 1, or that changes when you swap row pairs or halves, tells you exactly which layout assumption is wrong. Report the number.

### 1b. What the sensor actually is (45 points)

Nothing in this course has yet asked what a pixel value *means*. This section does, and it is written to be done from this page alone.

> **One dataset produces every number below**
>
> You will take **one exposure sweep**, look at **one 100 × 100 pixel region** in the centre of the frame, and from that single set of measurements extract linearity, signal-to-noise ratio, conversion gain, dynamic range and an estimate of quantum efficiency.
>
> Set it up once, run it once, and spend your time on the analysis rather than on repeated benchwork.

#### The measurement

1. Point the camera at a **uniformly illuminated white target** — a sheet of white paper lit evenly, or a diffuser over the lens. Do not move it, do not change the lighting, and do not touch the focus for the rest of this section.
2. Measure the **illuminance on the target**, in lux. A phone light meter is acceptable; record which you used.
3. Sweep the exposure in about **15 steps**, from the shortest the sensor allows up to and slightly beyond saturation.
4. At each exposure, capture **two consecutive frames**, A and B.
5. Also capture two frames with the lens capped, at the shortest exposure. These are your **dark frames**.

In the central 100 × 100 region of each pair, compute three numbers:

| Quantity | How | What it contains |
|---|---|---|
| **Mean signal**, DN | mean of the ROI in (A + B) / 2 | the signal |
| **Temporal noise**, DN | std(A − B) / √2 | read noise and shot noise only |
| **Spatial spread**, DN | std of the ROI in (A + B) / 2 | the above *plus* the fixed pattern |

> **Use the difference of two frames for the noise, not one frame**
>
> A single frame's spread includes the **fixed pattern** — the permanent pixel-to-pixel differences baked into the silicon. That is a bias, not noise: it is identical in every frame, it does not average away, and it is not what you are trying to measure here.
>
> Subtracting two frames cancels it exactly and leaves twice the temporal variance. Getting this wrong does not produce an obviously bad plot. It produces a conversion gain that is wrong by a factor you cannot see.

#### 1. Linearity of the pixel response

- Plot **mean DN** against exposure time, with error bars from the temporal noise.
- Fit a straight line over the region below saturation, and report the **R²**.
- Report the maximum deviation from that line, as a percentage of full scale, and the exposure at which it occurs.
- On the same axes plot the **spatial spread** against exposure. State how it behaves differently from the temporal noise, and why.

#### 2. SNR as a function of exposure

- Plot **SNR = mean / temporal noise** against mean signal, on log axes.
- Mark the region where read noise dominates and the region where shot noise does, and give the signal level at which they cross.
- Report the **peak SNR**, as a ratio and in dB, and the exposure at which it occurs.
- The shot-limited part of the curve has a characteristic slope. State what it is and why.

#### 3. Conversion gain

Plot **temporal variance (DN²) against mean signal (DN)**. Over the shot-limited region this is a straight line.

| From the fit | You get |
|---|---|
| **slope** | conversion gain *K*, in electrons per DN. Slope = 1 / *K*. |
| **intercept** at zero signal | read noise squared, in DN². Take the square root and multiply by *K* for electrons. |
| **where it departs** at the top | the onset of saturation, which gives you full well in DN and then in electrons |

Cross-check your read noise against the dark frames: std(dark A − dark B) / √2, times *K*. Report both and say whether they agree.

#### 4. Dynamic range

**Dynamic range = full well ÷ read noise**, both in electrons. Report it as a ratio and in dB (20 log<sub>10</sub> of the ratio).

Compare with the datasheet. If your figure is lower, name which of the two terms is responsible and what in your setup could have caused it.

#### 5. Quantum efficiency for a white target

You now know how many **electrons** a pixel collected. To get quantum efficiency you also need how many **photons** arrived, and that is a photometry calculation with assumptions you must state.

| Step | From |
|---|---|
| 1. Illuminance on the target, lux | your measurement |
| 2. Target luminance = illuminance × reflectance / π, cd/m² | assume a reflectance for white paper and state it |
| 3. Image-plane illuminance = π × luminance × transmission / (4 × f-number²), lux | your lens f-number; assume a transmission and state it |
| 4. Irradiance = image-plane illuminance / luminous efficacy, W/m² | assume an efficacy for your white source and state it |
| 5. Photon energy = hc / λ, J | assume an effective wavelength and state it |
| 6. Photons per pixel per second = irradiance × pixel area / photon energy | the pixel pitch is in the datasheet |
| 7. Electrons per pixel = (mean DN − dark DN) × K | **this is where your conversion gain enters** |
| 8. **QE = electrons / photons** | at one exposure well inside the linear region |

> **This is an order-of-magnitude estimate and it is graded as one**
>
> Six of those eight steps carry an assumption. The marks are for the **chain being right**, every assumption being **stated with an uncertainty**, and the final number being **compared honestly** against the datasheet.
>
> Note where the conversion gain enters. Without it you have DN, and DN is a number the camera made up. Only *K* turns it into electrons, and only electrons can be compared with photons. That is what a photon transfer curve is *for*.

### Demo & Submission

Upload all Verilog and Python for Part 1 to this assignment as separate files, along with your plots and the data behind them, by the **Milestone 1** deadline on the project brief. Late work costs 10% per every 5 hours.

#### What the TA Checks

| # | The TA does this | This must happen |
|---|---|---|
| **0** | **Opens this assignment in Canvas before starting** | **the code is submitted.** |
| 1 | Watches a 30-second acquisition | ≥ 350 fps at 648 × 488, with the drop count reported |
| 2 | Asks which pixel format and why | a format, and the bandwidth arithmetic that forced it |
| 3 | Looks at the eye scan | width in taps and ps, operating point at the centre, margins stated |
| 4 | Looks at the cross-port comparison | a correlation number between the LVDS and parallel images of one scene |
| 5 | Looks at the linearity plot | mean DN against exposure with a fit, R² and the worst deviation stated |
| 6 | Looks at the SNR curve | the read-to-shot crossover marked, peak SNR in dB |
| 7 | Looks at the variance-against-signal plot | a straight shot-limited region, with conversion gain and read noise off the fit |
| 8 | Asks why the noise came from a difference of two frames | the fixed-pattern argument, in the student's own words |
| 9 | Asks for dynamic range and QE | both, with units, and every assumption in the QE chain named |

Check 8 is the one that separates a student who ran a procedure from one who knows why it is the procedure.
