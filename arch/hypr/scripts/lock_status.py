#!/usr/bin/env python3
"""Telemetry and Now Playing media/art helpers for hyprlock."""

import glob
import html
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

CACHE_DIR = os.path.expanduser("~/.cache/hyprlock")
ART_FILE = os.path.join(CACHE_DIR, "active.png")
ART_KEY_FILE = os.path.join(CACHE_DIR, "art.key")
ART_PX = 168
MAX_ART_BYTES = 5 * 1024 * 1024

PLAYER_META = {
    "spotify": ("", "SPOTIFY"),
    "firefox": ("", "FIREFOX"),
    "chromium": ("", "CHROMIUM"),
    "mpv": ("", "MPV"),
    "vlc": ("󰕼", "VLC"),
}


def _read_text(path):
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except OSError:
        return ""


def _write_text(path, text):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(f"{text}\n")
    os.replace(tmp, path)


def _run(cmd, timeout=2):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip()
    except Exception:
        return 1, ""


def _truncate(text, limit=30):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _fmt_us(us_raw):
    try:
        secs = max(0, int(float(us_raw) // 1_000_000))
    except (TypeError, ValueError):
        return ""
    mins, secs = divmod(secs, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours > 0 else f"{mins}:{secs:02d}"


def _progress_bar(pos_raw, len_raw, width=18):
    try:
        pos_us, len_us = float(pos_raw), float(len_raw)
    except (TypeError, ValueError):
        return ""
    if len_us <= 0:
        return ""
    filled = round(max(0.0, min(1.0, pos_us / len_us)) * width)
    return f"{'━' * filled}{'─' * (width - filled)}  {_fmt_us(pos_us)} / {_fmt_us(len_us)}"


def _query_active_player():
    if not shutil.which("playerctl"):
        return None
    rc, out = _run(
        [
            "playerctl",
            "-a",
            "--format",
            "{{playerName}}\t{{status}}\t{{artist}}\t{{title}}\t{{position}}\t{{mpris:length}}\t{{mpris:artUrl}}",
            "metadata",
        ]
    )
    if rc != 0 or not out:
        return None

    candidates = []
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) < 4:
            continue
        name, status, artist, title = [c.strip() for c in cols[:4]]
        if name == "playerctld" or name.endswith(".playerctld"):
            continue
        if status not in ("Playing", "Paused") or not (title or artist):
            continue
        candidates.append({
            "prio": 0 if status == "Playing" else 1,
            "name": name,
            "status": status,
            "artist": artist,
            "title": title,
            "pos_raw": cols[4].strip() if len(cols) > 4 else "",
            "len_raw": cols[5].strip() if len(cols) > 5 else "",
            "art_url": cols[6].strip() if len(cols) > 6 else "",
        })

    if not candidates:
        return None
    candidates.sort(key=lambda item: item["prio"])
    return candidates[0]


def _player_badge(player_name):
    low = player_name.lower()
    for key, meta in PLAYER_META.items():
        if key in low:
            return meta
    return ("󰎈", player_name.split(".", 1)[0].upper()[:12] or "MEDIA")


def format_media():
    p = _query_active_player()
    if p is None:
        return ""

    _p_icon, p_label = _player_badge(p["name"])
    s_icon = "󰐊" if p["status"] == "Playing" else "󰏤"
    state_word = "PLAYING" if p["status"] == "Playing" else "PAUSED"

    header_bits = [f"{s_icon}  {state_word}", p_label]
    if p["artist"] and p["title"]:
        header_bits.append(_truncate(p["artist"], 16))
    lines = [
        f"<span alpha=\"58%\">{html.escape(' · '.join(header_bits))}</span>",
        f"<b>{html.escape(_truncate(p['title'] or p['artist'], 30))}</b>",
    ]
    prog = _progress_bar(p["pos_raw"], p["len_raw"])
    if prog:
        lines.append(f"<span alpha=\"65%\">{html.escape(prog)}</span>")
    return "\n".join(lines)


def _write_png(surf, out_path):
    tmp = f"{out_path}.tmp.{os.getpid()}"
    surf.write_to_png(tmp)
    os.replace(tmp, out_path)


def _render_art_png(glyph, art_url):
    import cairo

    if not glyph:
        _write_png(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1), ART_FILE)
        return

    if art_url:
        raw = None
        if art_url.startswith("file://"):
            path = urllib.parse.unquote(urllib.parse.urlparse(art_url).path)
            try:
                with open(path, "rb") as f:
                    data = f.read(MAX_ART_BYTES + 1)
                    raw = data if len(data) <= MAX_ART_BYTES else None
            except OSError:
                pass
        elif art_url.startswith(("http://", "https://")):
            try:
                req = urllib.request.Request(art_url, headers={"User-Agent": "hyprlock-art"})
                with urllib.request.urlopen(req, timeout=2) as res:
                    data = res.read(MAX_ART_BYTES + 1)
                    raw = data if len(data) <= MAX_ART_BYTES else None
            except Exception:
                pass
        if raw:
            try:
                import gi

                gi.require_version("GdkPixbuf", "2.0")
                gi.require_version("Gdk", "3.0")
                from gi.repository import Gdk, GdkPixbuf

                loader = GdkPixbuf.PixbufLoader()
                loader.write(raw)
                loader.close()
                pb = loader.get_pixbuf()
                side = min(pb.get_width(), pb.get_height())
                sub = pb.new_subpixbuf((pb.get_width() - side) // 2, (pb.get_height() - side) // 2, side, side)
                scaled = sub.scale_simple(ART_PX, ART_PX, GdkPixbuf.InterpType.BILINEAR)
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, ART_PX, ART_PX)
                ctx = cairo.Context(surf)
                Gdk.cairo_set_source_pixbuf(ctx, scaled, 0, 0)
                ctx.paint()
                ctx.set_source_rgba(0.18, 0.18, 0.18, 1.0)
                ctx.set_line_width(2.0)
                ctx.rectangle(1, 1, ART_PX - 2, ART_PX - 2)
                ctx.stroke()
                _write_png(surf, ART_FILE)
                return
            except Exception:
                pass

    import gi

    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo

    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, ART_PX, ART_PX)
    ctx = cairo.Context(surf)
    ctx.set_source_rgba(0.04, 0.04, 0.04, 1.0)
    ctx.rectangle(0, 0, ART_PX, ART_PX)
    ctx.fill()
    ctx.set_source_rgba(0.18, 0.18, 0.18, 1.0)
    ctx.set_line_width(2.0)
    ctx.rectangle(1, 1, ART_PX - 2, ART_PX - 2)
    ctx.stroke()

    layout = PangoCairo.create_layout(ctx)
    layout.set_font_description(Pango.FontDescription("JetBrainsMono Nerd Font 50"))
    layout.set_text(glyph, -1)
    _ink, logical = layout.get_pixel_extents()
    ctx.set_source_rgba(0.85, 0.85, 0.85, 1.0)
    ctx.move_to((ART_PX - logical.width) / 2.0 - logical.x, (ART_PX - logical.height) / 2.0 - logical.y)
    PangoCairo.show_layout(ctx, layout)
    _write_png(surf, ART_FILE)


