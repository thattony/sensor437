#!/usr/bin/env python3
r"""
final_part2.py - Final Project Part 2: six sensors on one timeline (2a) and closed-loop tracking (2b).
LVDS bit file with the Part 2 hardware (design ID 0xEC437008: hdl/Sensor_Sequencer.v, hdl/Motor_PWM.v).
Every command saves JSON / NPZ / PNG in ../results/. Run on the lab PC from U:\\ece437\\final\\python.

  THE DEMO IN ONE COMMAND:  ..\demo.bat   (= python final_part2.py demo)  - every step below in order, with prompts.
    python final_part2.py setup                           once per bench: motor supply V/A (E3631A +6V), finds the LEDs, the
                                                          threshold, the motor direction and the smallest moving duty
                                                          -> results/rig_config.json (used by every command), setup.png
    python final_part2.py summary                         every TA check's numbers -> results/demo_summary.md
    python final_part2.py supply-off                      E3631A output OFF (emergency / end of session)
  2a. Six sensors, one timeline
    python final_part2.py sensors [--seconds 30]          all six at their maximum rates WHILE the camera streams 648 x 488
                                                          (live table: value + measured rate), frame markers, ack errors,
                                                          drops, interval histogram -> results/sensors.json, sensors_jitter.png
    python final_part2.py sensors --temp-hz 100 [--seconds 10]
                                                          the temperature sensor polled at 100 Hz: repeated values
                                                          -> results/sensors_temp100.json
  2b. Closed-loop tracking (Pmod DHB1 on PMOD J1 or J2, pins 1/2 = EN/DIR)
    python final_part2.py motor --duty 0.4 --ms 50 [--dir -1]   one hardware-timed burst (bench check: wiring, direction)
    python final_part2.py jitter [--seconds 5]            motor off, target still: centroid jitter -> results/jitter.json
    python final_part2.py actuator [--duties 0.25,0.35,0.5] [--bursts 20,40] [--reps 5]
                                                          repeatable bursts both directions, image displacement of a fixed
                                                          reference after settling, onset delay, same-direction vs reversal
                                                          -> results/actuator.json, actuator.png
    python final_part2.py speed --name slow|fast [--seconds 15]  motor disarmed, camera held fixed: the target's image speed
                                                          along the path (for the lag term) -> results/speed_<name>.json
    python final_part2.py track --name stationary|slow|fast [--seconds 30]
                                                          the closed loop; press M in the console each time the target
                                                          passes a mark -> results/track_<name>.json/.npz/.png
    python final_part2.py latency [--changes 10]          tracking on; make abrupt target changes: frame -> command ->
                                                          first camera motion -> results/latency.json, latency.png
    python final_part2.py budget                          error budget from the files above (no board) -> results/error_budget.md
  Common options: --axis x|y (controlled image axis), --sign +1|-1 (which DIR moves the image toward +axis),
  --exp MS (exposure), --thr DN (bright threshold, 8-bit scale), --ref-rows A:B (rows where the fixed reference is),
  --target-rows A:B (rows searched for the target), --pmod-ch2 (DHB1 channel 2: pins 7/8).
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
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

COLS, ROWS = 648, 488
OKCLK_HZ = 100.8e6
DESIGN_ID_P2 = 0xEC437008

# ---- endpoints (hdl/SensorBoard_Top.v) ------------------------------------------------------------
EP_SEQ_CFG, EP_SEQ_P01, EP_SEQ_P23, EP_SEQ_P45 = 0x08, 0x09, 0x0A, 0x0B
EP_MOT_CMD, EP_MOT_CFG, EP_MOT_PER = 0x0C, 0x0D, 0x0E
EP_SEQ_STATUS, EP_MOT_STATUS, EP_TS = 0x30, 0x31, 0x32
EP_RECORDS = 0xA2
SEQ_POLL, SEQ_OWN0, SEQ_OWN1, SEQ_FRAMES, SEQ_MOTOR, SEQ_CLEAR = 1, 2, 4, 8, 16, 32

# ---- the six sensors (hdl/Sensor_Sequencer.v table) -----------------------------------------------
SENSORS = [  # id, name, target Hz, unit
    (0, "ADT7420 temperature", 1000.0 / 240, "°C"),
    (1, "HTS221 humidity", 12.5, "%RH"),
    (2, "LPS35HW pressure", 75.0, "hPa"),
    (3, "AD7156 capacitance", 50.0, "code"),
    (4, "LSM303 magnetometer", 220.0, "gauss"),
    (5, "LSM303 accelerometer", 400.0, "g"),
]
ID_FRAME, ID_MOTOR = 6, 7
REC_DTYPE = None        # numpy structured dtype, made on first use


def out(name):
    os.makedirs(RESULTS, exist_ok=True)
    return os.path.join(RESULTS, name)


def save_json(name, obj):
    with open(out(name), "w") as f:
        json.dump(obj, f, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    print("saved %s" % out(name))


def load_json(name):
    p = out(name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def s16(v):
    return v - 65536 if v >= 32768 else v


# ====================================================================================================
# Telemetry: the record pipe
# ====================================================================================================
class Telemetry:
    """Drains PipeOut 0xA2 (16-byte records) and unwraps the 32-bit timestamps onto one 64-bit timeline."""

    def __init__(self, cam):
        import numpy as np
        global REC_DTYPE
        self.cam = cam
        self.np = np
        if REC_DTYPE is None:
            REC_DTYPE = np.dtype([("w0", "<u4"), ("ts", "<u4"), ("pl", "u1", (8,))])
        self.t_last = None          # unwrapped (int) timestamp of the newest record
        self.chunks = []
        self.status_last = 0

    # ---- sensor configuration through u_i2c (100 kHz), before the hand-over ---------------------
    def configure_sensors(self, verbose=True):
        sb = self.cam
        sb.wire_in(EP_SEQ_CFG, 0)                    # u_i2c owns both buses
        ok_all = True

        def chk(name, addr, reg, want, bus):
            nonlocal ok_all
            d, info = sb.i2c_read(addr, reg, 1, bus=bus)
            good = (info["acks"] == 0 and d[0] == want)
            ok_all &= good
            if verbose:
                print("  %-22s ID reg 0x%02X = 0x%02X (want 0x%02X) %s" % (name, reg, d[0], want, "OK" if good else "CHECK"))

        def wr(addr, reg, val, bus):
            nonlocal ok_all
            info = sb.i2c_write(addr, reg, val, bus=bus)
            ok_all &= (info["acks"] == 0)

        chk("ADT7420", 0x48, 0x0B, 0xCB, 0)
        wr(0x48, 0x03, 0x80, 0)                      # 16-bit, continuous: a new conversion every 240 ms
        chk("HTS221", 0x5F, 0x0F, 0xBC, 0)
        wr(0x5F, 0x20, 0x87, 0)                      # PD = 1, BDU = 1, ODR = 12.5 Hz
        chk("LPS35HW", 0x5C, 0x0F, 0xB1, 0)
        wr(0x5C, 0x10, 0x52, 0)                      # ODR = 75 Hz, BDU = 1
        chk("AD7156", 0x48, 0x0F, 0x19, 1)           # default config: both channels, continuous
        chk("LSM303 magnetometer", 0x1E, 0x0A, 0x48, 1)
        wr(0x1E, 0x00, 0x1C, 1)                      # CRA: DO = 111 -> 220 Hz
        wr(0x1E, 0x01, 0x20, 1)                      # CRB: +-1.3 gauss, 1100 LSB/gauss (XY), 980 (Z)
        wr(0x1E, 0x02, 0x00, 1)                      # MR: continuous conversion
        wr(0x19, 0x20, 0x77, 1)                      # CTRL_REG1_A: 400 Hz, XYZ on (no WHO_AM_I on the accelerometer)
        wr(0x19, 0x23, 0x88, 1)                      # CTRL_REG4_A: BDU, +-2 g, high resolution
        d, info = sb.i2c_read(0x19, 0x20, 1, bus=1)
        ok_all &= (d[0] == 0x77)
        if verbose:
            print("  %-22s CTRL_REG1_A read back 0x%02X (want 0x77) %s" % ("LSM303 accelerometer", d[0], "OK" if d[0] == 0x77 else "CHECK"))
        # HTS221 calibration (16 bytes from 0x30, auto-increment = bit 7 of the sub-address)
        cal = []
        for r in range(0x30, 0x40, 4):
            d, _ = sb.i2c_read(0x5F, 0x80 | r, 4, bus=0)
            cal += d
        self.hts_cal = cal
        return ok_all

    def start(self, poll=True, frames=True, motor=True, temp_period_ms=None):
        p0 = 0 if temp_period_ms is None else int(round(temp_period_ms * 10))
        self.cam.wire_in(EP_SEQ_P01, p0, update=False)
        self.cam.wire_in(EP_SEQ_P23, 0, update=False)
        self.cam.wire_in(EP_SEQ_P45, 0, update=False)
        self.cam.wire_in(EP_SEQ_CFG, SEQ_CLEAR)      # empties the FIFO, zeroes sequence numbers
        time.sleep(0.002)
        cfg = (SEQ_POLL | SEQ_OWN0 | SEQ_OWN1 if poll else 0) | (SEQ_FRAMES if frames else 0) | (SEQ_MOTOR if motor else 0)
        self.cam.wire_in(EP_SEQ_CFG, cfg)
        self.t_last = None
        self.chunks = []

    def stop(self):
        self.cam.wire_in(EP_SEQ_CFG, 0)

    def status(self):
        s = self.cam.wire_out(EP_SEQ_STATUS)
        self.status_last = s
        return {"present": bool(s >> 31), "missed": (s >> 24) & 0x7F, "dropped": (s >> 16) & 0xFF,
                "overflow": bool(s & 0x8000), "fill_words": s & 0x1FFF}

    def drain(self):
        """Read every whole record now in the FIFO; returns them (structured array with an int64 't' column)."""
        np = self.np
        st = self.status()
        n = st["fill_words"] // 4
        if n == 0:
            return None
        buf = self.cam.read_pipe(n * 16, addr=EP_RECORDS)
        raw = np.frombuffer(bytes(buf), dtype=REC_DTYPE)
        ts = raw["ts"].astype(np.int64)
        t = np.empty(n, dtype=np.int64)
        last = self.t_last if self.t_last is not None else int(ts[0])
        for i in range(n):           # records are only roughly time-ordered (a sensor is stamped at its START): signed delta
            d = ((int(ts[i]) - (last & 0xFFFFFFFF) + 0x80000000) & 0xFFFFFFFF) - 0x80000000
            last = last + d
            t[i] = last
        self.t_last = int(max(t.max(), self.t_last or 0))
        rec = {"id": (raw["w0"] >> 24).astype(np.int16), "flags": ((raw["w0"] >> 20) & 0xF).astype(np.int8),
               "len": ((raw["w0"] >> 16) & 0xF).astype(np.int8), "seq": (raw["w0"] & 0xFFFF).astype(np.int32),
               "t": t, "pl": raw["pl"].copy()}
        self.chunks.append(rec)
        return rec

    def all(self):
        np = self.np
        if not self.chunks:
            return {"id": np.zeros(0, np.int16), "flags": np.zeros(0, np.int8), "len": np.zeros(0, np.int8),
                    "seq": np.zeros(0, np.int32), "t": np.zeros(0, np.int64), "pl": np.zeros((0, 8), np.uint8)}
        return {k: np.concatenate([c[k] for c in self.chunks]) for k in self.chunks[0]}

    def now(self):
        """The FPGA's timestamp counter now (unwrapped against the records)."""
        ts = self.cam.wire_out(EP_TS)
        if self.t_last is None:
            return ts
        d = ((ts - (self.t_last & 0xFFFFFFFF) + 0x80000000) & 0xFFFFFFFF) - 0x80000000
        return self.t_last + d

    # ---- payload decoding --------------------------------------------------------------------------
    def value(self, sid, pl):
        b = [int(x) for x in pl]
        if sid == 0:
            return s16((b[0] << 8) | b[1]) / 128.0
        if sid == 1:
            return self._hts_rh(s16(b[0] | (b[1] << 8)))
        if sid == 2:
            p = b[0] | (b[1] << 8) | (b[2] << 16)
            if p & 0x800000:
                p -= 1 << 24
            return p / 4096.0
        if sid == 3:
            return ((b[1] << 8) | b[2]) >> 4
        if sid == 4:
            x, z, y = s16((b[0] << 8) | b[1]), s16((b[2] << 8) | b[3]), s16((b[4] << 8) | b[5])
            return math.sqrt((x / 1100.0) ** 2 + (y / 1100.0) ** 2 + (z / 980.0) ** 2)
        if sid == 5:
            x, y, z = (s16(b[0] | (b[1] << 8)) >> 4, s16(b[2] | (b[3] << 8)) >> 4, s16(b[4] | (b[5] << 8)) >> 4)
            return math.sqrt(x * x + y * y + z * z) / 1000.0
        return float("nan")

    def _hts_rh(self, h_out):
        c = getattr(self, "hts_cal", None)
        if not c or len(c) < 16:
            return float(h_out)
        h0, h1 = c[0] / 2.0, c[1] / 2.0
        h0_t0 = s16(c[6] | (c[7] << 8))
        h1_t0 = s16(c[10] | (c[11] << 8))
        if h1_t0 == h0_t0:
            return float(h_out)
        return h0 + (h1 - h0) * (h_out - h0_t0) / (h1_t0 - h0_t0)


