#!/usr/bin/env python3
"""Reveal Waybar when the cursor dwells at the top screen edge."""

import json
import subprocess
import time

from common import (
    current_monitor,
    get_cursor_pos,
    get_monitor_bounds,
    hypr_ipc,
    is_fullscreen,
    is_process_running,
    wayland_env,
)

TOP_THRESHOLD = 5
DWELL_CANCEL_Y = 12
BAR_HEIGHT = 35
DWELL_TIME = 0.05
ACTIVE_POLL = 0.015
IDLE_POLL = 0.05
TRANSITION_TIMEOUT = 0.25


def toggle_waybar():
    subprocess.run(["pkill", "-SIGUSR1", "-x", "waybar"])


def get_waybar_layer_state():
    """Return (has_layer, is_visible, hud_open), or None on IPC failure."""
    out = hypr_ipc("j/layers")
    if not out:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    has_layer = False
    is_visible = False
    hud_open = False
    for monitor_data in data.values():
        for lvl, layers in monitor_data.get("levels", {}).items():
            for layer in layers:
                ns = layer.get("namespace")
                if ns == "waybar":
                    has_layer = True
                    try:
                        if int(lvl) >= 2:
                            is_visible = True
                    except (TypeError, ValueError):
                        pass
                elif ns == "hud-menu":
                    hud_open = True
    return has_layer, is_visible, hud_open


def wait_for_waybar_ready(proc, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        state = get_waybar_layer_state()
        if state is not None and state[0]:
            time.sleep(0.02)
            return True
        time.sleep(0.02)
    return False


class WaybarAutohide:
    def __init__(self, now=None):
        if now is None:
            now = time.monotonic()
        self.edge_enter_time = None
        self.pending_visible = None
        self.pending_deadline = 0.0
        self.monitors = get_monitor_bounds()
        self.last_mon_check = now

    def step(self, now=None):
        if now is None:
            now = time.monotonic()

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
        running = is_process_running("waybar")
        if running:
            state = get_waybar_layer_state()
            if state is None:
                return ACTIVE_POLL if rel_y <= BAR_HEIGHT else IDLE_POLL
            has_layer, visible, hud_open = state
        else:
            has_layer, visible, hud_open = False, False, False
            self.pending_visible = None

        if self.pending_visible is not None:
            if visible == self.pending_visible or now >= self.pending_deadline:
                self.pending_visible = None

        if visible and self.pending_visible is not False:
            self.edge_enter_time = None
        elif rel_y <= TOP_THRESHOLD:
            if self.edge_enter_time is None:
                self.edge_enter_time = now
        elif rel_y > DWELL_CANCEL_Y:
            self.edge_enter_time = None

        if self.pending_visible is None:
            if visible:
                if not hud_open and (rel_y > BAR_HEIGHT or is_fullscreen()):
                    toggle_waybar()
                    self.pending_visible = False
                    self.pending_deadline = now + TRANSITION_TIMEOUT
                    self.edge_enter_time = None
            elif self.edge_enter_time is not None and now - self.edge_enter_time >= DWELL_TIME:
                if is_fullscreen():
                    self.edge_enter_time = None
                elif not running:
                    self.edge_enter_time = None
                    proc = subprocess.Popen(["waybar"], env=wayland_env())
                    if wait_for_waybar_ready(proc):
                        pos2 = get_cursor_pos(default=None)
                        state2 = get_waybar_layer_state()
                        if pos2 is not None and state2 is not None:
                            m2 = current_monitor(self.monitors, pos2[0], pos2[1])
                            if pos2[1] - m2["y"] <= BAR_HEIGHT and not is_fullscreen() and not state2[1]:
                                toggle_waybar()
                                self.pending_visible = True
                                self.pending_deadline = time.monotonic() + TRANSITION_TIMEOUT
                elif has_layer:
                    toggle_waybar()
                    self.pending_visible = True
                    self.pending_deadline = now + TRANSITION_TIMEOUT
                    self.edge_enter_time = None

        active = (
            visible
            or self.edge_enter_time is not None
            or self.pending_visible is not None
            or rel_y <= BAR_HEIGHT
        )
        return ACTIVE_POLL if active else IDLE_POLL


def main():
    controller = WaybarAutohide()
    while True:
        time.sleep(controller.step())


if __name__ == "__main__":
    main()
