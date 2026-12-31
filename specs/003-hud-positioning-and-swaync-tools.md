# 003: HUD Positioning Without Waybar & SwayNC Tooling Audit

- **Status:** Implemented
- **Date:** 2026-12-30

---

## 1. Goal & Context

1. **Eliminate the ghost Waybar gap on `hud-menu` (and `hw-osd`):** When `hud_menu.py` is opened without Waybar visible (`Super+Escape` for `power`, `Super+P` / `XF86Display` for `display`, etc.), it currently floats at `TOP = 36px` (`exclusive_zone = -1`), leaving a Waybar-height dead gap at the top-right corner. Update `hud-menu` (and `hw-osd`) to respect Waybar's exclusive zone dynamically so they sit flush near the top edge when Waybar is closed and shift cleanly below Waybar when Waybar is open—without accidental hover triggers or spurious hover-dismissals.
2. **Audit and refine SwayNC quick controls & desktop tools:** Fix functional bugs in [swaync_actions.sh](../arch/hypr/scripts/swaync_actions.sh) (notably `caffeine` killing `hypridle` sleep hooks and `sleep 0.15` capture races), expose the `Display` HUD (`hud_menu.py --show display`) while keeping `Ollama`, and keep the grid clean without adding `Power`, `hyprsunset`, or `hyprpicker`.

### Repository Invariants
- Preserve `#0a0a0a` / `#000000` opaque monochrome HUD surfaces, `no_anim = true` on `hud-(menu|backdrop)` and `hw-osd`, and `0` blur / `0` shadows (`AGENTS.md`).
- No hardcoded `/home/<user>` paths in tracked files (`scripts/verify.sh`).
- Keep configs minimal and non-redundant (`AGENTS.md`).

---

## 2. Non-Goals

- Changing `hud-menu` from top-right anchoring to center-screen modals (top-right keeps identical muscle memory whether opened from Waybar modules like `custom/power` / `network` / `battery` or via keybinds).
- Adding `ddcutil` external-monitor brightness control to SwayNC's `backlight` widget (`ddcutil` is not installed and SwayNC's `backlight` widget targets `/sys/class/backlight` only).
- Adding redundant launchers already covered by Waybar/SwayNC (`pavucontrol`, `nm-applet`, `blueman-applet`).

---

## 3. Part 1: HUD Positioning & Waybar Edge Cases

### 3.1 Root Cause
- [hud_menu.py](../arch/hypr/scripts/hud_menu.py): `self.window` sets `Gtk4LayerShell.set_exclusive_zone(self.window, -1)` and `Edge.TOP` margin `36` (`32px` Waybar height + `4px` gap), whereas `self.backdrop` already uses `exclusive_zone = 0` so clicks on Waybar reach Waybar.
- [osd_notify.py](../arch/hypr/scripts/osd_notify.py): `TOP_MARGIN = 40` with `exclusive_zone = 0`, placing `hw-osd` `40px` from top when Waybar is closed and `72px` (`32 + 40`) when Waybar is open.

### 3.2 Design & Edge-Case Mitigations
1. **Exclusive-zone-aware margins:**
   - In `hud_menu.py` (`HudMenu.__init__`): set `Gtk4LayerShell.set_exclusive_zone(self.window, 0)`, `Edge.TOP` margin `8`, and `Edge.RIGHT` margin `8`.
     - **Waybar closed:** `hud-menu` sits symmetrically `8px` from the top-right screen edges (zero `36px` gap).
     - **Waybar open (`exclusive: true`, `height: 32`):** Hyprland automatically shifts `hud-menu` below Waybar's exclusive zone (`32 + 8 = 40px` from screen top, `8px` clear gap below Waybar, zero overlap).
   - In `osd_notify.py`: lower `TOP_MARGIN` from `40` to `12` (`12px` from screen edge without Waybar; `12px` below Waybar when open).
