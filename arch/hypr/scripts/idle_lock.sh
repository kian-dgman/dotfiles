#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID}}"
mkdir -p -m 700 "$RUNTIME_DIR" 2>/dev/null || true
IDLE_FLAG="${RUNTIME_DIR}/hypr-idle-lock-${UID}.flag"

case "${1:-}" in
    --idle-lock)
        touch "$IDLE_FLAG"
        exec loginctl lock-session
        ;;
    --lock)
        grace=0
        if [ -f "$IDLE_FLAG" ]; then
            now=$(date +%s)
            mtime=$(stat -c %Y "$IDLE_FLAG" 2>/dev/null || echo 0)
            rm -f "$IDLE_FLAG"
            [ $((now - mtime)) -le 5 ] && grace=3
        fi
        pidof hyprlock >/dev/null 2>&1 && exit 0
        "$SCRIPT_DIR/hud_menu.py" --hide >/dev/null 2>&1 || true
        pkill -INT -x rofi >/dev/null 2>&1 || true
        swaync-client -cp -sw >/dev/null 2>&1 || true
        "$SCRIPT_DIR/lock_status.py" art >/dev/null 2>&1 || true
        exec hyprlock --immediate-render --grace "$grace"
        ;;
    --before-sleep)
        rm -f "$IDLE_FLAG"
        "$SCRIPT_DIR/monitor_switch.py" --before-sleep || true
        loginctl lock-session || true
        for _ in $(seq 1 30); do
            pidof hyprlock >/dev/null 2>&1 && { sleep 0.15; break; }
            sleep 0.05
        done
        ;;
    --sleep-if-idle)
        if grep -qx 1 /sys/class/power_supply/ADP*/online 2>/dev/null; then
            playerctl -a status 2>/dev/null | grep -q "Playing" && exit 0
        fi
        exec systemctl suspend-then-hibernate
        ;;
    *)
        echo "Usage: $(basename "$0") <--idle-lock|--lock|--before-sleep|--sleep-if-idle>" >&2
        exit 1
        ;;
esac
