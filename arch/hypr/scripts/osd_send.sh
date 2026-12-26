#!/usr/bin/env bash

PAYLOAD="$1"
SOCK="/tmp/hypr-hw-osd-$(id -u).sock"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [ -S "$SOCK" ]; then
    printf '%s\n' "$PAYLOAD" | socat -u - UNIX-CONNECT:"$SOCK" 2>/dev/null || true
    exit 0
fi

# Start osd_notify.py if not up yet; flock in osd_notify.py deduplicates concurrent starts.
"$SCRIPT_DIR/osd_notify.py" >/dev/null 2>&1 &
(
    for _ in $(seq 1 40); do
        if [ -S "$SOCK" ]; then
            printf '%s\n' "$PAYLOAD" | socat -u - UNIX-CONNECT:"$SOCK" 2>/dev/null || true
            exit 0
        fi
        sleep 0.05
    done
) >/dev/null 2>&1 &