def accel_xyz(pl):
    """LSM303 accelerometer payload rows (N x 8) -> N x 3 in g (12-bit, 1 mg/LSB at +-2 g HR)."""
    import numpy as np
    p = pl.astype(np.int32)
    v = np.stack([p[:, 0] | (p[:, 1] << 8), p[:, 2] | (p[:, 3] << 8), p[:, 4] | (p[:, 5] << 8)], 1)
    v = np.where(v >= 32768, v - 65536, v) >> 4
    return v / 1000.0


# ====================================================================================================
# Motor
# ====================================================================================================
class Motor:
    """Pmod DHB1 channel through hdl/Motor_PWM.v. Every command is one UpdateWireIns; the FPGA applies it at a
    recorded clock edge (motor record, id 7) and drops EN on a stale command (watchdog) or at the end of a burst."""

    def __init__(self, cam, pwm_hz=200, watchdog_ms=150, ch2=False, sign=+1):
        self.cam, self.sign = cam, sign
        self.tog = 0
        self.cfg_base = ((watchdog_ms & 0xFF) << 16) | ((1 << 24) if ch2 else 0)
        cam.wire_in(EP_MOT_PER, int(round(OKCLK_HZ / pwm_hz)), update=False)
        cam.wire_in(EP_MOT_CMD, 0, update=False)
        cam.wire_in(EP_MOT_CFG, self.cfg_base)          # disarmed
        self.pwm_hz = pwm_hz
        self.armed = False

    def arm(self, on=True, burst_ms=0.0):
        self.burst_ms = burst_ms
        v = self.cfg_base | (int(round(burst_ms * 10)) & 0xFFFF) | ((1 << 31) if on else 0)
        self.cam.wire_in(EP_MOT_CFG, v)
        self.armed = on

    def command(self, drive, tag=0, burst=False):
        """drive in [-1, 1]: sign = image direction (+ moves the image toward +axis with --sign set right), |drive| = duty."""
        duty = int(round(min(1.0, abs(drive)) * 4095))
        en = 1 if duty > 0 else 0
        direction = 1 if (drive * self.sign) > 0 else 0
        self.tog ^= 1
        v = (duty & 0xFFF) | (direction << 12) | (en << 13) | ((1 if burst else 0) << 14) | (self.tog << 15) | ((tag & 0xFFFF) << 16)
        self.cam.wire_in(EP_MOT_CMD, v)

    def stop(self, tag=0):
        self.command(0.0, tag)

    def status(self):
        s = self.cam.wire_out(EP_MOT_STATUS)
        return {"duty": s & 0xFFF, "dir": (s >> 12) & 1, "driving": (s >> 13) & 1, "burst": (s >> 14) & 1,
                "dead": (s >> 15) & 1, "watchdog_stop": (s >> 16) & 1, "applied": (s >> 24) & 0xFF}


def motor_records(rec):
    """Motor records -> dict of arrays: t, duty (0..1), flags, tag."""
    import numpy as np
    m = rec["id"] == ID_MOTOR
    pl = rec["pl"][m].astype(np.int64)
    return {"t": rec["t"][m], "duty": (pl[:, 0] | ((pl[:, 1] & 0xF) << 8)) / 4095.0, "flags": pl[:, 2],
            "tag": pl[:, 3] | (pl[:, 4] << 8), "driving": (pl[:, 2] & 1).astype(bool), "dir": ((pl[:, 2] >> 1) & 1)}


def frame_markers(rec):
    import numpy as np
    m = rec["id"] == ID_FRAME
    pl = rec["pl"][m].astype(np.int64)
    return {"t": rec["t"][m], "count": pl[:, 0] | (pl[:, 1] << 8), "seq": pl[:, 2] | (pl[:, 3] << 8),
            "rows": pl[:, 4] | (pl[:, 5] << 8), "streamed": (pl[:, 6] & 1).astype(bool)}


# ====================================================================================================
# The rig: camera stream + telemetry + motor
# ====================================================================================================
# ====================================================================================================
# Bench supply: HP/Agilent E3631A, +6 V output (P6V) -> Pmod DHB1 VM (motor power)
# ====================================================================================================
SUPPLY_V_MAX, SUPPLY_A_MAX = 6.0, 1.5       # the gearmotor is a 6 V part; 1.5 A = the limit Lab 8 used with this motor
SUPPLY_V_DEFAULT, SUPPLY_A_DEFAULT = 6.0, 1.5   # Lab 8 settings for this motor + DHB1 + E3631A


def find_e3631a(rm, timeout_ms=1500):
    """(instrument, resource) for the E3631A or (None, None). Tries the port it was found on last time first (saved in
    rig_config.json), so the empty serial ports, which never answer, are only probed when it has moved."""
    known = (load_config() or {}).get("supply_res")
    try:
        res_list = list(rm.list_resources())
    except Exception:
        res_list = []
    order = ([known] if known in res_list else []) + [r for r in res_list if r != known]
    for res in order:
        try:
            inst = rm.open_resource(res, open_timeout=500)
            inst.timeout = timeout_ms
            idn = inst.query("*IDN?").strip()
            if "E3631A" in idn:
                if res != known:
                    cfg = load_config() or {}
                    cfg["supply_res"] = res
                    save_config(cfg)
                return inst, res
            inst.close()
        except Exception:
            try:
                inst.close()
            except Exception:
                pass
    return None, None


class Supply:
    """E3631A over VISA (found by *IDN?, RS-232 on this bench). P6V carries the motor; P25V/N25V are set to 0 V because
    OUTPut ON switches all three outputs. The output is ON only while a command is driving the rig, and goes OFF on
    every exit path: close(), Rig.close(), and an atexit hook (Ctrl+C or a crash)."""
    _all = []

    def __init__(self, volts, amps, verbose=True):
        if not (0.5 <= volts <= SUPPLY_V_MAX):
            raise ValueError("motor supply %.2f V outside 0.5 .. %.1f V" % (volts, SUPPLY_V_MAX))
        if not (0.01 <= amps <= SUPPLY_A_MAX):
            raise ValueError("current limit %.3f A outside 0.01 .. %.1f A" % (amps, SUPPLY_A_MAX))
        import pyvisa
        self.rm = pyvisa.ResourceManager()
        self.ps, self.res = find_e3631a(self.rm)
        if self.ps is not None:
            self.ps.timeout = 3000
        if self.ps is None:
            raise RuntimeError("E3631A power supply not found (is it on, and its RS-232/USB cable connected?)")
        Supply._all.append(self)
        self.volts, self.amps = volts, amps
        self._w("SYSTem:REMote")
        self._w("*CLS")
        self._w("OUTPut:STATe OFF")
        for ch in ("P25V", "N25V"):
            self._w("INSTrument:SELect %s" % ch)
            self._w("VOLTage 0")
        self._w("APPLy P6V, %.3f, %.3f" % (volts, amps))
        rb = self.ps.query("APPLy? P6V").strip().strip('"').split(",")
        if abs(float(rb[0]) - volts) > 0.01 or abs(float(rb[1]) - amps) > 0.005:
            self.off()
            raise RuntimeError("E3631A P6V reads back %s, wanted %.3f V / %.3f A" % (rb, volts, amps))
        err = self.ps.query("SYSTem:ERRor?").strip()
        if verbose:
            print("supply: E3631A on %s, P6V set to %.2f V, current limit %.3f A, output OFF (%s)" % (self.res, volts, amps, err))

    def _w(self, cmd):
        self.ps.write(cmd)
        time.sleep(0.06)                     # the E3631A's RS-232 has no flow control worth trusting

    def on(self):
        self._w("OUTPut:STATe ON")
        if self.ps.query("OUTPut:STATe?").strip() not in ("1", "ON"):
            raise RuntimeError("E3631A output did not switch on")
        time.sleep(0.3)
        v, i = self.measure()
        print("supply: output ON, P6V %.3f V, %.3f A" % (v, i))
        if v < self.volts - 0.3:
            self.off()
            raise RuntimeError("P6V reads %.2f V with the motor idle: current limiting or a short - output switched OFF" % v)

    def off(self):
        try:
            self.ps.write("OUTPut:STATe OFF")
            time.sleep(0.06)
        except Exception as e:
            print("WARNING: could not switch the supply off (%s) - SWITCH IT OFF BY HAND" % e)

    def measure(self):
        v = float(self.ps.query("MEASure:VOLTage:DC? P6V"))
        i = float(self.ps.query("MEASure:CURRent:DC? P6V"))
        return v, i

    def close(self):
        if self.ps is None:
            return
        self.off()
        try:
            st = self.ps.query("OUTPut:STATe?").strip()
            print("supply: output %s" % ("OFF (confirmed)" if st in ("0", "OFF") else "reads '%s' - SWITCH IT OFF BY HAND" % st))
            self.ps.write("SYSTem:LOCal")
            self.ps.close()
        except Exception:
            pass
        self.ps = None


def _supplies_off():
    for s in Supply._all:
        if s.ps is not None:
            s.off()


import atexit                                # noqa: E402
atexit.register(_supplies_off)


# ---- rig configuration: what `setup` measured, reused by every later command ----------------------
CONFIG_KEYS = {"sign": 1, "thr": 200, "exp": 1.0, "ref_rows": None, "target_rows": None, "min_duty": 0.12, "kp": 0.002,
               "deadband": 6.0, "max_duty": 0.25, "supply_v": None, "supply_a": None, "pmod_ch2": False, "axis": "x",
               "travel_px": 200.0}


def load_config():
    return load_json("rig_config.json") or {}


def save_config(cfg):
    save_json("rig_config.json", cfg)


class Rig:
    def __init__(self, a, need_motor=True):
        import numpy as np
        from final_part1 import open_cam, lvds_up
        self.np = np
        self.a = a
        self.cam = open_cam()
        did = self.cam.design_id()
        if did != DESIGN_ID_P2:
            sys.exit("design ID 0x%08X: this is not the Part 2 bit file (want 0x%08X) - build it: ./build.sh --lvds" % (did, DESIGN_ID_P2))
        lvds_up(self.cam)
        self.tel = Telemetry(self.cam)
        self.mot = Motor(self.cam, pwm_hz=a.pwm_hz, watchdog_ms=a.watchdog_ms, ch2=a.pmod_ch2, sign=a.sign) if need_motor else None
        self.sup = None
        if need_motor:
            if a.supply_v and a.supply_a:
                self.sup = Supply(a.supply_v, a.supply_a)
            else:
                print("NOTE: no motor supply settings (run `setup`, or give --supply-v/--supply-a): the supply is NOT switched on")
        self.fb = self.cam.frame_blocks(ROWS) * 1024
        self.toff = ROWS * COLS * 3 // 2
        self.streaming = False

    def start_stream(self, poll=False, temp_period_ms=None):
        self.tel.start(poll=poll, frames=True, motor=True, temp_period_ms=temp_period_ms)
        self.cam.acq_start(rows=ROWS, clk40=True, exposure_ms=self.a.exp, free_run=True, trailer=True)
        self.cam.stream_on()
        self.streaming = True

    def stop_stream(self):
        if self.mot:
            self.arm(False)
        if self.streaming:
            self.cam.stream_off()
            self.cam.acq_stop()
            self.streaming = False
        self.tel.stop()

    def read(self, k=1):
        """k packed frames -> (raw8 k x frame_bytes view, trailer seqs)."""
        np = self.np
        raw = self.cam.read_stream(k, ROWS, unpack=False)
        tr = raw[:, self.toff:self.toff + 2].astype(np.int64)
        return raw, (tr[:, 0] | (tr[:, 1] << 8))

    def arm(self, on=True, burst_ms=0.0):
        """Motor power and arming together: supply ON then arm; disarm then supply OFF."""
        if on:
            if self.sup is not None and not getattr(self, "_sup_on", False):
                self.sup.on()
                self._sup_on = True
            self.mot.arm(True, burst_ms=burst_ms)
        else:
            if self.mot:
                self.mot.stop()
                self.mot.arm(False)
            if self.sup is not None and getattr(self, "_sup_on", False):
                self.sup.off()
                self._sup_on = False

    def close(self):
        try:
            self.stop_stream()
        finally:
            try:
                if self.sup is not None:
                    self.sup.close()
            finally:
                self.cam.close()


