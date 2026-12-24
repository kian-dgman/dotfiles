#!/bin/bash

# Configuration files
SESSION_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/hypr"
SESSION_FILE="$SESSION_DIR/session_state.json"
HASH_FILE="$SESSION_DIR/last_clients_hash"

mkdir -p "$SESSION_DIR"

# Check if jq is installed
if ! command -v jq &> /dev/null; then
    echo "Error: jq is required for session saving. Please install it using 'sudo pacman -S jq'"
    exit 1
fi

# Get all clients in JSON format
clients=$(hyprctl clients -j) || exit 1

# Skip .desktop scans and file writes if window layout hasn't changed
clients_hash=$(printf '%s' "$clients" | jq -c '[.[] | {c: .class, t: .title, wi: .workspace.id, wn: .workspace.name}]' | sha256sum | awk '{print $1}')
if [ -f "$SESSION_FILE" ] && [ -f "$HASH_FILE" ] && [ "$(cat "$HASH_FILE")" = "$clients_hash" ]; then
    exit 0
fi

# Prepare JSON lists
firefox_windows="[]"
other_windows="[]"
declare -A cmd_cache

# Helper function to get execution command from desktop file
get_cmd_for_class() {
    local class="$1"
    if [ -n "${cmd_cache[$class]+set}" ]; then
        echo "${cmd_cache[$class]}"
        return
    fi

    local class_lower
    class_lower=$(echo "$class" | tr '[:upper:]' '[:lower:]')
    local result=""

    # Common manual overrides to skip desktop search for performance
    case "$class_lower" in
        "kitty") result="kitty" ;;
        "thunar") result="thunar" ;;
        "firefox") result="firefox" ;;
        "spotify") result="spotify" ;;
        "discord") result="discord" ;;
        "steam") result="steam" ;;
    esac

    if [ -z "$result" ]; then
        local desktop_file
        desktop_file=$(grep -rl "StartupWMClass=$class" /usr/share/applications/ ~/.local/share/applications/ 2>/dev/null | head -n 1)

        if [ -z "$desktop_file" ]; then
            desktop_file=$(grep -rl "StartupWMClass=$class_lower" /usr/share/applications/ ~/.local/share/applications/ 2>/dev/null | head -n 1)
        fi

        if [ -z "$desktop_file" ]; then
            desktop_file=$(find /usr/share/applications/ ~/.local/share/applications/ -iname "*${class_lower}*.desktop" 2>/dev/null | head -n 1)
        fi

        if [ -n "$desktop_file" ]; then
            local exec_line
            exec_line=$(grep -m 1 "^Exec=" "$desktop_file" | cut -d'=' -f2-)
            # Strip trailing %u, %U, %f, %F, and quotes
            result=$(echo "$exec_line" | sed 's/ %[uUfF]//g' | sed 's/"//g')
        else
            result="$class_lower"
        fi
    fi

    cmd_cache[$class]="$result"
    echo "$result"
}

# Parse clients
while read -r client; do
    [ -z "$client" ] && continue

    class=$(echo "$client" | jq -r '.class')
    title=$(echo "$client" | jq -r '.title')
    workspace_id=$(echo "$client" | jq -r '.workspace.id')
    workspace_name=$(echo "$client" | jq -r '.workspace.name')

    # Ignore empty classes or workspace id of 0 (invalid)
    if [ -z "$class" ] || [ "$workspace_id" -eq 0 ]; then
        continue
    fi

    # Determine the workspace target: special workspaces have negative IDs
    # Use their name (e.g. "special:magic") so restore places them correctly
    if [ "$workspace_id" -lt 0 ]; then
        ws_target="$workspace_name"
        is_special="true"
    else
        ws_target="$workspace_id"
        is_special="false"
    fi

    if [ "$class" = "firefox" ]; then
        # Save title, workspace, and whether it's a special workspace
        firefox_windows=$(echo "$firefox_windows" | jq \
            --arg title "$title" \
            --arg ws "$ws_target" \
            --arg special "$is_special" \
            '. + [{"title": $title, "workspace": $ws, "special": ($special == "true")}]')
    else
        # Find launch command for other windows
        cmd=$(get_cmd_for_class "$class")
        other_windows=$(echo "$other_windows" | jq \
            --arg cmd "$cmd" \
            --arg ws "$ws_target" \
            --arg special "$is_special" \
            '. + [{"cmd": $cmd, "workspace": $ws, "special": ($special == "true")}]')
    fi
done < <(echo "$clients" | jq -c '.[]')

# Save to state file and record hash
jq -n \
  --argjson ff "$firefox_windows" \
  --argjson other "$other_windows" \
  '{firefox: $ff, other: $other}' > "$SESSION_FILE" && printf '%s\n' "$clients_hash" > "$HASH_FILE"
