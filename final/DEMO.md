# Final Project Part 1: demo, step by step

Everything runs from `U:\ece437\final\python` on the lab PC, with one script: `final_part1.py`.
Each command prints its numbers and saves JSON and PNG files in `U:\ece437\final\results\`.

The Python that runs it needs numpy and matplotlib. If `python` says `No module named 'numpy'` (the lab PC's
plain Python 3.15 has neither), use Anaconda's: `C:\ProgramData\Anaconda3\python.exe final_part1.py ...`, or
`pip install numpy matplotlib` once.

## The spec and where each part is met

| Spec (Part 1 handout) | Where | How |
|---|---|---|
| **1a** Differential buffers, input delay per lane, deserialiser | `hdl/CMV300_Lvds.v` | IBUFDS (LVDS_25, DIFF_TERM) → IDELAYE2 (VAR_LOAD, 32 taps × 78.125 ps, 200 MHz IDELAYCTRL) → ISERDESE2 6:1 DDR on BUFIO / BUFR ÷ 3; 4 data lanes, the control lane, the DDR clock |
| Word aligner on the training pattern, then hold it | `hdl/CMV300_Lvds.v` | Control lane: search the 12 bit offsets for the idle word 0x080, lock after 16 in a row; drops after 4 bad words. Data lanes: search for the training word (reg 61 = 0x055) on DVAL = 0 words, lock after 16 in a row, then **hold**: a locked data lane stays locked (misses are counted, `cam.lvds_diag()`); it re-aligns only on a realign or when the control lane unlocks (see "Found on the board") |
| Delay calibration to the eye **centre** | `final_part1.py eye` | Sweeps all 32 taps on every lane with the alignment frozen, counting per tap (a) words that are *exactly* the training word (a step 255 → 0 where the sample point crosses a bit edge) and (b) words that are *any rotation* of it (dips only on the jittery transition). Puts each lane at the centre of its eye, saves the taps to `build/lvds_taps.json`. `configure()` loads them every run |
| Same FIFO entry format as the parallel capture | `hdl/CMV300_LvdsCapture.v` | 48-bit entry = 4 × 12-bit lanes {Out4, Out3, Out2, Out1}, bit 48 = end of frame; DMA, ring and host code unchanged |
| ≥ 350 fps at 648 × 488 for ≥ 30 s | `final_part1.py rate` | 40 MHz CLK_IN, 480 Mbit/s per lane, free-run + stream mode, packed 12-bit |
| Drops counted; gaps, never damage | `final_part1.py rate` | A frame trailer (sequence number + start time, `wi04[6]`) sits in the frame's padding: gaps = drops. Ring drop counter, non-zero padding bytes, repeated sequence numbers, FIFO overflow, frames lost to an unlock, all reported |
| Eye width in taps and ps, centre, margins | `final_part1.py eye` | `results/eye_scan.png/.json` |
| Cross-port referee | `final_part1.py xport par / lvds / compare` | Same scene through both ports, Pearson r, plus the r of wrong layouts (row pairs swapped, halves swapped, Out2 ↔ Out3) |
| Pixel format justified from measured pipe bandwidth | `final_part1.py bandwidth` | Measured MB/s and a table of 16 / 12 / 10 / 8-bit needs at 350 fps |
| **1b** One sweep, ~15 steps, A/B pairs, dark pair, central 100 × 100 | `final_part1.py ptc`, `dark` | Finds saturation, then 15 exposures from the minimum (8.1 µs) to 1.1 × saturation, two consecutive frames each |
| Linearity, SNR, conversion gain, read noise (two routes), full well, DR, QE | `final_part1.py analyze` | `results/ptc_report.md` (one table), 4 plots, `ptc_report.json` |

## Found on the board (2026-12-07) and fixed

Three faults showed up only on the real sensor; each was measured, fixed and re-measured:

1. **Every LVDS frame lost its first 36 rows** (452 of 488; 244 → 208, 100 → 64: always 36). The parallel-vs-LVDS
   comparison located them: the LVDS frame matched parallel rows 36..487 (r = 0.998 at a 36-row shift). Cause: just
   before each frame the sensor sends 8 × 324 = 2592 words on the data lanes that are *not* the training pattern
   while the control word still reads idle (0x080) - measured with the new miss counter, every frame. The old
   aligner treated 4 misses as lost lock, unlocked all four data lanes, and the capture (which needs all lanes
   aligned) only started the frame once they had re-locked on the single training word between bursts: 18 bursts =
   36 rows. Rules that judged fewer words (outside FOT; only while idle) were tried on the board via `cfg[29:28]` and
   failed. Fix: a locked data lane holds its word boundary (it is fixed by the BUFR/ISERDES phase after a reset and
   cannot move while the clock runs). Now 488/244/100 rows exactly, 0 frames lost.
2. **CLK_IN fell back to 25 MHz whenever an acquisition started** (words/ms 40,000 at idle, ~35,600 while
   acquiring, under a sensor PLL set for the 32-50 MHz band). `acq_start()` rewrote WireIn 0x04 bits 15:0 without
   bit 2 (40 MHz select). Fixed in `python/cmv300.py`; now 40,000 words/ms while acquiring and 486 fps at 0.5 ms
   exposure (datasheet: 480 fps).
3. **The eye scan could not see a clean bit edge** (Out3 reported "no transition"): it counted any rotation of the
   training word as a pass, and past a clean edge the word is just the neighbouring rotation. It now also counts
   exact matches (`cfg[30]`), and every lane shows its edge.

LVDS bit file rebuilt 2026-12-07 with Vivado 2022.2 on the lab PC (`C:\fb`, short path: the FrontPanel IP's files
exceed Windows' 260-character limit under the user profile; the MIG's instantiation template is skipped, it is not
needed to build), timing met: WNS +0.208 ns, WHS +0.023 ns (`build/lvds/`). The previous LVDS bit file is kept as
`bitfile/SensorBoard_Top_lvds_old_36rows.bit.bak`. LVDS testbench on the new receiver: `RESULT: ALL PASS`.

Checked before the lab, in simulation: the LVDS testbench (`./build.sh --sim-lvds`, `sim/sim_lvds.log`: `RESULT: ALL PASS`, 103 checks: lock on the training pattern, tap load, realign, freeze, frame geometry, ring frames pixel-exact in lane order, free-run drops, lock at 480 Mbit/s with 40 MHz CLK_IN, stream frames); the parallel testbench (`./build.sh --sim`, `RESULT: ALL PASS`, 99 checks); and the frame trailer (`sim/tb_trailer.v`: entries, then trailer, then token, sequence numbers counting). Both bit files were built 2026-12-06 with Vivado 2024.1 on EWS Linux, timing met: parallel `bitfile/SensorBoard_Top.bit` (WNS +0.208 ns, WHS +0.010 ns, block RAM 87.5 of 105 tiles), LVDS `bitfile/SensorBoard_Top_lvds.bit` (WNS +0.208 ns, WHS +0.031 ns, block RAM 25.5 of 105: the LVDS build has no snapshot buffer); reports in `build/` and `build/lvds/`. The analysis was tested on synthetic frames with known K, read noise, full well and QE, and recovered all four within its error bars. Every command was run once against a simulated camera. Board results are in the steps below.

## Before the lab (once)

1. Check that `U:\ece437\final\bitfile\` holds `SensorBoard_Top.bit` (parallel) and `SensorBoard_Top_lvds.bit` (LVDS).
2. On the lab PC, in a terminal:
   ```
   cd U:\ece437\final\python
   python -c "import numpy, matplotlib"
   ```
   If that fails: `pip install numpy matplotlib`, or use `C:\ProgramData\Anaconda3\python.exe` in place of `python`.
3. Bring: a sheet of white paper, a desk lamp (white LED if possible), the lens cap, and a phone light-meter app (or a lux meter).
4. Plug the XEM7310 into a **USB 3.0** port. The script warns if it links at USB 2.0; at USB 2.0 nothing in 1a works.

## Part 1a (about 10 minutes)

### Step 1. Status: the link is up

```
python final_part1.py status
```

Expect: IDELAYCTRL ready, clock running, **words/ms = 40,000** (CLK_IN 40 MHz), all five lanes locked with 255/255 hits, and one **488** × 648 frame. It also prints the training misses the data lanes counted during that frame: **2592 per lane** (8 bursts × 324 words before every frame, control word 0x080) is normal for this sensor - it is the reason the lanes hold their lock (see "Found on the board").

Measured 2026-12-07: words/ms 39,984, all five lanes locked 255/255, 488 rows × 648 px, misses [2592, 2592, 2592, 2592].

If a lane says `hunting`: run step 2 (the eye scan) first. The bit file starts every lane at tap 10, which may sit on a transition.

### Step 2. Eye scan (TA check 3)

```
python final_part1.py eye
```

Takes about a minute. For each lane it prints a 32-character bar (`#` = open: exactly the training word in all 8 × 255 words; `~` = on a transition: bits scrambled; `.` = past a bit edge: the neighbouring rotation), the eye width in taps and ps, the tap chosen, and the margin each side. Show `results\eye_scan.png`.

