# dotfiles

Personal configuration files split into portable CLI/editor configs (`swe/`) and Arch + Hyprland desktop configs (`arch/`).

## Layout

```text
swe/
  kanata/   Keyboard layers & home-row mods (config.kbd)
  kitty/    Terminal config
  nvim/     Tuned LazyVim config
  tmux/     Tmux config + TPM plugins
  zsh/      Zsh config + prompt
arch/
  hypr/     Hyprland (Lua), hypridle, hyprlock, hyprpaper, autohide/OSD/session scripts
  ly/       Ly TTY display manager config (synced to /etc/ly/config.ini)
  rofi/     App launcher theme & config
  swaync/   Notification center & quick controls
  waybar/   Status bar & power menu
```

## Install

Run `./install.sh` with one or more service names:

```bash
./install.sh nvim tmux zsh kitty kanata
./install.sh hypr rofi swaync waybar
```

Existing target files/directories are backed up with a `.bak.<timestamp>` suffix before symlinking.

## Dependencies

### `swe`
* **Core:** `neovim` (`>= 0.11.2`), `tmux`, `zsh`, `git`, `fd`, `fzf`, `ripgrep`, `JetBrainsMono Nerd Font`
* **Zsh plugins:** clone [`zsh-autosuggestions`](https://github.com/zsh-users/zsh-autosuggestions) and [`zsh-syntax-highlighting`](https://github.com/zsh-users/zsh-syntax-highlighting) into `~/.zsh/`
* **Tmux plugins:** clone [`tpm`](https://github.com/tmux-plugins/tpm) into `~/.tmux/plugins/tpm`, then press `<prefix>I` inside tmux
* **Optional:** `kitty`, `kanata`, `zoxide` (frecency source for `tmux-sessionizer` & `zsh`; falls back to `fd` if missing/empty)

### `arch`
* **Hyprland stack:** `hyprland >= 0.57` (for native Lua config `hyprland.lua`), `hypridle`, `hyprlock`, `hyprpaper`, `hyprpolkitagent`, `waybar`, `rofi`, `swaync`, `nwg-displays`
* **Script runtime deps:** `python3`, `gtk4-layer-shell`, `python-gobject`, `python-cairo`, `jq`, `socat`, `playerctl`, `brightnessctl`, `grim`, `slurp`, `wl-copy`, `wf-recorder`, `cliphist`, `satty`, `batsignal`, `nm-applet`, `blueman-applet`, `pavucontrol`, `thunar`, `tumbler`, `ffmpegthumbnailer`

## Hardware / Machine Notes

* **Wallpaper:** `hyprlock.conf` and `hyprpaper.conf` point to `~/Pictures/Wallpapers/wallpaper.png`.
* **GPU env vars:** `arch/hypr/hyprland.lua` auto-enables `LIBVA_DRIVER_NAME=nvidia` and `__GLX_VENDOR_LIBRARY_NAME=nvidia` only when `/proc/driver/nvidia/version` exists.
* **Backlight:** `arch/swaync/config.json` uses `nvidia_wmi_ec_backlight` (check `ls /sys/class/backlight` for your laptop, e.g. `intel_backlight` or `amdgpu_bl0`).
* **Generated monitor config:** `arch/hypr/monitors.lua` is git-ignored because `monitor_switch.py` regenerates it on display changes.
* **Login manager (`ly`):** `arch/ly/config.ini` is tracked in the repo and synced manually to `/etc/ly/config.ini` (`sudo install -m 644 arch/ly/config.ini /etc/ly/config.ini`).
* **Passwordless Ollama HUD auto-lifecycle (optional):** To allow `Super+A` (`hud_menu.py`) to auto-start and auto-stop `ollama.service` via `systemctl --no-ask-password` without polkit prompts, add `/etc/polkit-1/rules.d/50-ollama.rules`:
  ```js
  polkit.addRule(function(action, subject) {
      if (action.id == "org.freedesktop.systemd1.manage-units" &&
          action.lookup("unit") == "ollama.service" && subject.isInGroup("wheel"))
          return polkit.Result.YES;
  });
  ```
