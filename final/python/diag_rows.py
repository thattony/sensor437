#!/usr/bin/env python3
"""diag_rows.py - why does an LVDS frame come back with ~450 rows instead of 488?

Grabs a few frames under different settings and prints, for each: rows per frame (host and FPGA counter),
pixels per row, sensor frame period, frames abandoned after a lost lane lock, and the lane lock afterwards.
    python diag_rows.py
"""
import time
from final_part1 import open_cam, lvds_up
from cmv300 import LVDS_LANES

CASES = [  # label, acq_start keyword arguments
    ("488 rows, exp 1 ms, default (as status)", dict(rows=488, exposure_ms=1.0)),
    ("488 rows, exp 1 ms, period 20 ms",        dict(rows=488, exposure_ms=1.0, period_ms=20)),
    ("488 rows, exp 0.1 ms, period 20 ms",      dict(rows=488, exposure_ms=0.1, period_ms=20)),
    ("488 rows, exp 5 ms, period 20 ms",        dict(rows=488, exposure_ms=5.0, period_ms=20)),
    ("244 rows, exp 1 ms, period 20 ms",        dict(rows=244, exposure_ms=1.0, period_ms=20)),
    ("100 rows, exp 1 ms, period 20 ms",        dict(rows=100, exposure_ms=1.0, period_ms=20)),
    ("488 rows, test pattern, period 20 ms",    dict(rows=488, exposure_ms=1.0, period_ms=20, test_pattern=True)),
    ("488 rows, exp 1 ms, free-run",            dict(rows=488, exposure_ms=1.0, free_run=True)),
]


def main():
    with open_cam() as cam:
        lvds_up(cam)
        for label, kw in CASES:
            lost0 = cam.wire_out(0x29) & 0xFFFF
            cam.acq_start(clk40=True, **kw)
            rows = []
            try:
                for _ in range(5):
                    px, info = cam.grab_frame(timeout=2.0)
                    rows.append(info["rows"])
                err = ""
            except Exception as e:
                err = "  ERROR %s" % e
            g = cam.geometry()
            per = cam.frame_period_us()
            cam.acq_stop()
            lost = ((cam.wire_out(0x29) & 0xFFFF) - lost0) & 0xFFFF
            st = cam.lvds_status()
            print("%-40s host rows %s | FPGA %d rows x %d px | period %.0f us | abandoned %d | locked %s%s" %
                  (label, rows, g["rows_per_frame"], g["pixels_per_row"], per, lost, st["locked"], err))
        for lane in range(5):
            cam.lvds_select(lane); time.sleep(0.005)
            s = cam.lvds_status()
            print("  lane %d %-4s tap %2d  hits %3d/255" % (lane, LVDS_LANES[lane], s["tap"], s["hits"]))
        cam.lvds_select(0)


if __name__ == "__main__":
    main()