# ---- the fast 8-bit half-resolution view used by the detector -----------------------------------
def view8(raw8):
    """Packed LVDS frame -> 244 x 648 uint8 (even rows, top 8 of 12 bits). Lane order (Fig. 19): every 6 bytes are
    {row 2b px k, row 2b px 324+k, row 2b+1 px k, row 2b+1 px 324+k}; row 2b uses pixels 0 and 1 of each group."""
    import numpy as np
    g = raw8[:ROWS * COLS * 3 // 2].reshape(ROWS // 2, 324, 6)
    img = np.empty((ROWS // 2, COLS), dtype=np.uint8)
    img[:, :324] = (g[:, :, 0] >> 4) | ((g[:, :, 1] & 0x0F) << 4)     # pixel 0: bits 11:4
    img[:, 324:] = g[:, :, 2]                                         # pixel 1: bits 11:4 = byte 2
    return img


def parse_rows(s, default):
    if not s:
        return default
    a, b = s.split(":")
    return (int(a) // 2, int(b) // 2)            # full-frame rows -> view8 rows


class Detector:
    """Bright-target detector. A fixed threshold on brightness, not frame differencing, so the background moving
    across the image while the camera turns does not look like a target: only pixels above --thr count. A valid
    detection needs min_px..max_px bright pixels in the search band; the centroid is the intensity-weighted mean of
    (I - thr) over those pixels, in FULL-FRAME pixel units (x: 0..647, y: 0..487)."""

    def __init__(self, thr=200, min_px=4, max_px=8000, rows=None, axis="x"):
        self.thr, self.min_px, self.max_px, self.rows, self.axis = thr, min_px, max_px, rows, axis

    def find(self, img, rows=None):
        import numpy as np
        r = rows or self.rows or (0, img.shape[0])
        sub = img[r[0]:r[1]]
        m = sub > self.thr
        n = int(m.sum())
        if n < self.min_px or n > self.max_px:
            return None
        ys, xs = np.nonzero(m)
        w = sub[ys, xs].astype(np.float64) - self.thr
        sw = w.sum()
        x = float((xs * w).sum() / sw)
        y = float(((ys + r[0]) * w).sum() / sw) * 2.0 + 0.5          # view8 row -> full-frame row
        return {"x": x, "y": y, "n": n, "peak": int(sub[ys, xs].max())}

    def pos(self, d):
        return d["x"] if self.axis == "x" else d["y"]

    def center(self):
        return (COLS - 1) / 2.0 if self.axis == "x" else (ROWS - 1) / 2.0


# ---- live display (separate process: matplotlib never stalls the control loop) ------------------
def _display_proc(q, axis, title, kq=None):
    import matplotlib.pyplot as plt
    for k in [k for k in plt.rcParams if k.startswith("keymap.")]:
        plt.rcParams[k] = []                      # no matplotlib shortcuts: q must not close the window, s must not save
    plt.ion()
    fig, ax = plt.subplots(figsize=(8, 3.5))
    if kq is not None:                            # keys typed in the picture window go to the script like console keys
        def on_key(ev):
            try:
                if ev.key:
                    kq.put_nowait("\r" if ev.key == "enter" else ev.key.lower())
            except Exception:
                pass
        fig.canvas.mpl_connect("key_press_event", on_key)
    im = None
    while True:
        item = q.get()
        while not q.empty():
            item = q.get()
        if item is None:
            break
        img, det, ref, txt = item
        if im is None:
            im = ax.imshow(img, cmap="gray", vmin=0, vmax=255, extent=(0, COLS, ROWS, 0), aspect="auto")
            if axis == "x":
                ax.axvline((COLS - 1) / 2, color="c", lw=1)
            else:
                ax.axhline((ROWS - 1) / 2, color="c", lw=1)
            mk, = ax.plot([], [], "r+", ms=18, mew=2)
            rk, = ax.plot([], [], "yx", ms=12, mew=2)
            tx = ax.set_title(title, fontsize=9)
        im.set_data(img)
        mk.set_data(([det[0]], [det[1]]) if det else ([], []))
        rk.set_data(([ref[0]], [ref[1]]) if ref else ([], []))
        tx.set_text(txt)
        fig.canvas.draw_idle()
        plt.pause(0.001)
        if not plt.fignum_exists(fig.number):
            break


class Display:
    """Live picture in its own process. Keys typed into the picture window (M, Q, Enter, +, -) reach key_pressed()."""

    def __init__(self, on, axis, title):
        self.q = None
        if not on:
            return
        import multiprocessing as mp
        self.q = mp.Queue(maxsize=2)
        self.kq = mp.Queue()
        _KEY_QUEUES.append(self.kq)
        self.p = mp.Process(target=_display_proc, args=(self.q, axis, title, self.kq), daemon=True)
        self.p.start()
        self.t_last = 0.0

    def show(self, img, det, ref, txt, every=0.08):
        if self.q is None or time.perf_counter() - self.t_last < every:
            return
        self.t_last = time.perf_counter()
        try:
            self.q.put_nowait((img.copy(), (det["x"], det["y"]) if det else None, (ref["x"], ref["y"]) if ref else None, txt))
        except Exception:
            pass

    def close(self):
        if self.q is None:
            return
        try:
            self.q.put_nowait(None)
        except Exception:
            pass
        # never let the exit wait on the queue's feeder thread or the window process (that wait could hang)
        self.q.cancel_join_thread()
        self.kq.cancel_join_thread()
        if self.kq in _KEY_QUEUES:
            _KEY_QUEUES.remove(self.kq)
        self.p.join(timeout=1.0)
        if self.p.is_alive():
            self.p.terminate()
            self.p.join(timeout=1.0)
        self.q = None


_KEY_QUEUES = []          # keys typed into open picture windows


def key_pressed():
    """Non-blocking key from the console (Windows msvcrt) or from an open picture window; lowercase char or None."""
    try:
        import msvcrt
        if msvcrt.kbhit():
            return msvcrt.getwch().lower()
    except ImportError:
        pass
    for kq in list(_KEY_QUEUES):
        try:
            return kq.get_nowait()
        except Exception:
            pass
    return None


# ====================================================================================================
# 2a: sensors
# ====================================================================================================
def rates_from(rec, sid):
    import numpy as np
    m = rec["id"] == sid
    t = rec["t"][m]
    if len(t) < 3:
        return None
    dt = np.diff(t) / OKCLK_HZ
    return {"n": int(m.sum()), "rate": (len(t) - 1) / ((t[-1] - t[0]) / OKCLK_HZ),
            "interval_mean_ms": float(dt.mean() * 1e3), "interval_sd_us": float(dt.std() * 1e6),
            "interval_min_ms": float(dt.min() * 1e3), "interval_max_ms": float(dt.max() * 1e3), "dt": dt}


def cmd_sensors(a):
    import numpy as np
    rig = Rig(a, need_motor=False)
    cam, tel = rig.cam, rig.tel
    try:
        print("configuring the six sensors through u_i2c (100 kHz):")
        if not tel.configure_sensors():
            print("WARNING: a sensor did not answer as expected (see above) - its records will carry NACK flags")
        temp_ms = None if not a.temp_hz else 1000.0 / a.temp_hz
        rig.start_stream(poll=True, temp_period_ms=temp_ms)
        k = a.chunk
        rig.read(k)                                      # warm-up
        d0 = cam.ring_status()["frames_dropped"]
        tel.drain()
        tel.chunks = []                                  # the 30 s window starts here
        seqs, t0 = [], time.perf_counter()
        t_disp = t0
        names = {s[0]: s for s in SENSORS}
        while True:
            raw, sq = rig.read(k)
            seqs.extend(sq.tolist())
            tel.drain()
            now = time.perf_counter()
            if now - t_disp >= 1.0:                      # the live display: value + measured rate, once a second
                t_disp = now
                rec = tel.all()
                lines = ["%5.1f s  camera %6.1f fps  records %6d  FIFO %4d words  dropped %d  missed %d" %
                         (now - t0, len(seqs) / (now - t0), len(rec["t"]), tel.status_last & 0x1FFF,
                          (tel.status_last >> 16) & 0xFF, (tel.status_last >> 24) & 0x7F)]
                for sid, name, hz, unit in SENSORS:
                    m = np.nonzero(rec["id"] == sid)[0]
                    if len(m) == 0:
                        lines.append("   %-22s  no records" % name); continue
                    r = rates_from(rec, sid)
                    v = tel.value(sid, rec["pl"][m[-1]])
                    lines.append("   %-22s %10.4f %-5s  %8.3f Hz (target %7.3f)  NACK %d" %
                                 (name, v, unit, r["rate"] if r else float("nan"), hz if sid or not temp_ms else a.temp_hz,
                                  int(((rec["flags"][m] >> 1) & 1).sum())))
                fm = rec["id"] == ID_FRAME
                if fm.sum() > 2:
                    tf = rec["t"][fm]
                    lines.append("   %-22s %10s        %8.3f Hz" % ("frame markers", "", (len(tf) - 1) / ((tf[-1] - tf[0]) / OKCLK_HZ)))
                print("\n".join(lines) + "\n")
            if now - t0 >= a.seconds:
                break
        dt = time.perf_counter() - t0
        tel.drain()
        st = tel.status()
        dropped_frames = cam.ring_status()["frames_dropped"] - d0
        rig.stop_stream()
        rec = tel.all()
    finally:
        rig.close()

    # ---- analysis ----
    fps = len(seqs) / dt
    s = np.array(seqs)
    gaps = int(((np.diff(s) & 0xFFFF) - 1).sum()) if len(s) > 1 else 0
    res = {"seconds": dt, "camera_fps_delivered": fps, "camera_seq_gaps": gaps, "ring_dropped": dropped_frames,
           "records": int(len(rec["t"])), "fifo_dropped_records": st["dropped"], "fifo_overflow": st["overflow"],
           "missed_polls": st["missed"], "sensors": {}, "temp_override_hz": a.temp_hz, "scl_hz": 400e3}
    all_ok = fps >= 350 and st["dropped"] == 0 and not st["overflow"]
    print("\n=== %.1f s, camera %.1f fps delivered (%d sequence gaps, ring dropped %d) ===" % (dt, fps, gaps, dropped_frames))
    for sid, name, hz, unit in SENSORS:
        target = a.temp_hz if (sid == 0 and a.temp_hz) else hz
        m = rec["id"] == sid
        r = rates_from(rec, sid)
        seqv = rec["seq"][m]
        seq_gaps = int(((np.diff(seqv) & 0xFFFF) - 1).sum()) if m.sum() > 1 else 0
        nack = int(((rec["flags"][m] >> 1) & 1).sum())
        ferr = int(((rec["flags"][m] >> 2) & 1).sum())
        late = int(((rec["flags"][m] >> 3) & 1).sum())
        pls = rec["pl"][m]
        same = int((pls[1:] == pls[:-1]).all(axis=1).sum()) if m.sum() > 1 else 0
        vals = [tel.value(sid, p) for p in pls[-200:]]
        dev = 100.0 * (r["rate"] - target) / target if r else float("nan")
        ok = r is not None and abs(dev) <= 0.5 and nack == 0 and ferr == 0 and seq_gaps == 0
        all_ok &= ok if not (sid == 0 and a.temp_hz) else True
        res["sensors"][name] = {"id": sid, "records": int(m.sum()), "rate_hz": r["rate"] if r else None, "target_hz": target,
                                "deviation_pct": dev, "nack": nack, "fsm_err": ferr, "late": late, "seq_gaps": seq_gaps,
                                "repeated_payloads": same, "repeated_fraction": same / max(1, m.sum() - 1),
                                "distinct_rate_hz": (m.sum() - same) / dt, "last_value": vals[-1] if vals else None, "unit": unit,
                                "interval_mean_ms": r["interval_mean_ms"] if r else None, "interval_sd_us": r["interval_sd_us"] if r else None,
                                "pass": ok}
        print("%-22s %6d records  %9.4f Hz  target %8.4f  %+.3f %%  NACK %d  gaps %d  repeated %5.1f %%  -> %s" %
              (name, m.sum(), r["rate"] if r else 0, target, dev, nack, seq_gaps, 100.0 * same / max(1, m.sum() - 1),
               "PASS" if ok else "CHECK"))
    fm = frame_markers(rec)
    if len(fm["t"]) > 2:
        mrate = (len(fm["t"]) - 1) / ((fm["t"][-1] - fm["t"][0]) / OKCLK_HZ)
        sq = fm["seq"][fm["streamed"]]
        res["frame_markers"] = {"n": int(len(fm["t"])), "rate_hz": mrate, "streamed": int(fm["streamed"].sum()),
                                "marker_count_gaps": int(((np.diff(fm["count"]) & 0xFFFF) - 1).sum()),
                                "camera_fps_delivered": fps}
        print("frame markers %d, %.3f Hz on the sensor clock (camera delivered %.1f fps; capture-count gaps %d)" %
              (len(fm["t"]), mrate, fps, res["frame_markers"]["marker_count_gaps"]))
    print("records %d, FIFO drops %d, overflow %s, missed polls %d" % (len(rec["t"]), st["dropped"], st["overflow"], st["missed"]))
    res["pass"] = bool(all_ok)
    print("RESULT: %s" % ("PASS" if all_ok else "CHECK"))
    name = "sensors_temp%d" % int(a.temp_hz) if a.temp_hz else "sensors"
    if a.temp_hz:
        r0 = res["sensors"][SENSORS[0][1]]
        print("\nTemperature polled at %.1f Hz: %.1f %% of readings repeat the previous one; distinct values arrive at %.2f Hz "
              "- the ADT7420 converts once per 240 ms (4.17 Hz) and the register holds the last result between conversions."
              % (r0["rate_hz"] or 0, 100 * r0["repeated_fraction"], r0["distinct_rate_hz"]))
    save_json(name + ".json", res)
    np.savez_compressed(out(name + "_records.npz"), **rec)

    # interval histogram of the accelerometer (fastest) - mean and jitter
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.6))
    for ax, sid in zip(axs, (5, 0 if a.temp_hz else 4)):
        r = rates_from(rec, sid)
        if not r:
            continue
        ax.hist(r["dt"] * 1e3, bins=80, color="C0")
        ax.set_xlabel("interval between consecutive readings (ms)"); ax.set_ylabel("count")
        ax.set_title("%s: mean %.4f ms, jitter (sd) %.2f us, min %.4f / max %.4f ms" %
                     (SENSORS[sid][1], r["interval_mean_ms"], r["interval_sd_us"], r["interval_min_ms"], r["interval_max_ms"]), fontsize=8)
    fig.tight_layout(); fig.savefig(out(name + "_jitter.png"), dpi=120)
    print("saved %s" % out(name + "_jitter.png"))


# ====================================================================================================
# 2b helpers
# ====================================================================================================
def frame_loop(rig, det, seconds, on_frame, display=None, ref_rows=None, title=""):
    """Read one frame per call, detect, call on_frame(i, seq, host_t, d_target, d_ref, img) -> text for the display.
    Records are drained every 8 frames. Returns per-frame log arrays."""
    np = rig.np
    log = {"seq": [], "host_t": [], "x": [], "y": [], "n": [], "valid": [], "rx": [], "ry": [], "rvalid": []}
    t0 = time.perf_counter()
    i = 0
    while True:
        raw, sq = rig.read(1)
        now = time.perf_counter() - t0
        img = view8(raw[0])
        d = det.find(img)
        r = det.find(img, rows=ref_rows) if ref_rows else None
        txt = on_frame(i, int(sq[0]), now, d, r, img)
        log["seq"].append(int(sq[0])); log["host_t"].append(now)
        log["x"].append(d["x"] if d else np.nan); log["y"].append(d["y"] if d else np.nan)
        log["n"].append(d["n"] if d else 0); log["valid"].append(d is not None)
        log["rx"].append(r["x"] if r else np.nan); log["ry"].append(r["y"] if r else np.nan); log["rvalid"].append(r is not None)
        if display:
            display.show(img, d, r, txt or title)
        if i % 8 == 0:
            rig.tel.drain()
        i += 1
        if txt == "STOP" or now >= seconds:
            break
    rig.tel.drain()
    return {k: np.array(v) for k, v in log.items()}


def seq_to_time(rec, seqs):
    """Frame trailer sequence numbers -> FPGA timestamps (frame end) through the frame markers; NaN if not found."""
    import numpy as np
    fm = frame_markers(rec)
    lut = {}
    for s, t, st in zip(fm["seq"], fm["t"], fm["streamed"]):
        if st:
            lut[int(s)] = int(t)
    return np.array([lut.get(int(s) & 0xFFFF, np.nan) for s in seqs], dtype=np.float64)


def target_rows(a):
    return parse_rows(a.target_rows, None)


def make_det(a, rows=None):
    return Detector(thr=a.thr, min_px=a.min_px, max_px=a.max_px, rows=rows, axis=a.axis)


# ====================================================================================================
# 2b: bench check, jitter, actuator, speed
# ====================================================================================================
def cmd_motor(a):
    rig = Rig(a)
    try:
        rig.tel.start(poll=False, frames=False, motor=True)
        rig.arm(True, burst_ms=a.ms)
        rig.mot.command(a.duty * a.dir, tag=1, burst=True)
        time.sleep(a.ms / 1000.0 + 0.1)
        rec = rig.tel.drain()
        mr = motor_records(rec) if rec else None
        if mr is not None and len(mr["t"]) >= 2:
            print("burst: duty %.2f, %s, start -> end %.3f ms on the FPGA clock" %
                  (mr["duty"][0], "DIR=1" if mr["dir"][0] else "DIR=0", (mr["t"][1] - mr["t"][0]) / OKCLK_HZ * 1e3))
        else:
            print("motor records: %s" % (mr,))
        rig.arm(False)
    finally:
        rig.close()


def cmd_motortest(a):
    """No camera needed. Pushes of --duty for --ms (default 50 %, 250 ms: about 40 deg at Lab 8's measured speed), first
    at 20 kHz PWM, then at Lab 8's 200 Hz, + then - each time. For every push: the FPGA's drive status read 5 ms in,
    and the E3631A current measured 60 ms in (one query, so it lands inside the push). Current = the motor gets power."""
    rig = Rig(a)
    if rig.sup is None:
        sys.exit("motortest needs the supply settings: run setup first, or give --supply-v 6 --supply-a 1.5")
    results = []
    try:
        for hz in (20000.0, 200.0):
            rig.cam.wire_in(EP_MOT_PER, int(round(OKCLK_HZ / hz)))
            for direction in (+1, -1):
                rig.arm(True, burst_ms=a.ms)
                time.sleep(0.3)
                rig.mot.command(a.duty * direction, tag=9, burst=True)
                time.sleep(0.005)
                st = rig.mot.status()
                time.sleep(0.055)
                i_on = float(rig.sup.ps.query("MEASure:CURRent:DC? P6V"))
                time.sleep(max(0.0, a.ms / 1000.0 + 0.4))
                results.append((hz, direction, st, i_on))
                print("push %s at %6.0f Hz PWM, duty %.0f %%, %.0f ms | FPGA 5 ms in: driving=%d dir=%d duty=%d | current 60 ms in: %.3f A"
                      % ("+" if direction > 0 else "-", hz, 100 * a.duty, a.ms, st["driving"], st["dir"], st["duty"], i_on))
                time.sleep(0.4)
        rig.arm(False)
    finally:
        rig.cam.wire_in(EP_MOT_PER, int(round(OKCLK_HZ / a.pwm_hz)))
        rig.close()
    drove = all(r[2]["driving"] for r in results)
    hi = {hz: max(r[3] for r in results if r[0] == hz) for hz in (20000.0, 200.0)}
    print()
    if not drove:
        print("RESULT: the FPGA did not report EN driving during a push - tell Claude (bit file / arming problem).")
    elif max(hi.values()) < 0.1:
        print("RESULT: the FPGA drove EN, but NO current flowed at either PWM rate: power is not reaching the motor.\n"
              "  Check: E3631A +6V (red) / COM (black) -> DHB1 blue block J4 VM / GND; motor wires on M1+ / M1-;\n"
              "  DHB1 pushed fully into J1 or J2 with its pin 1 at the header's pin 1 (not upside down or shifted by one).")
    elif hi[200.0] > 4 * hi[20000.0]:
        print("RESULT: 200 Hz drives the motor (%.3f A), 20 kHz barely does (%.3f A): this DHB1 does not follow 20 kHz.\n"
              "  The default is 200 Hz (as in Lab 8)." % (hi[200.0], hi[20000.0]))
    else:
        print("RESULT: current flowed (20 kHz %.3f A, 200 Hz %.3f A): the motor IS powered. If the arm did not turn, it is "
              "jammed or against a stop." % (hi[20000.0], hi[200.0]))


def cmd_jitter(a):
    import numpy as np
    rig = Rig(a, need_motor=False)
    det = make_det(a, target_rows(a))
    disp = Display(a.display, a.axis, "jitter: motor off")
    try:
        rig.start_stream()
        rig.read(4)
        log = frame_loop(rig, det, a.seconds, lambda *x: None, disp, parse_rows(a.ref_rows, None))
        rig.stop_stream()
    finally:
        disp.close(); rig.close()
    v = log["valid"]
    p = log["x"] if a.axis == "x" else log["y"]
    rp = log["rx"] if a.axis == "x" else log["ry"]
    res = {"frames": int(len(v)), "valid": int(v.sum()), "fps": len(v) / log["host_t"][-1],
           "target_mean_px": float(np.nanmean(p)), "target_sd_px": float(np.nanstd(p)),
           "target_p2p_px": float(np.nanmax(p) - np.nanmin(p)) if v.any() else None,
           "ref_sd_px": float(np.nanstd(rp)) if log["rvalid"].any() else None, "axis": a.axis, "exp_ms": a.exp, "thr": a.thr}
    print("stationary centroid jitter along %s: sd %.3f px (p-p %.2f px) over %d valid of %d frames%s" %
          (a.axis, res["target_sd_px"], res["target_p2p_px"] or 0, res["valid"], res["frames"],
           (", reference sd %.3f px" % res["ref_sd_px"]) if res["ref_sd_px"] is not None else ""))
    save_json("jitter.json", res)


def cmd_actuator(a):
    """Bursts at each (duty, length) in both directions, `reps` times, in the order + + + - - - (so every condition has
    same-direction and reversal trials). Before each burst the fixed reference's position is averaged over 30 frames;
    after the burst the arm settles for --settle s and the reference is averaged again. Onset: first frame whose
    reference position differs from the pre-burst mean by more than --motion-px; its frame-end timestamp minus the
    burst's applied timestamp (motor record) is the onset delay. Accelerometer: mean gravity vector before/after."""
    import numpy as np
    rig = Rig(a)
    rows = parse_rows(a.ref_rows, None) or target_rows(a)
    det = make_det(a, rows)
    disp = Display(a.display, a.axis, "actuator")
    duties = [float(x) for x in a.duties.split(",")]
    bursts = [float(x) for x in a.bursts.split(",")]
    trials = []
    try:
        rig.start_stream(poll=True)                      # accelerometer at 400 Hz on the same timeline
        rig.read(4)
        last_dir = 0
        for dms in bursts:
            for du in duties:
                for direction in [+1] * a.reps + [-1] * a.reps:
                    rig.arm(True, burst_ms=dms)
                    pre = frame_loop(rig, det, 0.08, lambda *x: None, disp)
                    t_cmd_host = time.perf_counter()
                    tag = len(trials) & 0xFFFF
                    rig.mot.command(direction * du, tag=tag, burst=True)
                    post = frame_loop(rig, det, dms / 1000.0 + a.settle, lambda *x: None, disp)
                    rec = rig.tel.all()
                    mr = motor_records(rec)
                    k = np.nonzero((mr["tag"] == tag) & mr["driving"])[0]
                    t_on = int(mr["t"][k[-1]]) if len(k) else None
                    pp = pre["x"] if a.axis == "x" else pre["y"]
                    qp = post["x"] if a.axis == "x" else post["y"]
                    before, jit = float(np.nanmean(pp)), float(np.nanstd(pp))
                    after = float(np.nanmean(qp[-20:]))
                    t_post = seq_to_time(rec, post["seq"])
                    onset = None
                    if t_on is not None:
                        thr_px = max(a.motion_px, 4 * jit)
                        moved = np.nonzero((np.abs(qp - before) > thr_px) & (t_post > t_on))[0]
                        if len(moved):
                            onset = (t_post[moved[0]] - t_on) / OKCLK_HZ * 1e3
                    acc = rec["id"] == 5
                    tacc = rec["t"][acc]
                    xyz = accel_xyz(rec["pl"][acc])
                    ang = np.degrees(np.arctan2(xyz[:, 0], xyz[:, 1])) if len(xyz) else np.zeros(0)
                    a_before = float(ang[(tacc < (t_on or 0)) & (tacc > (t_on or 0) - 0.1 * OKCLK_HZ)].mean()) if t_on and len(ang) else None
                    a_after = float(ang[tacc > tacc[-1] - 0.1 * OKCLK_HZ].mean()) if len(ang) else None
                    tr = {"duty": du, "burst_ms": dms, "dir": direction, "prev_dir": last_dir,
                          "reversal": bool(last_dir != 0 and last_dir != direction), "pwm_hz": a.pwm_hz,
                          "start_px": before, "pre_jitter_px": jit, "after_px": after, "disp_px": after - before,
                          "onset_ms": onset, "valid_pre": int(pre["valid"].sum()), "valid_post": int(post["valid"].sum()),
                          "acc_angle_before_deg": a_before, "acc_angle_after_deg": a_after,
                          "acc_dangle_deg": (a_after - a_before) if (a_before is not None and a_after is not None) else None}
                    trials.append(tr)
                    last_dir = direction
                    print("duty %.2f  %5.1f ms  %s%s: start %6.1f px  displacement %+7.2f px  onset %s ms  accel %s deg" %
                          (du, dms, "+" if direction > 0 else "-", " (reversal)" if tr["reversal"] else "            ",
                           before, tr["disp_px"], "%.1f" % onset if onset is not None else "  - ",
                           "%+.2f" % tr["acc_dangle_deg"] if tr["acc_dangle_deg"] is not None else "-"))
                    # keep the arm near mid-travel: drift check
                    if abs(after - det.center()) > a.travel_px:
                        print("  reference %.0f px from centre: motor power is OFF - re-centre the arm by hand and press Enter" % (after - det.center()))
                        rig.arm(False)
                        input()
        rig.stop_stream()
    finally:
        disp.close(); rig.close()
    # ---- summary per condition
    summ = []
    det_px = max(a.motion_px, 3 * np.median([t["pre_jitter_px"] for t in trials]))
    for dms in bursts:
        for du in duties:
            for direction in (+1, -1):
                for rev in (False, True):
                    sel = [t for t in trials if t["duty"] == du and t["burst_ms"] == dms and t["dir"] == direction and t["reversal"] == rev]
                    if not sel:
                        continue
                    d = np.array([t["disp_px"] for t in sel])
                    on = np.array([t["onset_ms"] for t in sel if t["onset_ms"] is not None])
                    summ.append({"duty": du, "burst_ms": dms, "dir": direction, "reversal": rev, "n": len(sel),
                                 "disp_mean_px": float(d.mean()), "disp_sd_px": float(d.std(ddof=1)) if len(d) > 1 else 0.0,
                                 "onset_mean_ms": float(on.mean()) if len(on) else None, "onset_sd_ms": float(on.std()) if len(on) > 1 else None,
                                 "moved_every_time": bool((np.abs(d) > det_px).all())})
    reliable = [s for s in summ if s["moved_every_time"]]
    smallest = min(reliable, key=lambda s: (s["duty"] * s["burst_ms"], s["duty"])) if reliable else None
    print("\n%-6s %-8s %-4s %-9s %3s %12s %10s %12s" % ("duty", "burst", "dir", "reversal", "n", "mean px", "sd px", "onset ms"))
    for s in summ:
        print("%-6.2f %-8.1f %-4s %-9s %3d %12.2f %10.2f %12s" % (s["duty"], s["burst_ms"], "+" if s["dir"] > 0 else "-",
              "yes" if s["reversal"] else "no", s["n"], s["disp_mean_px"], s["disp_sd_px"],
              "%.1f" % s["onset_mean_ms"] if s["onset_mean_ms"] is not None else "-"))
    plus = [t["disp_px"] for t in trials if t["dir"] > 0 and np.isfinite(t["disp_px"]) and abs(t["disp_px"]) > 2.0]
    if len(plus) >= 2 and np.mean(plus) < 0:
        print("NOTE: + commands moved the image toward -%s: run track/latency with --sign %d" % (a.axis, -a.sign))
    if smallest:
        print("smallest tested command with motion every time (> %.2f px): duty %.2f for %.1f ms" % (det_px, smallest["duty"], smallest["burst_ms"]))
    # deg per px: accelerometer angle change against image displacement over all trials
    pairs = np.array([(t["disp_px"], t["acc_dangle_deg"]) for t in trials if t["acc_dangle_deg"] is not None and abs(t["disp_px"]) > det_px])
    cal = None
    if len(pairs) >= 4:
        A = np.vstack([pairs[:, 0], np.ones(len(pairs))]).T
        coef, resid, *_ = np.linalg.lstsq(A, pairs[:, 1], rcond=None)
        dof = max(1, len(pairs) - 2)
        s2 = float(((pairs[:, 1] - A @ coef) ** 2).sum() / dof)
        se = math.sqrt(s2 / ((pairs[:, 0] - pairs[:, 0].mean()) ** 2).sum())
        cal = {"deg_per_px": float(coef[0]), "deg_per_px_se": se, "n": int(len(pairs)),
               "lens_estimate_deg_per_px": math.degrees(7.4e-3 / 6.3)}
        print("degrees per pixel (accelerometer vs image, %d trials): %.4f +- %.4f deg/px (lens estimate 7.4 um / 6.3 mm = %.4f)" %
              (len(pairs), cal["deg_per_px"], se, cal["lens_estimate_deg_per_px"]))
    save_json("%s.json" % a.out_name, {"trials": trials, "summary": summ, "detect_threshold_px": det_px,
                                "smallest_reliable": smallest, "deg_per_px": cal, "pwm_hz": a.pwm_hz, "settle_s": a.settle,
                                "axis": a.axis, "sign": a.sign})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4))
    for i, s in enumerate(summ):
        ax.errorbar(i, s["disp_mean_px"], yerr=s["disp_sd_px"], fmt="o" if not s["reversal"] else "s",
                    color="C0" if s["dir"] > 0 else "C3")
    ax.set_xticks(range(len(summ)))
    ax.set_xticklabels(["%.2f/%g%s%s" % (s["duty"], s["burst_ms"], "+" if s["dir"] > 0 else "-", "R" if s["reversal"] else "") for s in summ],
                       rotation=60, fontsize=7)
    ax.axhline(0, color="k", lw=0.5)
    ax.set_ylabel("settled displacement of the fixed reference (px)")
    ax.set_title("actuator: duty / burst ms / direction (R = reversal), mean +- sd", fontsize=9)
    fig.tight_layout(); fig.savefig(out("%s.png" % a.out_name), dpi=120); print("saved %s" % out("%s.png" % a.out_name))


