#!/usr/bin/env bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MONITOR_SWITCH="$SCRIPT_DIR/monitor_switch.py"
CAFFEINE_PID_FILE="${XDG_RUNTIME_DIR:-/tmp}/hypr-caffeine-${UID}.pid"
CSS_LOCK_FILE="${XDG_RUNTIME_DIR:-/tmp}/hypr-swaync-css-${UID}.lock"

caffeine_pid() {
    local pid
    [ -r "$CAFFEINE_PID_FILE" ] || return 1
    pid=$(cat "$CAFFEINE_PID_FILE" 2>/dev/null || true)
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    grep -qa "systemd-inhibit" "/proc/$pid/cmdline" 2>/dev/null || return 1
    printf '%s\n' "$pid"
}

wait_swaync_closed() {
    swaync-client -cp -sw >/dev/null 2>&1 || true
    local i
    for ((i = 0; i < 25; i++)); do
        if ! hyprctl layers 2>/dev/null | grep -q "swaync-control-center"; then
            break
        fi
        sleep 0.02
    done
}

sync_profile_css() {
    local css_file cfg_file active_profile status_json ollama_active css tmp
    css_file="$HOME/.config/swaync/profile-active.css"
    cfg_file="$HOME/.config/swaync/config.json"
    [ -f "$cfg_file" ] || cfg_file="$SCRIPT_DIR/../../swaync/config.json"
    (
        flock -x 9
        active_profile=$(powerprofilesctl get 2>/dev/null || true)
        status_json=$(python3 "$MONITOR_SWITCH" --status 2>/dev/null || true)
        systemctl is-active --quiet ollama.service 2>/dev/null && ollama_active=1 || ollama_active=0
        css=$(python3 - "$cfg_file" "$active_profile" "$status_json" "$ollama_active" <<'PY'
import json
import os
import sys

cfg_path, profile, raw_status, ollama_flag = sys.argv[1:5]
profile = profile.strip()
ollama_active = ollama_flag.strip() == "1"


def load_widget_actions(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r") as f:
            data = json.load(f)
        return data.get("widget-config") or {}
    except Exception:
        return {}


def active_rule(selector, hover_bg="var(--accent-solid)"):
    if hover_bg == "var(--accent-solid)":
        return (
            f"{selector}, {selector}:hover "
            "{ background: var(--accent-solid); color: var(--accent-ink); border-color: var(--accent-solid); }"
        )
    return (
        f"{selector} {{ background: var(--accent-solid); color: var(--accent-ink); border-color: var(--accent-solid); }}\n"
        f"{selector}:hover {{ background: {hover_bg}; color: var(--accent-ink); border-color: var(--accent-solid); }}"
    )


def find_command_token_indices(actions, cmd_prefix):
    indices = {}
    for idx, act in enumerate(actions or (), start=1):
        cmd = str((act or {}).get("command", ""))
        if cmd_prefix in cmd:
            token = cmd.split(cmd_prefix, 1)[1].strip().split()[0]
            if token:
                indices[token] = idx
    return indices


wcfg = load_widget_actions(cfg_path)
grid_actions = (wcfg.get("buttons-grid") or {}).get("actions") or []
display_actions = (wcfg.get("buttons-grid#display") or {}).get("actions") or []
profile_actions = (wcfg.get("buttons-grid#profile") or {}).get("actions") or []

profile_map = find_command_token_indices(profile_actions, "set-profile ")
display_map = find_command_token_indices(display_actions, "set-display ")
ollama_idx = next(
    (idx for idx, act in enumerate(grid_actions, start=1) if "--show chat" in str((act or {}).get("command", ""))),
    0,
)

rules = []
p_idx = profile_map.get(profile, 0)
if p_idx:
    rules.append(active_rule(f".widget-buttons-grid.profile flowbox > flowboxchild:nth-child({p_idx}) > button"))

if ollama_active and ollama_idx:
    rules.append(
        active_rule(
            f".widget-buttons-grid:not(.profile):not(.display) flowbox > flowboxchild:nth-child({ollama_idx}) > button",
            hover_bg="#e0e0e0",
        )
    )

if raw_status.strip():
    try:
        st = json.loads(raw_status)
    except ValueError:
        st = {}
    mode = st.get("mode", "")
    avail = set(st.get("available_modes") or [])
    for name, idx in display_map.items():
        sel = f".widget-buttons-grid.display flowbox > flowboxchild:nth-child({idx}) > button"
        if name == mode:
            rules.append(active_rule(sel))
        elif avail and name not in avail:
            rules.append(
                f"{sel}, {sel}:hover "
                "{ opacity: 0.35; background: transparent; border-color: transparent; color: var(--text-muted); }"
            )

print("\n".join(rules) if rules else "/* no active profile or display mode */")
PY
        )
        if [ ! -f "$css_file" ] || [ "$(cat "$css_file" 2>/dev/null)" != "$css" ]; then
            mkdir -p "$(dirname "$css_file")"
            tmp=$(mktemp "$(dirname "$css_file")/.profile-active.XXXXXX")
            printf '%s\n' "$css" > "$tmp"
            mv -f "$tmp" "$css_file"
            busctl --user call org.erikreider.swaync.cc /org/erikreider/swaync/cc org.erikreider.swaync.cc ReloadCss >/dev/null 2>&1 || swaync-client -rs >/dev/null 2>&1 || true
        fi
    ) 9>"$CSS_LOCK_FILE"
}

set_display_mode() {
    local mode="$1"
    local status_json reason err
    case "$mode" in
        external|extend|mirror|laptop) ;;
        *)
            notify-send -u low -t 2500 "Display" "Invalid display mode: ${mode:-none}"
            return 0
            ;;
    esac

    status_json=$(python3 "$MONITOR_SWITCH" --status 2>/dev/null || true)
    if [ -n "$status_json" ]; then
        reason=$(python3 - "$mode" "$status_json" <<'PY'
import json
import sys

mode = sys.argv[1]
try:
    st = json.loads(sys.argv[2])
except ValueError:
    sys.exit(0)

avail = st.get("available_modes") or []
if avail and mode not in avail:
    if st.get("lid_closed") and mode in ("extend", "mirror", "laptop"):
        print("Open laptop lid to use internal display")
    else:
        print("No external monitor connected")
PY
        )
        if [ -n "$reason" ]; then
            notify-send -u low -t 2500 "Display" "$reason"
            sync_profile_css
            return 0
        fi
    fi

    if ! err=$(python3 "$MONITOR_SWITCH" --mode "$mode" 2>&1); then
        notify-send -u low -t 2500 "Display" "${err:-Unable to set display mode $mode}"
    fi
    sync_profile_css
}

