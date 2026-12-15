# Part 1b: what the sensor is

Central 100 x 100 region (rows 194..293, columns 274..373 (100 x 100, centre)), 12-bit, LVDS at 40 MHz CLK_IN. One exposure sweep, two frames per step.

| Exposure (ms) | Mean (DN) | Signal (DN) | Temporal noise (DN) | (raw std(A-B)/√2) | B vs A brightness | Spatial spread (DN) | SNR |
|---|---|---|---|---|---|---|---|
| 0.0081 | 205.1 | 47.0 | 5.58 | 8.29 | +9.99 % | 24.11 | 8.4 |
| 0.1300 | 327.1 | 169.0 | 7.93 | 14.11 | +1.24 % | 23.87 | 21.3 |
| 0.3006 | 498.5 | 340.4 | 10.25 | 12.32 | -2.17 % | 26.48 | 33.2 |
| 0.5119 | 709.8 | 551.7 | 12.30 | 13.08 | +4.45 % | 34.14 | 44.8 |
| 0.8613 | 1063.7 | 905.5 | 16.12 | 16.14 | +3.27 % | 44.35 | 56.2 |
| 1.2837 | 1465.0 | 1306.9 | 17.84 | 18.14 | -1.18 % | 64.14 | 73.2 |
| 1.7144 | 1909.7 | 1751.6 | 21.39 | 23.09 | +1.20 % | 89.10 | 81.9 |
| 2.1450 | 2303.1 | 2145.0 | 23.48 | 23.83 | +1.41 % | 89.64 | 91.3 |
| 2.5756 | 2690.9 | 2532.7 | 24.67 | 25.14 | +0.09 % | 109.17 | 102.7 |
| 3.0062 | 3096.0 | 2937.8 | 24.50 | 25.69 | +0.56 % | 122.52 | 119.9 |
| 3.4287 | 3447.1 | 3289.0 | 24.93 | 25.08 | -0.74 % | 134.96 | 131.9 |
| 3.7781 | 3725.5 | 3567.3 | 25.78 | 26.65 | +0.14 % | 137.33 | 138.4 |
| 4.0300 | 3894.9 | 3736.8 | 28.14 | 28.89 | -0.17 % | 123.66 | 132.8 |
| 4.2900 | 4013.6 | 3855.4 | 22.34 | 23.29 | +0.29 % | 98.09 | 172.6 |
| 4.7206 | 4091.0 | 3932.9 | 7.84 | 7.93 | -0.01 % | 18.48 | 501.5 |

Temporal noise: std(A - B - fitted quadratic surface) / sqrt 2: a slow brightness change between A and B (source flicker) removed. Raw values in brackets. Dark frames: 4.23 DN corrected, 4.23 DN raw (no light, no flicker: the correction leaves real pixel noise alone).

| Quantity | Measured | Datasheet |
|---|---|---|
| Linearity R² | 0.999413 | |
| Worst deviation | 1.308 % of full scale (4095 DN) at 3.43 ms | |
| Peak SNR | 103 = 40.2 dB at 2.58 ms (signal 2533 DN; shot limit √(S·K) = 104) | |
| Read/shot crossover | 121 DN | |
| Shot-limited SNR slope (log-log) | 0.54 | 0.5 |
| Conversion gain K | 4.23 ± 0.16 e⁻/DN (0.236 DN/e⁻) | 5.0 e⁻/DN (0.2 LSB/e⁻) |
| Read noise, fit intercept | 5.34 ± 1.28 DN = 22.6 e⁻ | 20 e⁻ |
| Read noise, dark frames | 4.23 DN = 17.9 e⁻ | 20 e⁻ |
| Full well | 2735 ± 203 DN = 11576 ± 857 e⁻ | 20000 e⁻ |
| Dynamic range | 512 : 1 = 54.2 dB (with the dark-frame read noise: 646 : 1 = 56.2 dB) | 60 dB |
| QE (white target) | 65 ± 27 % | > 50 % with microlenses (§2.1) |

Read noise used for the dynamic range: fit intercept.

Full well: variance leaves the shot-noise line between 2533 DN (2.58 ms, on the line) and 2938 DN (3.01 ms, 17 % below it). Saturated plateau 4091 DN: ADC full scale (4095): the converter clips before the well fills.

Read noise, two routes: 5.34 ± 1.28 DN (fit intercept, an extrapolation to zero signal) vs 4.23 DN (dark frames, measured directly): they differ by 26 % = 0.9 standard deviations of the intercept, so they agree within the fit's uncertainty.

Peak SNR is taken over the points still on the photon-transfer line. Past the onset of saturation mean / noise keeps rising (502 at 4.72 ms) only because the response compresses and the noise shrinks, not because the pixel improves.

## QE chain

| Step | Value | Assumption (relative uncertainty) |
|---|---|---|
| 1. Illuminance at the screen | 240 lx | meter flat against the white screen, Luxmeter_phone_app (±25 %) |
| 2. Screen luminance E/π | 76.4 cd/m² | a large emitter against the meter gives E = π·L if it is Lambertian; an LCD is brighter straight on (±25 %) |
| 3. Image-plane illuminance π·L·T/(4N²) | 13.50 lx | lens f/2.0 (±10 % on N²), transmission T = 0.90 (±6 %) |
| 4. Irradiance = lux / efficacy | 0.045 W/m² | luminous efficacy 300 lm/W (±17 %) |
| 5. Photon energy hc/λ | 3.61e-19 J | λ = 550 nm (±5 %) |
| 6. Photons per pixel per second | 6.82e+06 | pixel 7.4 µm square (datasheet) |
| Photons in 0.861 ms | 5876 | |
| 7. Electrons = signal × K | 3832 | K from the fit (±4 %) |
| 8. QE | 65.2 % ± 26.9 % | total ±41 % |

Most sensitive assumption: **illuminance (meter)**.

Lens: Marshall V-4406.3-2.0-IRC (6.3 mm, fixed f/2.0 iris, 5 elements, IR-cut at 660 nm; schematic, `Sensor and lens.md`). Sensor: monochrome CMV300 - no 2 x 2 colour-filter pattern in the images (the four phases of each 2 x 2 block agree within 0.7 %), so the QE compares with the monochrome curve and no colour-filter factor enters.

Plots: `ptc_linearity.png`, `ptc_snr.png`, `ptc_variance.png`, `ptc_noise.png`.