2. **Edge Case — Cursor brushes top edge (`rel_y <= 5`) while `hud-menu` is open (`waybar.py`):**
   - Because `hud-menu` now sits at `y = 8`, reaching for the HUD header/refresh button can cross `rel_y <= 5`.
   - Update [waybar.py](../arch/hypr/scripts/autohide/waybar.py) (`if not running:` branch): suppress hover-open whenever `is_layer_open("hud-menu")` or `is_layer_open("rofi")` is true.
   - Preserve existing `elif self.opened_by_hover:` behavior: if Waybar was *already* open via hover before `hud-menu` opened, `waybar.py` continues holding Waybar open until `hud-menu` closes so clicking between Waybar modules stays uninterrupted.
3. **Edge Case — Manual `Super+N` opens or closes Waybar while `hud-menu` is open (`hud_menu.py`):**
   - With `exclusive_zone = 0`, toggling Waybar via `Super+N` slides Waybar in/out cleanly above `hud-menu` with zero overlap, and `self.backdrop` (`exclusive_zone = 0`) keeps Waybar interactive.
   - **Geometry-shift leave guard:** If the cursor was inside `hud-menu` (`self.entered_card == True`) when Waybar toggles and shifts the card by `32px`, GTK4 may emit a `leave` + backdrop `motion` event. Track `self._waybar_open` (checked via `is_layer_open("waybar")` or `hyprctl layers` inside `_on_card_leave` / `_on_backdrop_motion`): when Waybar's open state changes while `hud-menu` is visible, reset `self.entered_card = False` and set a short `0.35s` shift grace window (`self._shift_grace_until`) instead of scheduling `hide()`.
4. **Edge Case — Multi-monitor (`Extend` mode):**
   - `hud-menu` is pinned via `select_monitor(..., get_active_monitor())` and `exclusive_zone = 0` applies per output in Hyprland, so Waybar on Monitor B never shifts `hud-menu` on Monitor A.
5. **Edge Case — `rofi.py` coordination:**
   - Update [rofi.py](../arch/hypr/scripts/autohide/rofi.py) to also suppress left-edge hover reveal while `is_layer_open("hud-menu")` is true (matching `swaync.py` and `waybar.py`).

---

## 4. Part 2: SwayNC Quick Controls & Tooling Audit

### 4.1 Current State & Findings
- **Widgets ([arch/swaync/config.json](../arch/swaync/config.json)):** `title`, `dnd`, `notifications`, `mpris` (`playerctld` blacklisted), `volume` (per-app), `backlight` (`nvidia_wmi_ec_backlight`), `buttons-grid` (4×2), `buttons-grid#profile` (`Saver | Balanced | Perf`).
- **Current 8 tiles:** `Wi-Fi` (`nmcli`), `Bluetooth` (`bluetoothctl`), `Awake` (`hypridle`), `Ollama` (`systemctl`), `Annotated Screenshot` (`grim`+`slurp`+`satty`), `Screen Record` (`wf-recorder`), `Mic Mute` (`pactl`), `Clipboard` (`cliphist`+`rofi`).
- **Bugs & Gaps Identified:**
  1. **`caffeine-toggle` kills `hypridle` (`swaync_actions.sh`):** `pkill -x hypridle` also disables `hypridle.conf`'s `before_sleep_cmd` (`monitor_switch.py --before-sleep && loginctl lock-session`) and `after_sleep_cmd` (`monitor_switch.py --wake`). Because `hypridle` natively honors `logind` idle locks (`systemd idle inhibit active`), replacing `pkill -x hypridle` with a `systemd-inhibit --what=idle --who=caffeine --why="Awake mode" --mode=block sleep infinity` child process keeps all sleep/wake hooks intact.
  2. **Screenshot / Screen Record hide race (`swaync_actions.sh`):** `swaync-client -cp -sw` triggers Hyprland's `slide right` (`layersOut` speed `1.5`), which can outlast `sleep 0.15` and leak SwayNC into `slurp`/`grim`. Replace fixed `sleep 0.15` with a helper (`wait_swaync_closed`) that polls `hyprctl layers` (up to `0.5s`) until `swaync-control-center` is unmapped.
  3. **Clipboard (`rofi`) collision:** If `rofi` is already open when `clipboard` runs from SwayNC, `rofi -dmenu` can fail or conflict. Wait for SwayNC close and dismiss any active `rofi` instance first if needed.
  4. **Missing mouse-accessible HUD entry points in SwayNC:** When Waybar is autohidden, opening SwayNC (right edge) has **no** button to open the `Display` switcher (`hud_menu.py --show display`) or `Power` menu (`hud_menu.py --show power`), even though `hud_menu.py` already auto-dismisses SwayNC cleanly on launch.
  5. **Tooling assessment (installed vs. missing lightweight tools):**
     - **Good as-is (keep):** `nmcli`, `bluetoothctl`, `pactl`/`wpctl`, `grim`+`slurp`+`satty`, `wf-recorder`, `cliphist`, `playerctl`, `powerprofilesctl`, `ollama` (if used regularly; otherwise replaceable).
     - **Worth adding (not currently installed):**
       - `hyprsunset` (official Hyprland blue-light / night-temperature filter toggle, e.g. `4000K` — currently no night-light tool is installed).
       - `hyprpicker` (optional lightweight Hyprland color picker `hyprpicker -a` — pairs naturally with Screenshot & Clipboard if desired).

