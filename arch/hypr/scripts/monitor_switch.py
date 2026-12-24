#!/usr/bin/env python3
"""Automatic two-mode monitor switcher for Hyprland and nwg-displays.

Two exclusive modes:
- Monitor mode: whenever any external monitor is connected, enable only the
  external monitor(s) and disable the laptop internal panel (eDP-1).
- Laptop mode: when no external monitor is connected, enable only eDP-1.

Integrates with nwg-displays profiles (`laptop` and `monitor`), keeping
`monitors.lua`, `monitors.conf` (if present), and `active_profile.json` in sync.
"""

import argparse
import datetime
import fcntl
import json
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time

HYPR_DIR = os.path.expanduser("~/.config/hypr")
MONITORS_LUA = os.path.join(HYPR_DIR, "monitors.lua")
MONITORS_CONF = os.path.join(HYPR_DIR, "monitors.conf")

NWG_DIR = os.path.expanduser("~/.config/nwg-displays")
NWG_CONFIG = os.path.join(NWG_DIR, "config")
NWG_PROFILES_DIR = os.path.join(NWG_DIR, "profiles")
NWG_ACTIVE_PROFILE = os.path.join(NWG_DIR, "active_profile.json")
MONITOR_CACHE_FILE = os.path.join(NWG_DIR, "monitors_cache.json")

TRANSFORMS_INT_TO_STR = {
    0: "normal",
    1: "90",
    2: "180",
    3: "270",
    4: "flipped",
    5: "flipped-90",
    6: "flipped-180",
    7: "flipped-270",
}
TRANSFORMS_STR_TO_INT = {v: k for k, v in TRANSFORMS_INT_TO_STR.items()}

DEFAULT_LAPTOP_SPEC = {
    "name": "eDP-1",
    "description": "",
    "x": 0,
    "y": 0,
    "physical_width": 0,
    "physical_height": 0,
    "transform": "normal",
    "scale": "auto",
    "scale_filter": None,
    "refresh": 60.0,
    "dpms": True,
    "adaptive_sync": False,
    "custom_mode": False,
    "mirror": "",
    "ten_bit": False,
    "color_mode": "",
    "sdr_brightness": 1.0,
    "sdr_saturation": 1.0,
    "primary": False,
    "hdr_min_lum": 0.0,
    "hdr_max_lum": 0.0,
    "hdr_max_avg_lum": 0.0,
    "active": True,
}

DEFAULT_NWG_CONFIG = {
    "view-scale": 0.5,
    "snap-threshold": 10,
    "indicator-timeout": 500,
    "custom-mode": [],
    "use-desc": False,
    "confirm-timeout": 10,
    "profile-bound-wallpapers": True,
}


def is_laptop_output(name):
    return name == "eDP-1" or name.startswith("eDP-")


def load_json(path, default=None):
    try:
        with open(path, "r") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, path)


def get_nwg_config():
    cfg = load_json(NWG_CONFIG)
    if isinstance(cfg, dict):
        return cfg
    return dict(DEFAULT_NWG_CONFIG)