def cmd_speed(a):
    """Motor disarmed, camera fixed: the target moved along the marked path; its image speed (px/s) for the lag term."""
    import numpy as np
    rig = Rig(a, need_motor=False)
    det = make_det(a, target_rows(a))
    disp = Display(a.display, a.axis, "speed (%s): camera fixed - move the target along the path" % a.name)
    try:
        rig.start_stream()
        rig.read(4)
        log = frame_loop(rig, det, a.seconds, lambda *x: None, disp)
        rig.stop_stream()
        rec = rig.tel.all()
    finally:
        disp.close(); rig.close()
    t = seq_to_time(rec, log["seq"]) / OKCLK_HZ
    p = log["x"] if a.axis == "x" else log["y"]
    ok = log["valid"] & np.isfinite(t)
    tt, pp = t[ok], p[ok]
    # speed: robust over 20-frame windows
    sp = []
    for i in range(0, len(tt) - 20, 5):
        dt = tt[i + 20] - tt[i]
        if dt > 0:
            sp.append(abs(pp[i + 20] - pp[i]) / dt)
    sp = np.array(sp)
    moving = sp[sp > 20] if len(sp) else sp
    res = {"name": a.name, "frames": int(len(p)), "valid": int(log["valid"].sum()),
           "speed_median_px_s": float(np.median(moving)) if len(moving) else 0.0,
           "speed_p95_px_s": float(np.percentile(moving, 95)) if len(moving) else 0.0,
           "range_px": float(np.nanmax(pp) - np.nanmin(pp)) if len(pp) else 0.0}
    print("%s: image speed while moving median %.0f px/s, 95th percentile %.0f px/s, range %.0f px" %
          (a.name, res["speed_median_px_s"], res["speed_p95_px_s"], res["range_px"]))
    save_json("speed_%s.json" % a.name, res)