def resolve_art_path():
    os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
    p = _query_active_player()
    if p is None:
        key, glyph, art_url = "empty", "", ""
    else:
        glyph, _ = _player_badge(p["name"])
        art_url = p["art_url"]
        key = f"url:{art_url}" if art_url else f"glyph:{glyph}"

    if os.path.isfile(ART_FILE) and _read_text(ART_KEY_FILE) == key:
        return ART_FILE

    _render_art_png(glyph, art_url)
    _write_text(ART_KEY_FILE, key)
    return ART_FILE


def _rfkill_enabled(kind):
    states = []
    for type_path in glob.glob("/sys/class/rfkill/rfkill*/type"):
        if _read_text(type_path) == kind:
            state = _read_text(os.path.join(os.path.dirname(type_path), "state"))
            if state:
                states.append(state == "1")
    return any(states) if states else None


def _wifi_segment():
    if any(_read_text(p) == "up" for p in glob.glob("/sys/class/net/wl*/operstate")):
        rc, out = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
        if rc == 0:
            for line in out.splitlines():
                name, _, ctype = line.rpartition(":")
                if ctype == "802-11-wireless" and name:
                    return f"󰖩 {_truncate(name, 14)}"
        return "󰖩 Wi-Fi"

    rfkill = _rfkill_enabled("wlan")
    if rfkill is False:
        return "󰖪 Off"
    if rfkill is None:
        rc, radio = _run(["nmcli", "radio", "wifi"])
        if rc == 0 and radio.strip() != "enabled":
            return "󰖪 Off"
    return "󰖪"


def _bt_audio_segment():
    if _rfkill_enabled("bluetooth") is False or not glob.glob("/sys/class/bluetooth/hci*") or not shutil.which("bluetoothctl"):
        return ""
    rc, conn_out = _run(["bluetoothctl", "devices", "Connected"])
    if rc != 0 or not conn_out:
        return ""

    audio_icons = {"audio-headset", "audio-headphones", "audio-card"}
    for line in conn_out.splitlines():
        parts = line.split(" ", 2)
        if len(parts) < 3 or parts[0] != "Device":
            continue
        mac, dev_name = parts[1], parts[2].strip()
        rc_i, info_out = _run(["bluetoothctl", "info", mac])
        if rc_i != 0 or not info_out:
            continue
        icon_name = ""
        battery = ""
        for s in (ln.strip() for ln in info_out.splitlines()):
            if s.startswith("Icon:"):
                icon_name = s.split(":", 1)[1].strip()
            elif s.startswith("Battery Percentage:"):
                m = re.search(r"\((\d+)\)", s)
                if m:
                    battery = m.group(1)
        if icon_name in audio_icons:
            return f"󰋋 {battery}%" if battery else f"󰋋 {_truncate(dev_name, 12)}"
    return ""


def _battery_segment():
    bats = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bats:
        return ""
    cap_raw = _read_text(os.path.join(bats[0], "capacity"))
    if not cap_raw.isdigit():
        return ""
    cap = int(cap_raw)
    st = _read_text(os.path.join(bats[0], "status"))
    if st in ("Charging", "Full", "Not charging"):
        icon = ""
    elif cap >= 85:
        icon = ""
    elif cap >= 60:
        icon = ""
    elif cap >= 35:
        icon = ""
    elif cap >= 15:
        icon = ""
    else:
        icon = ""
    return f"{icon} {cap}%"


def format_telemetry():
    segs = [s for s in (_wifi_segment(), _bt_audio_segment(), _battery_segment()) if s]
    return html.escape("  ·  ".join(segs))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "media":
        out = format_media()
        if out:
            print(out)
    elif mode == "art":
        print(resolve_art_path())
    elif mode == "telemetry":
        out = format_telemetry()
        if out:
            print(out)
    else:
        print(f"Usage: {os.path.basename(sys.argv[0])} <media|art|telemetry>", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