def run_hyprctl(args):
    try:
        res = subprocess.run(
            ["hyprctl"] + args,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.returncode == 0, res.stdout.strip()
    except Exception as e:
        print(f"[monitor_switch] hyprctl {args} failed: {e}", file=sys.stderr)
        return False, ""


def get_monitors_all():
    ok, out = run_hyprctl(["monitors", "all", "-j"])
    if not ok or not out:
        return []
    try:
        data = json.loads(out)
        return data if isinstance(data, list) else []
    except Exception as e:
        print(f"[monitor_switch] failed parsing monitors json: {e}", file=sys.stderr)
        return []


def spec_from_live_monitor(m):
    """Build an nwg-displays style display dict from a live hyprctl monitor dict."""
    t_val = m.get("transform", 0)
    transform = TRANSFORMS_INT_TO_STR.get(t_val, "normal")
    cm = m.get("colorManagementPreset", "")
    color_mode = cm if cm in ("auto", "wide", "edid", "hdr", "hdredid") else ""
    cur_fmt = m.get("currentFormat", "")
    return {
        "name": m.get("name", ""),
        "description": m.get("description", ""),
        "x": int(m.get("x", 0)),
        "y": int(m.get("y", 0)),
        "physical_width": int(m.get("width", 0)),
        "physical_height": int(m.get("height", 0)),
        "transform": transform,
        "scale": float(m.get("scale", 1.0)),
        "scale_filter": None,
        "refresh": round(float(m.get("refreshRate", 60.0)), 2),
        "dpms": bool(m.get("dpmsStatus", True)),
        "adaptive_sync": bool(m.get("vrr", False)),
        "custom_mode": False,
        "mirror": "",
        "ten_bit": cur_fmt in ("XRGB2101010", "XBGR2101010"),
        "color_mode": color_mode,
        "sdr_brightness": float(m.get("sdrBrightness", 1.0)),
        "sdr_saturation": float(m.get("sdrSaturation", 1.0)),
        "primary": False,
        "hdr_min_lum": 0.0,
        "hdr_max_lum": 0.0,
        "hdr_max_avg_lum": 0.0,
        "active": not bool(m.get("disabled", False)),
    }


def _match_spec_in_list(displays, name, description):
    if description:
        for d in displays:
            if d.get("description") == description and d.get("physical_width", 0) > 0:
                return dict(d)
    for d in displays:
        if d.get("name") == name and d.get("physical_width", 0) > 0:
            return dict(d)
    return None


def find_saved_spec(name, description, preferred_profile):
    """Look up saved display settings from nwg-displays profiles and cache."""
    candidates = []
    if preferred_profile:
        candidates.append(os.path.join(NWG_PROFILES_DIR, f"{preferred_profile}.json"))
    if os.path.isdir(NWG_PROFILES_DIR):
        for fname in sorted(os.listdir(NWG_PROFILES_DIR)):
            if fname.endswith(".json"):
                path = os.path.join(NWG_PROFILES_DIR, fname)
                if path not in candidates:
                    candidates.append(path)

    for path in candidates:
        data = load_json(path)
        if isinstance(data, dict) and isinstance(data.get("displays"), list):
            spec = _match_spec_in_list(data["displays"], name, description)
            if spec:
                spec["name"] = name
                if description:
                    spec["description"] = description
                spec["active"] = True
                return spec

    cache = load_json(MONITOR_CACHE_FILE, default={})
    if isinstance(cache, dict):
        for key in (description, name):
            if key and isinstance(cache.get(key), dict):
                spec = dict(cache[key])
                if spec.get("physical_width", 0) > 0:
                    spec["name"] = name
                    if description:
                        spec["description"] = description
                    spec["active"] = True
                    return spec

    return None


def pick_preferred_mode(live_mon):
    """Pick the best mode from availableModes when no saved profile exists."""
    modes = live_mon.get("availableModes") or []
    best = None
    best_score = (-1, -1, -1.0)
    for entry in modes:
        if not isinstance(entry, str) or "@" not in entry:
            continue
        clean = entry[:-2] if entry.endswith("Hz") else entry
        try:
            wh, r_str = clean.split("@", 1)
            w_str, h_str = wh.split("x", 1)
            w, h, r = int(w_str), int(h_str), float(r_str)
        except Exception:
            continue
        # Prefer first/highest resolution, then ~60Hz+ refresh
        score = (w * h, 1 if r >= 59.0 else 0, r)
        if score > best_score:
            best_score = score
            best = (w, h, round(r, 2))
    return best


def build_target_spec(live_mon, preferred_profile, pos_x=0, pos_y=0):
    name = live_mon.get("name", "")
    desc = live_mon.get("description", "")
    saved = find_saved_spec(name, desc, preferred_profile)
    if saved:
        saved["x"] = pos_x
        saved["y"] = pos_y
        saved["active"] = True
        return saved

    # Unknown output (or first-time laptop): use its currently active mode if
    # already enabled, otherwise pick highest available mode with auto scale.
    if not live_mon.get("disabled", True) and live_mon.get("width", 0) > 0:
        spec = spec_from_live_monitor(live_mon)
        spec["x"] = pos_x
        spec["y"] = pos_y
        spec["active"] = True
        return spec

    spec = dict(DEFAULT_LAPTOP_SPEC)
    spec["name"] = name
    spec["description"] = desc
    spec["x"] = pos_x
    spec["y"] = pos_y
    spec["scale"] = "auto"
    mode = pick_preferred_mode(live_mon)
    if mode:
        spec["physical_width"], spec["physical_height"], spec["refresh"] = mode
    else:
        spec["physical_width"] = 0
        spec["physical_height"] = 0
        spec["refresh"] = 60.0
    return spec


def format_hyprctl_monitor_rule(spec):
    name = spec["name"]
    if not spec.get("active", True):
        return f"{name},disable"

    w = spec.get("physical_width", 0)
    h = spec.get("physical_height", 0)
    r = spec.get("refresh", 60.0)
    mode = f"{w}x{h}@{r}" if w and h else "preferred"
    pos = f"{spec.get('x', 0)}x{spec.get('y', 0)}"
    scale = spec.get("scale", "auto")

    parts = [name, mode, pos, str(scale)]
    if spec.get("mirror"):
        parts.extend(["mirror", str(spec["mirror"])])

    color_mode = spec.get("color_mode") or ""
    hdr = color_mode in ("hdr", "hdredid")
    if spec.get("ten_bit") or hdr:
        parts.extend(["bitdepth", "10"])
    if color_mode:
        parts.extend(["cm", color_mode])
        if hdr:
            if spec.get("sdr_brightness", 1.0) != 1.0:
                parts.extend(["sdrbrightness", str(spec["sdr_brightness"])])
            if spec.get("sdr_saturation", 1.0) != 1.0:
                parts.extend(["sdrsaturation", str(spec["sdr_saturation"])])

    vrr = "1" if spec.get("adaptive_sync") else "0"
    parts.extend(["vrr", vrr])

    t_code = TRANSFORMS_STR_TO_INT.get(spec.get("transform", "normal"), 0)
    if t_code:
        parts.extend(["transform", str(t_code)])

    return ",".join(parts)


def write_monitors_files(specs, profile_name):
    """Write monitors.lua (and monitors.conf if it exists) in nwg-displays format."""
    now = datetime.datetime.now()
    ts = now.strftime("%Y-%m-%d at %H:%M:%S")
    lua_lines = [f"-- Generated by monitor_switch.py (profile: {profile_name}) on {ts}.\n"]
    conf_lines = [f"# Generated by monitor_switch.py (profile: {profile_name}) on {ts}.\n"]

    for d in specs:
        name = d["name"]
        lua_props = [f'    output = "{name}"']
        if not d.get("active", True):
            lua_props.append("    disabled = true")
            conf_lines.append(f"monitor={name},disable")
        else:
            w = d.get("physical_width", 0)
            h = d.get("physical_height", 0)
            r = d.get("refresh", 60.0)
            mode = f"{w}x{h}@{r}" if w and h else "preferred"
            pos = f"{d.get('x', 0)}x{d.get('y', 0)}"
            scale = d.get("scale", "auto")
            scale_lua = f'"{scale}"' if isinstance(scale, str) else f"{scale}"

            lua_props.extend([
                f'    mode = "{mode}"',
                f'    position = "{pos}"',
                f"    scale = {scale_lua}",
            ])
            conf_line = f"monitor={name},{mode},{pos},{scale}"

            if d.get("mirror"):
                lua_props.append(f'    mirror = "{d["mirror"]}"')
                conf_line += f",mirror,{d['mirror']}"

            color_mode = d.get("color_mode") or ""
            hdr = color_mode in ("hdr", "hdredid")
            if d.get("ten_bit") or hdr:
                lua_props.append("    bitdepth = 10")
                conf_line += ",bitdepth,10"

            if color_mode:
                lua_props.append(f'    cm = "{color_mode}"')
                conf_line += f",cm,{color_mode}"
                if hdr:
                    sb = d.get("sdr_brightness", 1.0)
                    ss = d.get("sdr_saturation", 1.0)
                    if sb != 1.0:
                        lua_props.append(f"    sdrbrightness = {sb}")
                        conf_line += f",sdrbrightness,{sb}"
                    if ss != 1.0:
                        lua_props.append(f"    sdrsaturation = {ss}")
                        conf_line += f",sdrsaturation,{ss}"

            vrr = 1 if d.get("adaptive_sync") else 0
            lua_props.append(f"    vrr = {vrr}")
            conf_line += f",vrr,{vrr}"
            conf_lines.append(conf_line)

            t_code = TRANSFORMS_STR_TO_INT.get(d.get("transform", "normal"), 0)
            if t_code:
                lua_props.append(f"    transform = {t_code}")
                conf_lines.append(f"monitor={name},transform,{t_code}")

        lua_lines.append("hl.monitor({\n" + ",\n".join(lua_props) + "\n})")

    os.makedirs(HYPR_DIR, exist_ok=True)
    tmp_lua = f"{MONITORS_LUA}.tmp"
    with open(tmp_lua, "w") as f:
        f.write("\n".join(lua_lines) + "\n")
    os.replace(tmp_lua, MONITORS_LUA)

    if os.path.isfile(MONITORS_CONF):
        tmp_conf = f"{MONITORS_CONF}.tmp"
        with open(tmp_conf, "w") as f:
            f.write("\n".join(conf_lines) + "\n")
        os.replace(tmp_conf, MONITORS_CONF)


def update_nwg_active_profile(profile_name):
    save_json(NWG_ACTIVE_PROFILE, {"active_profile": profile_name})


def ensure_default_profiles():
    """Ensure laptop.json and monitor.json exist in nwg-displays profiles."""
    os.makedirs(NWG_PROFILES_DIR, exist_ok=True)
    nwg_cfg = get_nwg_config()

    laptop_path = os.path.join(NWG_PROFILES_DIR, "laptop.json")
    if not os.path.isfile(laptop_path):
        save_json(laptop_path, {"displays": [dict(DEFAULT_LAPTOP_SPEC)], "config": nwg_cfg})


def update_profile_and_cache(profile_name, specs):
    """Persist known monitor specs to nwg-displays profile and cache."""
    nwg_cfg = get_nwg_config()
    profile_path = os.path.join(NWG_PROFILES_DIR, f"{profile_name}.json")
    existing = load_json(profile_path, default={})
    if not isinstance(existing, dict):
        existing = {}

    merged = []
    seen = set()
    for s in specs:
        if s.get("physical_width", 0) > 0:
            merged.append(dict(s))
            seen.add(s["name"])
        elif not s.get("active", True) and is_laptop_output(s["name"]):
            # Preserve valid laptop resolution in monitor.json even while disabled
            laptop_spec = find_saved_spec(s["name"], s.get("description", ""), "laptop")
            if not laptop_spec:
                laptop_spec = dict(DEFAULT_LAPTOP_SPEC)
            laptop_spec["active"] = False
            merged.append(laptop_spec)
            seen.add(s["name"])

    for old in existing.get("displays", []):
        if old.get("name") not in seen:
            merged.append(old)

    save_json(profile_path, {"displays": merged, "config": nwg_cfg})

    cache = load_json(MONITOR_CACHE_FILE, default={})
    if not isinstance(cache, dict):
        cache = {}
    for s in specs:
        if s.get("active", True) and s.get("physical_width", 0) > 0:
            if s.get("description"):
                cache[s["description"]] = dict(s)
            cache[s["name"]] = dict(s)
    save_json(MONITOR_CACHE_FILE, cache)


def state_already_matches(monitors, target_specs):
    by_name = {m["name"]: m for m in monitors}
    for spec in target_specs:
        m = by_name.get(spec["name"])
        if not m:
            return False
        want_active = spec.get("active", True)
        is_active = not m.get("disabled", False)
        if want_active != is_active:
            return False
        if want_active:
            if int(m.get("x", 0)) != int(spec.get("x", 0)) or int(m.get("y", 0)) != int(spec.get("y", 0)):
                return False
            w = spec.get("physical_width", 0)
            h = spec.get("physical_height", 0)
            if w and h and (int(m.get("width", 0)) != int(w) or int(m.get("height", 0)) != int(h)):
                return False
            scale = spec.get("scale")
            if isinstance(scale, (int, float)) and abs(float(m.get("scale", 1.0)) - float(scale)) > 0.01:
                return False
    return True


def get_runtime_dir():
    for candidate in (os.getenv("XDG_RUNTIME_DIR"), f"/run/user/{os.getuid()}"):
        if candidate and os.path.isdir(candidate) and os.access(candidate, os.W_OK):
            return candidate
    return "/tmp"


def sync_monitors(dry_run=False, force_modeset=False):
    ensure_default_profiles()
    sync_lock_fd = None
    if not dry_run:
        runtime_dir = get_runtime_dir()
        sync_lock_fd = open(os.path.join(runtime_dir, "hypr_monitor_sync.lock"), "w")
        fcntl.flock(sync_lock_fd, fcntl.LOCK_EX)

    try:
        monitors = get_monitors_all()
        if not monitors:
            return
        _sync_monitors_impl(monitors, dry_run=dry_run, force_modeset=force_modeset)
    finally:
        if sync_lock_fd is not None:
            fcntl.flock(sync_lock_fd, fcntl.LOCK_UN)
            sync_lock_fd.close()


def _sync_monitors_impl(monitors, dry_run=False, force_modeset=False):

    laptop_mons = [m for m in monitors if is_laptop_output(m.get("name", ""))]
    ext_mons = [m for m in monitors if not is_laptop_output(m.get("name", ""))]

    if ext_mons:
        profile_name = "monitor"
        target_specs = []
        curr_x = 0
        for ext in ext_mons:
            spec = build_target_spec(ext, "monitor", pos_x=curr_x, pos_y=0)
            target_specs.append(spec)
            w = spec.get("physical_width") or ext.get("width") or 1920
            s = spec.get("scale") if isinstance(spec.get("scale"), (int, float)) else 1.0
            curr_x += int(round(w / s))

        for lap in laptop_mons:
            lap_spec = {
                "name": lap["name"],
                "description": lap.get("description", ""),
                "active": False,
            }
            target_specs.append(lap_spec)
    else:
        profile_name = "laptop"
        target_specs = []
        for lap in laptop_mons:
            target_specs.append(build_target_spec(lap, "laptop", pos_x=0, pos_y=0))

    already_ok = state_already_matches(monitors, target_specs)

    if dry_run:
        print(json.dumps({"profile": profile_name, "already_ok": already_ok, "specs": target_specs}, indent=2))
        return

    if not already_ok or force_modeset:
        # Always enable active target monitor(s) BEFORE disabling eDP-1 so Hyprland
        # keeps at least one active output and migrates workspaces cleanly.
        enabled_specs = [s for s in target_specs if s.get("active", True)]
        disabled_specs = [s for s in target_specs if not s.get("active", True)]

        for spec in enabled_specs:
            rule = format_hyprctl_monitor_rule(spec)
            run_hyprctl(["keyword", "monitor", rule])
            run_hyprctl(["dispatch", "dpms", "on", spec["name"]])

        # Brief settle before disabling internal panel when switching to external
        if disabled_specs and enabled_specs:
            time.sleep(0.1)

        for spec in disabled_specs:
            run_hyprctl(["dispatch", "dpms", "off", spec["name"]])
            rule = format_hyprctl_monitor_rule(spec)
            run_hyprctl(["keyword", "monitor", rule])

        # Resolve actual dimensions/refresh for any "preferred"/"auto" external monitor
        updated_monitors = {m["name"]: m for m in get_monitors_all()}
        for spec in target_specs:
            if spec.get("active", True) and (spec.get("physical_width", 0) == 0 or isinstance(spec.get("scale"), str)):
                live = updated_monitors.get(spec["name"])
                if live and not live.get("disabled", False) and live.get("width", 0) > 0:
                    spec["physical_width"] = int(live["width"])
                    spec["physical_height"] = int(live["height"])
                    spec["refresh"] = round(float(live.get("refreshRate", 60.0)), 2)
                    spec["scale"] = float(live.get("scale", 1.0))

        if not already_ok:
            write_monitors_files(target_specs, profile_name)
            update_profile_and_cache(profile_name, target_specs)

    update_nwg_active_profile(profile_name)


def dpms_off_active():
    """Turn DPMS off only on currently active monitors."""
    for m in get_monitors_all():
        if not m.get("disabled", False):
            run_hyprctl(["dispatch", "dpms", "off", m["name"]])


def before_sleep():
    """Ensure active monitor DPMS is on before s2idle so amdgpu wakes cleanly."""
    for m in get_monitors_all():
        if not m.get("disabled", False) and not m.get("dpmsStatus", True):
            run_hyprctl(["dispatch", "dpms", "on", m["name"]])


def signal_daemon_wake():
    """Notify the running daemon to run staggered wake recovery checks."""
    pid_path = os.path.join(get_runtime_dir(), "hypr_monitor_switch.pid")
    try:
        with open(pid_path, "r") as f:
            pid = int(f.read().strip())
        os.kill(pid, signal.SIGUSR1)
        return True
    except Exception:
        return False


def handle_wake():
    """Re-modeset active monitor and keep eDP-1 off after resume from sleep."""
    sync_monitors(force_modeset=True)
    if not signal_daemon_wake():
        for delay in (1.0, 2.5):
            time.sleep(delay)
            sync_monitors(force_modeset=True)


def sync_from_nwg_apply():
    """After nwg-displays Apply settles, save any user-applied monitor settings."""
    try:
        with open(MONITORS_LUA, "r") as f:
            first_line = f.readline()
    except Exception:
        return

    if "Generated by nwg-displays" not in first_line:
        return

    monitors = get_monitors_all()
    if not monitors:
        return

    ext_active = [m for m in monitors if not is_laptop_output(m.get("name", "")) and not m.get("disabled", False)]
    lap_active = [m for m in monitors if is_laptop_output(m.get("name", "")) and not m.get("disabled", False)]

    if ext_active and not lap_active:
        specs = [spec_from_live_monitor(m) for m in ext_active]
        for m in monitors:
            if is_laptop_output(m.get("name", "")):
                specs.append({"name": m["name"], "description": m.get("description", ""), "active": False})
        update_profile_and_cache("monitor", specs)
        update_nwg_active_profile("monitor")
    elif ext_active and lap_active:
        # Both enabled via GUI; preserve external monitor settings and enforce external-only mode
        specs = [spec_from_live_monitor(m) for m in ext_active]
        for m in monitors:
            if is_laptop_output(m.get("name", "")):
                specs.append({"name": m["name"], "description": m.get("description", ""), "active": False})
        update_profile_and_cache("monitor", specs)
        sync_monitors()
    elif lap_active and not any(not is_laptop_output(m.get("name", "")) for m in monitors):
        specs = [spec_from_live_monitor(m) for m in lap_active]
        update_profile_and_cache("laptop", specs)
        update_nwg_active_profile("laptop")


def get_socket2_path():
    sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    runtime_dir = os.getenv("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime_dir, "hypr", sig, ".socket2.sock")


def _start_sleep_watcher(wake_w_fd):
    """Watch logind PrepareForSleep D-Bus signal and notify daemon on resume."""
    state = {"proc": None, "stop": False}

    def _watch():
        while not state["stop"]:
            try:
                proc = subprocess.Popen(
                    [
                        "gdbus",
                        "monitor",
                        "--system",
                        "--dest",
                        "org.freedesktop.login1",
                        "--object-path",
                        "/org/freedesktop/login1",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                state["proc"] = proc
                for line in proc.stdout:
                    if state["stop"]:
                        break
                    if "PrepareForSleep (true,)" in line:
                        before_sleep()
                    elif "PrepareForSleep (false,)" in line:
                        try:
                            os.write(wake_w_fd, b"w")
                        except OSError:
                            pass
                proc.wait()
            except FileNotFoundError:
                return
            except Exception:
                pass
            if not state["stop"]:
                time.sleep(2)

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    return state


def run_daemon():
    runtime_dir = get_runtime_dir()
    lock_path = os.path.join(runtime_dir, "hypr_monitor_switch.lock")
    lock_fd = open(lock_path, "w")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return

    pid_path = os.path.join(runtime_dir, "hypr_monitor_switch.pid")
    with open(pid_path, "w") as f:
        f.write(str(os.getpid()))

    sock_path = get_socket2_path()
    if not sock_path:
        print("[monitor_switch] HYPRLAND_INSTANCE_SIGNATURE not set", file=sys.stderr)
        sys.exit(1)

    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)

    def _on_sigusr1(_signum, _frame):
        try:
            os.write(wake_w, b"s")
        except OSError:
            pass

    signal.signal(signal.SIGUSR1, _on_sigusr1)
    watcher_state = _start_sleep_watcher(wake_w)

    pending_nwg_sync_at = None
    wake_deadlines = []
    initial_synced = False

    try:
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.connect(sock_path)
                    if not initial_synced:
                        sync_monitors()
                        initial_synced = True
                    buf = ""
                    while True:
                        now = time.monotonic()
                        deadlines = []
                        if pending_nwg_sync_at is not None:
                            deadlines.append(pending_nwg_sync_at)
                        if wake_deadlines:
                            deadlines.append(wake_deadlines[0])

                        timeout = None
                        if deadlines:
                            timeout = max(0.05, min(deadlines) - now)

                        readable, _, _ = select.select([s, wake_r], [], [], timeout)

                        if wake_r in readable:
                            try:
                                data = os.read(wake_r, 64)
                            except OSError:
                                data = b""
                            now = time.monotonic()
                            if b"w" in data:
                                sync_monitors(force_modeset=True)
                            # Schedule follow-up checks for monitors that re-handshake slowly
                            wake_deadlines = [now + 1.0, now + 2.5, now + 4.5]

                        now = time.monotonic()
                        while wake_deadlines and now >= wake_deadlines[0]:
                            wake_deadlines.pop(0)
                            sync_monitors(force_modeset=True)

                        if not readable:
                            if pending_nwg_sync_at is not None and now >= pending_nwg_sync_at:
                                pending_nwg_sync_at = None
                                sync_from_nwg_apply()
                            continue

                        if s not in readable:
                            continue

                        chunk = s.recv(4096)
                        if not chunk:
                            # Compositor closed socket2 (Hyprland exited)
                            return

                        buf += chunk.decode("utf-8", errors="ignore")
                        while "\n" in buf:
                            line, buf = buf.split("\n", 1)
                            event = line.split(">>", 1)[0]
                            if event in ("monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2"):
                                pending_nwg_sync_at = None
                                # Debounce rapid hotplug events
                                time.sleep(0.25)
                                while select.select([s], [], [], 0)[0]:
                                    extra = s.recv(4096)
                                    if not extra:
                                        return
                                    buf += extra.decode("utf-8", errors="ignore")
                                    if "\n" in buf:
                                        buf = buf.rsplit("\n", 1)[-1]
                                sync_monitors()
                            elif event == "configreloaded":
                                confirm_timeout = int(get_nwg_config().get("confirm-timeout", 10))
                                pending_nwg_sync_at = time.monotonic() + confirm_timeout + 2
            except FileNotFoundError:
                return
            except Exception as e:
                print(f"[monitor_switch] socket loop error: {e}", file=sys.stderr)
                time.sleep(1)
    finally:
        watcher_state["stop"] = True
        if watcher_state["proc"] is not None:
            try:
                watcher_state["proc"].terminate()
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(description="Hyprland two-mode monitor switcher")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true", help="Sync monitors once and exit")
    group.add_argument("--daemon", action="store_true", help="Run hotplug listener daemon")
    group.add_argument("--dry-run", action="store_true", help="Print target config without applying")
    group.add_argument("--dpms-off", action="store_true", help="Turn DPMS off on active monitor(s)")
    group.add_argument("--dpms-on", action="store_true", help="Restore active monitor DPMS and enforce mode")
    group.add_argument("--before-sleep", action="store_true", help="Prepare active monitor before suspend")
    group.add_argument("--wake", action="store_true", help="Recover displays after suspend wake")
    args = parser.parse_args()

    if args.dry_run:
        sync_monitors(dry_run=True)
    elif args.once:
        sync_monitors()
    elif args.dpms_off:
        dpms_off_active()
    elif args.dpms_on:
        sync_monitors(force_modeset=True)
    elif args.before_sleep:
        before_sleep()
    elif args.wake:
        handle_wake()
    else:
        run_daemon()


if __name__ == "__main__":
    main()
