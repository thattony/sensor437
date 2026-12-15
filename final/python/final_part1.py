#!/usr/bin/env python3
"""
final_part1.py - Final Project Part 1: the fast link (1a) and what the sensor actually is (1b).

Every command saves its numbers (JSON) and plots (PNG) in ../results/. Run them in this order on the lab PC:

  1a. The fast link (LVDS build: bitfile/SensorBoard_Top_lvds.bit, CLK_IN = 40 MHz, 480 Mbit/s per lane)
    python final_part1.py status                  lane lock, taps, words per ms (= 40,000 at 40 MHz)
    python final_part1.py eye [--reads 8]         eye scan of the 5 lanes, operating point at the centre of each eye
                                                  -> results/eye_scan.json, eye_scan.png, build/lvds_taps.json
    python final_part1.py bandwidth               measured USB pipe bandwidth -> pixel-format table
                                                  -> results/bandwidth.json
    python final_part1.py rate [--seconds 30] [--exp 2.3]
                                                  648 x 488 frames streamed for 30 s: delivered fps, drops (sequence
                                                  gaps), damage checks -> results/rate.json, rate.png
    python final_part1.py xport par [--exp MS]    the cross-port referee, step 1: the scene through the PARALLEL port
    python final_part1.py xport lvds [--exp MS]   step 2: the same scene through LVDS (do not touch the camera between)
    python final_part1.py xport compare           correlation of the two -> results/xport.json, xport.png

  1b. What the sensor is (LVDS build, 12-bit, central 100 x 100 region)
    python final_part1.py ptc [--tsat MS]         exposure sweep, 15 steps, two frames per step (uniform white target)
                                                  -> results/ptc_sweep.npz
    python final_part1.py dark                    two frames at the shortest exposure, lens CAPPED -> results/ptc_dark.npz
    python final_part1.py analyze --lux LUX --fnum N [--meter NAME] [--efficacy LM_PER_W] ...
                                                  linearity, SNR, conversion gain, read noise, full well, dynamic range,
                                                  QE -> results/ptc_report.md, ptc_report.json, ptc_*.png

  analyze runs without the board (it only reads the .npz files), so it can be rerun at home.
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
RESULTS = os.path.normpath(os.path.join(HERE, "..", "results"))
for _s in (sys.stdout, sys.stderr):                 # e-, ², µ in the output: never crash on a cp1252 console or pipe
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

COLS, ROWS = 648, 488
TAP_PS = 1e12 / (32 * 2 * 200e6)          # IDELAYE2 tap with a 200 MHz reference: 78.125 ps
FULL_SCALE = 4095                          # 12-bit words (reg 68 = 0)
ROI = (slice(ROWS // 2 - 50, ROWS // 2 + 50), slice(COLS // 2 - 50, COLS // 2 + 50))   # central 100 x 100
LANES = ("Out1", "Out2", "Out3", "Out4", "ctrl")

# datasheet (CMV300.pdf v2.1 §1.3, §2.1) for the comparisons
DS = {"full_well_e": 20000, "dark_noise_e": 20, "conv_factor_lsb_per_e": 0.2, "K_e_per_dn": 5.0,
      "dynamic_range_db": 60, "pixel_pitch_um": 7.4, "qe_note": "> 50 % with microlenses (§2.1)",
      "fpn_lsb": 4}


def out(name):
    os.makedirs(RESULTS, exist_ok=True)
    return os.path.join(RESULTS, name)


def save_json(name, obj):
    with open(out(name), "w") as f:
        json.dump(obj, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    print("saved %s" % out(name))


# ----------------------------------------------------------------------------------------------------
# board helpers
# ----------------------------------------------------------------------------------------------------
def open_cam(parallel=False):
    from sensor_board import DEFAULT_BITFILE, LVDS_BITFILE
    from cmv300 import CMV300
    bit = DEFAULT_BITFILE if parallel else LVDS_BITFILE
    if not os.path.exists(bit):
        sys.exit("bit file not found: %s (build it: ./build.sh%s)" % (bit, "" if parallel else " --lvds"))
    cam = CMV300(bit)
    print("board %s, bit file %s, design ID 0x%08X, %s build" % (cam.model, os.path.basename(bit), cam.design_id(),
                                                              "LVDS" if cam.lvds else "parallel"))
    if not cam.warn_if_usb2():
        print("(continuing on USB 2.0: rates will be far below 350 fps)")
    cam.wait_ddr3()
    return cam


def lvds_up(cam):
    """40 MHz CLK_IN, sensor configured for 4 LVDS outputs / 12-bit, lanes locked (taps from build/lvds_taps.json)."""
    cam.set_clk40(True)
    cam.power_up()
    cam.configure(rows=ROWS, skip=0)
    return cam.lvds_wait_lock()


def grab_avg(cam, n, timeout):
    import numpy as np
    acc = None; seqs = []
    for _ in range(n):
        px, info = cam.grab_frame(timeout=timeout)
        a = np.asarray(px, dtype=np.float64)
        acc = a if acc is None else acc + a
        seqs.append(info["seq"])
    return acc / n, seqs


def grab_pair(cam, timeout):
    """Two consecutive frames (sequence numbers n, n+1) after one frame is thrown away (settings settle)."""
    import numpy as np
    cam.grab_frame(timeout=timeout)
    for _ in range(4):
        a, ia = cam.grab_frame(timeout=timeout)
        b, ib = cam.grab_frame(timeout=timeout)
        if ((ib["seq"] - ia["seq"]) & 0xFF) == 1:
            return np.asarray(a, dtype=np.uint16), np.asarray(b, dtype=np.uint16), (ia["seq"], ib["seq"])
    raise RuntimeError("could not get two consecutive frames (sequence %d, %d)" % (ia["seq"], ib["seq"]))


# ----------------------------------------------------------------------------------------------------
# 1a: status and eye scan
# ----------------------------------------------------------------------------------------------------
def cmd_status(a):
    from cmv300 import LVDS_LANES
    with open_cam() as cam:
        st = lvds_up(cam)
        print("IDELAYCTRL ready %s, LVDS clock running %s, words/ms = %d (40,000 at 40 MHz), lanes locked %s" %
              (st["idelayctrl_ready"], st["clock_running"], cam.clk_out_per_ms(), st["locked"]))
        for lane in range(5):
            cam.lvds_select(lane); time.sleep(0.005)
            s = cam.lvds_status()
            print("  lane %d %-4s %s  tap %2d (%4.0f ps)  word offset %2d bits  hits %3d/255" %
                  (lane, LVDS_LANES[lane], "locked " if s["locked"][lane] else "hunting", s["tap"], s["tap"] * TAP_PS,
                   s["half"] * 6 + s["slips"], s["hits"]))
        cam.acq_start(rows=ROWS, clk40=True, exposure_ms=1.0)
        px, info = cam.grab_frame(timeout=2.0)
        g = cam.geometry()
        dg = [cam.lvds_diag(l) for l in range(4)]
        cam.acq_stop()
        print("training misses on the locked data lanes during that frame (lane stays locked, hdl/CMV300_Lvds.v): %s; "
              "control word at the last miss: %s" % ([d["misses"] for d in dg], ["0x%03X" % d["ctrl_at_last_miss"] for d in dg]))
        import numpy as np
        a = np.asarray(px)
        print("one frame through the ring: %d rows x %d, mean %.1f DN, min %d, max %d; counters: %d px/row, %d rows; "
              "OR 0x%03X AND 0x%03X" % (a.shape[0], a.shape[1], a.mean(), a.min(), a.max(),
                                        g["pixels_per_row"], g["rows_per_frame"], g["or_mask"], g["and_mask"]))


def analyse_eye(exact_min, rot_min, ui_taps, n=32):
    """Eye of one lane from a frozen-alignment scan.
    exact_min[t] = worst count (of 255) of words that are EXACTLY the training word at tap t: 255 while the sample
    point stays inside the bit cell the lane was aligned in, 0 once it has crossed a bit edge (the word is then the
    neighbouring rotation). rot_min[t] = worst count of words that are ANY rotation of it: below 255 only where the
    sample point sits on the jittery transition itself (bits disagree within one word).
    A tap is open when both are 255. The open run around the aligned cell is the eye; an edge is measured where the
    run ends inside the 0..31 range, otherwise it lies one UI (minus the transition) from the measured edge."""
    ok = [e >= 255 and r >= 255 for e, r in zip(exact_min, rot_min)]
    runs, t = [], 0
    while t < n:
        if ok[t]:
            t0 = t
            while t < n and ok[t]:
                t += 1
            runs.append((t0, t - 1))
        else:
            t += 1
    trans = [t for t in range(n) if rot_min[t] < 255]                   # taps on a transition (jitter)
    r = {"open_runs": runs, "transition_taps": trans, "ui_taps": ui_taps}
    if not runs:
        r.update(method="no open tap (lane not receiving the training word)", width_taps=None, centre=None, tap=15,
                 margin_left_taps=None, margin_right_taps=None, left_edge=None, right_edge=None)
        return r
    g0, g1 = max(runs, key=lambda x: x[1] - x[0])
    left_meas, right_meas = g0 > 0, g1 < n - 1
    if left_meas and right_meas:
        width = g1 - g0 + 1
        method = "both edges measured"
    else:
        # transition width at the measured edge: the failing taps next to it that also fail the rotation test, at least
        # one tap (a clean edge is only located to within one tap)
        if left_meas:
            k, tw = g0 - 1, 0
            while k >= 0 and rot_min[k] < 255: tw += 1; k -= 1
        else:
            k, tw = g1 + 1, 0
            while k < n and rot_min[k] < 255: tw += 1; k += 1
        tw = max(tw, 1)
        width = ui_taps - tw
        if left_meas: g1 = g0 + width - 1
        else:         g0 = g1 - width + 1
        method = "%s edge measured, %s edge one UI away" % (("left", "right") if left_meas else ("right", "left"))
    centre = (g0 + g1) / 2.0
    tap = int(round(min(max(centre, 0), n - 1)))
    r.update(method=method, width_taps=float(width), centre=centre, tap=tap, left_edge=g0, right_edge=g1,
             margin_left_taps=tap - g0, margin_right_taps=g1 - tap,
             edge_note="open taps %d..%d measured; eye taken as taps %.1f..%.1f" % (max(runs, key=lambda x: x[1] - x[0]) + (g0, g1)))
    return r


def cmd_eye(a):
    import numpy as np
    from cmv300 import T_TAP_LOAD, LVDS_TAPS_FILE
    with open_cam() as cam:
        lvds_up(cam)
        f_clk = cam.clk_in_hz
        ui_ps = 1e12 / (12 * f_clk)
        ui_taps = ui_ps / TAP_PS
        print("CLK_IN %.0f MHz: %.0f Mbit/s per lane, one bit (UI) = %.0f ps = %.2f taps of %.3f ps" %
              (f_clk / 1e6, 12 * f_clk / 1e6, ui_ps, ui_taps, TAP_PS))
        print("each tap: alignment frozen, %d reads x 255 words of the exact-word count and of the any-rotation count" % a.reads)
        lanes = {}
        for lane in range(5):
            cam.lvds_wait_lock()                                  # aligned at the current tap before freezing
            ex, ro = [], []
            for tap in range(32):
                row = {}
                for exact in (True, False):
                    cam.lvds_select(lane, tap, freeze=True, exact=exact)
                    cam.cam_trigger(T_TAP_LOAD)
                    time.sleep(a.settle)
                    reads = []
                    for _ in range(a.reads):
                        time.sleep(0.0005)
                        reads.append(cam.lvds_status()["hits"])
                    row[exact] = reads
                ex.append(row[True]); ro.append(row[False])
            exmin = [min(h) for h in ex]; romin = [min(h) for h in ro]
            r = analyse_eye(exmin, romin, ui_taps)
            r["hits_exact"] = ex; r["hits_rot"] = ro
            r["error_rate"] = [1 - (sum(h) / len(h)) / 255.0 for h in ex]
            lanes[lane] = r
            cam.lvds_select(lane, r["tap"], freeze=False)
            cam.cam_trigger(T_TAP_LOAD)
            time.sleep(a.settle)
            cam.lvds_realign()
            bar = "".join("#" if (e >= 255 and q >= 255) else ("~" if q < 255 else ".") for e, q in zip(exmin, romin))
            if r["width_taps"] is not None:
                print("lane %d %-4s |%s| eye %5.1f taps = %4.0f ps (%s); tap %2d; margins %.1f / %.1f taps = %.0f / %.0f ps" %
                      (lane, LANES[lane], bar, r["width_taps"], r["width_taps"] * TAP_PS, r["method"], r["tap"],
                       r["margin_left_taps"], r["margin_right_taps"], r["margin_left_taps"] * TAP_PS, r["margin_right_taps"] * TAP_PS))
            else:
                print("lane %d %-4s |%s| %s" % (lane, LANES[lane], bar, r["method"]))
        print("(# open, ~ on a transition (bits scrambled), . past a bit edge (neighbouring rotation))")
        st = cam.lvds_wait_lock()
        print("all lanes locked again at the new taps: %s" % st["all_locked"])
        os.makedirs(os.path.dirname(LVDS_TAPS_FILE), exist_ok=True)
        with open(LVDS_TAPS_FILE, "w") as f:
            json.dump({str(k): v["tap"] for k, v in lanes.items()}, f)
        print("taps saved to %s (cmv300.configure() loads them every time)" % LVDS_TAPS_FILE)
        cam.acq_start(rows=ROWS, clk40=True, exposure_ms=1.0)      # a frame at the chosen taps, as a check
        px, info = cam.grab_frame(timeout=2.0)
        cam.acq_stop()
        widths = [v["width_taps"] for v in lanes.values() if v["width_taps"] is not None]
        res = {"clk_in_hz": f_clk, "bit_rate_mbps": 12 * f_clk / 1e6, "ui_ps": ui_ps, "ui_taps": ui_taps, "tap_ps": TAP_PS,
               "reads_per_tap": a.reads, "words_per_read": 255, "lanes": {LANES[k]: v for k, v in lanes.items()},
               "narrowest_eye_taps": min(widths) if widths else None,
               "narrowest_eye_ps": min(widths) * TAP_PS if widths else None,
               "frame_check": {"rows": info["rows"], "mean": float(np.asarray(px).mean())}}
        print("narrowest eye %.1f taps = %.0f ps; check frame %d rows" % (res["narrowest_eye_taps"], res["narrowest_eye_ps"], info["rows"]))
        save_json("eye_scan.json", res)
        plot_eye(res)


def plot_eye(res):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(5, 1, figsize=(8, 9), sharex=True)
    taps = list(range(32))
    for ax, (name, r) in zip(axes, res["lanes"].items()):
        er = [max(e, 1e-4) for e in r["error_rate"]]
        ax.bar(taps, er, color=["#c44" if e > 1e-4 else "#4a4" for e in er], width=0.9)
        ax.set_yscale("log"); ax.set_ylim(1e-4, 1.5)
        ax.axvline(r["tap"], color="k", lw=1.5)
        if r.get("left_edge") is not None:
            ax.axvspan(r["left_edge"] - 0.5, r["right_edge"] + 0.5, color="#4a4", alpha=0.12)
        if r["width_taps"] is not None:
            ax.set_title("%s: eye %.1f taps = %.0f ps, operating tap %d, margins %.1f / %.1f taps (%s)" %
                         (name, r["width_taps"], r["width_taps"] * res["tap_ps"], r["tap"], r["margin_left_taps"],
                          r["margin_right_taps"], r["method"]), fontsize=8)
        ax.set_ylabel("word error\nfraction", fontsize=7)
    axes[-1].set_xlabel("IDELAY tap (%.3f ps each)" % res["tap_ps"])
    fig.suptitle("Eye scan at %.0f Mbit/s (UI = %.0f ps = %.1f taps), alignment frozen, %d x 255 words per tap\n"
                 "red = fraction of words not exactly the training word, shaded = eye, black line = operating tap" %
                 (res["bit_rate_mbps"], res["ui_ps"], res["ui_taps"], res["reads_per_tap"]), fontsize=9)
    fig.tight_layout()
    fig.savefig(out("eye_scan.png"), dpi=120)
    print("saved %s" % out("eye_scan.png"))


# ----------------------------------------------------------------------------------------------------
# 1a: bandwidth and the pixel format
# ----------------------------------------------------------------------------------------------------
FORMATS = (("16-bit words (uint16 per pixel)", 2.0), ("packed 12-bit (2 pixels / 3 bytes) - used", 1.5),
           ("packed 10-bit (4 pixels / 5 bytes)", 1.25), ("8-bit (top 8 bits)", 1.0))


def cmd_bandwidth(a):
    import numpy as np
    from cmv300 import EP_CAM_STATUS, EP_READ_LEN, EP_BTPIPE, T_READ_REQ, T_READ_ACK
    with open_cam() as cam:
        lvds_up(cam)
        # (1) per-frame transfer time of frames that are already waiting in the ring (the link alone)
        cam.acq_start(rows=ROWS, clk40=True, exposure_ms=1.0)
        times, nbytes = [], 0
        for i in range(a.frames):
            t0 = time.time()
            while ((cam.wire_out(EP_CAM_STATUS) >> 5) & 7) == 0:
                if time.time() - t0 > 2: raise TimeoutError("no frame ready")
            cam.cam_trigger(T_READ_REQ)
            for _ in range(200):
                blocks = cam.wire_out(EP_READ_LEN) & 0xFFFF
                if blocks: break
            t1 = time.perf_counter()
            buf = cam.read_btpipe(EP_BTPIPE, blocks * 1024)
            t2 = time.perf_counter()
            cam.cam_trigger(T_READ_ACK)
            times.append(t2 - t1); nbytes = len(buf)
        cam.acq_stop()
        t = np.array(times[2:])
        single = nbytes / t.mean() / 1e6
        print("single-frame reads: %d bytes in %.3f ms (sd %.3f) -> %.1f MB/s" % (nbytes, t.mean() * 1e3, t.std() * 1e3, single))
        # (2) stream mode with the sensor as fast as it goes (exposure below readout): big multi-frame reads
        cam.acq_start(rows=ROWS, clk40=True, exposure_ms=a.exp, free_run=True)
        cam.stream_on()
        fb = cam.frame_blocks(ROWS) * 1024
        k = 32
        cam.read_stream(k, ROWS, unpack=False)          # warm-up
        d0 = cam.ring_status()["frames_dropped"]
        t1 = time.perf_counter(); n = 0
        while time.perf_counter() - t1 < a.seconds:
            cam.read_stream(k, ROWS, unpack=False); n += k
        dt = time.perf_counter() - t1
        rs = cam.ring_status()
        cam.stream_off(); cam.acq_stop()
        stream = n * fb / dt / 1e6
        sensor_fps = 1e6 / rs["frame_period_us"] if rs["frame_period_us"] else 0
        dropped = rs["frames_dropped"] - d0
        print("stream reads (%d frames per call): %.1f MB/s = %.1f fps delivered; sensor %.1f fps; %d frames dropped by the ring" %
              (k, stream, n / dt, sensor_fps, dropped))
        # the bare link = one frame per read (no host loop around it); the stream figure is a lower bound when nothing was
        # dropped (then the SENSOR set the pace, not the link)
        link = single
        rows = []
        print("\nbare link %.1f MB/s (one frame per read); stream %.1f MB/s %s" %
              (link, stream, "= every frame the sensor made (the sensor set the pace)" if dropped == 0 else "(the link set the pace)"))
        print("format       B/frame   350 fps: MB/s  of link    sensor %.0f fps: MB/s  of link   lossless" % sensor_fps)
        for name, bpp in FORMATS:
            frame = int(COLS * ROWS * bpp)
            need = 350 * frame / 1e6
            need_full = sensor_fps * frame / 1e6
            lossless = bpp >= 1.5
            rows.append({"format": name, "bytes_per_pixel": bpp, "frame_bytes": frame, "mb_s_at_350fps": need,
                         "fraction_of_link_at_350": need / link, "mb_s_at_sensor_rate": need_full,
                         "fraction_of_link_at_sensor_rate": need_full / link, "max_fps_on_link": link * 1e6 / (math.ceil(frame / 1024) * 1024),
                         "keeps_all_12_bits": lossless})
            print("  %-42s %7d   %6.1f   %5.1f %%   %6.1f   %5.1f %%   %s" %
                  (name, frame, need, 100 * need / link, need_full, 100 * need_full / link, "yes" if lossless else "no"))
        print("-> packed 12-bit: the only format that keeps all 12 bits AND leaves headroom at the sensor's full rate; "
              "16-bit at the full rate needs %.0f %% of the bare link" % (100 * sensor_fps * COLS * ROWS * 2 / 1e6 / link))
        sustained = link
        save_json("bandwidth.json", {"single_frame_read": {"bytes": nbytes, "ms_mean": t.mean() * 1e3, "ms_sd": t.std() * 1e3,
                                                           "mb_s": single, "frames": len(t)},
                                     "stream": {"seconds": dt, "frames": n, "mb_s": stream, "fps": n / dt,
                                                "sensor_fps": sensor_fps, "dropped": dropped, "frames_per_call": k,
                                                "exposure_ms": a.exp},
                                     "sustained_mb_s_used": sustained, "formats": rows})


# ----------------------------------------------------------------------------------------------------
# 1a: >= 350 fps for 30 s
# ----------------------------------------------------------------------------------------------------
def cmd_rate(a):
    import numpy as np
    with open_cam() as cam:
        lvds_up(cam)
        cam.acq_start(rows=ROWS, clk40=True, exposure_ms=a.exp, free_run=True, trailer=True)
        cam.stream_on()
        fb = cam.frame_blocks(ROWS) * 1024
        toff = ROWS * COLS * 3 // 2                      # trailer: bytes 474,336..474,341
        k = a.chunk
        raw = cam.read_stream(k, ROWS, unpack=False)     # warm-up: the sensor is running, the ring is streaming
        d0 = cam.ring_status()["frames_dropped"]
        lost0 = cam.wire_out(0x29) & 0xFFFF
        seqs, tss, t_read, pad_bad, means = [], [], [], 0, []
        t_start = time.perf_counter()
        last = None
        while True:
            raw = cam.read_stream(k, ROWS, unpack=False)
            now = time.perf_counter() - t_start
            tr = raw[:, toff:toff + 6].astype(np.uint64)
            seq = (tr[:, 0] | (tr[:, 1] << 8)).astype(np.int64)
            ts = (tr[:, 2] | (tr[:, 3] << 8) | (tr[:, 4] << 16) | (tr[:, 5] << 24)).astype(np.int64)
            pad_bad += int(np.count_nonzero(raw[:, toff + 6:]))           # bytes after the trailer must be zero
            seqs.extend(seq.tolist()); tss.extend(ts.tolist()); t_read.extend([now] * k)
            last = raw[-1]
            if len(means) < now:                                          # one decoded frame per second: scene sanity
                means.append(float(cam.unpack_frame(last, ROWS).mean()))
            if now >= a.seconds:
                break
        dt = time.perf_counter() - t_start
        rs = cam.ring_status()
        lost = ((cam.wire_out(0x29) & 0xFFFF) - lost0) & 0xFFFF
        ovf = cam.cam_status()["fifo_overflow"]
        cam.stream_off()
        misses = [cam.lvds_diag(l)["misses"] for l in range(4)]
        st = cam.lvds_status()
        cam.acq_stop()
        n = len(seqs)
        s = np.array(seqs); t = np.array(tss)
        steps = (np.diff(s) & 0xFFFF)
        gaps = int((steps - 1).sum())
        bad_steps = int(np.count_nonzero(steps == 0))
        words = (np.diff(t) & 0xFFFFFFFF)
        per = (words / steps.clip(1)) / cam.clk_in_hz                     # sensor frame period from the trailers
        # sensor rate = frames that entered the pipeline / time they spanned (trailer timestamps, 25 ns): the median
        # period alone overstates it, because some sensor frame periods are longer than the rest
        sensor_fps = float(steps.sum() / (words.sum() / cam.clk_in_hz)) if len(per) else 0
        per_us = np.percentile(per, [0, 50, 99, 100]) * 1e6 if len(per) else [0, 0, 0, 0]
        print("sensor frame period from the trailers: min %.0f us, median %.0f us, 99th percentile %.0f us, max %.0f us" % tuple(per_us))
        fps = n / dt
        dropped = rs["frames_dropped"] - d0
        ok = fps >= 350 and dt >= 30 and pad_bad == 0 and bad_steps == 0
        print("%d frames of 648 x 488 in %.2f s = %.1f fps delivered (%.1f MB/s), sensor %.1f fps" %
              (n, dt, fps, n * fb / dt / 1e6, sensor_fps))
        print("drops: %d sequence gaps in the trailers, ring counted %d dropped; damage checks: %d non-zero padding bytes, "
              "%d repeated sequence numbers, pixel FIFO overflow %s, frames abandoned on lost lock %d" %
              (gaps, dropped, pad_bad, bad_steps, ovf, lost))
        print("lanes locked at the end %s; training misses on the data lanes over the run %s (counted, saturate at 65535)" %
              (st["locked"], misses))
        print("RESULT: %s (>= 350 fps for >= 30 s, every delivered frame intact)" % ("PASS" if ok else "CHECK"))
        save_json("rate.json", {"seconds": dt, "frames": n, "fps_delivered": fps, "mb_s": n * fb / dt / 1e6,
                                "sensor_fps": sensor_fps, "sensor_period_us_min_median_p99_max": list(map(float, per_us)), "exposure_ms": a.exp, "seq_gaps": gaps, "ring_dropped": dropped,
                                "nonzero_padding_bytes": pad_bad, "repeated_seq": bad_steps, "fifo_overflow": ovf,
                                "frames_lost_lock": lost, "lanes_locked_end": st["locked"], "training_misses": misses, "frame_bytes": fb, "frames_per_read": k,
                                "mean_dn_per_second": means, "pass": ok, "first_seq": seqs[0], "last_seq": seqs[-1]})
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        tr = np.array(t_read)
        sec = np.floor(tr).astype(int)
        per_s = np.bincount(sec)[:int(dt)]
        cum_gaps = np.concatenate([[0], np.cumsum(steps - 1)])
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 5), sharex=True)
        ax1.plot(np.arange(len(per_s)) + 0.5, per_s, "o-", ms=3)
        ax1.axhline(350, color="r", lw=1, ls="--"); ax1.set_ylabel("frames delivered per s")
        ax1.set_title("648 x 488 over LVDS (40 MHz CLK_IN), packed 12-bit: %.1f fps over %.1f s, sensor %.1f fps" % (fps, dt, sensor_fps), fontsize=9)
        ax2.plot(tr, cum_gaps, "-"); ax2.set_ylabel("dropped frames\n(sequence gaps)"); ax2.set_xlabel("time (s)")
        fig.tight_layout(); fig.savefig(out("rate.png"), dpi=120); print("saved %s" % out("rate.png"))


# ----------------------------------------------------------------------------------------------------
# 1a: cross-port referee
# ----------------------------------------------------------------------------------------------------
def cmd_xport(a):
    import numpy as np
    if a.step in ("par", "lvds"):
        par = a.step == "par"
        with open_cam(parallel=par) as cam:
            if par:
                cam.acq_start(rows=ROWS, exposure_ms=a.exp)                       # 25 MHz, 10-bit, parallel port
            else:
                lvds_up(cam)
                cam.acq_start(rows=ROWS, clk40=True, exposure_ms=a.exp)           # 40 MHz, 12-bit, LVDS
            cam.grab_frame(timeout=2.0)
            img, seqs = grab_avg(cam, a.frames, timeout=2.0)
            cam.acq_stop()
        np.save(out("xport_%s.npy" % a.step), img)
        print("%s: %d frames averaged, exposure %.2f ms, mean %.1f DN, min %.0f, max %.0f -> %s" %
              (a.step, a.frames, a.exp, img.mean(), img.min(), img.max(), out("xport_%s.npy" % a.step)))
        return
    p = np.load(out("xport_par.npy")); l = np.load(out("xport_lvds.npy"))
    inner = (slice(2, ROWS - 2), slice(2, COLS - 2))           # without the dark reference rows/columns (§2.1)

    def corr(x, y):
        x = x[inner].ravel(); y = y[inner].ravel()
        return float(np.corrcoef(x, y)[0, 1])
    swap_rows = l.copy(); swap_rows[0::2], swap_rows[1::2] = l[1::2], l[0::2]
    swap_halves = np.concatenate([l[:, 324:], l[:, :324]], axis=1)
    shift1 = np.roll(l, 1, axis=1)
    lanes_12_34 = l.copy(); lanes_12_34[0::2, 324:], lanes_12_34[1::2, :324] = l[1::2, :324], l[0::2, 324:]
    alt = {"LVDS as decoded (Fig. 19 layout)": corr(p, l),
           "rows of each pair swapped": corr(p, swap_rows),
           "left and right halves swapped": corr(p, swap_halves),
           "Out2 and Out3 swapped": corr(p, lanes_12_34),
           "shifted one column": corr(p, shift1)}
    g, o = np.polyfit(p[inner].ravel(), l[inner].ravel(), 1)
    resid = l[inner] - (g * p[inner] + o)
    for k, v in alt.items():
        print("  %-36s r = %.5f" % (k, v))
    print("LVDS = %.3f x parallel + %.1f (expected ~4 x: 12-bit vs 10-bit), residual RMS %.1f DN" % (g, o, resid.std()))
    save_json("xport.json", {"correlation": alt["LVDS as decoded (Fig. 19 layout)"], "alternatives": alt,
                             "gain_lvds_per_parallel": g, "offset": o, "residual_rms_dn": float(resid.std()),
                             "region": "rows 2..485, columns 2..645"})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    ax[0].imshow(p, cmap="gray"); ax[0].set_title("parallel port (10-bit, 25 MHz)", fontsize=9)
    ax[1].imshow(l, cmap="gray"); ax[1].set_title("LVDS (12-bit, 40 MHz)", fontsize=9)
    idx = np.random.default_rng(0).choice(p[inner].size, 20000, replace=False)
    ax[2].plot(p[inner].ravel()[idx], l[inner].ravel()[idx], ",", alpha=0.5)
    ax[2].set_xlabel("parallel DN"); ax[2].set_ylabel("LVDS DN")
    ax[2].set_title("r = %.5f" % alt["LVDS as decoded (Fig. 19 layout)"], fontsize=9)
    for x in ax[:2]: x.axis("off")
    fig.tight_layout(); fig.savefig(out("xport.png"), dpi=110); print("saved %s" % out("xport.png"))


# ----------------------------------------------------------------------------------------------------
# 1b: the exposure sweep and the dark frames
# ----------------------------------------------------------------------------------------------------
def roi_mean(img):
    import numpy as np
    return float(np.asarray(img, dtype=np.float64)[ROI].mean())


def set_exp_and_restart(cam, ms):
    cam.acq_stop()
    cam.acq_start(rows=ROWS, clk40=True, exposure_ms=ms)
    v = cam.spi_read(42, 3)
    reg = v[0] | (v[1] << 8) | (v[2] << 16)
    return reg, reg * 325.0 / cam.clk_in_hz * 1e3        # exact exposure (Exp_time x 325 CLK_IN periods, §5.1)


def cmd_ptc(a):
    import numpy as np
    with open_cam() as cam:
        lvds_up(cam)
        t_min_ms = 325.0 / cam.clk_in_hz * 1e3            # Exp_time = 1: the shortest exposure
        if a.tsat is None:                                # find where the central region saturates
            print("finding saturation (ROI mean against exposure)...")
            ms, hist = 0.5, []
            while ms < a.max_ms:
                set_exp_and_restart(cam, ms)
                img, _ = grab_avg(cam, 1, timeout=3 * ms / 1e3 + 1)
                m = roi_mean(img)
                print("  %8.2f ms -> ROI mean %7.1f DN" % (ms, m))
                if not hist and m > 0.9 * FULL_SCALE:
                    sys.exit("already near saturation at %.2f ms: dim the light or close the aperture one stop" % ms)
                hist.append((ms, m))
                if len(hist) >= 2 and (m > 0.97 * FULL_SCALE or m < hist[-2][1] * 1.03):
                    break
                ms *= 1.6
            else:
                sys.exit("no saturation up to %.0f ms: add light or pass --tsat" % a.max_ms)
            plateau = max(m for _, m in hist)
            lo = max([x for x, m in hist if m < 0.98 * plateau] or [0.0])
            hi_ms = min(x for x, m in hist if m >= 0.98 * plateau)
            for _ in range(6):                            # bisect: first exposure at 98 % of the plateau
                mid = (lo + hi_ms) / 2
                set_exp_and_restart(cam, mid)
                img, _ = grab_avg(cam, 1, timeout=3 * mid / 1e3 + 1)
                m = roi_mean(img)
                print("  %8.2f ms -> ROI mean %7.1f DN" % (mid, m))
                if m >= 0.98 * plateau:
                    hi_ms = mid
                else:
                    lo = mid
            t_sat = hi_ms
            print("saturation near %.2f ms (plateau %.0f DN)" % (t_sat, plateau))
        else:
            t_sat = a.tsat
        fr = [0.0, 0.03, 0.07, 0.12, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.88, 0.94, 1.0, 1.1]   # denser at the top
        plan = [t_min_ms if f == 0 else f * t_sat for f in fr][:a.steps]
        A, B, exp_ms, regs, temps, seqs = [], [], [], [], [], []
        for ms in plan:
            reg, exact = set_exp_and_restart(cam, ms)
            fa, fb, sq = grab_pair(cam, timeout=3 * exact / 1e3 + 1)
            temps.append(cam.read_temperature())
            A.append(fa); B.append(fb); exp_ms.append(exact); regs.append(reg); seqs.append(sq)
            print("  Exp_time %6d = %9.4f ms: ROI mean %7.1f DN, temporal noise %6.2f DN (frames %d, %d)" %
                  (reg, exact, (roi_mean(fa) + roi_mean(fb)) / 2,
                   float(np.std(fa[ROI].astype(float) - fb[ROI].astype(float)) / math.sqrt(2)), sq[0], sq[1]))
        cam.acq_stop()
        np.savez_compressed(out("ptc_sweep.npz"), A=np.array(A), B=np.array(B), exposure_ms=np.array(exp_ms),
                            exp_reg=np.array(regs), temp_raw=np.array(temps), seqs=np.array(seqs),
                            clk_in_hz=cam.clk_in_hz, t_sat_ms=t_sat)
        print("saved %s" % out("ptc_sweep.npz"))


def cmd_dark(a):
    import numpy as np
    with open_cam() as cam:
        lvds_up(cam)
        reg, exact = set_exp_and_restart(cam, 0.001)      # rounds up to Exp_time = 1
        fa, fb, sq = grab_pair(cam, timeout=2.0)
        cam.acq_stop()
        np.savez_compressed(out("ptc_dark.npz"), A=fa, B=fb, exposure_ms=exact, exp_reg=reg)
        n = float(np.std(fa[ROI].astype(float) - fb[ROI].astype(float)) / math.sqrt(2))
        print("dark pair at %.4f ms: ROI mean %.1f DN, temporal noise %.2f DN -> %s" %
              (exact, (roi_mean(fa) + roi_mean(fb)) / 2, n, out("ptc_dark.npz")))


# ----------------------------------------------------------------------------------------------------
# 1b: the analysis (no board needed)
# ----------------------------------------------------------------------------------------------------
def linfit(x, y):
    import numpy as np
    (m, c), cov = np.polyfit(x, y, 1, cov=True) if len(x) > 2 else (np.polyfit(x, y, 1), np.zeros((2, 2)))
    yhat = m * x + c
    ss_res = float(((y - yhat) ** 2).sum()); ss_tot = float(((y - y.mean()) ** 2).sum())
    return float(m), float(c), float(math.sqrt(cov[0, 0])), float(math.sqrt(cov[1, 1])), 1 - ss_res / ss_tot


def diff_noise(d, detrend=True):
    """Temporal noise of one pixel from a frame difference d = A - B over the region: std(d) / sqrt 2.
    detrend: first subtract a least-squares quadratic surface (6 terms) from d. The fixed pattern already cancels in
    A - B; what the surface removes is a SLOW brightness change between the two frames (a flickering source: a screen
    refreshes at 60 Hz, a lamp on the mains at 100/120 Hz, and frames of a few ms catch different parts of that cycle;
    an LCD also redraws top to bottom, so the change is not even uniform). That change multiplies the scene's own
    gradient (vignetting) and would be counted as pixel noise. 6 of 10,000 degrees of freedom: white noise survives
    (variance scaled back by N / (N - 6))."""
    import numpy as np
    d = np.asarray(d, dtype=np.float64)
    if detrend:
        ny, nx = d.shape
        yy, xx = np.mgrid[0:ny, 0:nx]
        xx = xx / float(nx); yy = yy / float(ny)
        P = np.stack([np.ones_like(xx), xx, yy, xx * yy, xx ** 2, yy ** 2], -1).reshape(-1, 6)
        c = np.linalg.lstsq(P, d.ravel(), rcond=None)[0]
        r = d.ravel() - P @ c
        return float(math.sqrt((r ** 2).sum() / (r.size - 6)) / math.sqrt(2))
    return float(d.std() / math.sqrt(2))


def cmd_analyze(a):
    import numpy as np
    sw = np.load(a.sweep)
    dk = np.load(a.dark)
    A = sw["A"].astype(np.float64); B = sw["B"].astype(np.float64); t = sw["exposure_ms"].astype(np.float64)
    order = np.argsort(t); A, B, t = A[order], B[order], t[order]
    dA = dk["A"].astype(np.float64); dB = dk["B"].astype(np.float64)

    mean = np.array([((A[i] + B[i]) / 2)[ROI].mean() for i in range(len(t))])
    det = not a.no_detrend
    tnoise = np.array([diff_noise((A[i] - B[i])[ROI], det) for i in range(len(t))])
    tnoise_raw = np.array([diff_noise((A[i] - B[i])[ROI], False) for i in range(len(t))])
    flicker = np.array([100 * (B[i][ROI].mean() / A[i][ROI].mean() - 1) for i in range(len(t))])
    spatial = np.array([((A[i] + B[i]) / 2)[ROI].std() for i in range(len(t))])
    dark_mean = float(((dA + dB) / 2)[ROI].mean())
    dark_noise = diff_noise((dA - dB)[ROI], det)
    dark_noise_raw = diff_noise((dA - dB)[ROI], False)
    sig = mean - dark_mean
    var = tnoise ** 2

    # saturation: the variance peaks where the well (or the ADC) fills, then collapses
    ip = int(np.argmax(var))
    sat_mean = float(mean.max())
    # 1. linearity: straight line through the points below saturation (signal < 85 % of the top of the curve)
    lin = np.where((sig <= 0.85 * (sat_mean - dark_mean)) & (np.arange(len(t)) <= ip))[0]
    m_lin, c_lin, _, _, r2 = linfit(t[lin], mean[lin])
    dev = mean[lin] - (m_lin * t[lin] + c_lin)
    iw = int(np.argmax(np.abs(dev)))
    max_dev_pct = float(abs(dev[iw]) / FULL_SCALE * 100)

    # 3. conversion gain: variance against signal over the shot-limited part (5 % .. 70 % of the signal at the variance peak)
    s_peak = float(sig[ip])
    shot = np.where((sig >= 0.05 * s_peak) & (sig <= 0.70 * s_peak))[0]
    if len(shot) < 3:
        shot = np.where((sig > 0) & (np.arange(len(t)) < ip))[0]
    slope, icpt, slope_sd, icpt_sd, r2_ptc = linfit(sig[shot], var[shot])
    K = 1.0 / slope                                     # e- per DN
    K_sd = slope_sd / slope ** 2
    read_dn_fit = math.sqrt(icpt) if icpt > 0 else float("nan")
    read_e_fit = read_dn_fit * K
    read_e_dark = dark_noise * K
    # full well: where the measured variance leaves the line at the top (onset of saturation). The onset lies between
    # the last point still on the line (within 10 %) and the first point below it; report the middle, half the gap as error.
    above = [i for i in np.lexsort((t, sig)) if sig[i] > 0.5 * s_peak]   # by signal, ties by exposure
    first_off = next((i for i in above if var[i] < 0.9 * (slope * sig[i] + icpt)), None)
    if first_off is None:
        fw_dn, fw_dn_sd, fw_how = float(sig.max()), 0.0, "no departure reached: lower bound (highest signal measured)"
        dep = []
    else:
        on = [i for i in above if sig[i] < sig[first_off] and var[i] >= 0.9 * (slope * sig[i] + icpt)]
        last_on = on[-1] if on else ip
        fw_dn = float((sig[last_on] + sig[first_off]) / 2)
        fw_dn_sd = float(abs(sig[first_off] - sig[last_on]) / 2)
        fw_how = ("variance leaves the shot-noise line between %.0f DN (%.3g ms, on the line) and %.0f DN (%.3g ms, %.0f %% "
                  "below it)" % (sig[last_on], t[last_on], sig[first_off], t[first_off],
                                 100 * (1 - var[first_off] / (slope * sig[first_off] + icpt))))
        dep = [int(first_off)]
    fw_e = fw_dn * K
    plateau = float(mean.max())
    clip = "ADC full scale (4095): the converter clips before the well fills" if plateau > FULL_SCALE - 8 else \
        "below ADC full scale: the pixel well (or its output swing) limits"
    read_e = read_e_fit if (read_e_fit == read_e_fit and icpt_sd < icpt) else read_e_dark
    read_src = "fit intercept" if read_e is read_e_fit else "dark frames (the fit intercept is not resolved)"

    # 2. SNR against signal
    snr = np.where(tnoise > 0, sig / tnoise, np.nan)
    # past full well the response compresses: the noise shrinks faster than the mean grows, so mean / noise rises
    # without the pixel getting any better. Peak SNR and the shot slope use only points still on the PTC line.
    past = (sig > 0.5 * s_peak) & (var < 0.9 * (slope * sig + icpt))
    valid = (np.arange(len(t)) <= ip) & ~past
    isnr = int(np.nanargmax(np.where(valid & (sig > 0), snr, np.nan)))
    iall = int(np.nanargmax(np.where(sig > 0, snr, np.nan)))
    read_dn = read_e / K
    s_cross = K * read_dn ** 2                         # read variance = shot variance: S/K = sigma_r^2
    hi = np.where((sig > 3 * s_cross) & valid & (sig > 0))[0]
    snr_slope = float(np.polyfit(np.log10(sig[hi]), np.log10(snr[hi]), 1)[0]) if len(hi) >= 2 else float("nan")

    # 4. dynamic range
    dr = fw_e / read_e
    dr_lo, dr_hi = (fw_e - fw_dn_sd * K) / read_e, (fw_e + fw_dn_sd * K) / read_e
    dr_dark = fw_e / read_e_dark
    # do the two read-noise routes agree within the fit's own uncertainty? (the intercept is an extrapolation)
    rn_fit_sd = icpt_sd / (2 * read_dn_fit) if read_dn_fit == read_dn_fit and read_dn_fit > 0 else float("nan")
    rn_sigma = abs(read_dn_fit - dark_noise) / rn_fit_sd if rn_fit_sd == rn_fit_sd and rn_fit_sd > 0 else float("nan")
    # 5. QE at one exposure well inside the linear region (signal nearest 40 % of full well)
    iq = int(np.argmin(np.abs(sig - 0.4 * fw_dn)))
    qe = qe_chain(a, sig[iq] * K, t[iq], K, K_sd)

    res = {"roi": "rows %d..%d, columns %d..%d (100 x 100, centre)" % (ROI[0].start, ROI[0].stop - 1, ROI[1].start, ROI[1].stop - 1),
           "points": [{"exposure_ms": float(t[i]), "mean_dn": float(mean[i]), "signal_dn": float(sig[i]),
                       "temporal_noise_dn": float(tnoise[i]), "temporal_noise_raw_dn": float(tnoise_raw[i]),
                       "b_over_a_brightness_pct": float(flicker[i]), "spatial_spread_dn": float(spatial[i]),
                       "variance_dn2": float(var[i]), "snr": float(snr[i])} for i in range(len(t))],
           "dark": {"mean_dn": dark_mean, "temporal_noise_dn": dark_noise, "temporal_noise_raw_dn": dark_noise_raw,
                    "exposure_ms": float(dk["exposure_ms"])},
           "noise_method": ("std(A - B - fitted quadratic surface) / sqrt 2: a slow brightness change between A and B "
                            "(source flicker) removed" if det else "std(A - B) / sqrt 2, no correction"),
           "linearity": {"fit_points": lin.tolist(), "slope_dn_per_ms": m_lin, "offset_dn": c_lin, "r2": r2,
                         "max_dev_pct_fs": max_dev_pct, "max_dev_at_ms": float(t[lin][iw]), "full_scale_dn": FULL_SCALE},
           "ptc": {"fit_points": shot.tolist(), "slope": slope, "slope_sd": slope_sd, "intercept_dn2": icpt,
                   "intercept_sd": icpt_sd, "r2": r2_ptc, "K_e_per_dn": K, "K_sd": K_sd,
                   "read_noise_dn_fit": read_dn_fit, "read_noise_e_fit": read_e_fit,
                   "read_noise_dn_dark": dark_noise, "read_noise_e_dark": read_e_dark,
                   "read_noise_dn_fit_sd": rn_fit_sd, "read_noise_routes_sigma": rn_sigma,
                   "read_noise_e_used": read_e, "read_noise_source": read_src,
                   "variance_peak_at_ms": float(t[ip]), "departure_points": dep,
                   "full_well_dn": fw_dn, "full_well_dn_sd": fw_dn_sd, "full_well_e": fw_e, "full_well_e_sd": fw_dn_sd * K,
                   "full_well_how": fw_how, "plateau_mean_dn": plateau, "plateau_limit": clip},
           "snr": {"peak": float(snr[isnr]), "peak_db": 20 * math.log10(snr[isnr]), "peak_at_ms": float(t[isnr]),
                   "peak_at_signal_dn": float(sig[isnr]), "read_shot_crossover_dn": s_cross,
                   "peak_shot_limit": math.sqrt(sig[isnr] * K),
                   "highest_mean_over_noise_any_point": float(snr[iall]), "highest_at_ms": float(t[iall]),
                   "shot_slope_measured": snr_slope, "shot_slope_expected": 0.5},
           "dynamic_range": {"ratio": dr, "db": 20 * math.log10(dr), "db_range": [20 * math.log10(dr_lo), 20 * math.log10(dr_hi)],
                             "ratio_dark_read_noise": dr_dark, "db_dark_read_noise": 20 * math.log10(dr_dark)},
           "qe": qe, "datasheet": DS}
    save_json("ptc_report.json", res)
    plot_ptc(res, t, mean, sig, tnoise, spatial, var, snr, m_lin, c_lin, lin, slope, icpt, shot, s_cross, ip)
    write_report(res, a)


def qe_chain(a, electrons, t_ms, K, K_sd):
    """Photons per pixel from the measured illuminance (the handout's 8 steps), each assumption with a relative uncertainty."""
    h, c = 6.62607015e-34, 2.99792458e8
    E = a.lux; R = a.reflectance; T = a.transmission; N = a.fnum; eta = a.efficacy; lam = a.wavelength * 1e-9
    pitch = DS["pixel_pitch_um"] * 1e-6
    L = E * R / math.pi                                   # 2. target luminance, cd/m^2
    E_img = math.pi * L * T / (4 * N ** 2)                # 3. image-plane illuminance, lux
    irr = E_img / eta                                     # 4. irradiance, W/m^2
    e_ph = h * c / lam                                    # 5. photon energy, J
    ph_s = irr * pitch ** 2 / e_ph                        # 6. photons per pixel per second
    photons = ph_s * t_ms * 1e-3
    qe = electrons / photons                              # 7-8
    rel = {"illuminance (meter)": a.lux_unc, ("screen: Lambertian emitter" if a.target == "screen" else "reflectance"): a.reflectance_unc / R, "lens transmission": a.transmission_unc / T,
           "f-number (enters squared)": 2 * a.fnum_unc / N, "luminous efficacy": a.efficacy_unc / eta,
           "effective wavelength": a.wavelength_unc / a.wavelength, "conversion gain K (fit)": K_sd / K}
    tot = math.sqrt(sum(v ** 2 for v in rel.values()))
    return {"inputs": {"illuminance_lux": E, "meter": a.meter, "target": a.target, "reflectance": R, "transmission": T, "f_number": N,
                       "efficacy_lm_per_w": eta, "wavelength_nm": a.wavelength, "pixel_pitch_um": DS["pixel_pitch_um"],
                       "exposure_ms": t_ms},
            "steps": {"1_illuminance_lux": E, "2_luminance_cd_m2": L, "3_image_plane_lux": E_img, "4_irradiance_w_m2": irr,
                      "5_photon_energy_j": e_ph, "6_photons_per_pixel_per_s": ph_s, "photons_in_exposure": photons,
                      "7_electrons": electrons, "8_qe": qe},
            "relative_uncertainty": rel, "total_relative_uncertainty": tot, "qe": qe, "qe_sd": qe * tot,
            "most_sensitive": max(rel, key=rel.get)}


def plot_ptc(res, t, mean, sig, tnoise, spatial, var, snr, m_lin, c_lin, lin, slope, icpt, shot, s_cross, ip):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    L = res["linearity"]; P = res["ptc"]; S = res["snr"]
    # 1. mean against exposure, fit, error bars from the temporal noise
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.errorbar(t, mean, yerr=tnoise, fmt="o", ms=4, capsize=3, label="mean of (A+B)/2, error bar = temporal noise")
    tt = np.linspace(0, t[lin].max() * 1.05, 50)
    ax.plot(tt, m_lin * tt + c_lin, "r-", lw=1, label="fit: %.1f DN/ms x t + %.1f DN, R$^2$ = %.6f" % (m_lin, c_lin, L["r2"]))
    ax.plot(L["max_dev_at_ms"], m_lin * L["max_dev_at_ms"] + c_lin, "kx", ms=10,
            label="worst deviation %.3f %% of full scale at %.3g ms" % (L["max_dev_pct_fs"], L["max_dev_at_ms"]))
    ax.plot(t, spatial, "s-", ms=3, color="tab:green", label="spatial spread (std over the region)")
    ax.plot(t, tnoise, "^-", ms=3, color="tab:orange", label="temporal noise")
    ax.set_xlabel("exposure (ms)"); ax.set_ylabel("DN (12-bit)"); ax.set_title("Linearity, central 100 x 100", fontsize=10)
    ax.legend(fontsize=7); fig.tight_layout(); fig.savefig(out("ptc_linearity.png"), dpi=120); plt.close(fig)
    # 2. SNR against signal, log-log, crossover marked
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    past = (sig > 0.5 * sig[ip]) & (var < 0.9 * (slope * sig + icpt))       # beyond full well: noise collapses, SNR meaningless
    ok = (sig > 0) & ~past
    ax.loglog(sig[ok], snr[ok], "o", ms=4, label="SNR = signal / temporal noise")
    if past.any():
        ax.loglog(sig[past], snr[past], "o", ms=4, mfc="none", mec="0.6", label="past full well (noise clipped, not real SNR)")
    ss = np.logspace(np.log10(max(sig[ok].min(), 0.1)), np.log10(sig[sig > 0].max()), 100)
    K = P["K_e_per_dn"]; rd = P["read_noise_e_used"] / K
    ax.loglog(ss, ss / np.sqrt(rd ** 2 + ss / K), "k-", lw=0.8, label="model: S / sqrt(read$^2$ + S/K)")
    ax.axvline(s_cross, color="r", ls="--", lw=1, label="read = shot noise at %.0f DN" % s_cross)
    ax.axvspan(ss[0], s_cross, color="#fdd", alpha=0.5, label="read-noise limited")
    ax.axvspan(s_cross, ss[-1], color="#dfd", alpha=0.5, label="shot-noise limited (slope 1/2)")
    ax.plot(S["peak_at_signal_dn"], S["peak"], "k*", ms=12, label="peak %.0f = %.1f dB at %.3g ms" % (S["peak"], S["peak_db"], S["peak_at_ms"]))
    ax.set_xlabel("signal above dark (DN)"); ax.set_ylabel("SNR"); ax.set_title("SNR against signal", fontsize=10)
    ax.legend(fontsize=7, loc="upper left"); fig.tight_layout(); fig.savefig(out("ptc_snr.png"), dpi=120); plt.close(fig)
    # 3. temporal variance against signal (photon transfer), fit over the shot-limited region
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.plot(sig, var, "o", ms=4, label="temporal variance = var(A-B)/2")
    ax.plot(sig[shot], var[shot], "o", ms=6, mfc="none", mec="r", label="points in the fit")
    xx = np.linspace(0, sig.max(), 50)
    ax.plot(xx, slope * xx + icpt, "r-", lw=1,
            label="slope %.4f DN$^2$/DN -> K = %.2f e$^-$/DN; intercept %.1f DN$^2$" % (slope, K, icpt))
    ax.axvline(P["full_well_dn"], color="k", ls=":", lw=1, label="leaves the line: full well %.0f DN = %.0f e$^-$" % (P["full_well_dn"], P["full_well_e"]))
    ax.set_xlabel("signal above dark (DN)"); ax.set_ylabel("variance (DN$^2$)"); ax.set_title("Photon transfer: variance against signal", fontsize=10)
    ax.legend(fontsize=7); fig.tight_layout(); fig.savefig(out("ptc_variance.png"), dpi=120); plt.close(fig)
    # 4. temporal noise and spatial spread against exposure
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.plot(t, tnoise, "o-", ms=4, label="temporal noise: std(A-B)/sqrt 2, slow flicker removed")
    if "temporal_noise_raw_dn" in res["points"][0]:
        ax.plot(t, [p["temporal_noise_raw_dn"] for p in res["points"]], ".:", color="tab:blue", alpha=0.5, label="same, raw")
    ax.plot(t, spatial, "s-", ms=4, label="spatial spread: std of (A+B)/2 (adds the fixed pattern)")
    ax.set_xlabel("exposure (ms)"); ax.set_ylabel("DN"); ax.set_title("Temporal noise and spatial spread", fontsize=10)
    ax.legend(fontsize=7); fig.tight_layout(); fig.savefig(out("ptc_noise.png"), dpi=120); plt.close(fig)
    print("saved %s, ptc_snr.png, ptc_variance.png, ptc_noise.png" % out("ptc_linearity.png"))


def write_report(r, a):
    L, P, S, D, Q = r["linearity"], r["ptc"], r["snr"], r["dynamic_range"], r["qe"]
    lines = ["# Part 1b: what the sensor is", "",
             "Central 100 x 100 region (%s), 12-bit, LVDS at 40 MHz CLK_IN. One exposure sweep, two frames per step." % r["roi"], "",
             "| Exposure (ms) | Mean (DN) | Signal (DN) | Temporal noise (DN) | (raw std(A-B)/√2) | B vs A brightness | Spatial spread (DN) | SNR |",
             "|---|---|---|---|---|---|---|---|"]
    for p in r["points"]:
        lines.append("| %.4f | %.1f | %.1f | %.2f | %.2f | %+.2f %% | %.2f | %.1f |" % (p["exposure_ms"], p["mean_dn"], p["signal_dn"],
                     p["temporal_noise_dn"], p["temporal_noise_raw_dn"], p["b_over_a_brightness_pct"], p["spatial_spread_dn"], p["snr"]))
    lines += ["", "Temporal noise: %s. Raw values in brackets. Dark frames: %.2f DN corrected, %.2f DN raw (no light, no "
              "flicker: the correction leaves real pixel noise alone)." % (r["noise_method"], r["dark"]["temporal_noise_dn"],
                                                                          r["dark"]["temporal_noise_raw_dn"])]
    ds = r["datasheet"]
    lines += ["", "| Quantity | Measured | Datasheet |", "|---|---|---|",
              "| Linearity R² | %.6f | |" % L["r2"],
              "| Worst deviation | %.3f %% of full scale (4095 DN) at %.3g ms | |" % (L["max_dev_pct_fs"], L["max_dev_at_ms"]),
              "| Peak SNR | %.0f = %.1f dB at %.3g ms (signal %.0f DN; shot limit √(S·K) = %.0f) | |" % (S["peak"], S["peak_db"], S["peak_at_ms"], S["peak_at_signal_dn"], S["peak_shot_limit"]),
              "| Read/shot crossover | %.0f DN | |" % S["read_shot_crossover_dn"],
              "| Shot-limited SNR slope (log-log) | %.2f | 0.5 |" % S["shot_slope_measured"],
              "| Conversion gain K | %.2f ± %.2f e⁻/DN (%.3f DN/e⁻) | %.1f e⁻/DN (%.1f LSB/e⁻) |" % (P["K_e_per_dn"], P["K_sd"], 1 / P["K_e_per_dn"], ds["K_e_per_dn"], ds["conv_factor_lsb_per_e"]),
              "| Read noise, fit intercept | %.2f ± %.2f DN = %.1f e⁻ | %d e⁻ |" % (P["read_noise_dn_fit"], P["read_noise_dn_fit_sd"], P["read_noise_e_fit"], ds["dark_noise_e"]),
              "| Read noise, dark frames | %.2f DN = %.1f e⁻ | %d e⁻ |" % (P["read_noise_dn_dark"], P["read_noise_e_dark"], ds["dark_noise_e"]),
              "| Full well | %.0f ± %.0f DN = %.0f ± %.0f e⁻ | %d e⁻ |" % (P["full_well_dn"], P["full_well_dn_sd"], P["full_well_e"], P["full_well_e_sd"], ds["full_well_e"]),
              "| Dynamic range | %.0f : 1 = %.1f dB (with the dark-frame read noise: %.0f : 1 = %.1f dB) | %d dB |" % (D["ratio"], D["db"], D["ratio_dark_read_noise"], D["db_dark_read_noise"], ds["dynamic_range_db"]),
              "| QE (white target) | %.0f ± %.0f %% | %s |" % (100 * Q["qe"], 100 * Q["qe_sd"], ds["qe_note"]), "",
              "Read noise used for the dynamic range: %s." % P["read_noise_source"], "",
              "Full well: %s. Saturated plateau %.0f DN: %s." % (P["full_well_how"], P["plateau_mean_dn"], P["plateau_limit"]), "",
              "Read noise, two routes: %.2f ± %.2f DN (fit intercept, an extrapolation to zero signal) vs %.2f DN (dark frames, measured "
              "directly): they differ by %.0f %% = %.1f standard deviations of the intercept, so they %s." % (
                  P["read_noise_dn_fit"], P["read_noise_dn_fit_sd"], P["read_noise_dn_dark"],
                  100 * (P["read_noise_dn_fit"] / P["read_noise_dn_dark"] - 1), P["read_noise_routes_sigma"],
                  "agree within the fit's uncertainty" if P["read_noise_routes_sigma"] <= 2 else "do not agree within the fit's uncertainty"), "",
              "Peak SNR is taken over the points still on the photon-transfer line. Past the onset of saturation mean / noise keeps "
              "rising (%.0f at %.3g ms) only because the response compresses and the noise shrinks, not because the pixel improves." % (
                  S["highest_mean_over_noise_any_point"], S["highest_at_ms"]), "",
              "## QE chain", "", "| Step | Value | Assumption (relative uncertainty) |", "|---|---|---|"]
    st, inp, rel = Q["steps"], Q["inputs"], Q["relative_uncertainty"]
    if inp.get("target") == "screen":
        lines += ["| 1. Illuminance at the screen | %.0f lx | meter flat against the white screen, %s (±%.0f %%) |" % (st["1_illuminance_lux"], inp["meter"], 100 * rel["illuminance (meter)"]),
                  "| 2. Screen luminance E/π | %.1f cd/m² | a large emitter against the meter gives E = π·L if it is Lambertian; an LCD is brighter straight on (±%.0f %%) |" % (st["2_luminance_cd_m2"], 100 * rel["screen: Lambertian emitter"])]
    else:
        lines += ["| 1. Illuminance on the target | %.0f lx | measured with %s (±%.0f %%) |" % (st["1_illuminance_lux"], inp["meter"], 100 * rel["illuminance (meter)"]),
                  "| 2. Target luminance E·R/π | %.1f cd/m² | white paper reflectance R = %.2f (±%.0f %%) |" % (st["2_luminance_cd_m2"], inp["reflectance"], 100 * rel["reflectance"])]
    lines += [
              "| 3. Image-plane illuminance π·L·T/(4N²) | %.2f lx | lens f/%.1f (±%.0f %% on N²), transmission T = %.2f (±%.0f %%) |" % (st["3_image_plane_lux"], inp["f_number"], 100 * rel["f-number (enters squared)"], inp["transmission"], 100 * rel["lens transmission"]),
              "| 4. Irradiance = lux / efficacy | %.3g W/m² | luminous efficacy %.0f lm/W (±%.0f %%) |" % (st["4_irradiance_w_m2"], inp["efficacy_lm_per_w"], 100 * rel["luminous efficacy"]),
              "| 5. Photon energy hc/λ | %.3g J | λ = %.0f nm (±%.0f %%) |" % (st["5_photon_energy_j"], inp["wavelength_nm"], 100 * rel["effective wavelength"]),
              "| 6. Photons per pixel per second | %.3g | pixel %.1f µm square (datasheet) |" % (st["6_photons_per_pixel_per_s"], inp["pixel_pitch_um"]),
              "| Photons in %.3g ms | %.0f | |" % (inp["exposure_ms"], st["photons_in_exposure"]),
              "| 7. Electrons = signal × K | %.0f | K from the fit (±%.0f %%) |" % (st["7_electrons"], 100 * rel["conversion gain K (fit)"]),
              "| 8. QE | %.1f %% ± %.1f %% | total ±%.0f %% |" % (100 * Q["qe"], 100 * Q["qe_sd"], 100 * Q["total_relative_uncertainty"]), "",
              "Most sensitive assumption: **%s**." % Q["most_sensitive"], "",
              "Lens: Marshall V-4406.3-2.0-IRC (6.3 mm, fixed f/2.0 iris, 5 elements, IR-cut at 660 nm; schematic, `Sensor and lens.md`). "
              "Sensor: monochrome CMV300 - no 2 x 2 colour-filter pattern in the images (the four phases of each 2 x 2 block agree "
              "within 0.7 %), so the QE compares with the monochrome curve and no colour-filter factor enters.", "",
              "Plots: `ptc_linearity.png`, `ptc_snr.png`, `ptc_variance.png`, `ptc_noise.png`."]
    with open(out("ptc_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines[-30:]))
    print("saved %s" % out("ptc_report.md"))


# ----------------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("eye"); p.add_argument("--reads", type=int, default=8); p.add_argument("--settle", type=float, default=0.003)
    p = sub.add_parser("bandwidth"); p.add_argument("--frames", type=int, default=100); p.add_argument("--seconds", type=float, default=5)
    p.add_argument("--exp", type=float, default=1.0)
    p = sub.add_parser("rate"); p.add_argument("--seconds", type=float, default=30.0); p.add_argument("--exp", type=float, default=2.3)
    p.add_argument("--chunk", type=int, default=32)
    p = sub.add_parser("xport"); p.add_argument("step", choices=["par", "lvds", "compare"])
    p.add_argument("--exp", type=float, default=10.0); p.add_argument("--frames", type=int, default=16)
    p = sub.add_parser("ptc"); p.add_argument("--tsat", type=float, default=None, help="saturation exposure in ms (skip the search)")
    p.add_argument("--max-ms", type=float, default=2000.0); p.add_argument("--steps", type=int, default=15)
    sub.add_parser("dark")
    p = sub.add_parser("analyze")
    p.add_argument("--no-detrend", action="store_true", help="temporal noise = plain std(A-B)/sqrt 2 (no flicker correction)")
    p.add_argument("--sweep", default=out("ptc_sweep.npz")); p.add_argument("--dark", default=out("ptc_dark.npz"))
    p.add_argument("--lux", type=float, required=True, help="illuminance on the target, lux")
    p.add_argument("--lux-unc", type=float, default=0.15, help="relative uncertainty of the meter (phone app: ~0.15)")
    p.add_argument("--meter", default="phone light-meter app")
    p.add_argument("--fnum", type=float, default=2.0,
                   help="lens f-number (default 2.0: Marshall V-4406.3-2.0-IRC, 6.3 mm, fixed f/2.0 iris - 'Sensor and lens.md')")
    p.add_argument("--fnum-unc", type=float, default=0.05, help="absolute uncertainty of the f-number marking... as a fraction x N")
    p.add_argument("--target", choices=["paper", "screen"], default="paper",
                   help="paper: white paper lit by a lamp, lux measured ON the paper (step 2 = E x R / pi); screen: a white "
                        "full-screen image on a display, lux measured with the meter flat AGAINST the screen (step 2 = E / pi, "
                        "Lambertian-emitter assumption, R = 1 +/- 25 %%)")
    p.add_argument("--reflectance", type=float, default=None); p.add_argument("--reflectance-unc", type=float, default=None)
    p.add_argument("--transmission", type=float, default=0.90); p.add_argument("--transmission-unc", type=float, default=0.05)
    p.add_argument("--efficacy", type=float, default=300.0, help="luminous efficacy of the source's radiation, lm/W (white LED ~300)")
    p.add_argument("--efficacy-unc", type=float, default=50.0)
    p.add_argument("--wavelength", type=float, default=550.0); p.add_argument("--wavelength-unc", type=float, default=30.0)
    a = ap.parse_args()
    if a.cmd == "analyze":
        a.fnum_unc = a.fnum_unc * a.fnum          # given as a fraction of N
        scr = a.target == "screen"
        if a.reflectance is None: a.reflectance = 1.0 if scr else 0.80
        if a.reflectance_unc is None: a.reflectance_unc = 0.25 if scr else 0.10
    {"status": cmd_status, "eye": cmd_eye, "bandwidth": cmd_bandwidth, "rate": cmd_rate, "xport": cmd_xport,
     "ptc": cmd_ptc, "dark": cmd_dark, "analyze": cmd_analyze}[a.cmd](a)


if __name__ == "__main__":
    main()
