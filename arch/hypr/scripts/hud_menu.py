#!/usr/bin/env python3
import argparse
import errno
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import audio_route

UID = os.getuid()
LOCK_PATH = f"/tmp/hypr-hud-menu-{UID}.lock"
SOCK_PATH = f"/tmp/hypr-hud-menu-{UID}.sock"
VALID_VIEWS = ("power", "wifi", "bluetooth", "audio", "battery", "display", "chat")
EXIT_HIDE_DELAY_MS = 180
CHARGE_STATE_PATH = "/var/lib/ideapad-charge-mode"
MONITOR_SWITCH_SCRIPT = os.path.expanduser("~/.config/hypr/scripts/monitor_switch.py")
SWAYNC_ACTIONS_SCRIPT = os.path.expanduser("~/.config/hypr/scripts/swaync_actions.sh")
CHAT_MAX_CONTEXT = 12
CHAT_MAX_HISTORY = 40
CHAT_STREAM_THROTTLE_S = 0.04
CHAT_CARD_WIDTH = 480
CHAT_SCROLL_WIDTH = 520
CHAT_SCROLL_HEIGHT = 440
CHAT_WRAP_CHARS = 62
OLLAMA_SERVICE = "ollama.service"
OLLAMA_START_TIMEOUT_S = 4.0
OLLAMA_POLL_INTERVAL_S = 0.2
SYSTEMCTL_AUTO_TIMEOUT_S = 15
SYSTEMCTL_INTERACTIVE_TIMEOUT_S = 30

DISPLAY_MODES = [
    ("1", "e", "external", "󰍹", "External Only"),
    ("2", "x", "extend", "󰍺", "Extend"),
    ("3", "m", "mirror", "󰄘", "Mirror"),
    ("4", "l", "laptop", "󰌢", "Laptop Only"),
]
DISPLAY_MODE_LABELS = {mode: label for _n, _a, mode, _i, label in DISPLAY_MODES}
DISPLAY_SHORTCUTS = {}
for _n, _a, _mode, _i, _lbl in DISPLAY_MODES:
    DISPLAY_SHORTCUTS[_n] = _mode
    DISPLAY_SHORTCUTS[f"kp_{_n}"] = _mode
    DISPLAY_SHORTCUTS[_a] = _mode

POWER_PROFILES = [
    ("performance", "󰓅", "Performance"),
    ("balanced", "󰾅", "Balanced"),
    ("power-saver", "󰾆", "Power Saver"),
]

CHARGE_TYPE_META = {
    "Fast": ("󱐋", "Rapid Charge", "Fast"),
    "Standard": ("󱊣", "Standard", "100%"),
    "Long_Life": ("󰂄", "Conservation", "~80% cap"),
}

POWER_ACTIONS = [
    ("l", "", "Lock", ["loginctl", "lock-session"]),
    ("s", "󰤄", "Suspend", ["systemctl", "suspend-then-hibernate"]),
    ("h", "󰋊", "Hibernate", ["systemctl", "hibernate"]),
    ("r", "󰜉", "Reboot", ["systemctl", "reboot"]),
    ("p", "⏻", "Shutdown", ["systemctl", "poweroff"]),
]

BT_ICONS = {
    "audio-headset": "󰋋",
    "audio-headphones": "󰋋",
    "audio-card": "󰓃",
    "input-mouse": "󰍽",
    "input-keyboard": "󰌌",
    "input-gaming": "󰊴",
    "phone": "󰄜",
}

HUD_CSS = """
window.hud-window,
window.hud-window.background,
window.hud-window.background:backdrop,
window.hud-backdrop,
window.hud-backdrop.background,
window.hud-backdrop.background:backdrop,
scrolledwindow.hud-scroll,
scrolledwindow.hud-scroll viewport,
scrolledwindow.hud-scroll undershoot,
scrolledwindow.hud-scroll overshoot {
    background: transparent;
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}

box.hud-backdrop-fill {
    background-color: rgba(0, 0, 0, 0.004);
}

box.hud-card {
    background-color: #000000;
    border: 1px solid #262626;
    border-radius: 14px;
    padding: 12px;
    min-width: 240px;
}

box.hud-card.wide {
    min-width: 330px;
}

box.hud-card.chat {
    min-width: __CHAT_CARD_WIDTH__px;
}

box.hud-header {
    padding: 0 2px 8px 2px;
    border-bottom: 1px solid #1a1a1a;
    margin-bottom: 8px;
}

label.hud-title {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 0.08em;
    color: #ffffff;
}

label.hud-sub {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    font-weight: 600;
    color: #8a8a8a;
}

label.hud-status {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    font-weight: 600;
    color: #8a8a8a;
    padding: 4px 2px 0 2px;
}

label.hud-status.error {
    color: #eb4d4b;
}

button.hud-icon-btn {
    background-color: #141414;
    border: 1px solid #262626;
    border-radius: 8px;
    color: #ffffff;
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 13px;
    font-weight: 700;
    padding: 3px 8px;
    min-height: 24px;
}

button.hud-icon-btn:hover {
    background-color: #ffffff;
    border-color: #ffffff;
    color: #000000;
}

button.hud-icon-btn.active {
    background-color: #ffffff;
    border-color: #ffffff;
    color: #000000;
}

switch.hud-switch {
    background-color: #1a1a1a;
    border: 1px solid #2e2e2e;
    border-radius: 99px;
    min-width: 40px;
    min-height: 22px;
}

switch.hud-switch:checked {
    background-color: #ffffff;
    border-color: #ffffff;
}

switch.hud-switch slider {
    background-color: #ffffff;
    border-radius: 99px;
    min-width: 16px;
    min-height: 16px;
    margin: 2px;
}

switch.hud-switch:checked slider {
    background-color: #000000;
}

scrolledwindow.hud-scroll {
    min-height: 40px;
}

scrolledwindow.hud-scroll scrollbar {
    background: transparent;
    border: none;
    margin-left: 4px;
}

scrolledwindow.hud-scroll scrollbar trough {
    background-color: #141414;
    border-radius: 99px;
    min-width: 5px;
}

scrolledwindow.hud-scroll scrollbar slider {
    background-color: #2e2e2e;
    border-radius: 99px;
    min-width: 5px;
    min-height: 24px;
}

scrolledwindow.hud-scroll scrollbar slider:hover {
    background-color: #8a8a8a;
}

button.hud-row {
    background-color: #0d0d0d;
    border: 1px solid #1c1c1c;
    border-radius: 10px;
    padding: 8px 10px;
    margin: 2px 0;
    color: #ffffff;
}

button.hud-row:hover,
button.hud-row:focus {
    background-color: #1c1c1c;
    border-color: #303030;
}

button.hud-row.active {
    background-color: #ffffff;
    border-color: #ffffff;
    color: #000000;
}

button.hud-row:disabled {
    opacity: 0.35;
}

label.hud-row-icon {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 15px;
    min-width: 22px;
}

label.hud-row-text {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 13px;
    font-weight: 700;
}

label.hud-row-meta {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    font-weight: 600;
    color: #8a8a8a;
}

button.hud-row.active label.hud-row-meta {
    color: #333333;
}

box.hud-pw-box {
    margin-top: 6px;
    padding-top: 8px;
    border-top: 1px solid #1a1a1a;
}

entry.hud-entry {
    background-color: #0d0d0d;
    border: 1px solid #2e2e2e;
    border-radius: 8px;
    color: #ffffff;
    caret-color: #ffffff;
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    padding: 5px 8px;
}

button.hud-submit {
    background-color: #ffffff;
    color: #000000;
    border: 1px solid #ffffff;
    border-radius: 8px;
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    font-weight: 800;
    padding: 5px 10px;
}

button.hud-submit:hover {
    background-color: #dcdcdc;
}

scale.hud-scale {
    padding: 4px 0;
}

scale.hud-scale trough {
    background-color: #242424;
    border-radius: 99px;
    min-height: 6px;
}

scale.hud-scale highlight {
    background-color: #ffffff;
    border-radius: 99px;
    min-height: 6px;
}

scale.hud-scale slider {
    background-color: #ffffff;
    border: 2px solid #000000;
    border-radius: 99px;
    min-width: 14px;
    min-height: 14px;
    margin: -5px 0;
}

scale.hud-scale.muted highlight {
    background-color: #555555;
}

scale.hud-scale.muted slider {
    background-color: #8a8a8a;
}

label.hud-section {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.08em;
    color: #8a8a8a;
    margin: 8px 2px 3px 2px;
}

label.hud-vol-pct {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    font-weight: 700;
    color: #ffffff;
    min-width: 38px;
}

box.hud-chat-list {
    padding-bottom: 4px;
}

box.hud-chat-turn {
    padding: 2px 2px 0 2px;
}

box.hud-chat-assistant {
    background-color: #141414;
    border: 1px solid #262626;
    border-radius: 10px;
    padding: 8px 10px;
}

label.hud-chat-role {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.06em;
    color: #8a8a8a;
}

label.hud-chat-user {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    color: #dcdcdc;
}

label.hud-chat-body {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    color: #ffffff;
}

label.hud-chat-body selection,
label.hud-chat-user selection {
    background-color: #ffffff;
    color: #000000;
}

label.hud-chat-hint {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    color: #8a8a8a;
    padding: 10px 2px;
}

button.hud-icon-btn.compact {
    font-size: 11px;
    padding: 2px 7px;
    min-height: 20px;
}

box.hud-chat-input {
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px solid #1a1a1a;
}

button.hud-submit:disabled {
    opacity: 0.35;
}
""".replace("__CHAT_CARD_WIDTH__", str(CHAT_CARD_WIDTH))


def run_cmd(cmd, timeout=10):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def wifi_icon(signal):
    if signal >= 75:
        return "󰤨"
    if signal >= 50:
        return "󰤥"
    if signal >= 25:
        return "󰤢"
    return "󰤟"


def query_wifi(rescan=False):
    _, radio_out, _ = run_cmd(["nmcli", "radio", "wifi"], timeout=3)
    if radio_out.strip() != "enabled":
        return False, [], set()

    if rescan:
        run_cmd(["nmcli", "device", "wifi", "rescan"], timeout=8)

    _, saved_out, _ = run_cmd(["nmcli", "-t", "-f", "NAME", "connection", "show"], timeout=3)
    saved = {line.strip() for line in saved_out.splitlines() if line.strip()}

    list_cmd = ["nmcli", "-t", "-f", "ACTIVE,SSID,SECURITY,SIGNAL", "device", "wifi", "list"]
    if not rescan:
        list_cmd.extend(["--rescan", "no"])
    _, list_out, _ = run_cmd(list_cmd, timeout=6)
    by_ssid = {}
    for line in list_out.splitlines():
        parts = [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]
        if len(parts) < 4:
            continue
        active = parts[0] == "yes"
        ssid = parts[1].strip()
        security = parts[2].strip()
        try:
            signal = int(parts[3] or 0)
        except ValueError:
            signal = 0
        if not ssid:
            continue
        prev = by_ssid.get(ssid)
        if prev is None or active or (not prev["active"] and signal > prev["signal"]):
            by_ssid[ssid] = {
                "ssid": ssid,
                "active": active,
                "security": "" if security == "--" else security,
                "signal": signal,
            }

    networks = sorted(by_ssid.values(), key=lambda n: (not n["active"], -n["signal"], n["ssid"].lower()))
    return True, networks, saved


