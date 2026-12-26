#!/usr/bin/env bash

ACTION="$1"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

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

"$SCRIPT_DIR/osd_send.sh" "{\"icon\":\"$ICON\",\"label\":\"${PERCENT}%\",\"value\":$PERCENT,\"muted\":false}"
