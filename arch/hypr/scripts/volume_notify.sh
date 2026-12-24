#!/usr/bin/env bash

ACTION="$1"
STEP="2%"
SOCK="/tmp/hypr-hw-osd-$(id -u).sock"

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
    local payload="$1"
    [ -S "$SOCK" ] && printf '%s\n' "$payload" | socat -u - UNIX-CONNECT:"$SOCK" 2>/dev/null || true
}

if [ "$ACTION" = "mic-mute" ]; then
    MIC_INFO=$(wpctl get-volume @DEFAULT_AUDIO_SOURCE@)
    if [[ "$MIC_INFO" == *"[MUTED]"* ]]; then
        send_osd '{"icon":"󰍭","label":"MIC MUTED","muted":true}'
    else
        send_osd '{"icon":"󰍬","label":"MIC ON","muted":false}'
    fi
else
    VOL_INFO=$(wpctl get-volume @DEFAULT_AUDIO_SINK@)
    VOL_NUM=$(awk '{print $2}' <<< "$VOL_INFO")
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