- The alignment is frozen during the scan, so moving the tap past a bit edge turns the training word into its neighbouring rotation: the exact-word count steps from 255 to 0 there. That is the edge.
- At 480 Mbit/s one bit is 2083 ps = 26.7 taps; the 32-tap range (2.5 ns) is a little wider than one bit. On this board each lane's edge sits at tap 9-11 and the next edge one UI later (tap ~36-38) is past the end of the range, so one edge is measured and the other is placed one UI away: width = UI − transition width (at least 1 tap: a clean edge is only located to ±1 tap). The output says so.
- The operating point is the middle of that eye, not the first tap that works.

Measured 2026-12-07 (40 MHz CLK_IN):

| Lane | Edge (last failing tap) | Eye | Operating tap | Margins left / right |
|---|---|---|---|---|
| Out1 | 10 | 25.7 taps = 2005 ps | 23 | 12.0 / 12.7 taps = 938 / 990 ps |
| Out2 | 11 | 25.7 taps = 2005 ps | 24 | 12.0 / 12.7 taps = 938 / 990 ps |
| Out3 | 9 | 25.7 taps = 2005 ps | 22 | 12.0 / 12.7 taps = 938 / 990 ps |
| Out4 | 10 | 25.7 taps = 2005 ps | 23 | 12.0 / 12.7 taps = 938 / 990 ps |
| ctrl | 10 (2-tap transition) | 24.7 taps = 1927 ps | 23 | 12.0 / 11.7 taps = 938 / 911 ps |

