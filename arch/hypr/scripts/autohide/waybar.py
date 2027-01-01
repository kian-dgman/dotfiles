#!/usr/bin/env python3
"""Spawn Waybar on top-edge hover and close it when the cursor leaves."""

import os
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

TOP_THRESHOLD = 5
DWELL_CANCEL_Y = 12
BAR_HEIGHT = 35
DWELL_TIME = 0.05
EXIT_DWELL = 0.18
OPEN_GRACE = 0.2
CLOSE_COOLDOWN = 0.3
ACTIVE_POLL = 0.015
IDLE_POLL = 0.05


def stop_waybar(proc=None):
    """Terminate Waybar and reap the child process if owned by this daemon."""
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            pass
    if proc is None or proc.poll() is None:
        subprocess.run(["pkill", "-x", "waybar"], check=False)
    if proc is not None:
        proc.poll()


class WaybarAutohide:
    def __init__(self, now=None):
        if now is None:
            now = time.monotonic()
        self.proc = None
        self.opened_by_hover = False
        self.open_time = 0.0
        self.last_close = -CLOSE_COOLDOWN
        self.was_running = False
        # Defer arming until the first valid cursor read so a boot-time y=0 cursor won't trigger reveal.
        self.armed = None
        self.edge_enter_time = None
        self.exit_enter_time = None
        self.monitors = get_monitor_bounds()
        self.last_mon_check = now

    def step(self, now=None):
        if now is None:
            now = time.monotonic()

        if is_screen_locked():
            self.edge_enter_time = None
            self.exit_enter_time = None
            return LOCKED_POLL

        pos = get_cursor_pos(default=None)
        if pos is None:
            return IDLE_POLL
        cx, cy = pos

        if now - self.last_mon_check >= 5.0 or not any(
            m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"]
            for m in self.monitors
        ):
            self.monitors = get_monitor_bounds()
            self.last_mon_check = now

        mon = current_monitor(self.monitors, cx, cy)
        rel_y = cy - mon["y"]
        if self.armed is None:
            self.armed = rel_y > TOP_THRESHOLD

        if self.proc is not None and self.proc.poll() is not None:
            self.proc = None
        running = self.proc is not None or is_layer_open("waybar")
        if not running:
            if self.opened_by_hover or (self.was_running and rel_y <= TOP_THRESHOLD):
                self.armed = False
                self.last_close = now
            if self.opened_by_hover:
                self.opened_by_hover = False
                self.exit_enter_time = None
            if rel_y > BAR_HEIGHT:
                self.armed = True

            self.exit_enter_time = None
            if not self.armed or (now - self.last_close <= CLOSE_COOLDOWN):
                self.edge_enter_time = None
            elif rel_y <= TOP_THRESHOLD:
                if is_fullscreen() or is_layer_open("hud-menu") or is_layer_open("rofi"):
                    self.edge_enter_time = None
                elif self.edge_enter_time is None:
                    self.edge_enter_time = now
            elif rel_y > DWELL_CANCEL_Y:
                self.edge_enter_time = None
            elif self.edge_enter_time is not None and (is_fullscreen() or is_layer_open("hud-menu") or is_layer_open("rofi")):
                self.edge_enter_time = None

            if self.edge_enter_time is not None and now - self.edge_enter_time >= DWELL_TIME:
                if is_process_running("waybar"):
                    self.armed = False
                    self.edge_enter_time = None
                else:
                    self.proc = subprocess.Popen(
                        ["waybar"],
                        cwd=os.path.expanduser("~"),
                        env=wayland_env(),
                        start_new_session=True,
                    )
                    self.opened_by_hover = True
                    self.open_time = now
                    self.armed = False
                    self.edge_enter_time = None
        elif self.opened_by_hover:
            self.edge_enter_time = None
            hud_open = is_layer_open("hud-menu")
            if not hud_open and is_fullscreen():
                stop_waybar(self.proc)
                self.proc = None
                self.opened_by_hover = False
                self.last_close = now
                self.exit_enter_time = None
            elif not hud_open and rel_y > BAR_HEIGHT and (now - self.open_time > OPEN_GRACE):
                if self.exit_enter_time is None:
                    self.exit_enter_time = now
                elif now - self.exit_enter_time >= EXIT_DWELL:
                    stop_waybar(self.proc)
                    self.proc = None
                    self.opened_by_hover = False
                    self.last_close = now
                    self.exit_enter_time = None
            else:
                self.exit_enter_time = None
        else:
            self.edge_enter_time = None
            self.exit_enter_time = None

        self.was_running = running

        active = (
            self.edge_enter_time is not None
            or self.exit_enter_time is not None
            or self.opened_by_hover
            or rel_y <= 40
        )
        return ACTIVE_POLL if active else IDLE_POLL


def main():
    controller = WaybarAutohide()
    while True:
        time.sleep(controller.step())


if __name__ == "__main__":
    main()