def parse_bt_devices(raw):
    devices = {}
    for line in raw.splitlines():
        parts = line.split(" ", 2)
        if len(parts) >= 3 and parts[0] == "Device":
            devices[parts[1]] = parts[2].strip()
    return devices


def query_bluetooth():
    _, show_out, _ = run_cmd(["bluetoothctl", "show"], timeout=3)
    if "Powered: yes" not in show_out:
        return False, []

    _, all_out, _ = run_cmd(["bluetoothctl", "devices"], timeout=3)
    _, conn_out, _ = run_cmd(["bluetoothctl", "devices", "Connected"], timeout=3)
    _, pair_out, _ = run_cmd(["bluetoothctl", "devices", "Paired"], timeout=3)

    all_devs = parse_bt_devices(all_out)
    connected = set(parse_bt_devices(conn_out).keys())
    paired = set(parse_bt_devices(pair_out).keys())

    items = []
    for mac, name in all_devs.items():
        if mac not in connected and mac not in paired and re.fullmatch(r"([0-9A-F]{2}-){5}[0-9A-F]{2}", name):
            continue
        is_conn = mac in connected
        is_paired = mac in paired or is_conn
        icon = "󰂯"
        battery = None
        if is_paired:
            _, info_out, _ = run_cmd(["bluetoothctl", "info", mac], timeout=2)
            for line in info_out.splitlines():
                line = line.strip()
                if line.startswith("Icon:"):
                    icon = BT_ICONS.get(line.split(":", 1)[1].strip(), "󰂯")
                elif line.startswith("Battery Percentage:"):
                    match = re.search(r"\((\d+)\)", line)
                    if match:
                        battery = match.group(1)
        items.append({
            "mac": mac,
            "name": name,
            "connected": is_conn,
            "paired": is_paired,
            "icon": icon,
            "battery": battery,
        })

    items.sort(key=lambda d: (not d["connected"], not d["paired"], d["name"].lower()))
    return True, items


def _parse_volume_pct(vol_map):
    vals = []
    for entry in (vol_map or {}).values():
        pct = str(entry.get("value_percent", "")).rstrip("%")
        if pct.isdigit():
            vals.append(int(pct))
    return min(100, round(sum(vals) / len(vals))) if vals else 0


def _parse_audio_devices(json_out, default_name, is_source, cards_index=None):
    try:
        raw = json.loads(json_out)
    except ValueError:
        return []
    devices = []
    for item in raw:
        name = item.get("name", "")
        props = item.get("properties") or {}
        if is_source and (
            item.get("monitor_source")
            or name.endswith(".monitor")
            or props.get("device.class") == "monitor"
        ):
            continue
        if not is_source:
            kind = audio_route.classify_sink(item, cards_index=cards_index)
            if (
                kind == "hdmi"
                and name != default_name
                and not audio_route.is_sink_available(item, cards_index=cards_index)
            ):
                continue
            desc = audio_route.sink_label(item, cards_index=cards_index)
        else:
            desc = item.get("description") or props.get("node.description") or name
        devices.append({
            "name": name,
            "desc": desc,
            "active": name == default_name,
            "mute": bool(item.get("mute", False)),
            "volume": _parse_volume_pct(item.get("volume")),
            "icon": audio_route.audio_icon(item, is_source=is_source, cards_index=cards_index),
        })
    devices.sort(key=lambda d: (not d["active"], d["desc"].lower()))
    return devices


def query_audio():
    _, def_sink, _ = run_cmd(["pactl", "get-default-sink"], timeout=3)
    _, def_src, _ = run_cmd(["pactl", "get-default-source"], timeout=3)
    rc_s, sinks_out, err_s = run_cmd(["pactl", "-f", "json", "list", "sinks"], timeout=4)
    rc_i, srcs_out, _ = run_cmd(["pactl", "-f", "json", "list", "sources"], timeout=4)
    if rc_s != 0 and rc_i != 0:
        return False, [], [], err_s or "Audio server unavailable"
    rc_c, cards_out, _ = run_cmd(["pactl", "-f", "json", "list", "cards"], timeout=4)
    cards_index = {}
    if rc_c == 0 and cards_out:
        try:
            cards_index = audio_route.index_cards(json.loads(cards_out))
        except ValueError:
            cards_index = {}
    sinks = _parse_audio_devices(sinks_out, def_sink.strip(), is_source=False, cards_index=cards_index)
    sources = _parse_audio_devices(srcs_out, def_src.strip(), is_source=True, cards_index=cards_index)
    return True, sinks, sources, ""


def _read_sysfs(path):
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except OSError:
        return ""