# ====================================================================================================
# 2b: tracking and latency
# ====================================================================================================
class Controller:
    """Proportional drive on the signed error with a deadband and a minimum duty (the gearmotor does not move below
    it - stiction, measured by `actuator`). Output in [-max_duty, max_duty]; sign = direction that reduces the error."""

    def __init__(self, a, center):
        self.kp, self.dead, self.dmin, self.dmax, self.center = a.kp, a.deadband, a.min_duty, a.max_duty, center
        self.lost = 0
        self.lost_frames = a.lost_frames

    def update(self, pos):
        if pos is None:
            self.lost += 1
            return 0.0 if self.lost >= self.lost_frames else None      # None = keep the last command (watchdog still runs)
        self.lost = 0
        e = pos - self.center
        if abs(e) <= self.dead:
            return 0.0
        mag = min(self.dmax, self.dmin + self.kp * (abs(e) - self.dead))
        return -mag if e > 0 else mag          # drive the image back toward the centre


def run_tracking(a, name, seconds, latency_mode=False):
    import numpy as np
    rig = Rig(a)
    det = make_det(a, target_rows(a))
    ref_rows = parse_rows(a.ref_rows, None)
    ctl = Controller(a, det.center())
    disp = Display(a.display, a.axis, "tracking %s" % name)
    marks = []
    cmds = []            # (frame index, seq, drive, host time)
    saved = []
    state = {"last_drive": None, "t_cmd": 0.0, "ref0": None, "limited": 0}

    def on_frame(i, seq, now, d, r, img):
        drive = ctl.update(det.pos(d) if d else None)
        # soft travel limit: the fixed reference's image position measures the arm angle; never drive further out
        if r is not None:
            rp = det.pos(r)
            if state["ref0"] is None:
                state["ref0"] = rp
            off = rp - state["ref0"]
            if drive and ((off > a.travel_px and drive > 0) or (off < -a.travel_px and drive < 0)):
                drive = 0.0
                state["limited"] += 1
        # refresh at least every 50 ms (the watchdog is --watchdog-ms) and on every change
        if drive is not None and (drive != state["last_drive"] or now - state["t_cmd"] > 0.05):
            rig.mot.command(drive, tag=seq)
            state["last_drive"], state["t_cmd"] = drive, now
            cmds.append((i, seq, drive, now))
        k = key_pressed()
        if k == "m":
            marks.append({"host_t": now, "fpga_t": rig.tel.now(), "seq": seq})
            print("mark %d at %.2f s" % (len(marks), now))
        elif k == "q":
            return "STOP"
        if i % a.save_every == 0 and len(saved) < 40:
            saved.append((seq, img.copy(), d))
        e = (det.pos(d) - det.center()) if d else None
        return "%s  t %.1f s  err %s px  drive %+.2f  marks %d" % (name, now, "%+.1f" % e if e is not None else "LOST",
                                                                     state["last_drive"] or 0.0, len(marks))

    try:
        rig.start_stream(poll=True)                     # accelerometer on the timeline too
        rig.read(4)
        rig.arm(True)
        print("tracking '%s' for %.0f s - press M when the target passes a mark, Q to stop" % (name, seconds))
        log = frame_loop(rig, det, seconds, on_frame, disp, ref_rows)
        rig.stop_stream()
        rec = rig.tel.all()
    finally:
        disp.close(); rig.close()

    p = log["x"] if a.axis == "x" else log["y"]
    err = p - det.center()
    v = log["valid"]
    t_fr = seq_to_time(rec, log["seq"])
    host_t = log["host_t"]
    dur = float(host_t[-1] - host_t[0]) if len(host_t) > 1 else 0.0
    mr = motor_records(rec)
    fm = frame_markers(rec)
    sensor_fps = (len(fm["t"]) - 1) / ((fm["t"][-1] - fm["t"][0]) / OKCLK_HZ) if len(fm["t"]) > 2 else 0.0
    ev = err[v]
    res = {"name": name, "seconds": dur, "frames_evaluated": int(len(v)), "valid": int(v.sum()),
           "lost_fraction": float(1 - v.mean()) if len(v) else 1.0,
           "rms_px": float(np.sqrt(np.mean(ev ** 2))) if len(ev) else None,
           "p95_abs_px": float(np.percentile(np.abs(ev), 95)) if len(ev) else None,
           "mean_px": float(ev.mean()) if len(ev) else None,
           "frames_processed_fps": len(v) / dur if dur else 0.0, "sensor_fps": sensor_fps,
           "controller_updates": len(cmds), "controller_update_hz": len(cmds) / dur if dur else 0.0,
           "motor_records": int(len(mr["t"])), "marks": marks, "axis": a.axis, "travel_limited_frames": state["limited"],
           "gains": {"kp": a.kp, "deadband": a.deadband, "min_duty": a.min_duty, "max_duty": a.max_duty}}
    if len(marks) >= 2:
        tm = [m["fpga_t"] / OKCLK_HZ for m in marks]
        res["traversal_s"] = list(np.diff(tm))
    # delivered = frames the controller saw per second; every processed frame produces a decision, so the controller
    # update rate (decisions) = delivered rate; "controller_update_hz" counts commands actually sent (changes + refreshes)
    print("%s: %.1f s, %d frames evaluated (%.1f fps processed, sensor %.1f fps), valid %d, lost %.2f %%" %
          (name, dur, len(v), res["frames_processed_fps"], sensor_fps, v.sum(), 100 * res["lost_fraction"]))
    if res["rms_px"] is not None:
        print("  error along %s: RMS %.2f px, 95th percentile |e| %.2f px, mean %+.2f px; %d commands (%.1f Hz)" %
              (a.axis, res["rms_px"], res["p95_abs_px"], res["mean_px"], len(cmds), res["controller_update_hz"]))
    if "traversal_s" in res:
        print("  traversal times between marks: %s s" % ", ".join("%.2f" % x for x in res["traversal_s"]))
    save_json("track_%s.json" % name, res)
    np.savez_compressed(out("track_%s.npz" % name), seq=log["seq"], host_t=host_t, fpga_t=t_fr, pos=p, valid=v, n=log["n"],
                        rx=log["rx"], ry=log["ry"], rvalid=log["rvalid"], cmd=np.array(cmds, dtype=np.float64),
                        **{"rec_" + k: val for k, val in rec.items()})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tt = (t_fr - np.nanmin(t_fr)) / OKCLK_HZ
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    ax1.plot(tt[v], err[v], ".", ms=2)
    ax1.plot(tt[~v], np.zeros((~v).sum()), "rx", ms=3, label="lost")
    ax1.axhline(0, color="k", lw=0.5)
    ax1.set_ylabel("target - centre along %s (px)" % a.axis)
    ax1.set_title("%s: RMS %.2f px, p95 %.2f px, lost %.2f %%" % (name, res["rms_px"] or 0, res["p95_abs_px"] or 0, 100 * res["lost_fraction"]), fontsize=9)
    for m in marks:
        ax1.axvline(m["fpga_t"] / OKCLK_HZ - np.nanmin(t_fr) / OKCLK_HZ, color="g", lw=0.8)
    td = (mr["t"] - np.nanmin(t_fr)) / OKCLK_HZ
    ax2.step(td, np.where(mr["dir"] > 0, 1, -1) * mr["duty"] * mr["driving"], where="post")
    ax2.set_ylabel("drive"); ax2.set_xlabel("time (s, FPGA clock)")
    fig.tight_layout(); fig.savefig(out("track_%s.png" % name), dpi=120); print("saved %s" % out("track_%s.png" % name))
    # representative detections
    if saved:
        n = min(8, len(saved))
        idx = np.linspace(0, len(saved) - 1, n).astype(int)
        fig, axs = plt.subplots(2, 4, figsize=(12, 4))
        for ax, j in zip(axs.ravel(), idx):
            sq, img, d = saved[j]
            ax.imshow(img, cmap="gray", vmin=0, vmax=255, extent=(0, COLS, ROWS, 0), aspect="auto")
            if d:
                ax.plot(d["x"], d["y"], "r+", ms=14, mew=2)
            ax.axvline((COLS - 1) / 2, color="c", lw=0.8) if a.axis == "x" else ax.axhline((ROWS - 1) / 2, color="c", lw=0.8)
            ax.set_title("seq %d %s" % (sq, "x=%.1f" % d["x"] if d else "LOST"), fontsize=7); ax.axis("off")
        fig.tight_layout(); fig.savefig(out("track_%s_frames.png" % name), dpi=100); print("saved %s" % out("track_%s_frames.png" % name))
    return res


