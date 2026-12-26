#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

RESTART_DAEMONS=0
for arg in "$@"; do
  case "$arg" in
    --daemons) RESTART_DAEMONS=1 ;;
    -h|--help)
      echo "Usage: $(basename "$0") [--daemons]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

./scripts/verify.sh

if command -v swaync-client >/dev/null 2>&1 && pgrep -x swaync >/dev/null 2>&1; then
  echo "==> Reloading SwayNC config and CSS"
  "$HOME/.config/hypr/scripts/swaync_actions.sh" sync-profile || true
  swaync-client -R -sw >/dev/null || true
  swaync-client -rs -sw >/dev/null || true
fi

if [[ "$RESTART_DAEMONS" -eq 1 ]] && command -v hyprctl >/dev/null 2>&1; then
  echo "==> Restarting HUD and autohide daemons"
  pkill -f '/.config/hypr/scripts/hud_menu.py --daemon' || true
  pkill -f '/.config/hypr/scripts/autohide/waybar.py' || true
  pkill -f '/.config/hypr/scripts/autohide/rofi.py' || true
  pkill -f '/.config/hypr/scripts/autohide/swaync.py' || true
  sleep 0.2
  hyprctl dispatch exec "python3 $HOME/.config/hypr/scripts/hud_menu.py --daemon" >/dev/null
  hyprctl dispatch exec "python3 $HOME/.config/hypr/scripts/autohide/waybar.py" >/dev/null
  hyprctl dispatch exec "python3 $HOME/.config/hypr/scripts/autohide/rofi.py" >/dev/null
  hyprctl dispatch exec "python3 $HOME/.config/hypr/scripts/autohide/swaync.py" >/dev/null
fi

echo "==> Apply complete"