def _format_duration(hours):
    total_mins = int(round(hours * 60))
    if total_mins <= 0:
        return ""
    h, m = divmod(total_mins, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def query_battery(include_profile=True):
    bat_dir = None
    try:
        for name in sorted(os.listdir("/sys/class/power_supply")):
            if name.startswith("BAT"):
                bat_dir = os.path.join("/sys/class/power_supply", name)
                break
    except OSError:
        pass

    info = {
        "capacity": None,
        "status": "",
        "watts": None,
        "time_str": "",
        "health": None,
        "cycles": None,
        "charge_path": "",
        "charge_types": [],
        "active_charge": "",
        "charge_error": "",
    }

    if bat_dir:
        info["status"] = _read_sysfs(os.path.join(bat_dir, "status"))
        cap = _read_sysfs(os.path.join(bat_dir, "capacity"))
        if cap.isdigit():
            info["capacity"] = int(cap)

        cyc = _read_sysfs(os.path.join(bat_dir, "cycle_count"))
        if cyc.isdigit():
            info["cycles"] = int(cyc)

        try:
            e_now = int(_read_sysfs(os.path.join(bat_dir, "energy_now")) or 0)
            e_full = int(_read_sysfs(os.path.join(bat_dir, "energy_full")) or 0)
            e_des = int(_read_sysfs(os.path.join(bat_dir, "energy_full_design")) or 0)
            p_now = int(_read_sysfs(os.path.join(bat_dir, "power_now")) or 0)
        except ValueError:
            e_now = e_full = e_des = p_now = 0

        if e_full > 0 and e_des > 0:
            info["health"] = min(100, round(e_full * 100 / e_des))
        if p_now > 0:
            info["watts"] = p_now / 1_000_000.0
            if info["status"] == "Discharging" and e_now > 0:
                info["time_str"] = _format_duration(e_now / p_now)
            elif info["status"] == "Charging" and e_full > e_now:
                info["time_str"] = _format_duration((e_full - e_now) / p_now)

        ct_path = os.path.join(bat_dir, "charge_types")
        if os.path.exists(ct_path):
            try:
                with open(ct_path, "r") as f:
                    ct_raw = f.read().strip()
            except OSError as exc:
                ct_raw = ""
                if exc.errno == errno.EINVAL:
                    # ideapad_acpi returns EINVAL when both Fast and Long_Life EC bits are set.
                    info["charge_path"] = ct_path
                    info["charge_types"] = list(CHARGE_TYPE_META.keys())
                    info["charge_error"] = "Charge mode unreadable — pick a mode to reset"
            if ct_raw:
                info["charge_path"] = ct_path
                for tok in ct_raw.split():
                    if tok.startswith("[") and tok.endswith("]"):
                        clean = tok[1:-1]
                        info["active_charge"] = clean
                    else:
                        clean = tok
                    info["charge_types"].append(clean)

    active_profile = ""
    if include_profile:
        rc, prof_out, _ = run_cmd(["powerprofilesctl", "get"], timeout=3)
        active_profile = prof_out.strip() if rc == 0 else ""
    return info, active_profile


def _save_charge_mode(mode):
    if mode not in CHARGE_TYPE_META:
        return
    try:
        with open(CHARGE_STATE_PATH, "w") as f:
            f.write(f"{mode}\n")
    except OSError:
        pass


def set_charge_type(path, mode):
    try:
        with open(path, "w") as f:
            f.write(mode)
        _save_charge_mode(mode)
        return 0, ""
    except PermissionError:
        rc, _out, err = run_cmd(
            ["pkexec", "sh", "-c", 'printf %s "$1" > "$2"', "_", mode, path],
            timeout=30,
        )
        if rc == 0:
            _save_charge_mode(mode)
        return rc, err
    except OSError as exc:
        return 1, str(exc)


def query_display_status():
    rc, out, err = run_cmd([sys.executable, MONITOR_SWITCH_SCRIPT, "--status"], timeout=5)
    if rc != 0 or not out:
        return False, {}, err or "Display status unavailable"
    try:
        return True, json.loads(out), ""
    except ValueError as exc:
        return False, {}, str(exc)


def ollama_base_url(host=None):
    raw = (os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434") if host is None else host).strip()
    if not raw:
        return "http://127.0.0.1:11434"
    if raw.startswith(":"):
        raw = f"http://127.0.0.1{raw}"
    elif "://" not in raw:
        raw = f"http://{raw}"
    return raw.rstrip("/")


def query_ollama_models(base_url=None, timeout=3):
    url = f"{(base_url or ollama_base_url()).rstrip('/')}/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        return False, [], f"HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, OSError, ValueError, AttributeError) as exc:
        reason = getattr(exc, "reason", exc)
        return False, [], str(reason)

    models = [
        str(item.get("name", "")).strip()
        for item in (data.get("models") or [])
        if isinstance(item, dict) and str(item.get("name", "")).strip()
    ]
    return True, models, ""


def _abort_http_stream(res):
    if res is None:
        return
    # Shut down the raw socket first so blocked readline() exits immediately without locking BufferedReader.
    raw = getattr(getattr(res, "fp", None), "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
            return
        except OSError:
            pass
    threading.Thread(target=lambda r=res: r.close(), daemon=True).start()


def _is_connection_error_msg(err_msg):
    low = (err_msg or "").lower()
    return any(
        tok in low
        for tok in (
            "connection refused",
            "errno 111",
            "connection reset",
            "broken pipe",
            "timed out",
            "temporary failure in name resolution",
            "name or service not known",
            "network is unreachable",
            "no route to host",
            "cannot assign requested address",
            "remote end closed",
        )
    )


def stream_ollama_chat(
    model,
    messages,
    on_chunk=None,
    on_done=None,
    on_error=None,
    cancel_event=None,
    base_url=None,
    timeout=60,
    on_open=None,
    on_thinking=None,
):
    url = f"{(base_url or ollama_base_url()).rstrip('/')}/api/chat"
    payload_msgs = [
        {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
        for m in messages[-CHAT_MAX_CONTEXT:]
        if m.get("content")
    ]
    body = json.dumps({"model": model, "messages": payload_msgs, "stream": True}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    res = None
    seen_content = False
    try:
        res = urllib.request.urlopen(req, timeout=timeout)
        if on_open is not None:
            on_open(res)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return
            raw_line = res.readline()
            if not raw_line:
                break
            if cancel_event is not None and cancel_event.is_set():
                return
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                if on_error is not None and not (cancel_event and cancel_event.is_set()):
                    on_error(str(chunk["error"]))
                return
            msg_obj = chunk.get("message") or {}
            thinking_delta = msg_obj.get("thinking", "")
            delta = msg_obj.get("content", "")
            if thinking_delta and not seen_content and not delta and on_thinking is not None:
                on_thinking(thinking_delta)
            if delta:
                seen_content = True
                if on_chunk is not None:
                    on_chunk(delta)
            if chunk.get("done"):
                break
        if on_done is not None and not (cancel_event and cancel_event.is_set()):
            on_done()
    except urllib.error.HTTPError as exc:
        if cancel_event is not None and cancel_event.is_set():
            return
        detail = f"HTTP {exc.code}: {exc.reason}"
        try:
            err_body = exc.read().decode("utf-8", errors="replace").strip()
            if err_body:
                parsed = json.loads(err_body)
                if isinstance(parsed, dict) and parsed.get("error"):
                    detail = str(parsed["error"])
        except Exception:
            pass
        if on_error is not None:
            on_error(detail)
    except (urllib.error.URLError, OSError, ValueError, AttributeError) as exc:
        if cancel_event is not None and cancel_event.is_set():
            return
        reason = getattr(exc, "reason", exc)
        if on_error is not None:
            on_error(str(reason))
    finally:
        if res is not None:
            try:
                res.close()
            except Exception:
                pass


class HudMenu:
    def __init__(self, app):
        self.app = app
        self.visible = False
        self.active_view = None
        self.pw_ssid = None
        self.busy = False
        self.auth_active = False
        self.entered_card = False
        self._exit_timer_id = None
        self._waybar_open = False
        self._shift_grace_until = 0.0
        self._current_monitor = None
        self._display_available_modes = set()
        self.chat_messages = []
        self.chat_models = []
        self.chat_model = ""
        self.chat_service_up = False
        self.chat_service_checked = False
        self.chat_streaming = False
        self.chat_pinned = False
        self.chat_owned_service = False
        self.chat_starting = False
        self.chat_pending_prompt = ""
        self.chat_auto_start_denied = False
        self._ollama_lock = threading.Lock()
        self._ollama_desired_active = False
        self.chat_generation = 0
        self.chat_cancel_event = None
        self.chat_response_stream = None
        self.chat_entry = None
        self.chat_scroll = None
        self.chat_follow_bottom = True
        self._chat_saved_scroll = None
        self._chat_programmatic_scroll = False
        self._chat_scroll_idle_id = None
        self.chat_active_label = None
        self.chat_active_role_label = None
        self.chat_active_copy_btn = None
        self.chat_action_btn = None
        self.chat_switch_btn = None
        self.chat_refresh_btn = None
        self.chat_pin_btn = None
        self.chat_start_btn = None
        self.views = {
            "power": self._open_power,
            "wifi": self._open_wifi,
            "bluetooth": self._open_bluetooth,
            "audio": self._open_audio,
            "battery": self._open_battery,
            "display": self._open_display,
            "chat": self._open_chat,
        }
        self._slider_timers = {}

        load_css(HUD_CSS)

        self.backdrop = Gtk.ApplicationWindow(application=app)
        self.backdrop.set_hide_on_close(True)
        self.backdrop.connect("close-request", lambda *_a: (self.hide(), True)[1])
        self.backdrop.add_css_class("hud-backdrop")
        self.backdrop.set_decorated(False)
        Gtk4LayerShell.init_for_window(self.backdrop)
        Gtk4LayerShell.set_namespace(self.backdrop, "hud-backdrop")
        Gtk4LayerShell.set_layer(self.backdrop, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self.backdrop, Gtk4LayerShell.KeyboardMode.NONE)
        # 0 respects Waybar's exclusive zone so Waybar module clicks switch views while clicks below dismiss.
        Gtk4LayerShell.set_exclusive_zone(self.backdrop, 0)
        for edge in (
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
        ):
            Gtk4LayerShell.set_anchor(self.backdrop, edge, True)

        backdrop_box = Gtk.Box()
        backdrop_box.add_css_class("hud-backdrop-fill")
        backdrop_box.set_hexpand(True)
        backdrop_box.set_vexpand(True)
        self.backdrop.set_child(backdrop_box)

        click = Gtk.GestureClick()
        click.set_button(0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_args: self.hide())
        self.backdrop.add_controller(click)

        self.backdrop_motion = Gtk.EventControllerMotion()
        self.backdrop_motion.connect("motion", self._on_backdrop_motion)
        self.backdrop.add_controller(self.backdrop_motion)

        self.window = Gtk.ApplicationWindow(application=app)
        self.window.set_hide_on_close(True)
        self.window.connect("close-request", lambda *_a: (self.hide(), True)[1])
        self.window.add_css_class("hud-window")
        self.window.set_decorated(False)
        self.window.set_resizable(False)

        Gtk4LayerShell.init_for_window(self.window)
        Gtk4LayerShell.set_namespace(self.window, "hud-menu")
        Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self.window, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)
        Gtk4LayerShell.set_exclusive_zone(self.window, 0)
        Gtk4LayerShell.set_anchor(self.window, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(self.window, Gtk4LayerShell.Edge.RIGHT, True)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.TOP, 8)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.RIGHT, 8)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.card.add_css_class("hud-card")
        self.window.set_child(self.card)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.window.add_controller(key_ctrl)

        self.win_motion = Gtk.EventControllerMotion()
        self.win_motion.connect("enter", self._on_card_enter)
        self.win_motion.connect("leave", self._on_card_leave)
        self.window.add_controller(self.win_motion)

    def _cancel_exit_timer(self):
        if self._exit_timer_id is not None:
            GLib.source_remove(self._exit_timer_id)
            self._exit_timer_id = None

    def _should_hold_open(self):
        if self.pw_ssid is not None or self.auth_active or self.active_view == "chat":
            return True
        if self.win_motion.get_property("contains-pointer"):
            return True
        state = self.win_motion.get_current_event_state() | self.backdrop_motion.get_current_event_state()
        return bool(state & Gdk.ModifierType.BUTTON1_MASK)

    def _schedule_hover_hide(self):
        if not self.visible or self._exit_timer_id is not None or self._should_hold_open():
            return

        def on_timeout():
            self._exit_timer_id = None
            if self.visible and not self._should_hold_open():
                self.hide()
            return GLib.SOURCE_REMOVE

        self._exit_timer_id = GLib.timeout_add(EXIT_HIDE_DELAY_MS, on_timeout)

    def _is_waybar_open(self):
        rc, out, _ = run_cmd(["hyprctl", "layers", "-j"], timeout=1)
        return rc == 0 and '"waybar"' in out

    def _suppress_waybar_shift(self):
        now = time.monotonic()
        if now < self._shift_grace_until:
            return True
        cur_waybar = self._is_waybar_open()
        if cur_waybar != self._waybar_open:
            # Waybar toggling shifts exclusive-zone overlays; don't let GTK's synthetic leave close the HUD.
            self._waybar_open = cur_waybar
            self.entered_card = False
            self._shift_grace_until = now + 0.35
            self._cancel_exit_timer()
            return True
        return False

    def _on_card_enter(self, *_args):
        self.entered_card = True
        self._cancel_exit_timer()

    def _on_card_leave(self, *_args):
        if self._suppress_waybar_shift():
            return
        self._schedule_hover_hide()

    def _on_backdrop_motion(self, _ctrl, _x, _y):
        if not self.visible or not self.entered_card or self.win_motion.get_property("contains-pointer"):
            return
        if self._suppress_waybar_shift():
            return
        self._schedule_hover_hide()

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if keyval == Gdk.KEY_Escape:
            if self.pw_ssid is not None:
                self.pw_ssid = None
                self.show_menu("wifi", toggle=False)
            elif self.active_view == "chat" and self.chat_streaming:
                self._cancel_chat_stream(preserve_partial=True)
            else:
                self.hide()
            return True

        if self.active_view == "power":
            key_name = Gdk.keyval_name(keyval)
            if key_name:
                ch = key_name.lower()
                for shortcut, _icon, _label, cmd in POWER_ACTIONS:
                    if ch == shortcut:
                        self._run_power_action(cmd)
                        return True
        elif self.active_view == "display":
            key_name = Gdk.keyval_name(keyval)
            if key_name:
                ch = key_name.lower()
                if ch in ("d", "n"):
                    self._launch_nwg_displays()
                    return True
                mode = DISPLAY_SHORTCUTS.get(ch)
                if mode and mode in self._display_available_modes:
                    self._set_display_mode(mode)
                    return True
        elif self.active_view == "chat":
            key_name = Gdk.keyval_name(keyval) or ""
            if (state & Gdk.ModifierType.CONTROL_MASK) and key_name.lower() == "l":
                self._clear_chat()
                return True
            if (
                (keyval == Gdk.KEY_Up or key_name == "Up")
                and self.chat_entry is not None
                and self.chat_entry.has_focus()
                and not self.chat_entry.get_text().strip()
            ):
                last_user = next(
                    (m["content"] for m in reversed(self.chat_messages) if m.get("role") == "user" and m.get("content")),
                    "",
                )
                if last_user:
                    self.chat_entry.set_text(last_user)
                    self.chat_entry.set_position(-1)
                    return True
        return False

    def _run_power_action(self, cmd):
        self.hide()

        def worker():
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
            except OSError as exc:
                subprocess.Popen(["notify-send", "-u", "critical", "Power action failed", str(exc)])
                return
            try:
                _out, err = proc.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                return
            if proc.returncode != 0:
                msg = (err or "").strip().splitlines()
                detail = msg[0] if msg else f"{' '.join(cmd)} exited {proc.returncode}"
                subprocess.Popen(["notify-send", "-u", "critical", "Power action failed", detail])

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_chat_scroll_idle(self):
        if self._chat_scroll_idle_id is not None:
            GLib.source_remove(self._chat_scroll_idle_id)
            self._chat_scroll_idle_id = None

    def _clear_card(self):
        self._cancel_chat_scroll_idle()
        self.chat_active_label = None
        self.chat_active_role_label = None
        self.chat_active_copy_btn = None
        self.chat_action_btn = None
        self.chat_switch_btn = None
        self.chat_refresh_btn = None
        self.chat_pin_btn = None
        self.chat_start_btn = None
        child = self.card.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.card.remove(child)
            child = nxt

    def _run_async(self, work_fn, on_done):
        def worker():
            res = work_fn()
            GLib.idle_add(lambda: (on_done(res), GLib.SOURCE_REMOVE)[1])

        threading.Thread(target=worker, daemon=True).start()

    def _make_row(self, icon_str, text_str, meta_str="", active=False, on_click=None):
        btn = Gtk.Button()
        btn.add_css_class("hud-row")
        if active:
            btn.add_css_class("active")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        icon = Gtk.Label(label=icon_str)
        icon.add_css_class("hud-row-icon")
        row.append(icon)

        text = Gtk.Label(label=text_str)
        text.add_css_class("hud-row-text")
        text.set_xalign(0.0)
        text.set_hexpand(True)
        text.set_ellipsize(3)
        row.append(text)

        if meta_str:
            meta = Gtk.Label(label=meta_str)
            meta.add_css_class("hud-row-meta")
            row.append(meta)

        btn.set_child(row)
        if on_click is not None:
            btn.connect("clicked", on_click)
        return btn

    def _build_header(self, title_str, sub_str="", right_widgets=()):
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("hud-header")

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        left.set_hexpand(True)
        title = Gtk.Label(label=title_str)
        title.add_css_class("hud-title")
        title.set_xalign(0.0)
        left.append(title)

        if sub_str:
            sub = Gtk.Label(label=sub_str)
            sub.add_css_class("hud-sub")
            sub.set_xalign(0.0)
            left.append(sub)

        header.append(left)
        for widget in right_widgets:
            widget.set_valign(Gtk.Align.CENTER)
            header.append(widget)
        return header

    def _append_status(self, msg, is_error=False):
        if not msg:
            return
        last = self.card.get_last_child()
        if isinstance(last, Gtk.Label) and last.has_css_class("hud-status"):
            lbl = last
        else:
            lbl = Gtk.Label()
            lbl.add_css_class("hud-status")
            lbl.set_xalign(0.0)
            lbl.set_ellipsize(3)
            self.card.append(lbl)
        lbl.set_text(msg)
        if is_error:
            lbl.add_css_class("error")
        else:
            lbl.remove_css_class("error")

    def _render_toggle_list(
        self,
        view_name,
        title,
        enabled,
        off_msg,
        empty_msg,
        rows,
        on_refresh,
        on_toggle,
        extra_widgets=(),
        status_msg="",
        is_error=False,
    ):
        if not self.visible or self.active_view != view_name:
            return

        self._clear_card()
        self.card.add_css_class("wide")

        refresh_btn = Gtk.Button(label="󰑐")
        refresh_btn.add_css_class("hud-icon-btn")
        refresh_btn.set_sensitive(enabled and not self.busy)
        refresh_btn.connect("clicked", lambda _b: on_refresh())

        toggle = Gtk.Switch()
        toggle.add_css_class("hud-switch")
        toggle.set_active(enabled)
        toggle.connect("state-set", on_toggle)

        self.card.append(self._build_header(title, "On" if enabled else "Off", (refresh_btn, toggle)))

        if not enabled:
            self._append_status(off_msg)
            return

        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        if not rows:
            empty = Gtk.Label(label=empty_msg)
            empty.add_css_class("hud-status")
            empty.set_xalign(0.0)
            list_box.append(empty)
        else:
            for icon, text, meta, active, cb in rows:
                list_box.append(self._make_row(icon, text, meta, active=active, on_click=cb))

        scroll = self._make_scroll(list_box, max_height=320)
        self.card.append(scroll)

        for widget in extra_widgets:
            self.card.append(widget)
        self._append_status(status_msg, is_error=is_error)

    def _make_scroll(self, child, max_height=320):
        scroll = Gtk.ScrolledWindow()
        scroll.add_css_class("hud-scroll")
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(False)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(max_height)
        scroll.set_child(child)
        return scroll

    def _open_power(self):
        self.card.remove_css_class("wide")
        hint = Gtk.Label(label="ESC")
        hint.add_css_class("hud-sub")
        self.card.append(self._build_header("POWER", right_widgets=(hint,)))
        for shortcut, icon, label, cmd in POWER_ACTIONS:
            self.card.append(
                self._make_row(
                    icon,
                    label,
                    shortcut.upper(),
                    on_click=lambda _b, c=cmd: self._run_power_action(c),
                )
            )

    def _build_wifi_pw_box(self):
        pw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pw_box.add_css_class("hud-pw-box")

        pw_lbl = Gtk.Label(label=f"Password for {self.pw_ssid}")
        pw_lbl.add_css_class("hud-sub")
        pw_lbl.set_xalign(0.0)
        pw_box.append(pw_lbl)

        entry_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        entry = Gtk.PasswordEntry()
        entry.add_css_class("hud-entry")
        entry.set_show_peek_icon(True)
        entry.set_hexpand(True)

        submit = Gtk.Button(label="Join")
        submit.add_css_class("hud-submit")

        def do_join(_w):
            pw = entry.get_text()
            ssid = self.pw_ssid
            if pw and ssid:
                self.pw_ssid = None
                self._run_wifi_cmd(
                    ["nmcli", "device", "wifi", "connect", ssid, "password", pw],
                    f"Connecting to {ssid}...",
                )

        entry.connect("activate", do_join)
        submit.connect("clicked", do_join)
        entry_row.append(entry)
        entry_row.append(submit)
        pw_box.append(entry_row)
        GLib.idle_add(entry.grab_focus)
        return (pw_box,)

    def _render_wifi(self, state, status_msg="", is_error=False):
        enabled, networks, saved = state
        rows = [
            (
                wifi_icon(n["signal"]),
                n["ssid"],
                "Connected" if n["active"] else f"{'󰌾 ' if n['security'] else ''}{n['signal']}%",
                n["active"],
                lambda _b, net=n, sv=saved: self._on_wifi_click(net, sv),
            )
            for n in networks
        ]
        extra = self._build_wifi_pw_box() if self.pw_ssid is not None else ()
        self._render_toggle_list(
            view_name="wifi",
            title="WI-FI",
            enabled=enabled,
            off_msg="Wi-Fi radio is disabled",
            empty_msg="No networks found",
            rows=rows,
            on_refresh=lambda: self._load_wifi(rescan=True),
            on_toggle=self._on_wifi_switch,
            extra_widgets=extra,
            status_msg=status_msg,
            is_error=is_error,
        )

    def _load_wifi(self, rescan=False):
        if rescan:
            self._append_status("Scanning networks...")
        self._run_async(lambda: query_wifi(rescan=rescan), self._render_wifi)

    def _open_wifi(self):
        self._render_wifi((True, [], set()), status_msg="Loading networks...")
        self._load_wifi()

    def _on_wifi_switch(self, _switch, state):
        self.pw_ssid = None

        def work():
            run_cmd(["nmcli", "radio", "wifi", "on" if state else "off"], timeout=5)
            if state:
                time.sleep(0.5)
            return query_wifi()

        self._run_async(work, self._render_wifi)
        return False

    def _on_wifi_click(self, net, saved):
        if self.busy:
            return
        ssid = net["ssid"]
        if net["active"]:
            self.pw_ssid = None
            self._run_wifi_cmd(["nmcli", "connection", "down", "id", ssid], f"Disconnecting {ssid}...")
        elif ssid in saved or not net["security"]:
            self.pw_ssid = None
            cmd = ["nmcli", "connection", "up", "id", ssid] if ssid in saved else ["nmcli", "device", "wifi", "connect", ssid]
            self._run_wifi_cmd(cmd, f"Connecting to {ssid}...")
        else:
            self.pw_ssid = ssid
            self._load_wifi()

    def _run_wifi_cmd(self, cmd, pending_msg):
        self.busy = True
        self._append_status(pending_msg)

        def work():
            rc, _out, err = run_cmd(cmd, timeout=20)
            self.busy = False
            msg = err.splitlines()[0] if rc != 0 and err else ""
            return rc != 0, msg, query_wifi()

        self._run_async(work, lambda res: self._render_wifi(res[2], res[1], res[0]))

    def _render_bluetooth(self, state, status_msg="", is_error=False):
        powered, devices = state
        rows = []
        for dev in devices:
            meta = f"{dev['battery']}%" if dev["connected"] and dev["battery"] else (
                "Connected" if dev["connected"] else ("Paired" if dev["paired"] else "Pair")
            )
            rows.append((dev["icon"], dev["name"], meta, dev["connected"], lambda _b, d=dev: self._on_bt_click(d)))

        self._render_toggle_list(
            view_name="bluetooth",
            title="BLUETOOTH",
            enabled=powered,
            off_msg="Bluetooth controller is off",
            empty_msg="No devices found",
            rows=rows,
            on_refresh=self._scan_bluetooth,
            on_toggle=self._on_bt_switch,
            status_msg=status_msg,
            is_error=is_error,
        )

    def _open_bluetooth(self):
        self._render_bluetooth((True, []), status_msg="Loading devices...")
        self._run_async(query_bluetooth, self._render_bluetooth)

    def _scan_bluetooth(self):
        if self.busy:
            return
        self.busy = True
        self._append_status("Scanning for devices...")

        def work():
            run_cmd(["bluetoothctl", "--timeout", "6", "scan", "on"], timeout=10)
            self.busy = False
            return query_bluetooth()

        self._run_async(work, self._render_bluetooth)

    def _on_bt_switch(self, _switch, state):
        def work():
            run_cmd(["bluetoothctl", "power", "on" if state else "off"], timeout=5)
            time.sleep(0.3)
            return query_bluetooth()

        self._run_async(work, self._render_bluetooth)
        return False

    def _on_bt_click(self, dev):
        if self.busy:
            return
        self.busy = True
        mac, name = dev["mac"], dev["name"]
        self._append_status(f"{'Disconnecting' if dev['connected'] else 'Connecting to'} {name}...")

        def work():
            if dev["connected"]:
                rc, _out, err = run_cmd(["bluetoothctl", "disconnect", mac], timeout=10)
            elif dev["paired"]:
                rc, _out, err = run_cmd(["bluetoothctl", "connect", mac], timeout=15)
            else:
                rc, _out, err = run_cmd(["bluetoothctl", "pair", mac], timeout=15)
                if rc == 0:
                    run_cmd(["bluetoothctl", "trust", mac], timeout=5)
                    rc, _out, err = run_cmd(["bluetoothctl", "connect", mac], timeout=15)
            self.busy = False
            msg = err.splitlines()[0] if rc != 0 and err else ""
            return rc != 0, msg, query_bluetooth()

        self._run_async(work, lambda res: self._render_bluetooth(res[2], res[1], res[0]))

    def _build_volume_row(self, key, icon_on, icon_off, vol, muted, on_mute, on_volume):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        mute_btn = Gtk.Button(label=icon_off if muted else icon_on)
        mute_btn.add_css_class("hud-icon-btn")
        mute_btn.connect("clicked", lambda _b: on_mute())
        row.append(mute_btn)

        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
        scale.add_css_class("hud-scale")
        if muted:
            scale.add_css_class("muted")
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(vol)

        pct_lbl = Gtk.Label(label="Muted" if muted else f"{vol}%")
        pct_lbl.add_css_class("hud-vol-pct")
        pct_lbl.set_xalign(1.0)

        def on_changed(s):
            val = int(round(s.get_value()))
            pct_lbl.set_text("Muted" if muted else f"{val}%")
            prev = self._slider_timers.pop(key, None)
            if prev is not None:
                GLib.source_remove(prev)
            self._slider_timers[key] = GLib.timeout_add(
                50,
                lambda v=val: (self._slider_timers.pop(key, None), on_volume(v), GLib.SOURCE_REMOVE)[2],
            )

        scale.connect("value-changed", on_changed)
        row.append(scale)
        row.append(pct_lbl)
        return row

    def _render_audio(self, state, status_msg="", is_error=False):
        if not self.visible or self.active_view != "audio":
            return

        ok, sinks, sources, err_msg = state
        self._clear_card()
        self.card.add_css_class("wide")

        mixer_btn = Gtk.Button(label="󰒓")
        mixer_btn.add_css_class("hud-icon-btn")
        mixer_btn.connect("clicked", lambda _b: (self.hide(), subprocess.Popen(["pavucontrol"])))

        def_sink = next((d for d in sinks if d["active"]), sinks[0] if sinks else None)
        def_src = next((d for d in sources if d["active"]), sources[0] if sources else None)
        sub = def_sink["desc"] if def_sink else "Unavailable"
        self.card.append(self._build_header("AUDIO", sub, (mixer_btn,)))

        if not ok:
            self._append_status(err_msg or status_msg, is_error=True)
            return

        if def_sink is not None:
            self.card.append(
                self._build_volume_row(
                    "sink",
                    "󰕾",
                    "󰖁",
                    def_sink["volume"],
                    def_sink["mute"],
                    lambda: self._run_audio_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]),
                    lambda v: self._run_async(
                        lambda: run_cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{v}%"], timeout=3),
                        lambda _r: None,
                    ),
                )
            )
        if def_src is not None:
            self.card.append(
                self._build_volume_row(
                    "source",
                    "󰍬",
                    "󰍭",
                    def_src["volume"],
                    def_src["mute"],
                    lambda: self._run_audio_cmd(["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle"]),
                    lambda v: self._run_async(
                        lambda: run_cmd(["pactl", "set-source-volume", "@DEFAULT_SOURCE@", f"{v}%"], timeout=3),
                        lambda _r: None,
                    ),
                )
            )

        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for label_text, devs, setter in (
            ("OUTPUT", sinks, "set-default-sink"),
            ("INPUT", sources, "set-default-source"),
        ):
            if not devs:
                continue
            sec = Gtk.Label(label=label_text)
            sec.add_css_class("hud-section")
            sec.set_xalign(0.0)
            list_box.append(sec)
            for dev in devs:
                meta = "Active" if dev["active"] else f"{dev['volume']}%"
                list_box.append(
                    self._make_row(
                        dev["icon"],
                        dev["desc"],
                        meta,
                        active=dev["active"],
                        on_click=lambda _b, s=setter, n=dev["name"]: self._run_audio_cmd(
                            ["pactl", s, n],
                            record_pref_sink=n if s == "set-default-sink" else None,
                        ),
                    )
                )

        self.card.append(self._make_scroll(list_box, max_height=250))
        self._append_status(status_msg, is_error=is_error)

    def _open_audio(self):
        self._render_audio((True, [], [], ""), status_msg="Loading audio...")
        self._run_async(query_audio, self._render_audio)

    def _run_audio_cmd(self, cmd, record_pref_sink=None):
        def work():
            rc, _out, err = run_cmd(cmd, timeout=5)
            if rc == 0 and record_pref_sink:
                try:
                    subprocess.Popen(
                        [sys.executable, MONITOR_SWITCH_SCRIPT, "--record-audio-pref", record_pref_sink],
                        start_new_session=True,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                    )
                except OSError:
                    pass
            msg = err.splitlines()[0] if rc != 0 and err else ""
            return rc != 0, msg, query_audio()

        self._run_async(work, lambda res: self._render_audio(res[2], res[1], res[0]))

    def _render_battery(self, state, status_msg="", is_error=False):
        if not self.visible or self.active_view != "battery":
            return
        self._clear_card()
        self.card.add_css_class("wide")

        info, active_profile = state
        parts = []
        if info["capacity"] is not None:
            parts.append(f"{info['capacity']}%")
        if info["status"]:
            parts.append(info["status"])
        if info["watts"] is not None:
            parts.append(f"{info['watts']:.1f} W")
        if info["time_str"]:
            parts.append(info["time_str"])
        sub = " · ".join(parts)

        refresh_btn = Gtk.Button(label="󰑐")
        refresh_btn.add_css_class("hud-icon-btn")
        refresh_btn.connect("clicked", lambda _b: self._open_battery())
        self.card.append(self._build_header("BATTERY", sub, (refresh_btn,)))

        sec_prof = Gtk.Label(label="POWER PROFILE")
        sec_prof.add_css_class("hud-section")
        sec_prof.set_xalign(0.0)
        self.card.append(sec_prof)

        for key, icon, label in POWER_PROFILES:
            is_act = key == active_profile
            self.card.append(
                self._make_row(
                    icon,
                    label,
                    "Active" if is_act else "",
                    active=is_act,
                    on_click=lambda _b, p=key: self._set_power_profile(p),
                )
            )

        if info["charge_types"]:
            sec_chg = Gtk.Label(label="CHARGE MODE")
            sec_chg.add_css_class("hud-section")
            sec_chg.set_xalign(0.0)
            self.card.append(sec_chg)

            for key in info["charge_types"]:
                icon, label, hint = CHARGE_TYPE_META.get(key, ("󰂄", key, ""))
                is_act = key == info["active_charge"]
                self.card.append(
                    self._make_row(
                        icon,
                        label,
                        "Active" if is_act else hint,
                        active=is_act,
                        on_click=lambda _b, m=key, p=info["charge_path"]: self._set_charge_mode(p, m),
                    )
                )

        if not status_msg:
            if info["charge_error"]:
                status_msg = info["charge_error"]
            else:
                meta_parts = []
                if info["health"] is not None:
                    meta_parts.append(f"{info['health']}% health")
                if info["cycles"] is not None:
                    meta_parts.append(f"{info['cycles']} cycles")
                status_msg = " · ".join(meta_parts)

        self._append_status(status_msg, is_error=is_error)

    def _open_battery(self):
        self._render_battery(query_battery(include_profile=False))
        self._run_async(query_battery, self._render_battery)

    def _notify_swaync_sync(self):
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

    def _set_power_profile(self, profile):
        def work():
            rc, _out, err = run_cmd(["powerprofilesctl", "set", profile], timeout=5)
            if rc == 0:
                self._notify_swaync_sync()
            msg = err.splitlines()[0] if rc != 0 and err else ""
            return rc != 0, msg, query_battery()

        self._run_async(work, lambda res: self._render_battery(res[2], res[1], res[0]))

    def _set_charge_mode(self, path, mode):
        self.auth_active = True

        def work():
            rc, err = set_charge_type(path, mode)
            msg = err.splitlines()[0] if rc != 0 and err else ""
            return rc != 0, msg, query_battery()

        def done(res):
            self.auth_active = False
            self._render_battery(res[2], res[1], res[0])

        self._run_async(work, done)

    def _render_display(self, state, status_msg="", is_error=False):
        if not self.visible or self.active_view != "display":
            return
        self._clear_card()
        self.card.add_css_class("wide")

        ok, data, err_msg = state
        monitors = data.get("monitors") or [] if isinstance(data, dict) else []
        active_mode = data.get("mode", "") if isinstance(data, dict) else ""
        available = data.get("available_modes") or [] if isinstance(data, dict) else []
        self._display_available_modes = set(available)

        if not ok:
            sub = "Unavailable"
        elif len(monitors) == 1 and monitors[0].get("is_laptop"):
            sub = "Laptop only"
        else:
            sub = f"{len(monitors)} connected · {DISPLAY_MODE_LABELS.get(active_mode, active_mode)}"

        refresh_btn = Gtk.Button(label="󰑐")
        refresh_btn.add_css_class("hud-icon-btn")
        refresh_btn.set_sensitive(not self.busy)
        refresh_btn.connect("clicked", lambda _b: self._open_display())
        self.card.append(self._build_header("DISPLAY", sub, (refresh_btn,)))

        sec_mode = Gtk.Label(label="MODE")
        sec_mode.add_css_class("hud-section")
        sec_mode.set_xalign(0.0)
        self.card.append(sec_mode)

        has_avail_info = bool(available or monitors)
        for num_key, alpha_key, mode_key, icon, label in DISPLAY_MODES:
            is_act = mode_key == active_mode
            is_avail = mode_key in self._display_available_modes
            meta = "Active" if is_act else f"{num_key}/{alpha_key.upper()}"
            btn = self._make_row(
                icon,
                label,
                meta,
                active=is_act,
                on_click=lambda _b, m=mode_key: self._set_display_mode(m),
            )
            if has_avail_info and not is_avail:
                btn.set_sensitive(False)
            self.card.append(btn)

        if monitors:
            sec_out = Gtk.Label(label="OUTPUTS")
            sec_out.add_css_class("hud-section")
            sec_out.set_xalign(0.0)
            self.card.append(sec_out)

            for m in monitors:
                icon = "󰌢" if m.get("is_laptop") else "󰍹"
                if m.get("active"):
                    hz = round(float(m.get("refresh", 60.0)))
                    scale = float(m.get("scale", 1.0))
                    meta = f"{m.get('width', 0)}x{m.get('height', 0)}@{hz} · {scale:g}x"
                    if m.get("mirror"):
                        meta = f"Mirror -> {m['mirror']}"
                else:
                    meta = "Off"
                self.card.append(
                    self._make_row(
                        icon,
                        m.get("name", ""),
                        meta,
                        on_click=lambda _b: self._launch_nwg_displays(),
                    )
                )

        self.card.append(
            self._make_row(
                "󰒓",
                "Display Settings",
                "D",
                on_click=lambda _b: self._launch_nwg_displays(),
            )
        )

        if not ok and not status_msg:
            status_msg = err_msg
            is_error = True
        self._append_status(status_msg, is_error=is_error)

    def _open_display(self):
        self._display_available_modes = set()
        self._render_display((True, {"mode": "", "available_modes": [], "monitors": []}, ""), status_msg="Loading displays...")
        self._run_async(query_display_status, self._render_display)

    def _bind_monitor(self, mon_name, unmap_if_changed=False):
        rebind = unmap_if_changed and (
            (mon_name and mon_name != self._current_monitor) or not self.window.get_visible()
        )
        if rebind:
            self.window.set_visible(False)
            self.backdrop.set_visible(False)
        if mon_name:
            select_monitor(self.backdrop, mon_name)
            select_monitor(self.window, mon_name)
            self._current_monitor = mon_name
        return rebind

    def _set_display_mode(self, mode):
        if self.busy:
            return
        self.busy = True
        label = DISPLAY_MODE_LABELS.get(mode, mode)
        self._append_status(f"Switching to {label}...")

        def work():
            rc, _out, err = run_cmd([sys.executable, MONITOR_SWITCH_SCRIPT, "--mode", mode], timeout=15)
            status_res = query_display_status()
            msg = err.splitlines()[0] if rc != 0 and err else f"Applied {label}"
            return rc != 0, msg, status_res

        def done(res):
            self.busy = False
            is_err, msg, status_res = res
            rebound = False
            if self.visible and self.active_view == "display":
                rebound = self._bind_monitor(get_active_monitor(), unmap_if_changed=True)
            self._render_display(status_res, status_msg=msg, is_error=is_err)
            if rebound:
                self.backdrop.set_visible(True)
                self.backdrop.present()
                self.window.set_visible(True)
                self.window.present()

        self._run_async(work, done)

    def _launch_nwg_displays(self):
        self.hide()
        subprocess.Popen(
            ["nwg-displays", "-w", f"/tmp/nwg-displays-workspaces-{UID}.conf"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _focus_chat_entry(self):
        entry = self.chat_entry
        if entry is None:
            return
        GLib.idle_add(
            lambda e=entry: (
                e.grab_focus() if (self.visible and self.active_view == "chat" and self.chat_entry is e) else None,
                GLib.SOURCE_REMOVE,
            )[1]
        )

    def _attach_chat_scroll(self, scroll):
        vadj = scroll.get_vadjustment()
        if vadj is None:
            return

        def on_bounds_changed(*_args):
            if self.chat_scroll is scroll:
                # Defer past GtkViewport::size_allocate so transcript bounds match vadjustment.
                self._scroll_chat_to_bottom()

        def on_value_changed(*_args):
            if self.chat_scroll is not scroll or self._chat_programmatic_scroll:
                return
            upper = vadj.get_upper()
            page = vadj.get_page_size()
            if upper <= page or page <= 0:
                return
            self.chat_follow_bottom = (vadj.get_value() + page) >= (upper - 24)
            self._chat_saved_scroll = None if self.chat_follow_bottom else vadj.get_value()

        vadj.connect("notify::upper", on_bounds_changed)
        vadj.connect("notify::page-size", on_bounds_changed)
        vadj.connect("value-changed", on_value_changed)

    def _sync_chat_scroll(self):
        scroll = self.chat_scroll
        if scroll is None or not self.visible or self.active_view != "chat":
            return
        vadj = scroll.get_vadjustment()
        if vadj is None:
            return
        upper = vadj.get_upper()
        page = vadj.get_page_size()
        if page <= 0 or upper <= page:
            return
        max_val = max(0.0, upper - page)
        if self.chat_follow_bottom:
            target = max_val
        elif self._chat_saved_scroll is not None:
            target = min(self._chat_saved_scroll, max_val)
        else:
            return
        if abs(vadj.get_value() - target) < 0.5:
            return
        self._chat_programmatic_scroll = True
        try:
            vadj.set_value(target)
        finally:
            self._chat_programmatic_scroll = False

    def _scroll_chat_to_bottom(self):
        scroll = self.chat_scroll
        if scroll is None or self._chat_scroll_idle_id is not None:
            return

        def on_idle():
            self._chat_scroll_idle_id = None
            if self.visible and self.active_view == "chat" and self.chat_scroll is scroll:
                self._sync_chat_scroll()
            return GLib.SOURCE_REMOVE

        self._chat_scroll_idle_id = GLib.idle_add(on_idle)

    def _open_chat(self):
        self._ollama_desired_active = True
        self.chat_auto_start_denied = False
        if not self.chat_service_up:
            self.chat_starting = True
        self._render_chat(scroll_bottom=True)
        self._focus_chat_entry()
        self._ensure_ollama_on_open()

    def _poll_ollama_until_ready(self, timeout_s=OLLAMA_START_TIMEOUT_S):
        deadline = time.monotonic() + timeout_s
        while True:
            if not self._ollama_desired_active:
                return False, []
            up, models, _err = query_ollama_models(timeout=1)
            if up:
                return True, models
            if time.monotonic() >= deadline:
                return False, []
            time.sleep(OLLAMA_POLL_INTERVAL_S)

    def _finish_ollama_startup(self, res):
        self.chat_starting = False
        self.auth_active = False
        self._manual_starting = False
        if not res or res.get("cancelled") or not self._ollama_desired_active:
            return
        if not self.visible or self.active_view != "chat":
            return

        up = res["up"]
        models = res["models"]
        err = res.get("err", "")
        is_err = bool(res.get("is_error", not up))
        unchanged = (
            self.chat_service_checked
            and self.chat_entry is not None
            and up == self.chat_service_up
            and models == self.chat_models
            and res.get("pinned", self.chat_pinned) == self.chat_pinned
            and not self.chat_pending_prompt
            and not err
        )

        self.chat_service_checked = True
        self.chat_service_up = up
        self.chat_models = models
        self.chat_owned_service = res.get("owned", self.chat_owned_service)
        self.chat_pinned = res.get("pinned", self.chat_pinned)
        self.chat_auto_start_denied = res.get("auto_denied", False)
        if models:
            if self.chat_model not in models:
                self.chat_model = models[0]
        else:
            self.chat_model = ""

        pending = self.chat_pending_prompt
        self.chat_pending_prompt = ""

        if pending:
            if up and self.chat_model:
                self._render_chat(status_msg="", is_error=False, scroll_bottom=True)
                self._send_chat_prompt(prompt_override=pending)
                return
            fail_msg = err or ("No models installed (run: ollama pull <model>)" if up else "Failed to start Ollama")
            self._render_chat(status_msg=fail_msg, is_error=True)
            if self.chat_entry is not None and not self.chat_entry.get_text().strip():
                self.chat_entry.set_text(pending)
                self.chat_entry.set_position(-1)
            self._focus_chat_entry()
            return

        if not unchanged:
            self._render_chat(status_msg=err, is_error=is_err)
        self._focus_chat_entry()

    def _start_and_poll_ollama(self, interactive):
        cmd = ["systemctl", "start", OLLAMA_SERVICE] if interactive else [
            "systemctl", "start", "--no-ask-password", OLLAMA_SERVICE,
        ]
        timeout = SYSTEMCTL_INTERACTIVE_TIMEOUT_S if interactive else SYSTEMCTL_AUTO_TIMEOUT_S
        rc, _out, err = run_cmd(cmd, timeout=timeout)
        if rc != 0:
            low = (err or "").lower()
            is_auth_err = (
                "interactive authentication" in low
                or "authentication" in low
                or "access denied" in low
                or not err
            )
            msg = (
                "Polkit rule needed for auto-start"
                if (not interactive and is_auth_err)
                else (err.splitlines()[0] if err else "Failed to start Ollama")
            )
            return {
                "up": False,
                "models": [],
                "err": msg,
                "is_error": interactive,
                "owned": False,
                "pinned": self.chat_pinned,
                "auto_denied": not interactive,
            }

        up, models = self._poll_ollama_until_ready()
        if not self._ollama_desired_active:
            if not self.chat_pinned:
                rc_stop, _out, _err = run_cmd(
                    ["systemctl", "stop", "--no-ask-password", OLLAMA_SERVICE],
                    timeout=SYSTEMCTL_AUTO_TIMEOUT_S,
                )
                if rc_stop == 0:
                    self._notify_swaync_sync()
            return {
                "up": False,
                "models": [],
                "err": "",
                "owned": False,
                "pinned": self.chat_pinned,
                "auto_denied": False,
                "cancelled": True,
            }
        if up:
            self._notify_swaync_sync()
            return {
                "up": True,
                "models": models,
                "err": "",
                "is_error": False,
                "owned": True,
                "pinned": self.chat_pinned,
                "auto_denied": False,
            }
        return {
            "up": False,
            "models": [],
            "err": f"Ollama did not respond within {int(OLLAMA_START_TIMEOUT_S)}s",
            "is_error": True,
            "owned": True,
            "pinned": self.chat_pinned,
            "auto_denied": False,
        }

    def _ensure_ollama_on_open(self):
        def work():
            with self._ollama_lock:
                if not self._ollama_desired_active:
                    return None
                up, models, _err_msg = query_ollama_models(timeout=1.5)
                if up:
                    external = not self.chat_owned_service
                    return {
                        "up": True,
                        "models": models,
                        "err": "",
                        "is_error": False,
                        "owned": self.chat_owned_service,
                        "pinned": True if external else self.chat_pinned,
                        "auto_denied": False,
                    }

                if not self._ollama_desired_active:
                    return None
                return self._start_and_poll_ollama(interactive=False)

        self._run_async(work, self._finish_ollama_startup)

    def _auto_stop_ollama(self, should_stop):
        if not should_stop:
            return

        def work():
            with self._ollama_lock:
                if self._ollama_desired_active or self.chat_pinned:
                    return None
                rc, _out, _err = run_cmd(
                    ["systemctl", "stop", "--no-ask-password", OLLAMA_SERVICE],
                    timeout=SYSTEMCTL_AUTO_TIMEOUT_S,
                )
                if rc == 0:
                    self._notify_swaync_sync()
                return rc == 0

        def done(stopped):
            if stopped and not self._ollama_desired_active:
                self.chat_service_up = False
                self.chat_owned_service = False
                self.chat_starting = False
                self.chat_models = []
                self.chat_model = ""
            return GLib.SOURCE_REMOVE

        def runner():
            res = work()
            if res is not None:
                GLib.idle_add(done, res)

        threading.Thread(target=runner, daemon=True).start()

    def _leave_chat_view(self):
        if self.chat_streaming or self.chat_cancel_event is not None or self.chat_response_stream is not None:
            self._cancel_chat_stream(preserve_partial=True, rerender=False)
        self.chat_pending_prompt = ""
        self._ollama_desired_active = False
        should_stop = self.chat_owned_service and not self.chat_pinned and (self.chat_service_up or self.chat_starting)
        if should_stop:
            self.chat_service_up = False
            self.chat_starting = False
            self._auto_stop_ollama(True)

    def _toggle_chat_pin(self):
        self.chat_pinned = not self.chat_pinned
        if not self.chat_pinned:
            self.chat_owned_service = True
            status = "Ollama will stop when chat closes"
        else:
            status = "Ollama will stay on after chat closes"
        self._render_chat(status_msg=status)
        self._focus_chat_entry()

    def _refresh_chat_models(self):
        def work():
            return query_ollama_models()

        def done(res):
            if not self.visible or self.active_view != "chat":
                return
            service_up, models, err_msg = res
            unchanged = (
                self.chat_service_checked
                and self.chat_entry is not None
                and service_up == self.chat_service_up
                and models == self.chat_models
            )
            if service_up and not self.chat_service_up and not self.chat_owned_service:
                self.chat_pinned = True
            elif not service_up:
                self.chat_owned_service = False
            self.chat_service_checked = True
            self.chat_service_up = service_up
            self.chat_models = models
            if models:
                if self.chat_model not in models:
                    self.chat_model = models[0]
            else:
                self.chat_model = ""
            if unchanged:
                return
            status = err_msg if (not service_up and err_msg) else ""
            self._render_chat(status_msg=status, is_error=False)
            self._focus_chat_entry()

        self._run_async(work, done)

    def _cycle_chat_model(self):
        if self.chat_streaming or len(self.chat_models) <= 1:
            return
        try:
            idx = self.chat_models.index(self.chat_model)
        except ValueError:
            idx = -1
        self.chat_model = self.chat_models[(idx + 1) % len(self.chat_models)]
        self._render_chat()
        self._focus_chat_entry()

    def _clear_chat(self):
        self._cancel_chat_stream(preserve_partial=False, rerender=False)
        self.chat_messages.clear()
        self.chat_follow_bottom = True
        self._chat_saved_scroll = None
        self._render_chat(scroll_bottom=True)
        self._focus_chat_entry()

    def _cancel_chat_stream(self, preserve_partial=True, rerender=True):
        self.chat_generation += 1
        if self.chat_cancel_event is not None:
            self.chat_cancel_event.set()
        if self.chat_response_stream is not None:
            _abort_http_stream(self.chat_response_stream)
            self.chat_response_stream = None
        self.chat_streaming = False
        if self.chat_messages and self.chat_messages[-1]["role"] == "assistant":
            if not preserve_partial or not self.chat_messages[-1]["content"]:
                self.chat_messages.pop()
        if rerender and self.visible and self.active_view == "chat":
            self._render_chat(scroll_bottom=True)
            self._focus_chat_entry()

    def _copy_chat_text(self, text):
        if not text:
            return
        try:
            res = subprocess.run(["wl-copy"], input=text, text=True, capture_output=True, timeout=3)
            if res.returncode == 0:
                self._append_status("Copied to clipboard")
            else:
                err = (res.stderr or "").strip().splitlines()
                self._append_status(err[0] if err else "Clipboard copy failed", is_error=True)
        except Exception as exc:
            self._append_status(str(exc) or "Clipboard copy failed", is_error=True)
        self._focus_chat_entry()

    def _start_ollama_service(self, interactive=True):
        if self.chat_starting or self.busy:
            return
        self.chat_starting = True
        self._manual_starting = interactive
        self.chat_auto_start_denied = False
        if interactive:
            self.auth_active = True
        if self.chat_start_btn is not None:
            self.chat_start_btn.set_label("Starting...")
            self.chat_start_btn.set_sensitive(False)
        self._render_chat(status_msg="Starting Ollama service...")

        def work():
            with self._ollama_lock:
                if not self._ollama_desired_active:
                    return None
                return self._start_and_poll_ollama(interactive=interactive)

        self._run_async(work, self._finish_ollama_startup)

    def _send_chat_prompt(self, prompt_override=None):
        if self.chat_streaming or self.chat_entry is None:
            return
        prompt = (self.chat_entry.get_text() if prompt_override is None else prompt_override).strip()
        if not prompt:
            if not self.chat_service_up and not self.chat_starting:
                self._start_ollama_service(interactive=True)
            return
        if self.chat_starting or not self.chat_service_up:
            if prompt_override is None:
                self.chat_entry.set_text("")
            self.chat_pending_prompt = prompt
            self._append_status("Starting Ollama — prompt queued...")
            if not self.chat_starting:
                self._start_ollama_service(interactive=True)
            self._focus_chat_entry()
            return
        if not self.chat_model:
            self._append_status("No models installed (run: ollama pull <model>)", is_error=True)
            return

        if prompt_override is None:
            self.chat_entry.set_text("")
        self.chat_messages.append({"role": "user", "content": prompt, "model": ""})
        if len(self.chat_messages) > CHAT_MAX_HISTORY - 1:
            self.chat_messages = self.chat_messages[-(CHAT_MAX_HISTORY - 1):]
        req_messages = list(self.chat_messages)
        model = self.chat_model
        self.chat_messages.append({"role": "assistant", "content": "", "model": model})

        self.chat_generation += 1
        req_gen = self.chat_generation
        cancel_event = threading.Event()
        self.chat_cancel_event = cancel_event
        self.chat_response_stream = None
        self.chat_streaming = True

        self._render_chat(scroll_bottom=True)
        self._focus_chat_entry()

        assistant_idx = len(self.chat_messages) - 1
        state_lock = threading.Lock()
        stream_state = {
            "text": "",
            "opened": False,
            "last_push": 0.0,
            "timer_pending": False,
            "thinking_chars": 0,
            "last_think_push": 0.0,
            "think_timer_pending": False,
        }

        def apply_text(text_val):
            if req_gen != self.chat_generation or cancel_event.is_set() or not self.chat_streaming:
                return GLib.SOURCE_REMOVE
            if assistant_idx < len(self.chat_messages):
                self.chat_messages[assistant_idx]["content"] = text_val
            if (
                self.visible
                and self.active_view == "chat"
                and self.chat_active_label is not None
            ):
                self.chat_active_label.set_text(text_val)
                if self.chat_active_role_label is not None and text_val:
                    self.chat_active_role_label.set_text(model or "OLLAMA")
                if self.chat_follow_bottom:
                    self._scroll_chat_to_bottom()
            return GLib.SOURCE_REMOVE

        def apply_thinking(think_count):
            if req_gen != self.chat_generation or cancel_event.is_set() or not self.chat_streaming:
                return GLib.SOURCE_REMOVE
            if assistant_idx < len(self.chat_messages) and self.chat_messages[assistant_idx]["content"]:
                return GLib.SOURCE_REMOVE
            if (
                self.visible
                and self.active_view == "chat"
                and self.chat_active_role_label is not None
            ):
                self.chat_active_role_label.set_text(f"Thinking · {think_count}...")
            return GLib.SOURCE_REMOVE

        def on_open(res):
            with state_lock:
                if req_gen == self.chat_generation and not cancel_event.is_set():
                    self.chat_response_stream = res
                    stream_state["opened"] = True
                else:
                    _abort_http_stream(res)

        def on_thinking(delta):
            if req_gen != self.chat_generation or cancel_event.is_set():
                return
            now = time.monotonic()
            push_count = None
            schedule_timer = False
            with state_lock:
                if stream_state["text"]:
                    return
                stream_state["thinking_chars"] += len(delta)
                if now - stream_state["last_think_push"] >= CHAT_STREAM_THROTTLE_S:
                    stream_state["last_think_push"] = now
                    stream_state["think_timer_pending"] = False
                    push_count = stream_state["thinking_chars"]
                elif not stream_state["think_timer_pending"]:
                    stream_state["think_timer_pending"] = True
                    schedule_timer = True

            if push_count is not None:
                GLib.idle_add(apply_thinking, push_count)
            elif schedule_timer:
                def flush_think_timer():
                    with state_lock:
                        stream_state["think_timer_pending"] = False
                        if stream_state["text"]:
                            return GLib.SOURCE_REMOVE
                        stream_state["last_think_push"] = time.monotonic()
                        count = stream_state["thinking_chars"]
                    return apply_thinking(count)

                GLib.timeout_add(int(CHAT_STREAM_THROTTLE_S * 1000), flush_think_timer)

        def on_chunk(delta):
            if req_gen != self.chat_generation or cancel_event.is_set():
                return
            now = time.monotonic()
            push_now = None
            schedule_timer = False
            with state_lock:
                stream_state["text"] += delta
                if now - stream_state["last_push"] >= CHAT_STREAM_THROTTLE_S:
                    stream_state["last_push"] = now
                    stream_state["timer_pending"] = False
                    push_now = stream_state["text"]
                elif not stream_state["timer_pending"]:
                    stream_state["timer_pending"] = True
                    schedule_timer = True

            if push_now is not None:
                GLib.idle_add(apply_text, push_now)
            elif schedule_timer:
                def flush_timer():
                    with state_lock:
                        stream_state["timer_pending"] = False
                        stream_state["last_push"] = time.monotonic()
                        snapshot = stream_state["text"]
                    return apply_text(snapshot)

                GLib.timeout_add(int(CHAT_STREAM_THROTTLE_S * 1000), flush_timer)

        def on_done():
            with state_lock:
                final_text = stream_state["text"]

            def finish():
                if req_gen != self.chat_generation or cancel_event.is_set():
                    return GLib.SOURCE_REMOVE
                self.chat_streaming = False
                self.chat_response_stream = None
                if not final_text:
                    if assistant_idx < len(self.chat_messages):
                        self.chat_messages.pop(assistant_idx)
                    if self.visible and self.active_view == "chat":
                        self._render_chat(scroll_bottom=self.chat_follow_bottom)
                        self._focus_chat_entry()
                    return GLib.SOURCE_REMOVE
                if assistant_idx < len(self.chat_messages):
                    self.chat_messages[assistant_idx]["content"] = final_text
                if self.visible and self.active_view == "chat":
                    if (
                        self.chat_active_label is not None
                        and self.chat_action_btn is not None
                        and self.chat_scroll is not None
                    ):
                        self.chat_active_label.set_text(final_text)
                        if self.chat_active_role_label is not None:
                            self.chat_active_role_label.set_text(model or "OLLAMA")
                        if self.chat_active_copy_btn is not None:
                            self.chat_active_copy_btn.set_sensitive(bool(final_text))
                        self.chat_active_label = None
                        self.chat_active_role_label = None
                        self.chat_active_copy_btn = None
                        self.chat_action_btn.set_label("Send")
                        no_models = self.chat_service_up and not self.chat_models
                        self.chat_action_btn.set_sensitive(not no_models)
                        if self.chat_switch_btn is not None:
                            self.chat_switch_btn.set_sensitive(True)
                        if self.chat_refresh_btn is not None:
                            self.chat_refresh_btn.set_sensitive(not self.busy)
                        if self.chat_follow_bottom:
                            self._scroll_chat_to_bottom()
                    else:
                        self._render_chat(scroll_bottom=self.chat_follow_bottom)
                    self._focus_chat_entry()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(finish)

        def on_error(err_msg):
            with state_lock:
                partial_text = stream_state["text"]
                was_opened = stream_state["opened"]

            def fail():
                if req_gen != self.chat_generation or cancel_event.is_set():
                    return GLib.SOURCE_REMOVE
                self.chat_streaming = False
                self.chat_response_stream = None
                is_conn = (not was_opened) and (not partial_text) and _is_connection_error_msg(err_msg)
                if assistant_idx < len(self.chat_messages):
                    if partial_text:
                        self.chat_messages[assistant_idx]["content"] = partial_text
                    elif not self.chat_messages[assistant_idx]["content"]:
                        self.chat_messages.pop(assistant_idx)
                if is_conn:
                    self.chat_service_up = False
                    self.chat_owned_service = False
                    self.chat_starting = False
                    self._notify_swaync_sync()
                    if (
                        self.chat_entry is not None
                        and not self.chat_entry.get_text().strip()
                        and self.chat_messages
                        and self.chat_messages[-1].get("role") == "user"
                        and self.chat_messages[-1].get("content") == prompt
                    ):
                        self.chat_messages.pop()
                        self.chat_entry.set_text(prompt)
                        self.chat_entry.set_position(-1)
                if self.visible and self.active_view == "chat":
                    self._render_chat(status_msg=err_msg, is_error=True, scroll_bottom=True)
                    self._focus_chat_entry()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(fail)

        threading.Thread(
            target=stream_ollama_chat,
            kwargs={
                "model": model,
                "messages": req_messages,
                "on_chunk": on_chunk,
                "on_done": on_done,
                "on_error": on_error,
                "cancel_event": cancel_event,
                "on_open": on_open,
                "on_thinking": on_thinking,
            },
            daemon=True,
        ).start()

    def _make_chat_label(self, text, css_class, selectable=False):
        lbl = Gtk.Label(label=text)
        lbl.add_css_class(css_class)
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(CHAT_WRAP_CHARS)
        lbl.set_xalign(0.0)
        if selectable:
            lbl.set_selectable(True)
        return lbl

    def _build_ollama_start_box(self, horizontal=False):
        box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL if horizontal else Gtk.Orientation.VERTICAL,
            spacing=8,
        )
        if horizontal:
            box.add_css_class("hud-chat-input")
        lbl = Gtk.Label(label="Starting Ollama..." if self.chat_starting else "Ollama service is off")
        lbl.add_css_class("hud-sub" if horizontal else "hud-chat-hint")
        lbl.set_xalign(0.0)
        if horizontal:
            lbl.set_hexpand(True)
        box.append(lbl)

        start_btn = Gtk.Button(label="Starting..." if self.chat_starting else "Start Ollama")
        start_btn.add_css_class("hud-submit")
        if not horizontal:
            start_btn.set_halign(Gtk.Align.START)
        start_btn.set_sensitive(not self.chat_starting and not self.busy)
        start_btn.connect("clicked", lambda _b: self._start_ollama_service(interactive=True))
        self.chat_start_btn = start_btn
        box.append(start_btn)
        return box

    def _render_chat(self, status_msg="", is_error=False, scroll_bottom=False):
        if not self.visible or self.active_view != "chat":
            return

        draft = self.chat_entry.get_text() if self.chat_entry is not None else ""
        if scroll_bottom:
            self.chat_follow_bottom = True
            self._chat_saved_scroll = None
        elif not self.chat_follow_bottom and self.chat_scroll is not None:
            old_vadj = self.chat_scroll.get_vadjustment()
            if old_vadj is not None and old_vadj.get_upper() > old_vadj.get_page_size():
                self._chat_saved_scroll = old_vadj.get_value()

        self._clear_card()
        self.card.remove_css_class("wide")
        self.card.add_css_class("chat")
        self.chat_active_label = None
        self.chat_active_role_label = None

        if self.chat_starting and not self.chat_service_up:
            sub = "Starting Ollama..."
        elif not self.chat_service_checked:
            sub = "Checking Ollama..."
        elif not self.chat_service_up:
            sub = "Service off"
        elif not self.chat_models:
            sub = "No models"
        else:
            mode_tag = "Always on" if self.chat_pinned else "Auto-off"
            sub = f"{self.chat_model} · {mode_tag}"

        right_btns = []
        if len(self.chat_models) > 1:
            try:
                idx = self.chat_models.index(self.chat_model)
            except ValueError:
                idx = 0
            next_model = self.chat_models[(idx + 1) % len(self.chat_models)]
            switch_btn = Gtk.Button(label="󰚩 Switch")
            switch_btn.add_css_class("hud-icon-btn")
            switch_btn.add_css_class("compact")
            switch_btn.set_tooltip_text(f"{idx + 1}/{len(self.chat_models)} · Next: {next_model}")
            switch_btn.set_sensitive(not self.chat_streaming)
            switch_btn.connect("clicked", lambda _b: self._cycle_chat_model())
            self.chat_switch_btn = switch_btn
            right_btns.append(switch_btn)

        if self.chat_service_up or self.chat_starting:
            pin_btn = Gtk.Button(label="󰐃 Keep On")
            pin_btn.add_css_class("hud-icon-btn")
            pin_btn.add_css_class("compact")
            if self.chat_pinned:
                pin_btn.add_css_class("active")
            pin_btn.connect("clicked", lambda _b: self._toggle_chat_pin())
            self.chat_pin_btn = pin_btn
            right_btns.append(pin_btn)

        clear_btn = Gtk.Button(label="󰃢")
        clear_btn.add_css_class("hud-icon-btn")
        clear_btn.connect("clicked", lambda _b: self._clear_chat())
        right_btns.append(clear_btn)

        refresh_btn = Gtk.Button(label="󰑐")
        refresh_btn.add_css_class("hud-icon-btn")
        refresh_btn.set_sensitive(not self.chat_streaming and not self.busy)
        refresh_btn.connect("clicked", lambda _b: self._refresh_chat_models())
        self.chat_refresh_btn = refresh_btn
        right_btns.append(refresh_btn)

        self.card.append(self._build_header("ASK OLLAMA", sub, tuple(right_btns)))

        transcript = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        transcript.add_css_class("hud-chat-list")
        show_start_btn = not self.chat_service_up and (
            self.chat_auto_start_denied
            or getattr(self, "_manual_starting", False)
            or (self.chat_service_checked and not self.chat_starting)
        )
        if not self.chat_messages:
            if show_start_btn:
                transcript.append(self._build_ollama_start_box(horizontal=False))
            elif self.chat_starting:
                transcript.append(
                    self._make_chat_label("Starting Ollama · Type a prompt and press Enter", "hud-chat-hint")
                )
            elif self.chat_service_checked and not self.chat_models:
                transcript.append(
                    self._make_chat_label("No models installed (run: ollama pull <model>)", "hud-chat-hint")
                )
            else:
                transcript.append(
                    self._make_chat_label("Ask anything · Enter to send · Esc to close", "hud-chat-hint")
                )
        else:
            last_idx = len(self.chat_messages) - 1
            for idx, msg in enumerate(self.chat_messages):
                if msg["role"] == "user":
                    turn = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    turn.add_css_class("hud-chat-turn")
                    role_lbl = Gtk.Label(label="YOU")
                    role_lbl.add_css_class("hud-chat-role")
                    role_lbl.set_xalign(0.0)
                    turn.append(role_lbl)
                    turn.append(self._make_chat_label(msg["content"], "hud-chat-user", selectable=True))
                    transcript.append(turn)
                else:
                    bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                    bubble.add_css_class("hud-chat-assistant")

                    top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    is_active = self.chat_streaming and idx == last_idx
                    role_text = "Thinking..." if (is_active and not msg["content"]) else (msg.get("model") or "OLLAMA")
                    role_lbl = Gtk.Label(label=role_text)
                    role_lbl.add_css_class("hud-chat-role")
                    role_lbl.set_xalign(0.0)
                    role_lbl.set_hexpand(True)
                    role_lbl.set_ellipsize(3)
                    top_row.append(role_lbl)

                    copy_btn = Gtk.Button(label="󰅌")
                    copy_btn.add_css_class("hud-icon-btn")
                    copy_btn.add_css_class("compact")
                    copy_btn.set_sensitive(bool(msg["content"]))
                    copy_btn.connect("clicked", lambda _b, m=msg: self._copy_chat_text(m["content"]))
                    top_row.append(copy_btn)
                    bubble.append(top_row)

                    body_lbl = self._make_chat_label(msg["content"], "hud-chat-body", selectable=True)
                    bubble.append(body_lbl)

                    if is_active:
                        self.chat_active_label = body_lbl
                        self.chat_active_role_label = role_lbl
                        self.chat_active_copy_btn = copy_btn

                    transcript.append(bubble)

        scroll = self._make_scroll(transcript, max_height=CHAT_SCROLL_HEIGHT)
        scroll.set_propagate_natural_width(False)
        scroll.set_max_content_width(CHAT_SCROLL_WIDTH)
        self.chat_scroll = scroll
        self._attach_chat_scroll(scroll)
        self.card.append(scroll)

        if self.chat_messages and show_start_btn:
            self.card.append(self._build_ollama_start_box(horizontal=True))

        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        input_row.add_css_class("hud-chat-input")

        entry = Gtk.Entry()
        entry.add_css_class("hud-entry")
        entry.set_placeholder_text("Ask Ollama...")
        entry.set_hexpand(True)
        if draft:
            entry.set_text(draft)
            entry.set_position(-1)
        entry.connect("activate", lambda _e: self._send_chat_prompt())
        self.chat_entry = entry
        input_row.append(entry)

        action_btn = Gtk.Button(label="Stop" if self.chat_streaming else "Send")
        action_btn.add_css_class("hud-submit")
        if not self.chat_streaming:
            no_models = self.chat_service_up and not self.chat_models
            action_btn.set_sensitive(not no_models)
        action_btn.connect(
            "clicked",
            lambda _b: self._cancel_chat_stream(preserve_partial=True) if self.chat_streaming else self._send_chat_prompt(),
        )
        self.chat_action_btn = action_btn
        input_row.append(action_btn)

        self.card.append(input_row)
        self._append_status(status_msg, is_error=is_error)

        if self.chat_follow_bottom or self._chat_saved_scroll is not None:
            self._scroll_chat_to_bottom()

    def show_menu(self, view, toggle=True):
        if toggle and self.visible and self.window.get_visible() and self.active_view == view:
            self.hide()
            return
        builder = self.views.get(view)
        if builder is None:
            return

        if self.active_view == "chat" and view != "chat":
            self._leave_chat_view()
        elif self.chat_streaming or self.chat_cancel_event is not None or self.chat_response_stream is not None:
            self._cancel_chat_stream(preserve_partial=True, rerender=False)
        was_visible = self.visible
        self.active_view = view
        self.pw_ssid = None
        self.busy = False
        self.auth_active = False
        self.entered_card = False
        self.chat_entry = None
        self.chat_scroll = None
        self.chat_follow_bottom = True
        self._chat_saved_scroll = None
        self._chat_programmatic_scroll = False
        self._cancel_chat_scroll_idle()
        self.chat_active_label = None
        self.chat_active_role_label = None
        self.chat_active_copy_btn = None
        self.chat_action_btn = None
        self.chat_switch_btn = None
        self.chat_refresh_btn = None
        self.chat_pin_btn = None
        self.chat_start_btn = None
        self.card.remove_css_class("wide")
        self.card.remove_css_class("chat")
        self._waybar_open = self._is_waybar_open()
        self._shift_grace_until = 0.0
        self._cancel_exit_timer()
        self.visible = True
        if self._bind_monitor(get_active_monitor(), unmap_if_changed=was_visible):
            was_visible = False
        self._clear_card()
        builder()
        if not was_visible:
            self._dismiss_swaync()
            self.backdrop.set_visible(True)
            self.backdrop.present()
        Gtk4LayerShell.set_keyboard_mode(self.window, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)
        self.window.set_visible(True)
        self.window.present()

    def _dismiss_swaync(self):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call(
                "org.erikreider.swaync.cc",
                "/org/erikreider/swaync/cc",
                "org.erikreider.swaync.cc",
                "SetVisibility",
                GLib.Variant("(b)", (False,)),
                None,
                Gio.DBusCallFlags.NO_AUTO_START,
                500,
                None,
                None,
            )
        except GLib.Error:
            pass

    def hide(self):
        if self.active_view == "chat" or self._ollama_desired_active:
            self._leave_chat_view()
        elif self.chat_streaming or self.chat_cancel_event is not None or self.chat_response_stream is not None:
            self._cancel_chat_stream(preserve_partial=True, rerender=False)
        self._cancel_exit_timer()
        for tid in self._slider_timers.values():
            GLib.source_remove(tid)
        self._slider_timers.clear()
        self.visible = False
        self.active_view = None
        self.pw_ssid = None
        self.busy = False
        self.auth_active = False
        self.entered_card = False
        self.chat_entry = None
        self.chat_scroll = None
        self.chat_follow_bottom = True
        self._chat_saved_scroll = None
        self._chat_programmatic_scroll = False
        self._cancel_chat_scroll_idle()
        self.chat_active_label = None
        self.chat_active_role_label = None
        self.chat_active_copy_btn = None
        self.chat_action_btn = None
        self.chat_switch_btn = None
        self.chat_refresh_btn = None
        self.chat_pin_btn = None
        self.chat_start_btn = None
        self.window.set_visible(False)
        self.backdrop.set_visible(False)


def _try_send(payload):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            sock.connect(SOCK_PATH)
            sock.sendall(payload)
            return True
    except OSError:
        return False


def send_menu_command(view):
    payload = (json.dumps({"menu": view}) + "\n").encode("utf-8")
    if _try_send(payload):
        return
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--daemon"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(40):
        time.sleep(0.05)
        if _try_send(payload):
            return


def send_hide_command():
    _try_send((json.dumps({"action": "hide"}) + "\n").encode("utf-8"))


def _ensure_gtk():
    global Gio, Gdk, GLib, Gtk, Gtk4LayerShell, Pango
    global acquire_lock, get_active_monitor, load_css, select_monitor, start_json_socket
    if "Gtk" in globals():
        return
    import layer_common
    from gi.repository import Gio as _Gio, Pango as _Pango

    Gio = _Gio
    Pango = _Pango
    Gdk = layer_common.Gdk
    GLib = layer_common.GLib
    Gtk = layer_common.Gtk
    Gtk4LayerShell = layer_common.Gtk4LayerShell
    acquire_lock = layer_common.acquire_lock
    get_active_monitor = layer_common.get_active_monitor
    load_css = layer_common.load_css
    select_monitor = layer_common.select_monitor
    start_json_socket = layer_common.start_json_socket


def run_daemon():
    _ensure_gtk()
    _lock = acquire_lock(LOCK_PATH)
    os.environ.setdefault("GDK_BACKEND", "wayland")

    app = Gtk.Application(application_id="dev.local.HudMenu")
    holder = {}

    def on_activate(gtk_app):
        if "hud" not in holder:
            hud = HudMenu(gtk_app)
            holder["hud"] = hud
            start_json_socket(
                SOCK_PATH,
                lambda p: hud.hide() if p.get("action") == "hide" else hud.show_menu(p.get("menu"), toggle=True),
            )

    app.connect("activate", on_activate)
    app.hold()
    app.run(None)


def main():
    parser = argparse.ArgumentParser(description="Hyprland monochrome HUD menu daemon")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--daemon", action="store_true", help="Run the persistent HUD daemon")
    group.add_argument("--show", choices=VALID_VIEWS, help="Show a specific HUD view")
    group.add_argument("--hide", action="store_true", help="Hide the HUD if open")
    args = parser.parse_args()

    if args.show:
        send_menu_command(args.show)
    elif args.hide:
        send_hide_command()
    else:
        run_daemon()


if __name__ == "__main__":
    main()