def cmd_track(a):
    run_tracking(a, a.name, a.seconds)


def cmd_latency(a):
    """Tracking runs; the operator makes N abrupt target changes (switch to a second LED / jump the light) with the
    loop settled in between. Offline, from the log:
      T1 = frame-end timestamp of the first frame whose target position jumped by > --jump-px from the settled value
      T2 = applied timestamp of the first motor record with EN on after T1 (its tag = the frame seq it was computed from)
      T3 = frame-end timestamp of the first frame after T2 whose fixed reference (--ref-rows) moved by > --motion-px
    Every timestamp is the FPGA okClk counter (9.92 ns); frame events are resolved to one frame period."""
    import numpy as np
    one_light = not a.ref_rows
    if one_light:
        print("latency: no fixed reference light - camera motion is measured on the target itself, which must be held "
              "STILL at its new place after each jump")
    run_tracking(a, "latency", a.seconds, latency_mode=True)
    analyse_latency(a)


def analyse_latency(a):
    """Target changes = the motor starting from rest (no drive for >= 0.4 s) while tracking.
      T1 = frame-end timestamp of the frame the first command was computed from (the command's tag is that frame's
           trailer sequence number; frame ends come from the frame markers, id 6)
      T2 = motor record (id 7) timestamp of that command = the okClk edge at which EN/DIR reached the output flops
      T3 = first frame after T2 whose fixed reference moved by > --motion-px (needs --ref-rows: a 2nd, fixed light).
           With one light the target itself moves in the hand during the change, so camera motion cannot be told apart
           from it in this trial: command -> first motion is then taken from the actuator bursts (results/actuator.json),
           where the same light stood still and the same FPGA burst records give the applied time."""
    import numpy as np
    one_light = not a.ref_rows
    z = np.load(out("track_latency.npz"))
    t, seqs = z["fpga_t"], z["seq"].astype(np.int64)
    rp = z["rx"] if a.axis == "x" else z["ry"]
    lut = {}
    for sq, tt in zip(seqs, t):
        if np.isfinite(tt):
            lut[int(sq) & 0xFFFF] = float(tt)
    mt, mpl = z["rec_t"][z["rec_id"] == ID_MOTOR].astype(np.float64), z["rec_pl"][z["rec_id"] == ID_MOTOR].astype(np.int64)
    duty = mpl[:, 0] | ((mpl[:, 1] & 0xF) << 8)
    on = ((mpl[:, 2] & 1) == 1) & (duty > 0)
    tag = mpl[:, 3] | (mpl[:, 4] << 8)
    events = []
    last_on = -1e18
    idle = 0.4 * OKCLK_HZ
    for k in range(len(mt)):
        if not on[k]:
            continue
        if mt[k] - last_on >= idle:
            T2 = mt[k]
            T1 = lut.get(int(tag[k]) & 0xFFFF)
            if T1 is not None and 0 <= T2 - T1 < 0.2 * OKCLK_HZ:
                T3 = None
                if not one_light:
                    i0 = int(np.searchsorted(t, T1))
                    base = rp[max(0, i0 - 20):i0]
                    base = base[np.isfinite(base)]
                    if len(base) > 2:
                        tol = max(a.motion_px, 4 * np.std(base))
                        after = np.nonzero((t > T2) & np.isfinite(rp) & (np.abs(rp - base.mean()) > tol))[0]
                        if len(after):
                            T3 = t[after[0]]
                events.append({"T1_s": T1 / OKCLK_HZ, "frame_to_cmd_ms": (T2 - T1) / OKCLK_HZ * 1e3,
                               "cmd_to_motion_ms": (T3 - T2) / OKCLK_HZ * 1e3 if T3 is not None else None,
                               "duty": float(duty[k]) / 4095})
        last_on = mt[k]
    a1 = np.array([e["frame_to_cmd_ms"] for e in events])
    if one_light:
        A = load_json("actuator.json") or {}
        a2 = np.array([tr["onset_ms"] for tr in A.get("trials", []) if tr.get("onset_ms") is not None])
        src2 = "actuator bursts with the light standing still (%d trials with detected motion, threshold %.1f px)" % (
            len(a2), A.get("detect_threshold_px", a.motion_px))
    else:
        a2 = np.array([e["cmd_to_motion_ms"] for e in events if e["cmd_to_motion_ms"] is not None])
        src2 = "fixed reference light in the latency trial (%d events)" % len(a2)
    fper = float(np.nanmedian(np.diff(t[np.isfinite(t)]))) / OKCLK_HZ * 1e3 if np.isfinite(t).sum() > 2 else None
    res = {"events": events, "n": len(events), "n_cmd_to_motion": int(len(a2)), "cmd_to_motion_source": src2,
           "frame_to_cmd_ms_mean": float(a1.mean()) if len(a1) else None, "frame_to_cmd_ms_sd": float(a1.std(ddof=1)) if len(a1) > 1 else None,
           "frame_to_cmd_ms_range": [float(a1.min()), float(a1.max())] if len(a1) else None,
           "cmd_to_motion_ms_mean": float(a2.mean()) if len(a2) else None, "cmd_to_motion_ms_sd": float(a2.std(ddof=1)) if len(a2) > 1 else None,
           "cmd_to_motion_ms_range": [float(a2.min()), float(a2.max())] if len(a2) else None,
           "total_ms_mean": float(a1.mean() + a2.mean()) if len(a1) and len(a2) else None,
           "total_ms_sd": float(np.hypot(a1.std(ddof=1), a2.std(ddof=1))) if len(a1) > 1 and len(a2) > 1 else None,
           "timestamp_resolution_ns": 1e9 / OKCLK_HZ, "frame_period_ms": fper,
           "motion_threshold_px": a.motion_px, "event_rule": "motor starts after >= 0.4 s without drive",
           "alignment": "frames: frame-end marker (id 6) matched to the frame trailer sequence number; command: motor "
                        "record (id 7) timestamp = clock edge the new EN/DIR reached the output flops, its tag = the "
                        "sequence number of the frame it was computed from; all on the okClk counter (9.92 ns)"}
    print("%d target changes: frame -> applied command %s ms; command -> first motion %s ms (%s); total %s ms "
          "(frame period %.3f ms)" %
          (len(events), "%.2f +- %.2f" % (res["frame_to_cmd_ms_mean"], res["frame_to_cmd_ms_sd"] or 0) if len(a1) else "-",
           "%.1f +- %.1f" % (res["cmd_to_motion_ms_mean"], res["cmd_to_motion_ms_sd"] or 0) if len(a2) else "-", src2,
           "%.1f" % res["total_ms_mean"] if res["total_ms_mean"] else "-", fper or 0))
    save_json("latency.json", res)


# ====================================================================================================
# error budget (offline)
# ====================================================================================================
def cmd_budget(a):
    import numpy as np
    J, A, L = load_json("jitter.json"), load_json("actuator.json"), load_json("latency.json")
    T = {n: load_json("track_%s.json" % n) for n in ("stationary", "slow", "fast")}
    S = {n: load_json("speed_%s.json" % n) for n in ("slow", "fast")}
    lines = ["# Error budget (pixels along the controlled axis)", ""]
    terms = {}
    if J:
        terms["stationary centroid jitter (sd)"] = J["target_sd_px"]
    if A and A.get("smallest_reliable"):
        sm = A["smallest_reliable"]
        sds = [s["disp_sd_px"] for s in A["summary"] if s["duty"] == sm["duty"] and s["burst_ms"] == sm["burst_ms"]]
        terms["actuator: smallest reliable step (mean |displacement|)"] = abs(sm["disp_mean_px"])
        terms["actuator: spread of that step (sd)"] = float(np.mean(sds)) if sds else None
        same = [s for s in A["summary"] if not s["reversal"]]
        rev = [s for s in A["summary"] if s["reversal"]]
        if same and rev:
            d_same = np.mean([abs(s["disp_mean_px"]) for s in same]); d_rev = np.mean([abs(s["disp_mean_px"]) for s in rev])
            terms["reversal: lost displacement (same - reversal, mean |px|)"] = float(d_same - d_rev)
            o_s = [s["onset_mean_ms"] for s in same if s["onset_mean_ms"]]; o_r = [s["onset_mean_ms"] for s in rev if s["onset_mean_ms"]]
            if o_s and o_r:
                terms["reversal: extra onset delay (ms, not px)"] = float(np.mean(o_r) - np.mean(o_s))
    lat_s = None
    if L and L.get("total_ms_mean"):
        lat_s = L["total_ms_mean"] / 1e3
    for n in ("slow", "fast"):
        if S.get(n) and lat_s:
            terms["lag %s: latency x image speed (%.0f px/s x %.1f ms)" % (n, S[n]["speed_median_px_s"], lat_s * 1e3)] = S[n]["speed_median_px_s"] * lat_s
    lines.append("| Term | px |")
    lines.append("|---|---|")
    for k, v in terms.items():
        lines.append("| %s | %s |" % (k, "%.2f" % v if v is not None else "-"))
    lines += ["", "| Trial | RMS px | p95 px | lost % | duration s | fps processed | sensor fps | commands/s |", "|---|---|---|---|---|---|---|---|"]
    for n, t in T.items():
        if t:
            lines.append("| %s | %.2f | %.2f | %.2f | %.1f | %.1f | %.1f | %.1f |" % (n, t["rms_px"] or 0, t["p95_abs_px"] or 0, 100 * t["lost_fraction"],
                                                                                  t["seconds"], t["frames_processed_fps"], t["sensor_fps"], t["controller_update_hz"]))
    if T.get("stationary") and J:
        rs, js = (T["stationary"]["rms_px"] or 0), J["target_sd_px"]
        if js >= 0.02:
            lines += ["", "Stationary RMS %.2f px vs centroid jitter %.2f px (ratio %.1f): above ~1 means the loop itself (deadband, "
                      "limit cycling around the minimum step) adds error beyond the centroid noise." % (rs, js, rs / js)]
        else:
            lines += ["", "Stationary RMS %.2f px; centroid jitter %.3f px is negligible, so the stationary error is the loop's own: "
                      "the deadband (%.1f px) and the minimum step." % (rs, js, a.deadband)]
    for n in ("slow", "fast"):
        k = [x for x in terms if x.startswith("lag %s" % n)]
        if T.get(n) and k:
            lines.append("%s trial RMS %.2f px vs predicted lag %.2f px." % (n, T[n]["rms_px"] or 0, terms[k[0]]))
    txt = "\n".join(lines) + "\n"
    print(txt)
    with open(out("error_budget.md"), "w", encoding="utf-8") as f:
        f.write(txt)
    save_json("error_budget.json", {"terms": terms, "trials": T, "latency": L, "speed": S})


