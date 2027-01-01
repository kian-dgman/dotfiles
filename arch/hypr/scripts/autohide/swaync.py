#!/usr/bin/env python3
"""Open SwayNC panel on right-edge hover and close it when the cursor leaves."""

import os
import subprocess
import time

from gi.repository import Gio, GLib

from common import (
    LOCKED_POLL,
    current_monitor,
    get_cursor_pos,
    get_monitor_bounds,
    hypr_ipc,
    is_fullscreen,
    is_layer_open,
    is_process_running,
    is_screen_locked,
    wayland_env,
)

RIGHT_THRESHOLD = 5
DWELL_CANCEL_X = 12
TOP_BAR_TRIGGER = 3
BAR_HEIGHT = 35
SWAYNC_WIDTH = 468
DWELL_TIME = 0.05
EXIT_DWELL = 0.18
OPEN_TIMEOUT = 2.0
ACTIVE_POLL = 0.015
IDLE_POLL = 0.05

_CC_BUS_NAME = "org.erikreider.swaync.cc"
_CC_OBJ_PATH = "/org/erikreider/swaync/cc"
_CC_PROXY = None
_PP_BUS_NAME = "org.freedesktop.UPower.PowerProfiles"
_PP_OBJ_PATH = "/org/freedesktop/UPower/PowerProfiles"
_PP_PROXY = None
_SYNC_SCRIPT = os.path.expanduser("~/.config/hypr/scripts/swaync_actions.sh")
_LAST_PROFILE = None


def _get_active_power_profile():
    global _PP_PROXY
    if _PP_PROXY is None or _PP_PROXY.get_name_owner() is None:
        _PP_PROXY = None
        try:
            proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM,
                (
                    Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES
                    | Gio.DBusProxyFlags.DO_NOT_CONNECT_SIGNALS
                    | Gio.DBusProxyFlags.DO_NOT_AUTO_START
                ),
                None,
                _PP_BUS_NAME,
                _PP_OBJ_PATH,
                "org.freedesktop.DBus.Properties",
                None,
            )
            if proxy.get_name_owner() is None:
                return None
            _PP_PROXY = proxy
        except GLib.Error:
            return None
    try:
        res = _PP_PROXY.call_sync(
            "Get",
            GLib.Variant("(ss)", (_PP_BUS_NAME, "ActiveProfile")),
            Gio.DBusCallFlags.NO_AUTO_START,
            500,
            None,
        )
        return str(res.unpack()[0])
    except GLib.Error:
        _PP_PROXY = None
        return None


def _trigger_sync_profile():
    global _LAST_PROFILE
    profile = _get_active_power_profile()
    if profile:
        _LAST_PROFILE = profile
    subprocess.Popen(
        [_SYNC_SCRIPT, "sync-profile"],
        env=wayland_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def _sync_profile_if_changed():
    global _LAST_PROFILE
    profile = _get_active_power_profile()
    if profile and profile != _LAST_PROFILE:
        _LAST_PROFILE = profile
        subprocess.Popen(
            [_SYNC_SCRIPT, "sync-profile"],
            env=wayland_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )


def _is_overlay_blocking():
    layers = hypr_ipc("j/layers")
    return "hud-menu" in layers or "rofi" in layers


def _get_cc_proxy():
    global _CC_PROXY
    if _CC_PROXY is not None:
        if _CC_PROXY.get_name_owner() is not None:
            return _CC_PROXY, True
        _CC_PROXY = None
    try:
        proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION,
            (
                Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES
                | Gio.DBusProxyFlags.DO_NOT_CONNECT_SIGNALS
                | Gio.DBusProxyFlags.DO_NOT_AUTO_START
            ),
            None,
            _CC_BUS_NAME,
            _CC_OBJ_PATH,
            _CC_BUS_NAME,
            None,
        )
        if proxy.get_name_owner() is None:
            return None, True
        _CC_PROXY = proxy
        return _CC_PROXY, True
    except GLib.Error:
        return None, False


def is_swaync_panel_open():
    global _CC_PROXY
    proxy, _has_dbus = _get_cc_proxy()
    if proxy is not None:
        try:
            res = proxy.call_sync("GetVisibility", None, Gio.DBusCallFlags.NO_AUTO_START, 500, None)
            return bool(res.unpack()[0])
        except GLib.Error:
            _CC_PROXY = None
    return is_layer_open("swaync-control-center")


def set_swaync_visible(visible):
    global _CC_PROXY
    proxy, has_dbus = _get_cc_proxy()
    if proxy is not None:
        try:
            proxy.call_sync(
                "SetVisibility",
                GLib.Variant("(b)", (visible,)),
                Gio.DBusCallFlags.NO_AUTO_START,
                1000,
                None,
            )
            return True
        except GLib.Error:
            _CC_PROXY = None
            return False
    if has_dbus or not is_process_running("swaync"):
        return False
    flag = "-op" if visible else "-cp"
    subprocess.Popen(["swaync-client", flag, "-sw"], env=wayland_env())
    return True


