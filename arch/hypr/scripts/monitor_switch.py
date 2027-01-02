#!/usr/bin/env python3
"""Topology-aware monitor switcher for Hyprland and nwg-displays."""

import argparse
import datetime
import fcntl
import glob
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import audio_route

HYPR_DIR = os.path.expanduser("~/.config/hypr")
MONITORS_LUA = os.path.join(HYPR_DIR, "monitors.lua")
MONITORS_CONF = os.path.join(HYPR_DIR, "monitors.conf")
SWAYNC_ACTIONS_SCRIPT = os.path.join(HYPR_DIR, "scripts", "swaync_actions.sh")

NWG_DIR = os.path.expanduser("~/.config/nwg-displays")
NWG_CONFIG = os.path.join(NWG_DIR, "config")
NWG_PROFILES_DIR = os.path.join(NWG_DIR, "profiles")
NWG_ACTIVE_PROFILE = os.path.join(NWG_DIR, "active_profile.json")
MONITOR_CACHE_FILE = os.path.join(NWG_DIR, "monitors_cache.json")
TOPOLOGY_PROFILES_FILE = os.path.join(NWG_DIR, "topology_profiles.json")
MONITOR_BLUETOOTH_FILE = os.path.join(NWG_DIR, "monitor_bluetooth.json")

LID_STATE_GLOB = "/proc/acpi/button/lid/*/state"
BACKLIGHT_GLOB = "/sys/class/backlight/*/brightness"
KBD_BACKLIGHT_BRIGHTNESS = "/sys/class/leds/platform::kbd_backlight/brightness"
VALID_MODES = ("external", "extend", "mirror", "laptop")
VALID_AUDIO_PREFS = ("auto", "external", "internal")
COLOR_MODES = ("auto", "wide", "edid", "hdr", "hdredid")
SUSPEND_COOLDOWN_SECS = 5.0
WAKE_COALESCE_SECS = 0.8
BT_ACTION_COOLDOWN_SECS = 8.0
MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")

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
    "profile-bound-wallpapers": False,
}


def is_laptop_output(name):
    return name == "eDP-1" or name.startswith("eDP-")


def output_key(m):
    desc = (m.get("description") or "").strip()
    return desc if desc else (m.get("name") or "").strip()


def topology_key(monitors):
    if monitors and all(is_laptop_output(m.get("name", "")) for m in monitors):
        return "laptop"
    keys = sorted(k for k in (output_key(m) for m in monitors) if k)
    return "|".join(keys) if keys else "laptop"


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


def load_topology_store():
    data = load_json(TOPOLOGY_PROFILES_FILE)
    if isinstance(data, dict) and isinstance(data.get("topologies"), dict):
        return data
    return {"version": 1, "topologies": {}}


def save_topology_store(store):
    save_json(TOPOLOGY_PROFILES_FILE, store)


def default_mode_for_monitors(monitors):
    has_ext = any(not is_laptop_output(m.get("name", "")) for m in monitors)
    return "external" if has_ext else "laptop"


def resolve_mode(monitors, store=None):
    if store is None:
        store = load_topology_store()
    tkey = topology_key(monitors)
    entry = store.get("topologies", {}).get(tkey)
    has_ext = any(not is_laptop_output(m.get("name", "")) for m in monitors)
    if isinstance(entry, dict):
        mode = entry.get("mode")
        if mode in VALID_MODES:
            if mode in ("external", "extend", "mirror") and not has_ext:
                return "laptop"
            return mode
    return default_mode_for_monitors(monitors)


def resolve_audio_preference(monitors, store=None):
    if store is None:
        store = load_topology_store()
    tkey = topology_key(monitors)
    entry = store.get("topologies", {}).get(tkey)
    if isinstance(entry, dict):
        pref = entry.get("audio_preference")
        if pref in VALID_AUDIO_PREFS:
            return pref
    return "auto"


def _sync_audio(monitors, mode, audio_pref, retry_hdmi_wait=0.0):
    try:
        audio_route.sync_audio_for_monitors(
            monitors,
            mode,
            audio_preference=audio_pref,
            retry_hdmi_wait=retry_hdmi_wait,
        )
    except Exception as e:
        print(f"[monitor_switch] audio sync failed: {e}", file=sys.stderr)


def load_monitor_bluetooth_rules():
    data = load_json(MONITOR_BLUETOOTH_FILE)
    if isinstance(data, dict):
        data = data.get("rules")
    if not isinstance(data, list):
        return []
    rules = []
    for item in data:
        if not isinstance(item, dict):
            continue
        mon = str(item.get("monitor") or "").strip()
        mac = str(item.get("mac") or "").strip().upper()
        if not mon or not MAC_RE.match(mac):
            continue
        rules.append({
            "monitor": mon,
            "mac": mac,
            "disconnect_on_unplug": bool(item.get("disconnect_on_unplug", True)),
            "power_on_if_off": bool(item.get("power_on_if_off", False)),
        })
    return rules


def _bt_state_path():
    return os.path.join(get_runtime_dir(), "hypr_monitor_bt.json")


