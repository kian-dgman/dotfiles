#!/bin/bash

SESSION_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/hypr"
SESSION_FILE="$SESSION_DIR/session_state.json"

if [ ! -f "$SESSION_FILE" ]; then
  echo "No saved session state found at $SESSION_FILE"
  exit 0
fi

if ! command -v jq &>/dev/null; then
  echo "Error: jq is required to restore sessions. Please install it using 'sudo pacman -S jq'"
  exit 1
fi

# Escape a string for inclusion inside double-quoted Lua string literals
escape_lua_str() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  printf '%s' "$s"
}

# Helper function to run direct Lua dispatch commands via hyprctl
run_lua_dispatch() {
  local lua_expr="$1"
  hyprctl dispatch "$lua_expr"
}

# Move a window to a target workspace without following focus
move_window_to_workspace() {
  local addr="$1"
  local target_ws="$2"
  local ws_lua

  if [[ "$target_ws" =~ ^[0-9]+$ ]]; then
    ws_lua="$target_ws"
  else
    ws_lua="\"$(escape_lua_str "$target_ws")\""
  fi

  local escaped_addr
  escaped_addr=$(escape_lua_str "address:$addr")
  run_lua_dispatch "hl.dsp.window.move({ workspace = $ws_lua, follow = false, window = \"$escaped_addr\" })"
}

# Strip trailing Firefox suffix (normal or Private Browsing) with any dash variety (-, –, —)
clean_firefox_title() {
  printf '%s' "$1" | sed -E 's/[[:space:]]*[-—–]?[[:space:]]*Mozilla Firefox([[:space:]]*\(?Private Browsing\)?)?$//'
}

# Keep track of window addresses we have already moved in this restore run
declare -A processed_addresses

# 1. Launch other applications on their respective workspaces
# Read list of other apps into an array to run in the main shell
mapfile -t apps < <(jq -c '.other[]' "$SESSION_FILE" 2>/dev/null)
for app in "${apps[@]}"; do
  [ -z "$app" ] && continue
  cmd=$(jq -r '.cmd // empty' <<< "$app")
  ws=$(jq -r '.workspace // empty' <<< "$app")

  if [ -n "$cmd" ] && [ -n "$ws" ]; then
    echo "Launching: $cmd on workspace $ws"
    escaped_cmd=$(escape_lua_str "$cmd")
    escaped_ws=$(escape_lua_str "$ws silent")
    run_lua_dispatch "hl.dsp.exec_cmd(\"$escaped_cmd\", { workspace = \"$escaped_ws\" })"
  fi
done

# 2. Handle Firefox windows
mapfile -t saved_firefoxes < <(jq -c '.firefox[]' "$SESSION_FILE" 2>/dev/null)
firefox_count="${#saved_firefoxes[@]}"