The edges differ by up to 2 taps (156 ps) between lanes: the lane-to-lane skew of this board, which is why each lane has its own tap.

**What would use up the margin** (say this): temperature and supply drift move the sensor's output timing and the FPGA's input delay (the tap size stays fixed: IDELAYCTRL calibrates it to the 200 MHz reference). Another board has other trace skew between lanes (the datasheet allows up to 1050 ps), which is why every lane gets its own tap. A longer flex adds loss and inter-symbol interference, which closes the eye from both sides. Jitter on the sensor clock eats it too.

### Step 3. Bandwidth and the pixel format (TA check 2)

```
python final_part1.py bandwidth
```

About 10 s. It measures the USB pipe two ways (one frame per read; then many frames per read in stream mode) and prints the table.

**The argument:** one 648 × 488 frame is 316,224 pixels. At 350 fps:

| Format | Bytes/frame | MB/s at 350 fps |
|---|---|---|
| 16-bit words | 632,448 | 221.4 |
| **packed 12-bit (used)** | 474,336 | **166.0** |
| packed 10-bit | 395,280 | 138.3 |
| 8-bit | 316,224 | 110.7 |

Measured 2026-12-07 (final code, 40 MHz): one frame per read 475,136 bytes in 1.536 ms = **309.4 MB/s** (the bare link);
stream mode, 32 frames per read, **231.7 MB/s = 487.6 fps with 0 frames dropped**, i.e. every frame the sensor made
(the sensor set the pace, ~479 fps). Against the bare link:

