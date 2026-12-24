#!/usr/bin/env bash

ACTION="$1"
SOCK="/tmp/hypr-hw-osd-$(id -u).sock"

case "$ACTION" in
    up)
        brightnessctl -e4 -n2 set 5%+ >/dev/null
        ;;
    down)
        brightnessctl -e4 -n2 set 5%- >/dev/null
        ;;
esac

INFO=$(brightnessctl -m info)
PERCENT=${INFO#*,*,*,}
PERCENT=${PERCENT%%%*}

if [ "$PERCENT" -ge 70 ]; then
    ICON="󰃠"
elif [ "$PERCENT" -ge 35 ]; then
    ICON="󰃟"
else
    ICON="󰃞"
fi

[ -S "$SOCK" ] && printf '{"icon":"%s","label":"%s%%","value":%s,"muted":false}\n' "$ICON" "$PERCENT" "$PERCENT" | socat -u - UNIX-CONNECT:"$SOCK" 2>/dev/null || true
