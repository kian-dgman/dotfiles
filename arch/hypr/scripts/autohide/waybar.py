#!/usr/bin/env python3
"""Reveal Waybar when the cursor dwells at the top screen edge."""

import signal
import subprocess
import time

from common import (
    current_monitor,
    get_cursor_pos,
    get_monitor_bounds,
    is_fullscreen,
    is_process_running,
    wayland_env,
)

TOP_THRESHOLD = 5
BAR_HEIGHT = 35
DWELL_TIME = 0.4


def toggle_waybar():
    subprocess.run(["pkill", "-SIGUSR1", "waybar"])


def wait_for_waybar_ready(timeout=3.0):
    """Wait until waybar is running and has installed its SIGUSR1 handler."""
    deadline = time.time() + timeout
    sig_bit = 1 << (signal.SIGUSR1 - 1)
    while time.time() < deadline:
        res = subprocess.run(["pgrep", "-x", "waybar"], capture_output=True, text=True)
        if res.returncode == 0:
            for pid in res.stdout.strip().split():
                try:
                    with open(f"/proc/{pid}/status") as f:
                        for line in f:
                            if line.startswith("SigCgt:"):
                                mask = int(line.split(":", 1)[1].strip(), 16)
                                if mask & sig_bit:
                                    time.sleep(0.15)
                                    return True
                except Exception:
                    pass
        time.sleep(0.05)
    return False


def main():
    visible = False
    edge_enter_time = None
    monitors = get_monitor_bounds()
    last_mon_check = time.time()

    while True:
        now = time.time()
        if now - last_mon_check > 5.0:
            monitors = get_monitor_bounds()
            last_mon_check = now

        cx, cy = get_cursor_pos()
        mon = current_monitor(monitors, cx, cy)
        rel_y = cy - mon["y"]
        running = is_process_running("waybar")

        if rel_y <= TOP_THRESHOLD:
            if is_fullscreen():
                edge_enter_time = None
                if visible and running:
                    toggle_waybar()
                    visible = False
            elif not visible:
                if edge_enter_time is None:
                    edge_enter_time = now
                elif now - edge_enter_time >= DWELL_TIME:
                    if not running:
                        subprocess.Popen(["waybar"], env=wayland_env())
                        if wait_for_waybar_ready():
                            toggle_waybar()
                            visible = True
                        time.sleep(0.3)
                    else:
                        toggle_waybar()
                        visible = True
                    edge_enter_time = None
        else:
            edge_enter_time = None
            if rel_y > BAR_HEIGHT and visible:
                if running:
                    toggle_waybar()
                visible = False

        time.sleep(0.05)


if __name__ == "__main__":
    main()