def main():
    swaync_opened_by_hover = False
    swaync_seen_open = False
    swaync_open_time = 0.0
    last_swaync_close = 0.0
    swaync_armed = True
    last_open_check = 0.0
    was_panel_open = False
    edge_enter_time = None
    exit_enter_time = None

    monitors = get_monitor_bounds()
    last_mon_check = time.monotonic()
    _trigger_sync_profile()

    while True:
        now = time.monotonic()
        if is_screen_locked():
            edge_enter_time = None
            exit_enter_time = None
            time.sleep(LOCKED_POLL)
            continue
        pos = get_cursor_pos(default=None)
        if pos is None:
            time.sleep(IDLE_POLL)
            continue
        cx, cy = pos

        if now - last_mon_check >= 5.0 or not any(
            m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"]
            for m in monitors
        ):
            monitors = get_monitor_bounds()
            last_mon_check = now

        mon = current_monitor(monitors, cx, cy)
        rel_x = cx - mon["x"]
        rel_y = cy - mon["y"]

        cc_proxy, _ = _get_cc_proxy()
        if cc_proxy is None and not is_process_running("swaync"):
            subprocess.Popen(
                ["systemctl", "--user", "start", "--no-block", "swaync.service"],
                env=wayland_env(),
            )
            time.sleep(0.3)

        if swaync_opened_by_hover and (now - last_open_check > 0.1):
            last_open_check = now
            panel_open = is_swaync_panel_open()
            if panel_open:
                swaync_seen_open = True
                if not was_panel_open:
                    was_panel_open = True
                    _trigger_sync_profile()
                else:
                    _sync_profile_if_changed()
            elif swaync_seen_open or (now - swaync_open_time > OPEN_TIMEOUT):
                swaync_opened_by_hover = False
                swaync_seen_open = False
                was_panel_open = False
                last_swaync_close = now
                exit_enter_time = None
        elif not swaync_opened_by_hover and (now - last_open_check > 0.2):
            last_open_check = now
            panel_open = is_swaync_panel_open()
            if panel_open and not was_panel_open:
                was_panel_open = True
                _trigger_sync_profile()
            elif not panel_open:
                was_panel_open = False

        if not swaync_opened_by_hover and rel_x < mon["w"] - DWELL_CANCEL_X:
            swaync_armed = True

        in_trigger = rel_x >= mon["w"] - RIGHT_THRESHOLD and rel_y > BAR_HEIGHT
        in_dwell_band = rel_x >= mon["w"] - DWELL_CANCEL_X and rel_y > BAR_HEIGHT

        if not swaync_opened_by_hover and (in_trigger or (edge_enter_time is not None and in_dwell_band)):
            exit_enter_time = None
            if not swaync_armed or (now - last_swaync_close <= 0.3) or is_fullscreen() or _is_overlay_blocking():
                edge_enter_time = None
            else:
                if edge_enter_time is None and in_trigger:
                    edge_enter_time = now
                if edge_enter_time is not None and now - edge_enter_time >= DWELL_TIME:
                    if is_swaync_panel_open():
                        swaync_armed = False
                        edge_enter_time = None
                    else:
                        if set_swaync_visible(True):
                            swaync_opened_by_hover = True
                            swaync_seen_open = False
                            was_panel_open = True
                            swaync_open_time = now
                            last_open_check = now
                            swaync_armed = False
                            edge_enter_time = None
                            _trigger_sync_profile()
        elif swaync_opened_by_hover:
            edge_enter_time = None
            if _is_overlay_blocking():
                set_swaync_visible(False)
                swaync_opened_by_hover = False
                swaync_seen_open = False
                was_panel_open = False
                last_swaync_close = now
                exit_enter_time = None
            elif swaync_seen_open and (rel_x < mon["w"] - SWAYNC_WIDTH or rel_y <= TOP_BAR_TRIGGER) and (now - swaync_open_time > 0.2):
                if exit_enter_time is None:
                    exit_enter_time = now
                elif now - exit_enter_time >= EXIT_DWELL:
                    set_swaync_visible(False)
                    swaync_opened_by_hover = False
                    swaync_seen_open = False
                    was_panel_open = False
                    last_swaync_close = now
                    exit_enter_time = None
            else:
                exit_enter_time = None
        else:
            edge_enter_time = None
            exit_enter_time = None

        active = (
            edge_enter_time is not None
            or exit_enter_time is not None
            or swaync_opened_by_hover
            or rel_x >= mon["w"] - 40
        )
        time.sleep(ACTIVE_POLL if active else IDLE_POLL)


if __name__ == "__main__":
    main()
