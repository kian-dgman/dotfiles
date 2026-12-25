#!/usr/bin/env python3
"""Open SwayNC panel on right-edge hover and close it when the cursor leaves."""

import subprocess
import time

from common import (
    current_monitor,
    get_cursor_pos,
    get_monitor_bounds,
    is_fullscreen,
    is_layer_open,
    is_process_running,
    wayland_env,
)

RIGHT_THRESHOLD = 5
BAR_HEIGHT = 35
SWAYNC_WIDTH = 468
DWELL_TIME = 0.4
EXIT_DWELL = 0.18
OPEN_GRACE = 0.5


def is_swaync_panel_open():
    return is_layer_open("swaync-control-center")


def main():
    swaync_opened_by_hover = False
    swaync_open_time = 0.0
    last_swaync_close = 0.0
    swaync_armed = True
    last_open_check = 0.0
    edge_enter_time = None
    exit_enter_time = None

    monitors = get_monitor_bounds()
    last_mon_check = time.time()

    while True:
        now = time.time()
        if now - last_mon_check > 5.0:
            monitors = get_monitor_bounds()
            last_mon_check = now

        cx, cy = get_cursor_pos()
        mon = current_monitor(monitors, cx, cy)
        rel_x = cx - mon["x"]
        rel_y = cy - mon["y"]

        if not is_process_running("swaync"):
            subprocess.Popen(["swaync"], env=wayland_env())
            time.sleep(0.3)

        if swaync_opened_by_hover and (now - swaync_open_time > OPEN_GRACE) and (now - last_open_check > 0.2):
            last_open_check = now
            if not is_swaync_panel_open():
                swaync_opened_by_hover = False
                last_swaync_close = now
                exit_enter_time = None

        if not swaync_opened_by_hover and rel_x < mon["w"] - 50:
            swaync_armed = True

        if rel_x >= mon["w"] - RIGHT_THRESHOLD and rel_y > BAR_HEIGHT:
            exit_enter_time = None
            if is_fullscreen():
                edge_enter_time = None
            elif not swaync_opened_by_hover and swaync_armed and (now - last_swaync_close > 0.3):
                if edge_enter_time is None:
                    edge_enter_time = now
                elif now - edge_enter_time >= DWELL_TIME:
                    if not is_swaync_panel_open():
                        subprocess.Popen(["swaync-client", "-op", "-sw"], env=wayland_env())
                        swaync_opened_by_hover = True
                        swaync_open_time = now
                        last_open_check = now
                    swaync_armed = False
                    edge_enter_time = None
            else:
                edge_enter_time = None
        elif swaync_opened_by_hover:
            edge_enter_time = None
            if rel_x < mon["w"] - SWAYNC_WIDTH and (now - swaync_open_time > 0.2):
                if exit_enter_time is None:
                    exit_enter_time = now
                elif now - exit_enter_time >= EXIT_DWELL:
                    subprocess.Popen(["swaync-client", "-cp", "-sw"], env=wayland_env())
                    swaync_opened_by_hover = False
                    last_swaync_close = now
                    exit_enter_time = None
            else:
                exit_enter_time = None
        else:
            edge_enter_time = None
            exit_enter_time = None

        active = edge_enter_time is not None or exit_enter_time is not None or swaync_opened_by_hover
        time.sleep(0.02 if active else 0.05)


if __name__ == "__main__":
    main()