def _run_bluetoothctl(args, timeout=3):
    env = dict(os.environ, LC_ALL="C")
    try:
        res = subprocess.run(
            ["bluetoothctl"] + list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return res.returncode, res.stdout
    except Exception:
        return 1, ""


def _bt_adapter_powered():
    rc, out = _run_bluetoothctl(["show"])
    return rc == 0 and any(line.strip() == "Powered: yes" for line in out.splitlines())


def _bt_device_connected(mac):
    rc, out = _run_bluetoothctl(["info", mac])
    return rc == 0 and any(line.strip() == "Connected: yes" for line in out.splitlines())


def _spawn_bluetoothctl(args):
    proc = subprocess.Popen(
        ["bluetoothctl"] + list(args),
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    threading.Thread(target=proc.wait, daemon=True).start()


def sync_monitor_bluetooth(monitors):
    rules = load_monitor_bluetooth_rules()
    if not rules or not shutil.which("bluetoothctl"):
        return

    present = {output_key(m) for m in monitors if output_key(m)}
    active = {output_key(m) for m in monitors if output_key(m) and not m.get("disabled", False)}

    state_path = _bt_state_path()
    state = load_json(state_path, default={})
    if not isinstance(state, dict):
        state = {}
    seen = set(state.get("seen_monitors") or [])
    prev_seen = set(seen)
    now = time.monotonic()
    last_attempts = {
        k: ts
        for k, ts in (state.get("last_attempts") or {}).items()
        if isinstance(ts, (int, float)) and 0 <= (now - ts) < BT_ACTION_COOLDOWN_SECS
    }

    connect_rules = [r for r in rules if r["monitor"] in active]
    present_macs = {r["mac"] for r in rules if r["monitor"] in present}
    active_macs = {r["mac"] for r in connect_rules}
    for r in connect_rules:
        seen.add(r["monitor"])

    disconnect_macs = []
    for r in rules:
        if r["monitor"] not in present and r["monitor"] in seen:
            seen.discard(r["monitor"])
            if (
                r["disconnect_on_unplug"]
                and r["mac"] not in present_macs
                and r["mac"] not in active_macs
                and r["mac"] not in disconnect_macs
            ):
                disconnect_macs.append(r["mac"])

    connect_macs = []
    for r in connect_rules:
        if r["mac"] not in connect_macs:
            connect_macs.append(r["mac"])

    state_dirty = seen != prev_seen
    if connect_macs or disconnect_macs:
        powered = _bt_adapter_powered()
        if not powered and any(r["power_on_if_off"] for r in connect_rules):
            rc, _ = _run_bluetoothctl(["power", "on"], timeout=5)
            powered = rc == 0

        if powered:
            for mac in connect_macs:
                key = f"connect:{mac}"
                if key in last_attempts:
                    continue
                if not _bt_device_connected(mac):
                    _spawn_bluetoothctl(["connect", mac])
                    last_attempts[key] = now
                    state_dirty = True

            for mac in disconnect_macs:
                key = f"disconnect:{mac}"
                if key in last_attempts:
                    continue
                if _bt_device_connected(mac):
                    _spawn_bluetoothctl(["disconnect", mac])
                    last_attempts[key] = now
                    state_dirty = True

    if state_dirty or last_attempts != (state.get("last_attempts") or {}):
        save_json(state_path, {
            "seen_monitors": sorted(seen),
            "last_attempts": last_attempts,
        })


def _sync_bluetooth(monitors):
    try:
        sync_monitor_bluetooth(monitors)
    except Exception as e:
        print(f"[monitor_switch] bluetooth sync failed: {e}", file=sys.stderr)


def run_hyprctl(args):
    try:
        res = subprocess.run(
            ["hyprctl"] + args,
            capture_output=True,
            text=True,
            timeout=5,
        )
        out = res.stdout.strip()
        ok = res.returncode == 0 and out != "unknown request" and not out.startswith("error:")
        return ok, out
    except Exception as e:
        print(f"[monitor_switch] hyprctl {args} failed: {e}", file=sys.stderr)
        return False, ""


def _lua_escape(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def format_lua_monitor_call(spec, single_line=False):
    name = _lua_escape(spec["name"])
    props = [f'output = "{name}"']
    if not spec.get("active", True):
        props.append("disabled = true")
    else:
        w = spec.get("physical_width", 0)
        h = spec.get("physical_height", 0)
        r = spec.get("refresh", 60.0)
        mode = f"{w}x{h}@{r}" if w and h else "preferred"
        pos = f"{spec.get('x', 0)}x{spec.get('y', 0)}"
        scale = spec.get("scale", "auto")
        scale_lua = f'"{_lua_escape(scale)}"' if isinstance(scale, str) else f"{scale}"

        props.extend([
            f'mode = "{mode}"',
            f'position = "{pos}"',
            f"scale = {scale_lua}",
        ])

        if spec.get("mirror"):
            props.append(f'mirror = "{_lua_escape(spec["mirror"])}"')

        color_mode = spec.get("color_mode") or ""
        hdr = color_mode in ("hdr", "hdredid")
        if spec.get("ten_bit") or hdr:
            props.append("bitdepth = 10")

        if color_mode:
            props.append(f'cm = "{_lua_escape(color_mode)}"')
            if hdr:
                if spec.get("sdr_brightness", 1.0) != 1.0:
                    props.append(f"sdrbrightness = {spec['sdr_brightness']}")
                if spec.get("sdr_saturation", 1.0) != 1.0:
                    props.append(f"sdrsaturation = {spec['sdr_saturation']}")

        vrr = 1 if spec.get("adaptive_sync") else 0
        props.append(f"vrr = {vrr}")

        t_code = TRANSFORMS_STR_TO_INT.get(spec.get("transform", "normal"), 0)
        if t_code:
            props.append(f"transform = {t_code}")

    if single_line:
        return "hl.monitor({ " + ", ".join(props) + " })"
    return "hl.monitor({\n" + ",\n".join(f"    {p}" for p in props) + "\n})"


def apply_monitor_spec(spec):
    return run_hyprctl(["eval", format_lua_monitor_call(spec, single_line=True)])


def apply_dpms(action, monitor_name):
    expr = f'hl.dsp.dpms({{action = "{_lua_escape(action)}", monitor = "{_lua_escape(monitor_name)}"}})'
    return run_hyprctl(["dispatch", expr])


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


def is_lid_closed():
    for path in sorted(glob.glob(LID_STATE_GLOB)):
        try:
            with open(path, "r") as f:
                content = f.read().lower()
            if "closed" in content:
                return True
            if "open" in content:
                return False
        except OSError:
            continue
    return False


def spec_from_live_monitor(m):
    """Build an nwg-displays style display dict from a live hyprctl monitor dict."""
    t_val = m.get("transform", 0)
    transform = TRANSFORMS_INT_TO_STR.get(t_val, "normal")
    cm = m.get("colorManagementPreset", "")
    color_mode = cm if cm in COLOR_MODES else ""
    cur_fmt = m.get("currentFormat", "")
    mirror_of = m.get("mirrorOf", "")
    mirror = "" if mirror_of in (None, "", "none") else str(mirror_of)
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
        "mirror": mirror,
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


def _match_topo_output(topo_entry, name, description):
    if not isinstance(topo_entry, dict):
        return None
    outputs = topo_entry.get("outputs")
    if not isinstance(outputs, dict):
        return None
    for key in (description.strip() if description else "", name):
        if key and isinstance(outputs.get(key), dict):
            spec = dict(outputs[key])
            if spec.get("physical_width", 0) > 0:
                spec["name"] = name
                if description:
                    spec["description"] = description
                return spec
    return None


def find_saved_spec(name, description, preferred_profile, topo_entry=None):
    """Look up saved display settings from topology store, nwg-displays profiles, and cache."""
    topo_spec = _match_topo_output(topo_entry, name, description)
    if topo_spec:
        topo_spec["active"] = True
        return topo_spec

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


def logical_size(spec, live_mon=None):
    w = spec.get("physical_width") or (live_mon.get("width") if live_mon else 0) or 1920
    h = spec.get("physical_height") or (live_mon.get("height") if live_mon else 0) or 1080
    scale = spec.get("scale")
    if not isinstance(scale, (int, float)) or scale <= 0:
        live_scale = live_mon.get("scale") if live_mon else None
        scale = live_scale if isinstance(live_scale, (int, float)) and live_scale > 0 else 1.0
    t_code = TRANSFORMS_STR_TO_INT.get(spec.get("transform", "normal"), 0)
    if t_code % 2 == 1:
        w, h = h, w
    return int(round(w / scale)), int(round(h / scale))


def build_target_spec(live_mon, preferred_profile, pos_x=0, pos_y=0, topo_entry=None, preserve_pos=False):
    name = live_mon.get("name", "")
    desc = live_mon.get("description", "")
    saved = find_saved_spec(name, desc, preferred_profile, topo_entry=topo_entry)
    if saved:
        if not preserve_pos:
            saved["x"] = pos_x
            saved["y"] = pos_y
        saved["active"] = True
        saved["mirror"] = ""
        return saved

    if not live_mon.get("disabled", True) and live_mon.get("width", 0) > 0:
        spec = spec_from_live_monitor(live_mon)
        if not preserve_pos:
            spec["x"] = pos_x
            spec["y"] = pos_y
        spec["active"] = True
        spec["mirror"] = ""
        return spec

    # Unseen disabled output: emit "preferred" + "auto" and resolve actual mode after modeset.
    spec = dict(DEFAULT_LAPTOP_SPEC)
    spec["name"] = name
    spec["description"] = desc
    spec["x"] = pos_x
    spec["y"] = pos_y
    spec["scale"] = "auto"
    spec["physical_width"] = 0
    spec["physical_height"] = 0
    spec["refresh"] = 60.0
    spec["mirror"] = ""
    return spec


def _has_saved_positions(topo_entry, mons):
    if len(mons) <= 1:
        return False
    if not isinstance(topo_entry, dict):
        return False
    outputs = topo_entry.get("outputs")
    if not isinstance(outputs, dict):
        return False
    coords = set()
    for m in mons:
        spec = _match_topo_output(topo_entry, m.get("name", ""), m.get("description", ""))
        if not spec or not spec.get("active", False):
            return False
        coords.add((int(spec.get("x", 0)), int(spec.get("y", 0))))
    return len(coords) == len(mons)


def build_target_specs(monitors, mode, topo_entry=None):
    laptop_mons = [m for m in monitors if is_laptop_output(m.get("name", ""))]
    ext_mons = [m for m in monitors if not is_laptop_output(m.get("name", ""))]
    target_specs = []

    if mode == "mirror":
        ordered = ext_mons + laptop_mons
        if not ordered:
            return target_specs
        primary = ordered[0]
        p_prof = "laptop" if is_laptop_output(primary.get("name", "")) else "monitor"
        p_spec = build_target_spec(primary, p_prof, pos_x=0, pos_y=0, topo_entry=topo_entry)
        p_spec["mirror"] = ""
        target_specs.append(p_spec)
        for sec in ordered[1:]:
            s_spec = dict(DEFAULT_LAPTOP_SPEC)
            s_spec.update({
                "name": sec.get("name", ""),
                "description": sec.get("description", ""),
                "x": 0,
                "y": 0,
                "physical_width": 0,
                "physical_height": 0,
                "scale": "auto",
                "active": True,
                "mirror": primary["name"],
            })
            target_specs.append(s_spec)
        return target_specs

    if mode == "external" and ext_mons:
        enabled_mons, disabled_mons = ext_mons, laptop_mons
    elif mode == "extend" and ext_mons:
        enabled_mons, disabled_mons = ext_mons + laptop_mons, []
    else:
        enabled_mons, disabled_mons = laptop_mons, ext_mons

    preserve = _has_saved_positions(topo_entry, enabled_mons)
    curr_x = 0
    for mon in enabled_mons:
        prof = "laptop" if is_laptop_output(mon.get("name", "")) else "monitor"
        spec = build_target_spec(
            mon,
            prof,
            pos_x=curr_x,
            pos_y=0,
            topo_entry=topo_entry,
            preserve_pos=preserve,
        )
        target_specs.append(spec)
        lw, _ = logical_size(spec, mon)
        curr_x += lw

    for mon in disabled_mons:
        target_specs.append({
            "name": mon["name"],
            "description": mon.get("description", ""),
            "active": False,
            "mirror": "",
        })

    return target_specs


def write_monitors_files(specs, profile_name):
    """Write monitors.lua (and monitors.conf if it exists) in nwg-displays format."""
    now = datetime.datetime.now()
    ts = now.strftime("%Y-%m-%d at %H:%M:%S")
    lua_lines = [f"-- Generated by monitor_switch.py (profile: {profile_name}) on {ts}.\n"]
    conf_lines = [f"# Generated by monitor_switch.py (profile: {profile_name}) on {ts}.\n"]

    for d in specs:
        name = d["name"]
        if not d.get("active", True):
            conf_lines.append(f"monitor={name},disable")
        else:
            w = d.get("physical_width", 0)
            h = d.get("physical_height", 0)
            r = d.get("refresh", 60.0)
            mode = f"{w}x{h}@{r}" if w and h else "preferred"
            pos = f"{d.get('x', 0)}x{d.get('y', 0)}"
            scale = d.get("scale", "auto")
            conf_line = f"monitor={name},{mode},{pos},{scale}"

            if d.get("mirror"):
                conf_line += f",mirror,{d['mirror']}"

            color_mode = d.get("color_mode") or ""
            hdr = color_mode in ("hdr", "hdredid")
            if d.get("ten_bit") or hdr:
                conf_line += ",bitdepth,10"

            if color_mode:
                conf_line += f",cm,{color_mode}"
                if hdr:
                    sb = d.get("sdr_brightness", 1.0)
                    ss = d.get("sdr_saturation", 1.0)
                    if sb != 1.0:
                        conf_line += f",sdrbrightness,{sb}"
                    if ss != 1.0:
                        conf_line += f",sdrsaturation,{ss}"

            vrr = 1 if d.get("adaptive_sync") else 0
            conf_line += f",vrr,{vrr}"
            conf_lines.append(conf_line)

            t_code = TRANSFORMS_STR_TO_INT.get(d.get("transform", "normal"), 0)
            if t_code:
                conf_lines.append(f"monitor={name},transform,{t_code}")

        lua_lines.append(format_lua_monitor_call(d))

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
    """Ensure config and laptop.json exist in nwg-displays profiles."""
    os.makedirs(NWG_PROFILES_DIR, exist_ok=True)
    if not os.path.isfile(NWG_CONFIG):
        save_json(NWG_CONFIG, dict(DEFAULT_NWG_CONFIG))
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


def update_topology_store(monitors, mode, specs, save_mode=True, save_outputs=True):
    store = load_topology_store()
    topos = store.setdefault("topologies", {})
    tkey = topology_key(monitors)
    entry = topos.get(tkey)
    if not isinstance(entry, dict):
        entry = {}
    if save_mode:
        entry["mode"] = mode
    entry["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")

    if save_outputs:
        outputs = entry.get("outputs")
        if not isinstance(outputs, dict):
            outputs = {}
        for s in specs:
            key = output_key(s)
            if not key:
                continue
            if s.get("physical_width", 0) > 0 and not s.get("mirror"):
                outputs[key] = dict(s)
            elif not s.get("active", True):
                prev = outputs.get(key)
                if isinstance(prev, dict) and prev.get("physical_width", 0) > 0:
                    prev_copy = dict(prev)
                    prev_copy["active"] = False
                    outputs[key] = prev_copy
                else:
                    saved = find_saved_spec(s["name"], s.get("description", ""), "laptop" if is_laptop_output(s["name"]) else "monitor")
                    if saved and saved.get("physical_width", 0) > 0:
                        saved["active"] = False
                        outputs[key] = saved
                    else:
                        outputs[key] = dict(s)
        entry["outputs"] = outputs

    topos[tkey] = entry
    save_topology_store(store)


def state_already_matches(monitors, target_specs, require_dpms_on=False):
    by_name = {m["name"]: m for m in monitors}
    for spec in target_specs:
        m = by_name.get(spec["name"])
        if not m:
            return False
        want_active = spec.get("active", True)
        is_active = not m.get("disabled", False)
        if want_active != is_active:
            return False
        if not want_active:
            continue
        if require_dpms_on and not bool(m.get("dpmsStatus", True)):
            return False

        want_mirror = str(spec.get("mirror") or "")
        if want_mirror == "none":
            want_mirror = ""
        actual_mirror = str(m.get("mirrorOf") or "")
        if actual_mirror == "none":
            actual_mirror = ""
        if actual_mirror != want_mirror:
            return False

        if not want_mirror:
            if int(m.get("x", 0)) != int(spec.get("x", 0)) or int(m.get("y", 0)) != int(spec.get("y", 0)):
                return False

        w = spec.get("physical_width", 0)
        h = spec.get("physical_height", 0)
        if w and h:
            if int(m.get("width", 0)) != int(w) or int(m.get("height", 0)) != int(h):
                return False
            r = spec.get("refresh", 0)
            if r and "refreshRate" in m and abs(float(m.get("refreshRate", 0)) - float(r)) > 0.5:
                return False

        scale = spec.get("scale")
        if isinstance(scale, (int, float)) and abs(float(m.get("scale", 1.0)) - float(scale)) > 0.01:
            return False

        want_t = TRANSFORMS_STR_TO_INT.get(spec.get("transform", "normal"), 0)
        if int(m.get("transform", 0)) != want_t:
            return False

        if bool(m.get("vrr", False)) != bool(spec.get("adaptive_sync", False)):
            return False

        want_cm = spec.get("color_mode") or ""
        actual_cm = str(m.get("colorManagementPreset", "") or "")
        if want_cm:
            if actual_cm != want_cm:
                return False
        elif actual_cm in ("wide", "edid", "hdr", "hdredid"):
            return False

        want_ten_bit = bool(spec.get("ten_bit", False)) or want_cm in ("hdr", "hdredid")
        actual_fmt = m.get("currentFormat", "")
        if actual_fmt or want_ten_bit:
            actual_ten_bit = actual_fmt in ("XRGB2101010", "XBGR2101010")
            if want_ten_bit != actual_ten_bit:
                return False

    return True


def get_runtime_dir():
    for candidate in (os.getenv("XDG_RUNTIME_DIR"), f"/run/user/{os.getuid()}"):
        if candidate and os.path.isdir(candidate) and os.access(candidate, os.W_OK):
            return candidate
    return "/tmp"


def _acquire_sync_lock():
    runtime_dir = get_runtime_dir()
    fd = open(os.path.join(runtime_dir, "hypr_monitor_sync.lock"), "w")
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _release_sync_lock(fd):
    if fd is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


def trigger_lid_suspend():
    ts_path = os.path.join(get_runtime_dir(), "hypr_lid_suspend.ts")
    now = time.monotonic()
    try:
        with open(ts_path, "r") as f:
            last = float(f.read().strip())
        if now - last < SUSPEND_COOLDOWN_SECS:
            return
    except Exception:
        pass

    try:
        with open(ts_path, "w") as f:
            f.write(f"{now}\n")
    except OSError:
        pass

    subprocess.run(["loginctl", "lock-session"], check=False)
    subprocess.Popen(
        ["systemctl", "suspend-then-hibernate"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def sync_monitors(dry_run=False, force_modeset=False, require_dpms_on=True, notify_sync=False):
    ensure_default_profiles()
    lock_fd = None if dry_run else _acquire_sync_lock()
    try:
        monitors = get_monitors_all()
        if not monitors:
            return
        _sync_monitors_impl(
            monitors,
            dry_run=dry_run,
            force_modeset=force_modeset,
            require_dpms_on=require_dpms_on,
            notify_sync=notify_sync,
        )
    finally:
        _release_sync_lock(lock_fd)


def _fallback_preferred_spec(spec):
    fallback = dict(spec)
    fallback["physical_width"] = 0
    fallback["physical_height"] = 0
    fallback["refresh"] = 60.0
    fallback["scale"] = "auto"
    return fallback


def _apply_target_specs(target_specs, monitors):
    enabled_specs = [s for s in target_specs if s.get("active", True)]
    disabled_specs = [s for s in target_specs if not s.get("active", True)]

    primary_specs = [s for s in enabled_specs if not s.get("mirror")]
    mirror_specs = [s for s in enabled_specs if s.get("mirror")]
    ordered_enabled = primary_specs + mirror_specs

    # Enable primary outputs before mirror outputs and before disabling internal panel.
    apply_ok = {}
    for spec in ordered_enabled:
        ok, _ = apply_monitor_spec(spec)
        apply_ok[spec["name"]] = ok
        apply_dpms("on", spec["name"])

    updated_monitors = {m["name"]: m for m in get_monitors_all()} if ordered_enabled else {}
    needs_retry = []
    for spec in ordered_enabled:
        live = updated_monitors.get(spec["name"])
        if (
            not apply_ok.get(spec["name"], True)
            or not live
            or live.get("disabled", False)
            or not bool(live.get("dpmsStatus", True))
        ):
            needs_retry.append((spec, live))

    if needs_retry:
        time.sleep(0.15)
        for spec, live in needs_retry:
            if not apply_ok.get(spec["name"], True) or not live or live.get("disabled", False):
                retry_spec = _fallback_preferred_spec(spec) if (spec.get("physical_width", 0) > 0 and not spec.get("mirror")) else spec
                apply_monitor_spec(retry_spec)
            apply_dpms("on", spec["name"])
        updated_monitors = {m["name"]: m for m in get_monitors_all()}

    can_disable = True
    if ordered_enabled and updated_monitors:
        can_disable = any(
            not updated_monitors.get(s["name"], {}).get("disabled", True)
            for s in ordered_enabled
        )

    if disabled_specs and ordered_enabled and can_disable:
        time.sleep(0.1)

    if can_disable:
        for spec in disabled_specs:
            apply_dpms("off", spec["name"])
            apply_monitor_spec(spec)
        if disabled_specs:
            updated_monitors = {m["name"]: m for m in get_monitors_all()}

    for spec in target_specs:
        if spec.get("active", True) and not spec.get("mirror") and (
            spec.get("physical_width", 0) == 0 or isinstance(spec.get("scale"), str)
        ):
            live = updated_monitors.get(spec["name"])
            if live and not live.get("disabled", False) and live.get("width", 0) > 0:
                resolved = spec_from_live_monitor(live)
                spec.update(resolved)


def _notify_swaync_sync():
    if not os.path.isfile(SWAYNC_ACTIONS_SCRIPT):
        return
    try:
        subprocess.Popen(
            [SWAYNC_ACTIONS_SCRIPT, "sync-profile"],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError:
        pass


def _sync_monitors_impl(
    monitors,
    dry_run=False,
    force_modeset=False,
    mode_override=None,
    persist_mode=False,
    require_dpms_on=True,
    notify_sync=False,
):
    ext_mons = [m for m in monitors if not is_laptop_output(m.get("name", ""))]
    lid_closed = is_lid_closed()

    if not ext_mons and lid_closed:
        if dry_run:
            print(json.dumps({
                "topology_key": topology_key(monitors),
                "mode": "suspend",
                "lid_closed": True,
                "already_ok": False,
                "specs": [],
            }, indent=2))
            return
        trigger_lid_suspend()
        return

    store = load_topology_store()
    tkey = topology_key(monitors)
    topo_entry = store.get("topologies", {}).get(tkey)
    saved_mode = mode_override or resolve_mode(monitors, store)
    effective_mode = "external" if (ext_mons and lid_closed) else saved_mode
    audio_pref = resolve_audio_preference(monitors, store)

    target_specs = build_target_specs(monitors, effective_mode, topo_entry=topo_entry)
    already_ok = state_already_matches(monitors, target_specs, require_dpms_on=require_dpms_on)

    if dry_run:
        print(json.dumps({
            "topology_key": tkey,
            "mode": effective_mode,
            "audio_preference": audio_pref,
            "lid_closed": lid_closed,
            "already_ok": already_ok,
            "specs": target_specs,
        }, indent=2))
        return

    nwg_profile = "laptop" if effective_mode == "laptop" else "monitor"
    if not already_ok or force_modeset:
        _apply_target_specs(target_specs, monitors)
        if not already_ok:
            write_monitors_files(target_specs, effective_mode)
            update_profile_and_cache(nwg_profile, target_specs)
            if not (ext_mons and lid_closed):
                update_topology_store(
                    monitors,
                    saved_mode,
                    target_specs,
                    save_mode=persist_mode or (tkey not in store.get("topologies", {})),
                    save_outputs=(effective_mode != "mirror"),
                )
    elif persist_mode:
        update_topology_store(
            monitors,
            saved_mode,
            target_specs,
            save_mode=True,
            save_outputs=(effective_mode != "mirror"),
        )

    update_nwg_active_profile(nwg_profile)
    if not already_ok or force_modeset or persist_mode or notify_sync:
        _notify_swaync_sync()

    if (not already_ok or force_modeset) and any(
        s.get("active", True) and is_laptop_output(s.get("name", ""))
        for s in target_specs
    ):
        ensure_visible_brightness()

    audio_monitors = (get_monitors_all() or monitors) if (not already_ok or force_modeset) else monitors
    retry_wait = 0.6 if (effective_mode != "laptop" and (not already_ok or force_modeset)) else 0.0
    _sync_audio(audio_monitors, effective_mode, audio_pref, retry_hdmi_wait=retry_wait)
    _sync_bluetooth(audio_monitors)


def apply_mode(requested_mode):
    ensure_default_profiles()
    lock_fd = _acquire_sync_lock()
    try:
        monitors = get_monitors_all()
        if not monitors:
            print("[monitor_switch] no monitors reported by Hyprland", file=sys.stderr)
            return 1
        has_ext = any(not is_laptop_output(m.get("name", "")) for m in monitors)
        if requested_mode in ("external", "extend", "mirror") and not has_ext:
            print(f"[monitor_switch] mode '{requested_mode}' requires an external monitor", file=sys.stderr)
            return 1

        target_mode = default_mode_for_monitors(monitors) if requested_mode == "auto" else requested_mode
        _sync_monitors_impl(
            monitors,
            force_modeset=False,
            mode_override=target_mode,
            persist_mode=True,
        )
        return 0
    finally:
        _release_sync_lock(lock_fd)


def build_status_payload(monitors, store=None, lid_closed=False):
    if store is None:
        store = load_topology_store()
    has_ext = any(not is_laptop_output(m.get("name", "")) for m in monitors)
    if has_ext and lid_closed:
        available_modes = ["external"]
        mode = "external"
    elif not has_ext:
        available_modes = ["laptop"]
        mode = "laptop"
    else:
        available_modes = list(VALID_MODES)
        if (
            "Generated by nwg-displays" in _first_line(MONITORS_LUA)
            or "Generated by nwg-displays" in _first_line(MONITORS_CONF)
        ):
            mode = _detect_applied_mode(monitors) or resolve_mode(monitors, store)
        else:
            mode = resolve_mode(monitors, store)
    mon_list = []
    for m in monitors:
        mirror_of = m.get("mirrorOf", "")
        mirror = "" if mirror_of in (None, "", "none") else str(mirror_of)
        mon_list.append({
            "name": m.get("name", ""),
            "description": m.get("description", ""),
            "is_laptop": is_laptop_output(m.get("name", "")),
            "active": not bool(m.get("disabled", False)),
            "x": int(m.get("x", 0)),
            "y": int(m.get("y", 0)),
            "width": int(m.get("width", 0)),
            "height": int(m.get("height", 0)),
            "refresh": round(float(m.get("refreshRate", 60.0)), 2),
            "scale": float(m.get("scale", 1.0)),
            "transform": TRANSFORMS_INT_TO_STR.get(m.get("transform", 0), "normal"),
            "mirror": mirror,
        })
    return {
        "topology_key": topology_key(monitors),
        "mode": mode,
        "available_modes": available_modes,
        "audio_preference": resolve_audio_preference(monitors, store),
        "lid_closed": lid_closed,
        "monitors": mon_list,
    }


def print_status():
    monitors = get_monitors_all()
    if not monitors:
        print("[monitor_switch] no monitors reported by Hyprland", file=sys.stderr)
        return 1
    payload = build_status_payload(monitors, lid_closed=is_lid_closed())
    print(json.dumps(payload, indent=2))
    return 0


def handle_lid_closed():
    ensure_default_profiles()
    lock_fd = _acquire_sync_lock()
    try:
        monitors = get_monitors_all()
        if not monitors:
            return
        ext_mons = [m for m in monitors if not is_laptop_output(m.get("name", ""))]
        if ext_mons:
            _sync_monitors_impl(monitors, mode_override="external", persist_mode=False, notify_sync=True)
        else:
            trigger_lid_suspend()
    finally:
        _release_sync_lock(lock_fd)


def handle_lid_open():
    sync_monitors(notify_sync=True)


def dpms_off_active():
    """Turn DPMS off only on currently active monitors."""
    for m in get_monitors_all():
        if not m.get("disabled", False):
            apply_dpms("off", m["name"])


def dpms_on_active():
    """Restore DPMS and brightness when monitors are off, disabled, or dimmed."""
    monitors = get_monitors_all()
    active_mons = [m for m in monitors if not m.get("disabled", False)]
    if not active_mons or any(not bool(m.get("dpmsStatus", True)) for m in active_mons):
        _recover_wake()
    else:
        ensure_visible_brightness(restore_kbd=True)


def before_sleep():
    """Ensure active monitor DPMS is on before s2idle so amdgpu wakes cleanly."""
    for m in get_monitors_all():
        if not m.get("disabled", False) and not m.get("dpmsStatus", True):
            apply_dpms("on", m["name"])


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


def _read_sysfs_int(path):
    try:
        with open(path, "r") as f:
            return int(f.read().strip())
    except Exception:
        return None


def _run_brightnessctl(args):
    try:
        subprocess.run(
            ["brightnessctl", "-q"] + args,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except Exception:
        pass


def ensure_visible_brightness(restore_kbd=False):
    """Restore panel backlight (and optionally kbd backlight) if left dimmed at 0/1."""
    if not shutil.which("brightnessctl"):
        return
    for bl_path in sorted(glob.glob(BACKLIGHT_GLOB)):
        val = _read_sysfs_int(bl_path)
        if val is None or val > 1:
            continue
        bl_dev = os.path.basename(os.path.dirname(bl_path))
        _run_brightnessctl(["-d", bl_dev, "-r"])
        val = _read_sysfs_int(bl_path)
        if val is not None and val <= 1:
            _run_brightnessctl(["-d", bl_dev, "set", "50%"])

    if restore_kbd and _read_sysfs_int(KBD_BACKLIGHT_BRIGHTNESS) == 0:
        _run_brightnessctl(["-rd", "platform::kbd_backlight"])


def _recover_wake():
    sync_monitors(force_modeset=True)
    ensure_visible_brightness(restore_kbd=True)


def handle_wake():
    """Re-modeset active monitor and restore brightness after resume from sleep/hibernate."""
    if signal_daemon_wake():
        return
    _recover_wake()
    for delay in (1.0, 2.5):
        time.sleep(delay)
        _recover_wake()


def _first_line(path):
    try:
        with open(path, "r") as f:
            return f.readline()
    except OSError:
        return ""


def _detect_applied_mode(monitors):
    ext_active = [m for m in monitors if not is_laptop_output(m.get("name", "")) and not m.get("disabled", False)]
    lap_active = [m for m in monitors if is_laptop_output(m.get("name", "")) and not m.get("disabled", False)]
    if ext_active:
        if any(m.get("mirrorOf") not in (None, "", "none") for m in monitors):
            return "mirror"
        if lap_active:
            return "extend"
        return "external"
    if lap_active:
        return "laptop"
    return None


def sync_from_nwg_apply():
    """After nwg-displays Apply settles, persist user-applied layout and regenerate monitors.lua."""
    if (
        "Generated by nwg-displays" not in _first_line(MONITORS_LUA)
        and "Generated by nwg-displays" not in _first_line(MONITORS_CONF)
    ):
        return

    lock_fd = _acquire_sync_lock()
    try:
        monitors = get_monitors_all()
        if not monitors:
            return
        mode = _detect_applied_mode(monitors)
        if not mode:
            return

        specs = []
        for m in monitors:
            if not m.get("disabled", False):
                specs.append(spec_from_live_monitor(m))
            else:
                specs.append({
                    "name": m["name"],
                    "description": m.get("description", ""),
                    "active": False,
                    "mirror": "",
                })

        nwg_profile = "laptop" if mode == "laptop" else "monitor"
        write_monitors_files(specs, mode)
        update_profile_and_cache(nwg_profile, specs)
        update_topology_store(
            monitors,
            mode,
            specs,
            save_mode=True,
            save_outputs=(mode != "mirror"),
        )
        update_nwg_active_profile(nwg_profile)
        _notify_swaync_sync()
        audio_pref = resolve_audio_preference(monitors)
        _sync_audio(monitors, mode, audio_pref, retry_hdmi_wait=0.6 if mode != "laptop" else 0.0)
        _sync_bluetooth(monitors)
    finally:
        _release_sync_lock(lock_fd)


def record_audio_preference(sink_name):
    if not sink_name:
        return 0
    lock_fd = _acquire_sync_lock()
    try:
        monitors = get_monitors_all()
        if not monitors:
            return 0
        tkey = topology_key(monitors)
        ext_active = any(
            not is_laptop_output(m.get("name", "")) and not m.get("disabled", False)
            for m in monitors
        )
        if tkey == "laptop" or not ext_active:
            return 0

        tier = audio_route.classify_sink_by_name(sink_name)
        if tier == "internal":
            new_pref = "internal"
        elif tier == "hdmi":
            new_pref = "external"
        else:
            return 0

        store = load_topology_store()
        topos = store.setdefault("topologies", {})
        entry = topos.get(tkey)
        if not isinstance(entry, dict):
            entry = {"mode": resolve_mode(monitors, store)}
        entry["audio_preference"] = new_pref
        entry["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        topos[tkey] = entry
        save_topology_store(store)
        return 0
    finally:
        _release_sync_lock(lock_fd)


def get_socket2_path():
    sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    runtime_dir = os.getenv("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime_dir, "hypr", sig, ".socket2.sock")


def parse_socket_events(buf):
    events = []
    while "\n" in buf:
        line, buf = buf.split("\n", 1)
        if line:
            events.append(line.split(">>", 1)[0])
    return events, buf


def _drain_socket_events(sock, buf, duration):
    deadline = time.monotonic() + duration
    collected = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        readable, _, _ = select.select([sock], [], [], remaining)
        if not readable:
            break
        chunk = sock.recv(4096)
        if not chunk:
            return collected, buf, True
        buf += chunk.decode("utf-8", errors="ignore")
        ev, buf = parse_socket_events(buf)
        collected.extend(ev)
    return collected, buf, False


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
        lock_fd.close()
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
    last_wake_at = -WAKE_COALESCE_SECS
    initial_synced = False

    hotplug_events = ("monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2")
    add_events = ("monitoradded", "monitoraddedv2")
    remove_events = ("monitorremoved", "monitorremovedv2")

    try:
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.connect(sock_path)
                    if not initial_synced:
                        sync_monitors(require_dpms_on=True)
                        ensure_visible_brightness()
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
                                os.read(wake_r, 64)
                            except OSError:
                                pass
                            now = time.monotonic()
                            if now - last_wake_at >= WAKE_COALESCE_SECS:
                                last_wake_at = now
                                _recover_wake()
                                wake_deadlines = [now + 1.0, now + 2.5, now + 4.5]

                        now = time.monotonic()
                        while wake_deadlines and now >= wake_deadlines[0]:
                            wake_deadlines.pop(0)
                            _recover_wake()

                        if pending_nwg_sync_at is not None and now >= pending_nwg_sync_at:
                            pending_nwg_sync_at = None
                            sync_from_nwg_apply()

                        if not readable:
                            continue

                        if s not in readable:
                            continue

                        chunk = s.recv(4096)
                        if not chunk:
                            return

                        buf += chunk.decode("utf-8", errors="ignore")
                        events, buf = parse_socket_events(buf)
                        ev_set = set(events)
                        saw_reload = "configreloaded" in ev_set

                        if ev_set.intersection(hotplug_events):
                            pending_nwg_sync_at = None
                            drained, buf, closed = _drain_socket_events(s, buf, 0.25)
                            ev_set.update(drained)

                            if not closed and ev_set.intersection(remove_events) and not ev_set.intersection(add_events):
                                # Extra grace window so transient DP/USB-C link drops don't flash eDP-1.
                                grace, buf, closed = _drain_socket_events(s, buf, 0.25)
                                ev_set.update(grace)

                            saw_reload = "configreloaded" in ev_set
                            sync_monitors()
                            if closed:
                                return

                        if saw_reload:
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
        for fd in (wake_r, wake_w):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        lock_fd.close()


def main():
    parser = argparse.ArgumentParser(description="Hyprland topology-aware monitor switcher")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true", help="Sync monitors once and exit")
    group.add_argument("--daemon", action="store_true", help="Run hotplug listener daemon")
    group.add_argument("--dry-run", action="store_true", help="Print target config without applying")
    group.add_argument("--status", action="store_true", help="Print current display topology and mode as JSON")
    group.add_argument("--mode", choices=("auto",) + VALID_MODES, help="Set and apply display mode for current topology")
    group.add_argument("--lid-closed", action="store_true", help="Handle laptop lid close event")
    group.add_argument("--lid-open", action="store_true", help="Handle laptop lid open event")
    group.add_argument("--dpms-off", action="store_true", help="Turn DPMS off on active monitor(s)")
    group.add_argument("--dpms-on", action="store_true", help="Restore active monitor DPMS and enforce mode")
    group.add_argument("--before-sleep", action="store_true", help="Prepare active monitor before suspend")
    group.add_argument("--wake", action="store_true", help="Recover displays after suspend wake")
    group.add_argument("--record-audio-pref", metavar="SINK", help="Record speaker/HDMI preference for active external topology")
    args = parser.parse_args()

    if args.dry_run:
        sync_monitors(dry_run=True)
    elif args.once:
        sync_monitors(require_dpms_on=True)
        ensure_visible_brightness()
    elif args.status:
        sys.exit(print_status())
    elif args.mode:
        sys.exit(apply_mode(args.mode))
    elif args.lid_closed:
        handle_lid_closed()
    elif args.lid_open:
        handle_lid_open()
    elif args.dpms_off:
        dpms_off_active()
    elif args.dpms_on:
        dpms_on_active()
    elif args.before_sleep:
        before_sleep()
    elif args.wake:
        handle_wake()
    elif args.record_audio_pref:
        sys.exit(record_audio_preference(args.record_audio_pref))
    else:
        run_daemon()


if __name__ == "__main__":
    main()