# ====================================================================================================
# setup: find the LEDs, the threshold, the motor direction and the smallest duty that moves the arm
# ====================================================================================================
def ask(prompt, default=None, cast=str):
    while True:
        r = input("%s%s: " % (prompt, " [%s]" % default if default is not None else "")).strip()
        if not r and default is not None:
            return cast(default)
        try:
            return cast(r)
        except ValueError:
            print("  ?")


def bright_bands(img, thr):
    """Row bands (view8 rows) holding pixels above thr: [(r0, r1, x_centroid, n, peak)], gaps > 4 rows split bands."""
    import numpy as np
    m = img > thr
    rows = np.nonzero(m.any(axis=1))[0]
    bands = []
    if len(rows) == 0:
        return bands
    start = prev = rows[0]
    for r in list(rows[1:]) + [None]:
        if r is None or r - prev > 4:
            sub = m[start:prev + 1]
            ys, xs = np.nonzero(sub)
            if len(xs) >= 3:
                bands.append((int(start), int(prev), float(xs.mean()), int(len(xs)), int(img[start:prev + 1].max())))
            if r is not None:
                start = r
        if r is not None:
            prev = r
    return bands


def measure_ref(rig, det, rows, seconds):
    import numpy as np
    log = frame_loop(rig, det, seconds, lambda *x: None, None, None) if rows is None else \
        frame_loop(rig, Detector(det.thr, det.min_px, det.max_px, rows, det.axis), seconds, lambda *x: None, None, None)
    p = log["x"] if det.axis == "x" else log["y"]
    return float(np.nanmean(p)) if np.isfinite(p).any() else float("nan"), float(np.nanstd(p)) if np.isfinite(p).any() else float("nan")


def preview(rig, a):
    """Live view to aim the LEDs: the brightest spot is marked; + / - change the exposure; Enter continues."""
    import numpy as np
    print("\nLIVE PREVIEW (window 'setup preview'). Put BOTH lights in view: the fixed reference near the TOP of the image,")
    print("the target LOWER down. You want 'peak' near 255 with the background low.")
    print("Keys in THIS console:  +  longer exposure    -  shorter exposure    Enter  done")
    disp = Display(a.display, a.axis, "setup preview")
    t_print = 0.0
    try:
        while True:
            raw, _ = rig.read(1)
            img = view8(raw[0])
            peak = int(img.max())
            bg = float(np.percentile(img, 99.0))
            nb = int((img > max(bg + 25, 0.5 * (peak + bg))).sum()) if peak > bg + 25 else 0
            yy, xx = np.unravel_index(int(img.argmax()), img.shape)
            d = {"x": float(xx), "y": float(2 * yy), "n": nb} if peak > bg + 25 else None
            txt = "exp %.2f ms  peak %d  background %.0f  bright px %d   (+/- exposure, Enter = done)" % (a.exp, peak, bg, nb)
            disp.show(img, d, None, txt)
            now = time.perf_counter()
            if now - t_print > 0.5:
                print("\r  " + txt + "   ", end="", flush=True)
                t_print = now
            k = key_pressed()
            if k in ("\r", "\n"):
                break
            if k in ("+", "=", "-", "_"):
                a.exp = min(20.0, a.exp * 2) if k in ("+", "=") else max(0.05, a.exp / 2)
                rig.stop_stream()
                rig.start_stream()
                rig.read(4)
    finally:
        print()
        disp.close()


def cmd_setup(a):
    import numpy as np
    cfg = load_config()
    print("\n--- motor supply (E3631A +6V output -> DHB1 VM) ---")
    v = ask("Motor supply voltage (V, max %.1f; Enter = Lab 8 setting)" % SUPPLY_V_MAX, cfg.get("supply_v") or SUPPLY_V_DEFAULT, float)
    i = ask("Current limit (A, max %.1f; Enter = Lab 8 setting)" % SUPPLY_A_MAX, cfg.get("supply_a") or SUPPLY_A_DEFAULT, float)
    if not (0.5 <= v <= SUPPLY_V_MAX and 0.01 <= i <= SUPPLY_A_MAX):
        sys.exit("refusing %.2f V / %.3f A (limits %.1f V, %.1f A)" % (v, i, SUPPLY_V_MAX, SUPPLY_A_MAX))
    cfg.update({"supply_v": v, "supply_a": i, "axis": a.axis, "exp": a.exp, "pmod_ch2": a.pmod_ch2})
    a.supply_v, a.supply_a = v, i
    save_config(cfg)

    print("\n--- finding the target and the fixed reference (both LEDs on, nothing moving) ---")
    rig = Rig(a)
    try:
        rig.start_stream()
        rig.read(4)
        preview(rig, a)
        cfg["exp"] = a.exp
        save_config(cfg)
        imgs = [view8(rig.read(1)[0][0]) for _ in range(30)]
        med = np.median(np.stack(imgs), axis=0)
        peak = float(med.max())
        bg = float(np.percentile(med, 99.0))
        thr = int(max(bg + 25, bg + 0.5 * (peak - bg)))
        print("image: background 99th percentile %.0f, peak %.0f (8-bit) -> threshold %d" % (bg, peak, thr))
        if peak < bg + 60:
            print("WARNING: nothing clearly brighter than the background. Brighter LEDs, a darker scene, or a longer --exp.")
        bands = bright_bands(med, thr)
        for k, (r0, r1, xc, n, pk) in enumerate(bands):
            print("  object %d: rows %d..%d, x %.0f, %d px, peak %d" % (k + 1, 2 * r0, 2 * r1 + 1, xc, n, pk))
        ref_rows = tgt_rows = None
        if len(bands) >= 2:
            k = ask("Which object is the FIXED reference (number)", 1, int) - 1
            t = ask("Which object is the TARGET (number)", 2 if k != 1 else 1, int) - 1
            rb, tb = bands[k], bands[t]
            ref_rows = (max(0, 2 * rb[0] - 40), min(ROWS, 2 * rb[1] + 41))
            if tb[0] > rb[1]:
                tgt_rows = (ref_rows[1] + 4, ROWS)
            else:
                tgt_rows = (0, max(2, ref_rows[0] - 4))
        elif len(bands) == 1:
            print("One bright object: it is the target. Camera motion is measured on it while it is held still "
                  "(actuator, latency), so keep it on a stand for those steps.")
            tgt_rows = (0, ROWS)
        else:
            print("No bright object found.")
        cfg.update({"thr": thr, "ref_rows": "%d:%d" % ref_rows if ref_rows else None,
                    "target_rows": "%d:%d" % tgt_rows if tgt_rows else None})
        save_config(cfg)
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(8, 3.6))
        ax.imshow(med, cmap="gray", vmin=0, vmax=255, extent=(0, COLS, ROWS, 0), aspect="auto")
        if ref_rows:
            ax.axhspan(ref_rows[0], ref_rows[1], color="y", alpha=0.2, label="reference rows")
        if tgt_rows:
            ax.axhspan(tgt_rows[0], tgt_rows[1], color="r", alpha=0.1, label="target rows")
        ax.axvline((COLS - 1) / 2, color="c", lw=1)
        if ref_rows or tgt_rows:
            ax.legend(fontsize=7, loc="upper right")
        ax.set_title("setup: threshold %d" % thr, fontsize=9)
        fig.tight_layout(); fig.savefig(out("setup.png"), dpi=110); plt.close(fig)
        print("saved %s" % out("setup.png"))

        if not ref_rows and not tgt_rows:
            print("Skipping the motor calibration (no light to watch). Aim a flashlight at the camera and run setup again.")
            return
        BURST = 20.0
        print("\n--- motor: direction and the smallest duty that moves the arm (%.0f ms bursts, %.0f Hz PWM) ---" % (BURST, a.pwm_hz))
        det = Detector(thr=thr, rows=parse_rows(cfg["ref_rows"] or cfg["target_rows"], None), axis=a.axis)
        rig.mot.sign = +1
        found = None
        for du in (0.06, 0.08, 0.10, 0.12, 0.15, 0.18, 0.22, 0.27, 0.33, 0.4, 0.5):
            rig.arm(True, burst_ms=BURST)
            p0, s0 = measure_ref(rig, det, None, 0.15)
            if not np.isfinite(p0):
                print("  the light is not in view - put it back in the middle of the picture and run setup again")
                break
            rig.mot.command(du, tag=1, burst=True)
            log = frame_loop(rig, det, 0.6, lambda *x: None)
            tr = log["x"] if a.axis == "x" else log["y"]
            fin = tr[np.isfinite(tr)]
            p1, _ = measure_ref(rig, det, None, 0.15)
            thr_px = max(1.5, 5 * (s0 if np.isfinite(s0) else 0.3))
            if np.isfinite(p1):
                d, how = p1 - p0, "settled"
            elif len(fin):                              # left the picture: direction from its last visible position
                d, how = fin[-1] - p0, "left the picture"
            else:
                d, how = float("nan"), "lost"
            print("  duty %.2f +: image %+.2f px (%s, threshold %.2f)" % (du, d, how, thr_px))
            if np.isfinite(d) and abs(d) > thr_px:
                found = (du, d)
                rig.mot.command(-du, tag=2, burst=True)          # take it back
                frame_loop(rig, det, 0.6, lambda *x: None)
                p2, _ = measure_ref(rig, det, None, 0.15)
                print("  duty %.2f -: image back to %.1f px (started at %.1f)" % (du, p2, p0))
                break
        rig.arm(False)
        if not found:
            print("No movement found up to 50 %% for %.0f ms. Check the supply output, the motor on M1 and the DHB1 header." % BURST)
            return
        du, d = found
        sign = 1 if d > 0 else -1
        cfg.update({"sign": sign, "min_duty": round(du, 2), "max_duty": round(min(0.6, du + 0.23), 2),
                    "step_px_at_min_duty": float(d), "step_burst_ms": BURST})
        save_config(cfg)
        print("direction: a + command moves the image toward %s%s -> sign %+d;  smallest moving duty %.2f "
              "(tracking will use %.2f .. %.2f)" % ("+" if d > 0 else "-", a.axis, sign, du, du, cfg["max_duty"]))
    finally:
        rig.close()
    print("\nsetup saved in %s - every later command uses it." % out("rig_config.json"))


# ====================================================================================================
# demo: every step in order
# ====================================================================================================
def sub_args(a, **kw):
    import copy
    b = copy.copy(a)
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def cmd_supply_off(a):
    """Emergency / end of session: E3631A output OFF, front panel back to local."""
    import pyvisa
    try:
        inst, res = find_e3631a(pyvisa.ResourceManager())
        if inst is None:
            print("E3631A not found - if its output is on, press its Output On/Off key")
            return
        inst.write("SYSTem:REMote"); time.sleep(0.06)
        inst.write("OUTPut:STATe OFF"); time.sleep(0.06)
        st = inst.query("OUTPut:STATe?").strip()
        print("E3631A on %s: output %s" % (res, "OFF" if st in ("0", "OFF") else st))
        inst.write("SYSTem:LOCal")
        inst.close()
    except KeyboardInterrupt:
        print("stopped - if the E3631A output is on, press its Output On/Off key")


