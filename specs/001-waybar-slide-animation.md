# 001: Waybar Slide-Down Animation

- **Status:** Implemented
- **Date:** 2026-12-25

## Goal
Give Waybar a smooth Hyprland `slide top` reveal/hide animation matching Rofi (`slide left`) and SwayNC (`slide right`) by replacing the persistent `start_hidden` + `SIGUSR1` toggle with spawn-on-hover / kill-on-exit, while preserving `hud-menu` coordination and handling startup/re-entry edge cases cleanly.

## Non-Goals
- Rewriting Waybar in AGS/Eww or adding CSS transitions inside `arch/waybar/style.css`.
- Changing `DWELL_TIME` (`0.05`s), `ACTIVE_POLL` (`0.015`s), or `IDLE_POLL` (`0.05`s).

## Edge Cases & Mitigations
1. **Startup visibility:** Remove `waybar &` from `hl.on("hyprland.start")` and remove `"start_hidden": true` from `arch/waybar/config.jsonc` so Waybar does not appear open on login.
2. **Cursor parked at top edge on boot (`(0, 0)` / `rel_y <= 5`):** Initialize `armed` on the first valid cursor read (`rel_y > TOP_THRESHOLD`) and re-arm once `rel_y > BAR_HEIGHT` (`35`) so a resting cursor at `y=0` on startup does not trigger an unintended reveal; once armed, normal `DWELL_TIME = 0.05`s applies.
3. **IPC unavailable during early compositor startup:** When `get_cursor_pos(default=None)` returns `None`, skip state updates and sleep `IDLE_POLL` until Hyprland IPC is ready.
4. **Manual `Super+N` vs. hover ownership:** Track `opened_by_hover` and `proc` (matching `rofi.py` and `swaync.py`) so Waybar toggled manually via `Super+N` is not auto-closed by `waybar.py` when the cursor is elsewhere.
5. **Rapid exit / slide-out re-trigger & zombie reaping:** Add `EXIT_DWELL = 0.18`s, a `0.2`s post-open grace window before exit checks, and a `0.3`s post-close cooldown before re-opening; terminate and reap `proc` (`poll()`) and check `is_process_running("waybar", proc)` so a second instance cannot spawn while the previous one is still exiting.
6. **`hud-menu` & fullscreen:** Keep Waybar open while `is_layer_open("hud-menu")` is true, and suppress hover reveal (and close hover-opened Waybar) when `is_fullscreen()` is true.
7. **Exclusive zone (`exclusive`):** Keep `"exclusive": true` so tiled windows push down when Waybar is visible.

## Config & Script Changes
- `arch/hypr/hyprland.lua`: Remove startup `waybar &`; replace `waybar-no-anim` (`no_anim = true`) with `waybar-slide` (`animation = "slide top"`).
- `arch/waybar/config.jsonc`: Remove `"start_hidden": true` while keeping `"exclusive": true`.
- `arch/hypr/scripts/autohide/waybar.py`: Switch from `SIGUSR1` + `lvl >= 2` layer detection to `Popen(["waybar"])` / `pkill -x waybar` with `opened_by_hover`, `armed`, `EXIT_DWELL = 0.18`, post-open/post-close guards, `hud-menu` check, and `proc` reaping.
- `SPEC.md`: Update Sections 3 and 4 to reflect `slide top`, removal of startup `waybar` / `start_hidden`, and updated `waybar.py` lifecycle.

## Verification
- `./scripts/verify.sh`
- `./scripts/apply.sh --daemons` (plus killing any pre-existing `start_hidden` `waybar` instance before testing hover + `Super+N`)