| Format | 350 fps needs | of link | full sensor rate (479 fps) needs | of link | keeps 12 bits |
|---|---|---|---|---|---|
| 16-bit words | 221.4 MB/s | 72 % | 302.9 MB/s | **98 %** | yes |
| **packed 12-bit (used)** | 166.0 MB/s | 54 % | 227.2 MB/s | 73 % | **yes** |
| packed 10-bit | 138.3 MB/s | 45 % | 189.3 MB/s | 61 % | no |
| 8-bit | 110.7 MB/s | 36 % | 151.4 MB/s | 49 % | no |

**The argument:** packed 12-bit is the only format that keeps every bit the sensor's ADC produces *and* carries the
sensor's full rate with headroom (73 % of the link; demonstrated: 487.6 fps streamed, 0 drops). 16-bit words would
carry the same information in 33 % more bytes and need 98 % of the bare link at the full rate: no headroom for the
host or USB, so frames would drop. 10-bit and 8-bit fit more easily but throw away the low bits that 1b measures
(read noise is 4.2 DN). (Lab 10 measured ~2.1 ms per 474 kB frame on the same link, consistent.)

### Step 4. 30-second acquisition (TA check 1)

Point the camera at a bright scene (the exposure is only 2.3 ms).

```
python final_part1.py rate
```

Runs 30 s. Expect **about 415 fps** from the sensor (frame period = FOT 0.1 ms + 2.3 ms exposure, because the exposure is longer than the 1.98 ms readout), all delivered, and `RESULT: PASS`. Show `results\rate.png` (frames per second, cumulative drops).

Measured 2026-12-07: **12,672 frames of 648 × 488 in 30.01 s = 422.2 fps delivered** (200.6 MB/s), sensor frame period 2405 µs from the trailers (415.8 fps, every period identical); **0 sequence gaps, ring counted 0 dropped**; 0 non-zero padding bytes, 0 repeated sequence numbers, no FIFO overflow, 0 frames abandoned on lost lock, all lanes locked at the end. `RESULT: PASS`. (Delivered fps is frames over the PC's wall clock and includes a few frames already buffered when the timer starts, hence slightly above the sensor's 415.8.)

- **Drops** = gaps in the sequence numbers carried in each frame's trailer, and the ring's own counter. Both are printed.
- **Never damage:** every frame's 794 padding bytes after the trailer are checked for zero, no sequence number repeats, the pixel FIFO never overflowed, no frame lost to a lane unlock.
- If drops appear because the host can't keep up: `python final_part1.py rate --exp 2.6` (sensor ~370 fps). Anything up to about 2.75 ms keeps the sensor ≥ 350 fps.

### Step 5. Cross-port referee (TA check 4)

