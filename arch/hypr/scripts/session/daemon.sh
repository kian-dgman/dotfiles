#!/bin/bash
# Periodically save the Hyprland session state.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SAVE_SCRIPT="$SCRIPT_DIR/save.sh"

sleep 5
while pgrep -f "scripts/session/restore\.sh" >/dev/null 2>&1; do
    sleep 1
done

while true; do
    if [ -f "$SAVE_SCRIPT" ]; then
        bash "$SAVE_SCRIPT"
    fi
    sleep 10
done