### 4.2 Final SwayNC Grid Layout (3×3)
Keep the existing toolset (`Ollama` retained; no `Power`, `hyprsunset`, or `hyprpicker`) and add `Display` (`hud_menu.py --show display`) in a balanced `buttons-per-row: 3` grid:

- **Row 1 (Connectivity & Display):** `󰖩` Wi-Fi (`nmcli`) | `` Bluetooth (`bluetoothctl`) | `󰍹` Display HUD (`hud_menu.py --show display`)
- **Row 2 (Toggles & Services):** `󰍬` Mic Mute (`pactl`) | `󰅶` Awake (`systemd-inhibit --what=idle`) | `󰚩` Ollama (`ollama.service`)
- **Row 3 (Capture & Clipboard):** `󰄀` Annotated Screenshot (`grim` + `slurp` + `satty`) | `󰑊` Screen Record (`wf-recorder`) | `󰅌` Clipboard (`cliphist` + `rofi`)

---

## 5. Config & Script Changes

- `arch/hypr/scripts/hud_menu.py`: Set `self.window` `exclusive_zone = 0`, `Edge.TOP` margin `8`, and add Waybar layer-shift hover-hide guard.
- `arch/hypr/scripts/osd_notify.py`: Lower `TOP_MARGIN` from `40` to `12`.
- `arch/hypr/scripts/autohide/waybar.py` & `rofi.py`: Suppress edge hover-open while `hud-menu` is open (and `rofi` for `waybar.py`).
- `arch/hypr/scripts/swaync_actions.sh`: Switch `caffeine` to `systemd-inhibit --what=idle`, add `wait_swaync_closed` for `screenshot-cc` / `rec-toggle --cc` / `clipboard` (with `rofi` guard).
- `arch/swaync/config.json`: Update `buttons-grid` to `buttons-per-row: 3` (3×3) with `Display` (`hud_menu.py --show display`).
- `SPEC.md`: Update Sections 4 and 5 to reflect updated HUD margins, autohide suppression, `systemd-inhibit` caffeine, and the 3×3 SwayNC controls.

---

## 6. Verification

- `./scripts/verify.sh`
- `./scripts/apply.sh --daemons`
- Live checks:
  1. Open `Super+P` (`display`) and `Super+Escape` (`power`) with Waybar closed -> verify `8px` top-right gap (no `36px` ghost gap).
  2. Brush top edge while `hud-menu` is open -> verify Waybar does not pop open; press `Super+N` -> verify Waybar slides in above `hud-menu`, `hud-menu` shifts cleanly below Waybar without overlapping or closing, and clicking another Waybar module switches HUD views.
  3. Trigger volume/brightness OSD with Waybar closed vs. open -> verify `12px` top/bar gap.
  4. Toggle Awake in SwayNC -> verify `systemd-inhibit --list` shows `caffeine` idle block while `pgrep -x hypridle` remains running.
  5. Trigger Annotated Screenshot & Screen Record from SwayNC -> verify SwayNC is never captured in the frame.
