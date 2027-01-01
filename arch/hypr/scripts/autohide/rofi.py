#!/usr/bin/env python3
"""Open Rofi on left-edge hover and close it when the cursor leaves."""

import subprocess
import time

from common import (
    LOCKED_POLL,
    current_monitor,
    get_cursor_pos,
    get_monitor_bounds,
    is_fullscreen,
    is_layer_open,
    is_process_running,
    is_screen_locked,
    wayland_env,
)

LEFT_THRESHOLD = 5
BAR_HEIGHT = 35
ROFI_WIDTH = 468
DWELL_TIME = 0.05
EXIT_DWELL = 0.18
ACTIVE_POLL = 0.015
IDLE_POLL = 0.05


def main():
    rofi_proc = None
    rofi_opened_by_hover = False
    rofi_open_time = 0.0
    last_rofi_close = 0.0
    rofi_armed = True
    edge_enter_time = None
    exit_enter_time = None

    monitors = get_monitor_bounds()
    last_mon_check = time.monotonic()

    while True:
        now = time.monotonic()
        if is_screen_locked():
            edge_enter_time = None
            exit_enter_time = None
            time.sleep(LOCKED_POLL)
            continue
        cx, cy = get_cursor_pos()
        if now - last_mon_check >= 5.0 or not any(
            m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"]
            for m in monitors
        ):
            monitors = get_monitor_bounds()
            last_mon_check = now

        mon = current_monitor(monitors, cx, cy)
        rel_x = cx - mon["x"]
        rel_y = cy - mon["y"]

        if rofi_proc is not None and rofi_proc.poll() is not None:
            rofi_proc = None
        rofi_running = rofi_proc is not None or is_layer_open("rofi")
        if not rofi_running:
            if rofi_opened_by_hover:
                rofi_opened_by_hover = False
                last_rofi_close = now
                exit_enter_time = None
            if rel_x > 50:
                rofi_armed = True

        if rel_x <= LEFT_THRESHOLD and rel_y > BAR_HEIGHT:
            exit_enter_time = None
            if is_fullscreen() or is_layer_open("hud-menu"):
                edge_enter_time = None
            elif not rofi_running and rofi_armed and (now - last_rofi_close > 0.3):
                if edge_enter_time is None:
                    edge_enter_time = now
                elif now - edge_enter_time >= DWELL_TIME:
                    if is_process_running("rofi"):
                        rofi_armed = False
                        edge_enter_time = None
                    else:
                        rofi_proc = subprocess.Popen(["rofi", "-show", "drun"], env=wayland_env())
                        rofi_opened_by_hover = True
                        rofi_open_time = now
                        rofi_armed = False
                        edge_enter_time = None
            else:
                edge_enter_time = None
        elif rofi_running and rofi_opened_by_hover:
            edge_enter_time = None
            if rel_x > ROFI_WIDTH and (now - rofi_open_time > 0.2):
                if exit_enter_time is None:
                    exit_enter_time = now
                elif now - exit_enter_time >= EXIT_DWELL:
                    subprocess.run(["pkill", "-INT", "-x", "rofi"])
                    if rofi_proc is not None:
                        rofi_proc.poll()
                    rofi_opened_by_hover = False
                    last_rofi_close = now
                    exit_enter_time = None
            else:
                exit_enter_time = None
        else:
            edge_enter_time = None
            exit_enter_time = None

        active = (
            edge_enter_time is not None
            or exit_enter_time is not None
            or rofi_opened_by_hover
            or rel_x <= 40
        )
        time.sleep(ACTIVE_POLL if active else IDLE_POLL)


if __name__ == "__main__":
    main()