take_screenshot() {
    local edit="$1"
    local geom out
    geom=$(slurp -d) || return 0
    [ -z "$geom" ] && return 0
    mkdir -p "$HOME/Pictures/Screenshots"
    out="$HOME/Pictures/Screenshots/shot-$(date +%Y-%m-%d_%H-%M-%S).png"
    if [ "$edit" = "1" ] && command -v satty >/dev/null; then
        grim -g "$geom" -t ppm - | satty --filename - --output-filename "$out" --copy-command wl-copy
    else
        grim -g "$geom" "$out" && wl-copy < "$out" && notify-send -u low -t 2500 -i "$out" "Screenshot Saved" "$out"
    fi
}

case "$1" in
    wifi-status)
        nmcli radio wifi | grep -q enabled && echo true || echo false
        ;;
    wifi-toggle)
        [ "$SWAYNC_TOGGLE_STATE" = "true" ] && nmcli radio wifi on || nmcli radio wifi off
        ;;
    bt-status)
        bluetoothctl show | grep -q "Powered: yes" && echo true || echo false
        ;;
    bt-toggle)
        [ "$SWAYNC_TOGGLE_STATE" = "true" ] && bluetoothctl power on || bluetoothctl power off
        ;;
    mic-status)
        LC_ALL=C pactl get-source-mute @DEFAULT_SOURCE@ 2>/dev/null | grep -q "no" && echo true || echo false
        ;;
    mic-toggle)
        [ "$SWAYNC_TOGGLE_STATE" = "true" ] && pactl set-source-mute @DEFAULT_SOURCE@ 0 || pactl set-source-mute @DEFAULT_SOURCE@ 1
        ;;
    caffeine-status)
        caffeine_pid >/dev/null && echo true || echo false
        ;;
    caffeine-toggle)
        if [ "$SWAYNC_TOGGLE_STATE" = "true" ]; then
            if ! caffeine_pid >/dev/null; then
                nohup systemd-inhibit --what=idle --who=caffeine --why="Awake mode" --mode=block sleep infinity </dev/null >/dev/null 2>&1 &
                printf '%s\n' "$!" > "$CAFFEINE_PID_FILE"
            fi
        else
            if pid=$(caffeine_pid); then
                pkill -P "$pid" 2>/dev/null || true
                kill "$pid" 2>/dev/null || true
            fi
            rm -f "$CAFFEINE_PID_FILE"
        fi
        ;;
    sync-profile)
        sync_profile_css
        ;;
    set-display)
        set_display_mode "$2"
        ;;
    set-profile)
        if ! err=$(powerprofilesctl set "$2" 2>&1); then
            notify-send -u critical -t 3000 "Power Profile Failed" "${err:-Unable to set $2}"
        fi
        sync_profile_css
        ;;
    profile-cycle)
        cur=$(powerprofilesctl get 2>/dev/null)
        case "$cur" in
            power-saver) next="balanced" ;;
            balanced) next="performance" ;;
            *) next="power-saver" ;;
        esac
        if err=$(powerprofilesctl set "$next" 2>&1); then
            notify-send -u low -t 1500 "Power Profile" "$next"
        else
            notify-send -u critical -t 3000 "Power Profile Failed" "${err:-Unable to set $next}"
        fi
        sync_profile_css
        ;;
    screenshot)
        take_screenshot 0
        ;;
    screenshot-edit)
        take_screenshot 1
        ;;
    screenshot-cc)
        wait_swaync_closed
        take_screenshot 1
        ;;
    rec-status)
        pgrep -x wf-recorder >/dev/null && echo true || echo false
        ;;
    rec-toggle)
        if pgrep -x wf-recorder >/dev/null; then
            pkill -INT -x wf-recorder
            notify-send -u low -t 2500 "Recording Saved" "$HOME/Videos/Recordings"
            exit 0
        fi
        if ! command -v wf-recorder >/dev/null; then
            notify-send -u critical -t 4000 "Screen Record" "Install wf-recorder: sudo pacman -S wf-recorder"
            exit 1
        fi
        if [ "$2" = "--cc" ]; then
            wait_swaync_closed
        fi
        geom=$(slurp -d) || exit 0
        [ -z "$geom" ] && exit 0
        mkdir -p "$HOME/Videos/Recordings"
        out="$HOME/Videos/Recordings/rec-$(date +%Y-%m-%d_%H-%M-%S).mp4"
        setsid -f wf-recorder -g "$geom" -f "$out" </dev/null >/dev/null 2>&1
        notify-send -u low -t 2500 "Recording Started" "$out"
        ;;
    clipboard)
        wait_swaync_closed
        pkill -INT -x rofi >/dev/null 2>&1 || true
        if ! command -v cliphist >/dev/null; then
            notify-send -u critical -t 4000 "Clipboard History" "Install cliphist: sudo pacman -S cliphist"
            exit 1
        fi
        sel=$(cliphist list | rofi -dmenu -p "CLIP")
        [ -n "$sel" ] && printf '%s\n' "$sel" | cliphist decode | wl-copy
        ;;
esac
