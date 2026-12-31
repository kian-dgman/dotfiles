#!/usr/bin/env bash

CAFFEINE_PID_FILE="${XDG_RUNTIME_DIR:-/tmp}/hypr-caffeine-${UID}.pid"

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
    local active idx css_file css tmp
    css_file="$HOME/.config/swaync/profile-active.css"
    active=$(powerprofilesctl get 2>/dev/null || true)
    case "$active" in
        power-saver) idx=1 ;;
        balanced) idx=2 ;;
        performance) idx=3 ;;
        *) idx=0 ;;
    esac
    if [ "$idx" -gt 0 ]; then
        css=".widget-buttons-grid.profile flowbox > flowboxchild:nth-child(${idx}) > button, .widget-buttons-grid.profile flowbox > flowboxchild:nth-child(${idx}) > button:hover { background: var(--accent-solid); color: var(--accent-ink); border-color: var(--accent-solid); }"
    else
        css="/* no active power profile */"
    fi
    if [ ! -f "$css_file" ] || [ "$(cat "$css_file" 2>/dev/null)" != "$css" ]; then
        mkdir -p "$(dirname "$css_file")"
        tmp=$(mktemp "$(dirname "$css_file")/.profile-active.XXXXXX")
        printf '%s\n' "$css" > "$tmp"
        mv -f "$tmp" "$css_file"
        busctl --user call org.erikreider.swaync.cc /org/erikreider/swaync/cc org.erikreider.swaync.cc ReloadCss >/dev/null 2>&1 || swaync-client -rs >/dev/null 2>&1 || true
    fi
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
    ollama-status)
        systemctl is-active --quiet ollama.service && echo true || echo false
        ;;
    ollama-toggle)
        if [ "$SWAYNC_TOGGLE_STATE" = "true" ]; then
            if err=$(systemctl start ollama.service 2>&1); then
                notify-send -u low -t 2000 "Ollama" "Service started"
            else
                notify-send -u critical -t 4000 "Ollama Start Failed" "${err:-Check polkit permissions}"
            fi
        else
            if err=$(systemctl stop ollama.service 2>&1); then
                notify-send -u low -t 2000 "Ollama" "Service stopped"
            else
                notify-send -u critical -t 4000 "Ollama Stop Failed" "${err:-Check polkit permissions}"
            fi
        fi
        ;;
esac
