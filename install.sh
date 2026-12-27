#!/usr/bin/env bash
set -euo pipefail

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

SWE_SERVICES=(kanata kitty nvim tmux zsh)
ARCH_SERVICES=(hypr rofi swaync waybar gtk)

usage() {
  cat <<EOF
Usage: $(basename "$0") <service>...

Symlink dotfile configs for one or more services.

Services:
  swe:   ${SWE_SERVICES[*]}
  arch:  ${ARCH_SERVICES[*]}

Options:
  -h, --help    Show this help
EOF
}

link_item() {
  local src="$1"
  local dst="$2"

  if [[ ! -e "$src" ]]; then
    echo "[err] missing source: $src" >&2
    return 1
  fi

  mkdir -p "$(dirname "$dst")"

  if [[ -L "$dst" ]] && [[ "$(readlink -f "$dst")" == "$(readlink -f "$src")" ]]; then
    echo "[ok]  $dst -> $src"
    return 0
  fi

  if [[ -e "$dst" || -L "$dst" ]]; then
    local backup="${dst}.bak.$(date +%Y%m%d%H%M%S)"
    mv "$dst" "$backup"
    echo "[bak] moved existing $dst -> $backup"
  fi

  ln -s "$src" "$dst"
  echo "[new] $dst -> $src"
}

install_service() {
  case "$1" in
    kanata) link_item "$DOTFILES_DIR/swe/kanata/config.kbd" "$HOME/.config/kanata/config.kbd" ;;
    kitty)  link_item "$DOTFILES_DIR/swe/kitty" "$HOME/.config/kitty" ;;
    nvim)   link_item "$DOTFILES_DIR/swe/nvim" "$HOME/.config/nvim" ;;
    tmux)   link_item "$DOTFILES_DIR/swe/tmux" "$HOME/.config/tmux" ;;
    zsh)    link_item "$DOTFILES_DIR/swe/zsh/zshrc" "$HOME/.zshrc" ;;
    hypr)   link_item "$DOTFILES_DIR/arch/hypr" "$HOME/.config/hypr" ;;
    rofi)   link_item "$DOTFILES_DIR/arch/rofi" "$HOME/.config/rofi" ;;
    swaync) link_item "$DOTFILES_DIR/arch/swaync" "$HOME/.config/swaync" ;;
    waybar)
      if [[ -f "$DOTFILES_DIR/arch/waybar/workspaces.c" ]] && command -v gcc >/dev/null 2>&1; then
        # shellcheck disable=SC2046
        gcc -O2 -shared -fPIC -Wall -Wextra \
          "$DOTFILES_DIR/arch/waybar/workspaces.c" \
          -o "$DOTFILES_DIR/arch/waybar/workspaces.so" \
          $(pkg-config --cflags --libs gtk+-3.0) -lpthread
        echo "[bld] $DOTFILES_DIR/arch/waybar/workspaces.so"
      fi
      link_item "$DOTFILES_DIR/arch/waybar" "$HOME/.config/waybar"
      ;;
    gtk)
      link_item "$DOTFILES_DIR/arch/gtk-3.0/settings.ini" "$HOME/.config/gtk-3.0/settings.ini"
      link_item "$DOTFILES_DIR/arch/gtk-3.0/gtk.css" "$HOME/.config/gtk-3.0/gtk.css"
      link_item "$DOTFILES_DIR/arch/gtk-4.0/settings.ini" "$HOME/.config/gtk-4.0/settings.ini"
      link_item "$DOTFILES_DIR/arch/gtk-4.0/gtk.css" "$HOME/.config/gtk-4.0/gtk.css"
      link_item "$DOTFILES_DIR/arch/gtk-4.0/gtk-dark.css" "$HOME/.config/gtk-4.0/gtk-dark.css"
      ;;
    *)
      echo "[err] unknown service: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
}

if [[ $# -eq 0 ]]; then
  usage
  exit 1
fi

for arg in "$@"; do
  case "$arg" in
    -h|--help)
      usage
      exit 0
      ;;
  esac
done

for svc in "$@"; do
  install_service "$svc"
done
