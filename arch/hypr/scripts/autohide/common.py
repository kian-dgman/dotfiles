"""Shared Hyprland IPC and process helpers for edge-triggered autohide daemons."""

import glob
import json
import os
import socket
import subprocess
import time

_HYPR_SOCK_CACHE = None
_LAST_LOCK_CHECK = 0.0
_WAS_LOCKED = False


def wayland_env():
    """Return environment dict with Wayland/X11 display defaults ensured."""
    env = os.environ.copy()
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    env.setdefault("DISPLAY", ":0")
    return env


def _get_hypr_socket():
    """Locate Hyprland's command UNIX socket without spawning hyprctl."""
    global _HYPR_SOCK_CACHE
    if _HYPR_SOCK_CACHE and os.path.exists(_HYPR_SOCK_CACHE):
        return _HYPR_SOCK_CACHE

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig:
        candidate = os.path.join(runtime_dir, "hypr", sig, ".socket.sock")
        if os.path.exists(candidate):
            _HYPR_SOCK_CACHE = candidate
            return candidate

    matches = glob.glob(os.path.join(runtime_dir, "hypr", "*", ".socket.sock"))
    if matches:
        _HYPR_SOCK_CACHE = matches[0]
        return _HYPR_SOCK_CACHE
    return None


def hypr_ipc(command):
    """Send a command over Hyprland's UNIX socket, falling back to hyprctl."""
    sock_path = _get_hypr_socket()
    if sock_path:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(1.0)
                sock.connect(sock_path)
                sock.sendall(command.encode("utf-8"))
                chunks = []
                while True:
                    chunk = sock.recv(8192)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8", errors="replace").strip()
        except OSError:
            pass

    args = command.split()
    if args and args[0].startswith("j/"):
        args = [args[0][2:], "-j"] + args[1:]
    try:
        return subprocess.check_output(["hyprctl"] + args, text=True).strip()
    except Exception:
        return ""


def is_fullscreen():
    """Return True if the active window or active workspace is fullscreen."""
    try:
        out = hypr_ipc("j/activewindow")
        if out:
            data = json.loads(out)
            fs = data.get("fullscreen", False)
            if fs is True or (isinstance(fs, (int, float)) and fs > 0):
                return True
            fsc = data.get("fullscreenClient", 0)
            if fsc is True or (isinstance(fsc, (int, float)) and fsc > 0):
                return True
    except Exception:
        pass

    try:
        out = hypr_ipc("j/activeworkspace")
        if out:
            data = json.loads(out)
            if data.get("hasfullscreen", False):
                return True
    except Exception:
        pass

    return False


def get_monitor_bounds():
    """Return logical (x, y, w, h) dicts for all enabled Hyprland outputs."""
    try:
        out = hypr_ipc("j/monitors")
        if out:
            monitors = json.loads(out)
            bounds = []
            for m in monitors:
                if m.get("disabled", False):
                    continue
                scale = m.get("scale", 1.0) or 1.0
                w = round(m.get("width", 1920) / scale)
                h = round(m.get("height", 1080) / scale)
                if m.get("transform", 0) % 2 == 1:
                    w, h = h, w
                bounds.append({"x": m.get("x", 0), "y": m.get("y", 0), "w": w, "h": h})
            if bounds:
                return bounds
    except Exception:
        pass
    return [{"x": 0, "y": 0, "w": 1920, "h": 1080}]


def get_cursor_pos(default=(9999, 9999)):
    """Return current logical cursor (x, y) coordinates."""
    out = hypr_ipc("cursorpos")
    if out:
        parts = out.split(",")
        if len(parts) == 2:
            try:
                return int(parts[0].strip()), int(parts[1].strip())
            except ValueError:
                pass
    return default


def is_layer_open(namespace):
    """Return True if a Hyprland layer matching `namespace` is open."""
    out = hypr_ipc("j/layers")
    return namespace in out


def current_monitor(monitors, cx, cy):
    """Return the monitor dict containing (cx, cy), falling back to monitors[0]."""
    for m in monitors:
        if m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"]:
            return m
    return monitors[0]


LOCKED_POLL = 0.25


def is_screen_locked(now=None):
    """Return True while hyprlock is running, throttled to avoid per-tick /proc scans."""
    global _LAST_LOCK_CHECK, _WAS_LOCKED
    if now is None:
        now = time.monotonic()
    if now - _LAST_LOCK_CHECK >= (0.25 if _WAS_LOCKED else 0.5):
        _LAST_LOCK_CHECK = now
        _WAS_LOCKED = is_process_running("hyprlock")
    return _WAS_LOCKED


def is_process_running(name, proc=None):
    """Return True if proc or a non-zombie process named `name` is running."""
    if proc is not None and proc.poll() is None:
        return True

    try:
        with os.scandir("/proc") as entries:
            for entry in entries:
                if not entry.name.isdigit():
                    continue
                try:
                    with open(os.path.join(entry.path, "comm"), "r") as f:
                        if f.read().rstrip("\n") != name:
                            continue
                    with open(os.path.join(entry.path, "stat"), "r") as f:
                        stat = f.read()
                    rparen = stat.rfind(")")
                    if rparen != -1 and len(stat) > rparen + 2 and stat[rparen + 2] != "Z":
                        return True
                except OSError:
                    continue
    except OSError:
        pass
    return False