Point the camera at a **static scene with fine detail** (printed text or a checkerboard: a smooth scene can't tell a wrong layout from a right one). Don't touch the camera or the light between the two captures.

```
python final_part1.py xport par
python final_part1.py xport lvds
python final_part1.py xport compare
```

`par` loads the parallel bit file (25 MHz, 10-bit), `lvds` the LVDS one (40 MHz, 12-bit). Each averages 16 frames at the same exposure in ms (default 10 ms; change with `--exp`, same value both times). `compare` prints:

- **r for the image as decoded**: should be ≥ 0.99.
- r for the wrong layouts (row pairs swapped, left/right halves swapped, Out2 ↔ Out3, shifted one column): all should be clearly lower. This is the proof that the lane-to-pixel layout (datasheet Fig. 19: Out1/Out2 = even row, Out3/Out4 = odd row) is right.
- The fit LVDS ≈ g × parallel + offset: g ≈ 4 (12-bit vs 10-bit, ADC gain is a little different at 40 MHz).

Show `results\xport.png`.

Measured 2026-12-07: a page of printed text shown on a laptop screen at full brightness, 4 ms exposure (the longest
that does not clip the 12-bit LVDS image), 32 frames averaged per port. **r = 0.99964** as decoded; wrong layouts:
rows of each pair swapped 0.99184, shifted one column 0.99168, Out2 <-> Out3 0.70154, left/right halves swapped 0.39860.
Fit LVDS = 6.77 x parallel + 96 DN, residual RMS 22 DN. The slope is 6.77 rather than 4 (12-bit vs 10-bit) because the
ADC gain setting depends on the clock (`cmv300.py`: unity gain is about 51 below 30 MHz) and is not retuned at
40 MHz: the LVDS path has ~1.7x more DN per electron, which the photon-transfer curve measures directly as K.
(Two earlier tries on a room scene gave r = 0.41 and 0.90 because the scene moved between captures; the static
background alone matched at r = 0.97.)

## Part 1b (about 20 minutes)

### Step 6. Set up the white target

White paper, lit evenly by the lamp, filling the whole frame (or a diffuser over the lens). Slightly defocused is fine. **From here on don't move anything, don't change the light, don't touch the focus or aperture.** Turn off the room's flickering lights if you can.

Write down:

- **Illuminance on the paper** (lux): phone light-meter on the paper, facing the lamp. Note which app or meter.
- **Lens f-number**: nothing to read - the lens is a Marshall V-4406.3-2.0-IRC with a **fixed f/2.0** iris (`Sensor and lens.md`); `analyze` uses 2.0 by default.
- **The light source type** (white LED, fluorescent, incandescent): it sets the luminous-efficacy assumption.

**Or use a laptop screen as the target** (what we did if there is no lamp): a plain white full-screen image at
**100 % brightness** (many laptops dim by flickering the backlight below 100 %), auto-brightness, night light and the
screen timeout off, the screen **5-10 cm from the lens** so its pixel grid blurs into an even field. Measure with the
phone **flat against the screen**, sensor facing it, and run `analyze --target screen --lux N`: step 2 becomes
luminance = E / π (true for a Lambertian emitter; an LCD is brighter straight on, so ±25 % is assumed and stated).
For the cross-port check a screen showing small text or a checkerboard is a good static, detailed scene.

### Step 7. Exposure sweep

```
python final_part1.py ptc
```

About 1 minute. It first finds saturation (doubling the exposure, then a bisection), then takes 15 exposures from 8.1 µs to 1.1 × saturation, two consecutive frames at each. Each line shows the mean and the temporal noise of the central 100 × 100.

- "already near saturation": close the aperture one stop or dim the lamp, rerun.
- "no saturation up to 2000 ms": more light.
- To redo with a known saturation time: `python final_part1.py ptc --tsat 12.5`.

### Step 8. Dark frames

Put the lens cap on.

```
python final_part1.py dark
```

### Step 9. Analysis (TA checks 5–9)

```
python final_part1.py analyze --lux 450
```

(your lux reading; f/2.0 is the default). It doesn't need the board, so it can be rerun anywhere with the saved `.npz` files. Options for the QE assumptions, all with defaults: `--reflectance 0.80 --reflectance-unc 0.10 --transmission 0.90 --transmission-unc 0.05 --efficacy 300 --efficacy-unc 50 --wavelength 550 --wavelength-unc 30 --lux-unc 0.15 --fnum-unc 0.05 --meter "phone app"`.

Output: `results\ptc_report.md` (the table, every number, the QE chain), `ptc_report.json`, and four plots:

| TA check | Show | Point at |
|---|---|---|
| 5 | `ptc_linearity.png` | the fit, R², the × at the worst deviation (% of 4095 and the exposure) |
| 6 | `ptc_snr.png` | red dashed line = read/shot crossover; star = peak SNR in dB; slope ½ in the green region |
| 7 | `ptc_variance.png` | the straight shot-limited region (red circles = fit points): slope = 1/K, intercept = read noise² |
| — | `ptc_noise.png` | temporal noise and spatial spread on common axes |
| 9 | `ptc_report.md` | dynamic range (ratio and dB), QE ± uncertainty, the assumption table |

### Measured 2026-12-07 (Part 1b)

Setup: a white full-screen image on a laptop screen at 100 % brightness, 5-10 cm from the lens; **240 lx** with the
*Luxmeter* phone app lying flat against the screen; lens f/2.0 (fixed); dark pair with the lens covered.
Commands: `python final_part1.py ptc`, `python final_part1.py dark`,
`python final_part1.py analyze --target screen --lux 240 --lux-unc 0.25 --meter Luxmeter_phone_app`.
Saturation of the central region at 4.29 ms; 15 exposures from 8.1 µs to 4.72 ms.

| Quantity | Measured | Datasheet |
|---|---|---|
| Linearity | R² = 0.99941; worst deviation 1.31 % of full scale at 3.43 ms | |
| Peak SNR | 103 = 40.2 dB at 2.58 ms (signal 2533 DN; shot limit √(S·K) = 104) | |
| Read/shot crossover | 121 DN | |
| Shot-limited SNR slope | 0.54 | 0.5 |
| Conversion gain K | **4.23 ± 0.16 e⁻/DN** | 5.0 e⁻/DN |
| Read noise | fit intercept 5.34 ± 1.28 DN = 22.6 e⁻; dark frames 4.23 DN = 17.9 e⁻ (0.9 σ apart: agree) | 20 e⁻ |
| Full well | 2735 ± 203 DN = 11,600 ± 860 e⁻ (variance leaves the line between 2533 and 2938 DN) | 20,000 e⁻ |
| Dynamic range | 512:1 = 54.2 dB (dark-frame read noise: 646:1 = 56.2 dB) | 60 dB |
| QE, white target | 65 ± 27 % (meter and screen-emission assumptions dominate) | > 50 % |

Everything in `results/ptc_report.md` / `.json` and the four `ptc_*.png`; the frames in `ptc_sweep.npz`, `ptc_dark.npz`.

**Flicker correction (say this if asked why the noise column has two values).** A screen refreshes at 60 Hz and the
exposures are 0.008-4.7 ms, so frames A and B catch different parts of the refresh: B differed from A by up to 10 %
in brightness, and an LCD redraws top to bottom, so the change is not even uniform. A brightness change between the
frames multiplies the scene's own gradient (vignetting, 24-137 DN across the region) and shows up in A − B as if it
were pixel noise. The analysis subtracts a fitted quadratic surface from A − B before taking std/√2: that removes 6
of 10,000 degrees of freedom, so real per-pixel noise survives (dark frames, which have no light to flicker: 4.23 DN
before and after). With it the photon-transfer points sit on the line (scatter 41 → 14 DN²) and the two read-noise
routes agree; without it (`--no-detrend`) the intercept says 7.4 DN against 4.2 DN from the dark frames.

**Why the numbers differ from the datasheet.** K = 4.23 rather than 5.0 e⁻/DN: about 18 % more gain at 40 MHz (the
ADC gain depends on the clock and is not retuned; the cross-port slope says the same). Full well 11.6 ke⁻ rather than
20 ke⁻: the variance leaves the shot-noise line at ~2700 DN while the mean still rises almost linearly to the ADC clip
at 4095, so the response compresses well before the ADC clips; with the higher gain the ADC itself would clip at
about 4095 − 158 = 3937 DN × 4.23 = 16.7 ke⁻ in any case. The dynamic range is low by 4-6 dB and the full-well term is
responsible: the read noise (18-23 e⁻) matches the datasheet's 20 e⁻.

## Talking points

**Check 7 (conversion gain).** Shot noise is Poisson: variance in electrons = mean in electrons. In DN: σ² = S/K + σ_read², so the line's slope is 1/K and its intercept is the read noise squared. The fit uses 5–70% of full well, where shot noise dominates and nothing clips. Datasheet: 0.2 LSB/e⁻ in 12-bit mode at the recommended gain (K = 5 e⁻/DN).

**Check 8 (why A − B).** Say it in your own words; the argument is this. Every pixel has its own fixed offset and its own gain (fixed-pattern noise). It's the same in every frame. The spread across the 100 × 100 region of one frame mixes those fixed differences with the random noise, and the gain part grows with signal. That bends the variance curve upward and gives a wrong K with no visible sign. Frames A and B carry the same fixed pattern, so A − B cancels it exactly and leaves only what changed: two independent draws of temporal noise. Their variance adds, so var(A − B) = 2σ², hence the ÷ 2 (or std ÷ √2). `ptc_noise.png` shows it: the spatial spread stays above the temporal noise and grows faster with signal. Averaging many frames reduces only the temporal noise; the fixed pattern stays.

**Full well.** Where the variance leaves the line at the top (the well or the ADC starts clipping, so the noise collapses). The report gives the last point on the line and the first point below it, and full well = halfway ± half the gap. It also says whether the plateau is at 4095 (the ADC clips first) or below it (the pixel limits).

**Read noise, two routes.** Intercept of the fit, and std(dark A − dark B)/√2. The report says whether they agree within 15%. The dark-frame value is usually the more precise one, because the intercept is an extrapolation.

**Check 9 (DR and QE).** DR = full well ÷ read noise, both in electrons, given as a ratio and in dB. Datasheet: 60 dB (20 ke⁻ full well, 20 e⁻ RMS dark noise). QE is an order-of-magnitude estimate: eight steps, each assumption with its uncertainty in the table. The script names the one that matters most, usually the luminous efficacy (lm/W for a white LED is somewhere around 250–350) or the meter. How to tighten it: measure the source's spectrum, or calibrate with a narrow-band (e.g. green LED + filter) source and a calibrated power meter. Compare honestly against the datasheet: QE > 50% with the microlenses (CMV300.pdf §2.1), and its spectral QE graph. A white-light estimate averages over the spectrum, so expect it below the peak.

## If something goes wrong

| Symptom | Do |
|---|---|
| `bit file not found` | bit files go in `U:\ece437\final\bitfile\` |
| `ConfigureFPGA failed` / `OpenBySerial failed` | close any other program holding the board (FrontPanel GUI, another Python) |
| A lane won't lock | `python final_part1.py eye` (it re-centres every lane), then `status` |
| `LVDS lanes did not lock` right after loading | check the 40 MHz sensor board variant; `python cmv300.py --lvds --clk40 lvds scan` shows the raw scan |
| `rate` drops many frames | USB 2.0 link (see the warning), or the PC is busy; raise `--exp` toward 2.7 |
| `xport` r ≈ 0.5 or negative | the layout check: see which "wrong layout" gives the highest r: that's the actual layout |
| `ptc` mean doesn't rise | lens cap still on, or the lamp is off |

## Files for the Part 1 upload

Verilog: `hdl/CMV300_Lvds.v`, `hdl/CMV300_LvdsCapture.v`, `hdl/CMV300_Subsystem.v` (changed), `constraints/lvds/cmv300_lvds.xdc`. Python: `python/final_part1.py`, `python/cmv300.py` (changed), `python/sensor_board.py` (changed: reusable read buffer), `python/diag_rows.py` (the row-loss diagnostic). Plots and data: everything in `results/` (`eye_scan.*`, `bandwidth.json`, `rate.*`, `xport.*`, `ptc_*`).
