#!/usr/bin/env bash

ACTION="$1"
STEP="2%"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

case "$ACTION" in
    up)
        wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ "$STEP"+
        ;;
    down)
        wpctl set-volume @DEFAULT_AUDIO_SINK@ "$STEP"-
        ;;
    mute)
        wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle
        ;;
    mic-mute)
        wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle
        ;;
esac

send_osd() {
    "$SCRIPT_DIR/osd_send.sh" "$1"
}

if [ "$ACTION" = "mic-mute" ]; then
    MIC_INFO=$(wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>/dev/null) || exit 0
    if [[ "$MIC_INFO" == *"[MUTED]"* ]]; then
        send_osd '{"icon":"󰍭","label":"MIC MUTED","muted":true}'
    else
        send_osd '{"icon":"󰍬","label":"MIC ON","muted":false}'
    fi
else
    VOL_INFO=$(wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>/dev/null) || exit 0
    VOL_NUM=$(awk '{print $2}' <<< "$VOL_INFO")
    [ -z "$VOL_NUM" ] && exit 0
    PERCENT=$(awk "BEGIN { printf \"%.0f\", $VOL_NUM * 100 }")

    if [[ "$VOL_INFO" == *"[MUTED]"* ]]; then
        send_osd "{\"icon\":\"󰖁\",\"label\":\"MUTED\",\"value\":$PERCENT,\"muted\":true}"
    else
        if [ "$PERCENT" -ge 65 ]; then
            ICON="󰕾"
        elif [ "$PERCENT" -ge 30 ]; then
            ICON="󰖀"
        elif [ "$PERCENT" -gt 0 ]; then
            ICON="󰕿"
        else
            ICON="󰖁"
        fi
        send_osd "{\"icon\":\"$ICON\",\"label\":\"${PERCENT}%\",\"value\":$PERCENT,\"muted\":false}"
    fi
fi