def cmd_demo(a):
    import traceback
    def duties():
        return ",".join("%.2f" % min(0.9, a.min_duty * k) for k in (1.0, 1.25, 1.5))
    steps = [
        ("setup", "Setup: supply settings, LEDs, threshold, motor direction, smallest moving duty",
         "Flashlight ON, resting STILL in the camera view (on a stand / propped up), arm at mid-travel. A 2nd fixed light is optional.",
         lambda: cmd_setup(a)),
        ("sensors", "2a / TA check 1+3: six sensors at full rate + camera >= 350 fps for 30 s",
         "Nothing to do - watch the live table.", lambda: cmd_sensors(sub_args(a, seconds=30, temp_hz=None))),
        ("temp100", "2a / TA check 2: temperature sensor polled at 100 Hz", "Nothing to do.",
         lambda: cmd_sensors(sub_args(a, seconds=10, temp_hz=100))),
        ("jitter", "2b: stationary centroid jitter (motor off)", "Flashlight resting still, arm still.",
         lambda: cmd_jitter(sub_args(a, seconds=5))),
        ("actuator", "2b / TA check 4: actuator characterisation (both directions, same-direction vs reversal)",
         "Flashlight resting STILL (its image shift = the camera turning). Hands off the arm. If it asks, re-centre the arm by hand (power is off then) and press Enter.",
         lambda: cmd_actuator(sub_args(a, duties=duties(), bursts="20,40", reps=a.reps, out_name="actuator"))),
        ("repeat", "TA check 4: a repeat command on request (smallest reliable duty, 20 ms, + then -)",
         "Flashlight resting still, hands off the arm.", lambda: cmd_actuator(sub_args(a, duties="%.2f" % a.min_duty, bursts="20", reps=1, out_name="actuator_repeat"))),
        ("speed_slow", "2b: target image speed, camera FIXED (motor off) - SLOW", "Move the target SLOWLY along the marked path, mark to mark, for 15 s.",
         lambda: cmd_speed(sub_args(a, name="slow", seconds=15))),
        ("speed_fast", "2b: target image speed, camera FIXED (motor off) - FAST", "Same path, FAST, for 15 s.",
         lambda: cmd_speed(sub_args(a, name="fast", seconds=15))),
        ("track_stationary", "2b / TA check 5: tracking, stationary target", "Hold the target still near the path's middle for 30 s.",
         lambda: run_tracking(a, "stationary", 30)),
        ("track_slow", "2b / TA check 5: tracking, SLOW moving target", "Move the target SLOWLY between the marks; press M at each mark.",
         lambda: run_tracking(a, "slow", 30)),
        ("track_fast", "2b / TA check 5: tracking, FAST moving target", "Same path, FAST; press M at each mark.",
         lambda: run_tracking(a, "fast", 30)),
        ("latency", "2b / TA check 6: loop latency", "Wait until the loop settles, then JUMP the flashlight ~3 cm sideways in one quick move and "
         "HOLD it dead still there for 2 s. Repeat ~10 times in 60 s (alternate left / right).",
         lambda: (run_tracking(a, "latency", 60), analyse_latency(a))),
        ("budget", "TA check 7: error budget", "Nothing to do.", lambda: cmd_budget(a)),
        ("summary", "Summary of every TA check", "Nothing to do.", lambda: cmd_summary(a)),
    ]
    only = set(a.steps.split(",")) if a.steps else None
    status = {}
    print("=" * 100)
    print("FINAL PROJECT PART 2 - DEMO.  At each step: Enter = run, s = skip, q = quit.  Ctrl+C stops a running step "
          "(motor power goes off) and moves on.")
    print("=" * 100)
    for key, title, todo, fn in steps:
        if only and key not in only:
            continue
        print("\n" + "-" * 100 + "\n[%s] %s\n  YOU: %s" % (key, title, todo))
        r = "" if a.yes else input("  Enter = run, s = skip, q = quit: ").strip().lower()
        if r == "q":
            break
        if r == "s":
            status[key] = "skipped"; continue
        t0 = time.time()
        try:
            fn()
            status[key] = "done (%.0f s)" % (time.time() - t0)
        except KeyboardInterrupt:
            status[key] = "stopped by Ctrl+C"
            print("\n  stopped.")
        except SystemExit as e:
            status[key] = "exit: %s" % e
            print("  %s" % e)
        except Exception as e:
            status[key] = "ERROR: %s" % e
            traceback.print_exc()
        finally:
            _supplies_off()
        if key == "setup":                       # later steps use what setup found
            for k, v in load_config().items():
                if hasattr(a, k) and k in CONFIG_KEYS and getattr(a, "_cli_" + k, None) is None:
                    setattr(a, k, v)
    print("\n" + "=" * 100)
    for k, v in status.items():
        print("  %-18s %s" % (k, v))
    print("results in %s (summary: demo_summary.md)" % RESULTS)


def cmd_summary(a):
    S, T1 = load_json("sensors.json"), load_json("sensors_temp100.json")
    A, AR, J, L = load_json("actuator.json"), load_json("actuator_repeat.json"), load_json("jitter.json"), load_json("latency.json")
    TR = {n: load_json("track_%s.json" % n) for n in ("stationary", "slow", "fast")}
    E = load_json("error_budget.json")
    L_ = ["# Part 2 demo summary", "", "## 2a", ""]
    if S:
        L_.append("**Check 1** - %.1f s, camera **%.1f fps** (sequence gaps %d), %d records, FIFO drops %d, missed polls %d: **%s**"
                  % (S["seconds"], S["camera_fps_delivered"], S["camera_seq_gaps"], S["records"], S["fifo_dropped_records"],
                     S["missed_polls"], "PASS" if S["pass"] else "CHECK"))
        L_ += ["", "| Sensor | Rate Hz | Target Hz | Dev % | NACK | Gaps | Interval mean ms | Jitter sd us | Repeated % |", "|---|---|---|---|---|---|---|---|---|"]
        for n, x in S["sensors"].items():
            L_.append("| %s | %.4f | %.4f | %+.4f | %d | %d | %.4f | %.2f | %.1f |" % (n, x["rate_hz"] or 0, x["target_hz"], x["deviation_pct"],
                      x["nack"], x["seq_gaps"], x["interval_mean_ms"] or 0, x["interval_sd_us"] or 0, 100 * x["repeated_fraction"]))
        fm = S.get("frame_markers", {})
        L_ += ["", "**Check 3** - frame markers %.3f Hz vs camera %.3f fps, marker gaps %d (same okClk counter as every sensor record)"
               % (fm.get("rate_hz", 0), fm.get("camera_fps_delivered", 0), fm.get("marker_count_gaps", -1))]
    if T1:
        x = T1["sensors"][SENSORS[0][1]]
        L_ += ["", "**Check 2** - temperature polled at %.1f Hz: %.1f %% repeated readings, distinct values at %.2f Hz "
               "(ADT7420: one conversion per 240 ms = 4.17 Hz; the register holds the last result)" % (x["rate_hz"], 100 * x["repeated_fraction"], x["distinct_rate_hz"])]
    L_ += ["", "## 2b", ""]
    if A:
        L_.append("**Check 4** - actuator: %d trials, detection threshold %.2f px, PWM %.0f Hz; smallest reliable: %s"
                  % (len(A["trials"]), A["detect_threshold_px"], A["pwm_hz"],
                     "duty %.2f, %.0f ms" % (A["smallest_reliable"]["duty"], A["smallest_reliable"]["burst_ms"]) if A["smallest_reliable"] else "none"))
        L_ += ["", "| Duty | Burst ms | Dir | Reversal | n | Mean px | SD px | Onset ms |", "|---|---|---|---|---|---|---|---|"]
        for x in A["summary"]:
            L_.append("| %.2f | %.0f | %s | %s | %d | %.2f | %.2f | %s |" % (x["duty"], x["burst_ms"], "+" if x["dir"] > 0 else "-",
                      "yes" if x["reversal"] else "no", x["n"], x["disp_mean_px"], x["disp_sd_px"],
                      "%.1f" % x["onset_mean_ms"] if x["onset_mean_ms"] is not None else "-"))
        if A.get("deg_per_px"):
            L_.append("\nDegrees per pixel: %.4f +- %.4f (accelerometer vs image, %d trials)" % (A["deg_per_px"]["deg_per_px"], A["deg_per_px"]["deg_per_px_se"], A["deg_per_px"]["n"]))
    if AR:
        L_.append("\nRepeat command: " + "; ".join("%s %+.2f px" % ("+" if t["dir"] > 0 else "-", t["disp_px"]) for t in AR["trials"]))
    if J:
        L_.append("\nStationary centroid jitter: %.3f px sd (%d valid of %d frames)" % (J["target_sd_px"], J["valid"], J["frames"]))
    if any(TR.values()):
        L_ += ["", "**Check 5** - tracking", "", "| Trial | RMS px | p95 px | Lost % | Duration s | Frames/s processed | Sensor fps | Commands/s | Traversal s |", "|---|---|---|---|---|---|---|---|---|"]
        for n, t in TR.items():
            if t:
                L_.append("| %s | %.2f | %.2f | %.2f | %.1f | %.1f | %.1f | %.1f | %s |" % (n, t["rms_px"] or 0, t["p95_abs_px"] or 0,
                          100 * t["lost_fraction"], t["seconds"], t["frames_processed_fps"], t["sensor_fps"], t["controller_update_hz"],
                          ", ".join("%.2f" % x for x in t.get("traversal_s", [])) or "-"))
    if L:
        L_ += ["", "**Check 6** - latency over %d target changes: frame -> command %s ms, command -> first motion %s ms, total %s ms; "
               "timestamp resolution %.2f ns, frame period %.3f ms, motion threshold %.1f px" %
               (L["n"], "%.2f +- %.2f" % (L["frame_to_cmd_ms_mean"], L["frame_to_cmd_ms_sd"] or 0) if L["frame_to_cmd_ms_mean"] is not None else "-",
                "%.2f +- %.2f" % (L["cmd_to_motion_ms_mean"], L["cmd_to_motion_ms_sd"] or 0) if L["cmd_to_motion_ms_mean"] is not None else "-",
                "%.2f" % L["total_ms_mean"] if L["total_ms_mean"] else "-", L["timestamp_resolution_ns"], L["frame_period_ms"] or 0, L["motion_threshold_px"])]
    if os.path.exists(out("error_budget.md")):
        with open(out("error_budget.md"), encoding="utf-8") as f:
            L_ += ["", "**Check 7** - error budget", "", f.read().replace("# Error budget", "###")]
    txt = "\n".join(L_) + "\n"
    with open(out("demo_summary.md"), "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)
    print("saved %s" % out("demo_summary.md"))


# ====================================================================================================
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["demo", "setup", "sensors", "motor", "motortest", "jitter", "actuator", "speed", "track", "latency",
                                   "budget", "summary", "supply-off"])
    p.add_argument("--steps", default=None, help="demo: only these steps (comma list, e.g. track_slow,track_fast)")
    p.add_argument("--yes", action="store_true", help="demo: do not wait for Enter between steps")
    p.add_argument("--seconds", type=float, default=None)
    p.add_argument("--temp-hz", type=float, default=None)
    p.add_argument("--chunk", type=int, default=32, help="frames per BTPipe read in `sensors`")
    p.add_argument("--min-px", type=int, default=4)
    p.add_argument("--max-px", type=int, default=8000)
    p.add_argument("--pwm-hz", type=float, default=200, help="PWM rate (200 Hz as in Lab 8: the DHB1 does not follow 20 kHz)")
    p.add_argument("--watchdog-ms", type=int, default=150)
    p.add_argument("--duty", type=float, default=0.4)
    p.add_argument("--dir", type=int, default=+1, choices=[-1, 1])
    p.add_argument("--ms", type=float, default=50.0)
    p.add_argument("--duties", default="0.25,0.35,0.5")
    p.add_argument("--bursts", default="20,40")
    p.add_argument("--reps", type=int, default=4)
    p.add_argument("--settle", type=float, default=0.6)
    p.add_argument("--motion-px", type=float, default=1.0)
    p.add_argument("--jump-px", type=float, default=15.0)
    p.add_argument("--name", default="stationary")
    p.add_argument("--out-name", default="actuator")
    p.add_argument("--lost-frames", type=int, default=10, help="stop the motor after this many frames without a target")
    p.add_argument("--save-every", type=int, default=400)
    p.add_argument("--no-display", dest="display", action="store_false")
    # rig settings: command line > results/rig_config.json (written by `setup`) > built-in default
    p.add_argument("--exp", type=float, default=None, help="exposure ms (default 1.0)")
    p.add_argument("--axis", choices=["x", "y"], default=None)
    p.add_argument("--sign", type=int, default=None, choices=[-1, 1])
    p.add_argument("--thr", type=int, default=None)
    p.add_argument("--target-rows", default=None)
    p.add_argument("--ref-rows", default=None)
    p.add_argument("--pmod-ch2", action="store_const", const=True, default=None)
    p.add_argument("--kp", type=float, default=None, help="duty per pixel of error beyond the deadband (0.002)")
    p.add_argument("--deadband", type=float, default=None)
    p.add_argument("--min-duty", type=float, default=None)
    p.add_argument("--max-duty", type=float, default=None)
    p.add_argument("--travel-px", type=float, default=None)
    p.add_argument("--supply-v", type=float, default=None)
    p.add_argument("--supply-a", type=float, default=None)
    a = p.parse_args()
    cfg = load_config()
    for k, d in CONFIG_KEYS.items():
        v = getattr(a, k)
        setattr(a, "_cli_" + k, v)
        if v is None:
            setattr(a, k, cfg.get(k, d) if cfg.get(k) is not None else d)
    if a.seconds is None:
        a.seconds = {"sensors": 30 if not a.temp_hz else 10, "jitter": 5, "speed": 15, "track": 30, "latency": 60}.get(a.cmd, 10)
    if a.cmd not in ("budget", "summary", "supply-off", "demo"):
        print("rig: axis %s, sign %+d, thr %d, exp %.2f ms, ref rows %s, target rows %s, min duty %.2f, supply %s" %
              (a.axis, a.sign, a.thr, a.exp, a.ref_rows, a.target_rows, a.min_duty,
               "%.2f V / %.3f A" % (a.supply_v, a.supply_a) if a.supply_v else "not set (run setup)"))
    if a.cmd == "motortest":
        if "--duty" not in sys.argv:
            a.duty = 0.5
        if "--ms" not in sys.argv:
            a.ms = 250.0
    {"demo": cmd_demo, "setup": cmd_setup, "sensors": cmd_sensors, "motor": cmd_motor, "motortest": cmd_motortest, "jitter": cmd_jitter,
     "actuator": cmd_actuator, "speed": cmd_speed, "track": cmd_track, "latency": cmd_latency, "budget": cmd_budget,
     "summary": cmd_summary, "supply-off": cmd_supply_off}[a.cmd](a)


if __name__ == "__main__":
    main()