if [ "$firefox_count" -gt 0 ]; then
  echo "Restoring $firefox_count Firefox windows..."

  saved_titles=()
  saved_clean_titles=()
  saved_workspaces=()
  saved_used=()

  for idx in "${!saved_firefoxes[@]}"; do
    saved_ff="${saved_firefoxes[$idx]}"
    s_title=$(jq -r '.title // empty' <<< "$saved_ff")
    s_ws=$(jq -r '.workspace // empty' <<< "$saved_ff")
    saved_titles[$idx]="$s_title"
    saved_clean_titles[$idx]=$(clean_firefox_title "$s_title")
    saved_workspaces[$idx]="$s_ws"
    saved_used[$idx]=0
  done

  # Launch Firefox if not running
  if ! pgrep -x firefox >/dev/null; then
    firefox &
  fi

  assign_match() {
    local addr="$1"
    local title="$2"
    local curr_ws="$3"
    local saved_idx="$4"
    local match_kind="$5"

    local target_ws="${saved_workspaces[$saved_idx]}"
    echo "Match ($match_kind): '$title' -> workspace $target_ws"
    if [ -n "$target_ws" ] && [ "$curr_ws" != "$target_ws" ]; then
      move_window_to_workspace "$addr" "$target_ws"
    fi
    saved_used[$saved_idx]=1
    processed_addresses[$addr]="true"
  }

  settle_ticks=0

  # Poll for up to 30 seconds (60 loops, 0.5s sleep) to let Firefox restore windows and load titles
  for i in {1..60}; do
    # If we have processed all saved Firefox windows, we can exit early!
    if [ "${#processed_addresses[@]}" -ge "$firefox_count" ]; then
      echo "All saved Firefox windows successfully restored and positioned."
      break
    fi

    sleep 0.5

    clients_json=$(hyprctl clients -j 2>/dev/null) || continue
    mapfile -t current_clients < <(jq -c '.[] | select(.class == "firefox")' <<< "$clients_json" 2>/dev/null)

    ready_addrs=()
    ready_titles=()
    ready_clean_titles=()
    ready_curr_ws=()
    total_ff_clients="${#current_clients[@]}"

    for client in "${current_clients[@]}"; do
      [ -z "$client" ] && continue

      addr=$(jq -r '.address // empty' <<< "$client")
      title=$(jq -r '.title // empty' <<< "$client")
      ws_id=$(jq -r '.workspace.id // 0' <<< "$client")
      ws_name=$(jq -r '.workspace.name // empty' <<< "$client")

      [ -z "$addr" ] && continue
      if [ "${processed_addresses[$addr]}" = "true" ]; then
        continue
      fi

      if [[ "$ws_id" =~ ^-?[0-9]+$ ]] && [ "$ws_id" -lt 0 ] && [ -n "$ws_name" ]; then
        curr_ws="$ws_name"
      else
        curr_ws="$ws_id"
      fi

      clean_curr=$(clean_firefox_title "$title")
      # Skip generic placeholder titles until the actual page title loads
      if [ -z "$title" ] || [ "$title" = "firefox" ] || [ -z "$clean_curr" ]; then
        continue
      fi

      ready_addrs+=("$addr")
      ready_titles+=("$title")
      ready_clean_titles+=("$clean_curr")
      ready_curr_ws+=("$curr_ws")
    done

    matched_this_tick=0

    # Pass 1: Exact title match against unused saved entries
    for r_idx in "${!ready_addrs[@]}"; do
      addr="${ready_addrs[$r_idx]}"
      [ "${processed_addresses[$addr]}" = "true" ] && continue
      clean_curr="${ready_clean_titles[$r_idx]}"
      curr_ws="${ready_curr_ws[$r_idx]}"

      best_idx=-1
      for s_idx in "${!saved_firefoxes[@]}"; do
        [ "${saved_used[$s_idx]}" -eq 1 ] && continue
        if [ "$clean_curr" = "${saved_clean_titles[$s_idx]}" ]; then
          if [ "$best_idx" -lt 0 ]; then
            best_idx="$s_idx"
          fi
          # Prefer keeping a window already on its saved workspace when identical titles exist
          if [ "${saved_workspaces[$s_idx]}" = "$curr_ws" ]; then
            best_idx="$s_idx"
            break
          fi
        fi
      done

      if [ "$best_idx" -ge 0 ]; then
        assign_match "$addr" "${ready_titles[$r_idx]}" "$curr_ws" "$best_idx" "exact"
        matched_this_tick=1
      fi
    done

    remaining_saved=$((firefox_count - ${#processed_addresses[@]}))
    if [ "$total_ff_clients" -ge "$firefox_count" ] && [ "${#ready_addrs[@]}" -ge "$remaining_saved" ]; then
      ready_all=1
    else
      ready_all=0
    fi

    # Wait until all expected windows have appeared (or 3s elapsed) before fuzzy/fallback matching
    if [ "$ready_all" -eq 1 ] || [ "$i" -ge 6 ]; then
      # Pass 2: Substring match against unused saved entries (preferring longest match)
      for r_idx in "${!ready_addrs[@]}"; do
        addr="${ready_addrs[$r_idx]}"
        [ "${processed_addresses[$addr]}" = "true" ] && continue
        clean_curr="${ready_clean_titles[$r_idx]}"
        curr_ws="${ready_curr_ws[$r_idx]}"

        best_idx=-1
        best_len=0
        for s_idx in "${!saved_firefoxes[@]}"; do
          [ "${saved_used[$s_idx]}" -eq 1 ] && continue
          clean_saved="${saved_clean_titles[$s_idx]}"
          [ -z "$clean_saved" ] && continue

          if [[ "$clean_curr" == *"$clean_saved"* || "$clean_saved" == *"$clean_curr"* ]]; then
            match_len="${#clean_saved}"
            if [ "$match_len" -gt "$best_len" ] || { [ "$match_len" -eq "$best_len" ] && [ "${saved_workspaces[$s_idx]}" = "$curr_ws" ]; }; then
              best_idx="$s_idx"
              best_len="$match_len"
            fi
          fi
        done

        if [ "$best_idx" -ge 0 ]; then
          assign_match "$addr" "${ready_titles[$r_idx]}" "$curr_ws" "$best_idx" "substring"
          matched_this_tick=1
        fi
      done
    fi

    if [ "$ready_all" -eq 1 ] && [ "$matched_this_tick" -eq 0 ]; then
      settle_ticks=$((settle_ticks + 1))
    else
      settle_ticks=0
    fi

    # Pass 3: Positional fallback if page titles changed across restarts
    if { [ "$ready_all" -eq 1 ] && [ "$settle_ticks" -ge 4 ]; } || [ "$i" -eq 60 ]; then
      for r_idx in "${!ready_addrs[@]}"; do
        addr="${ready_addrs[$r_idx]}"
        [ "${processed_addresses[$addr]}" = "true" ] && continue
        curr_ws="${ready_curr_ws[$r_idx]}"

        best_idx=-1
        for s_idx in "${!saved_firefoxes[@]}"; do
          [ "${saved_used[$s_idx]}" -eq 1 ] && continue
          if [ "$best_idx" -lt 0 ]; then
            best_idx="$s_idx"
          fi
          if [ "${saved_workspaces[$s_idx]}" = "$curr_ws" ]; then
            best_idx="$s_idx"
            break
          fi
        done

        if [ "$best_idx" -ge 0 ]; then
          assign_match "$addr" "${ready_titles[$r_idx]}" "$curr_ws" "$best_idx" "fallback"
        fi
      done
    fi
  done
fi
