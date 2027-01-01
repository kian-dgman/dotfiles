#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Checking Python scripts"
mapfile -t py_files < <(find arch/hypr/scripts tests -type f -name '*.py' 2>/dev/null | sort)
if [[ ${#py_files[@]} -gt 0 ]]; then
  python3 -m py_compile "${py_files[@]}"
fi

if [[ -d tests ]]; then
  echo "==> Running unit tests"
  python3 -m unittest discover -s tests
fi

if [[ -f arch/waybar/workspaces.c ]] && command -v gcc >/dev/null 2>&1 && pkg-config --exists gtk+-3.0; then
  echo "==> Checking Waybar CFFI module"
  # shellcheck disable=SC2046
  gcc -O2 -shared -fPIC -Wall -Wextra -Werror \
    arch/waybar/workspaces.c -o /tmp/waybar-workspaces-verify.so \
    $(pkg-config --cflags --libs gtk+-3.0) -lpthread
  rm -f /tmp/waybar-workspaces-verify.so
fi

echo "==> Checking shell scripts"
mapfile -t sh_files < <(
  find arch/hypr/scripts scripts .githooks -type f \( -name '*.sh' -o -path '.githooks/*' \) | sort
  printf '%s\n' install.sh
)
bash -n "${sh_files[@]}"

if command -v luac >/dev/null 2>&1; then
  echo "==> Checking Lua syntax"
  while IFS= read -r f; do
    luac -p "$f"
  done < <(
    find arch/hypr swe/nvim -type f -name '*.lua' ! -path 'arch/hypr/monitors.lua' | sort
  )
fi

echo "==> Checking JSON and JSONC configs"
python3 - <<'PY'
import json
import pathlib
import re

with open("arch/swaync/config.json", "r", encoding="utf-8") as f:
    json.load(f)

raw_waybar = pathlib.Path("arch/waybar/config.jsonc").read_text(encoding="utf-8")
stripped = re.sub(r'(?m)^\s*//.*$', '', raw_waybar)
stripped = re.sub(r'(?<![:"])//.*', '', stripped)
json.loads(stripped)
PY

echo "==> Checking GTK4 CSS"
python3 - <<'PY'
import os
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

css_files = [
    "arch/swaync/style.css",
    "arch/waybar/style.css",
    "arch/gtk-4.0/gtk.css",
    "arch/gtk-4.0/gtk-dark.css",
]
for path in css_files:
    if not os.path.exists(path):
        continue
    prov = Gtk.CssProvider()
    errs = []
    prov.connect("parsing-error", lambda _p, _s, e, out=errs: out.append(str(e)))
    prov.load_from_path(os.path.abspath(path))
    unexpected = [e for e in errs if "profile-active.css" not in e]
    if unexpected:
        raise SystemExit(f"CSS parse errors in {path}: {unexpected}")
PY

echo "==> Checking repo hygiene and install CLI"
if git grep -nE '/home/[a-zA-Z0-9._-]+' -- . ':(exclude)scripts/verify.sh' >/dev/null 2>&1; then
  echo "ERROR: Hardcoded /home/<user> path found in tracked files." >&2
  git grep -nE '/home/[a-zA-Z0-9._-]+' -- . ':(exclude)scripts/verify.sh' >&2
  exit 1
fi
./install.sh --help >/dev/null

echo "==> All checks passed"
