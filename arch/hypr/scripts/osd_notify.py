#!/usr/bin/env python3
"""Fast, opaque monochrome Wayland layer-shell OSD for volume, mic, and brightness."""

import ctypes
import fcntl
import json
import os
import socket
import subprocess
import sys
import threading

# Must be loaded with RTLD_GLOBAL before Gtk initializes libwayland-client.
ctypes.CDLL("/usr/lib/libgtk4-layer-shell.so.0", mode=ctypes.RTLD_GLOBAL)

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402


UID = os.getuid()
LOCK_PATH = f"/tmp/hypr-hw-osd-{UID}.lock"
SOCK_PATH = f"/tmp/hypr-hw-osd-{UID}.sock"
HIDE_DELAY_MS = 1000
TOP_MARGIN = 40

OSD_CSS = """
window.hw-osd-window,
window.hw-osd-window.background {
    background: transparent;
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}

box.hw-osd-pill {
    background-color: #0a0a0a;
    border: 1px solid #303030;
    border-radius: 14px;
    padding: 10px 16px;
    margin: 4px;
}

label.hw-osd-icon {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 17px;
    font-weight: 700;
    color: #ffffff;
    min-width: 22px;
}

label.hw-osd-icon.muted {
    color: #707070;
}

label.hw-osd-text {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 13px;
    font-weight: 800;
    color: #ffffff;
    min-width: 44px;
}

label.hw-osd-text.muted {
    color: #707070;
}

progressbar.hw-osd-bar {
    min-width: 170px;
}

progressbar.hw-osd-bar trough {
    background-color: #242424;
    border-radius: 99px;
    min-height: 6px;
    border: none;
}

progressbar.hw-osd-bar progress {
    background-color: #ffffff;
    border-radius: 99px;
    min-height: 6px;
}

progressbar.hw-osd-bar.muted progress {
    background-color: #555555;
}
"""


def acquire_single_instance_lock():
    """Ensure only one hardware OSD daemon runs per user."""
    lock_file = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)
    return lock_file


def get_active_monitor():
    """Return the active Hyprland monitor connector name, or None."""
    try:
        out = subprocess.check_output(["hyprctl", "activeworkspace", "-j"], text=True)
        return json.loads(out).get("monitor")
    except Exception:
        return None


class HardwareOSD:
    """Persistent opaque GTK4 layer-shell pill for volume/mic/brightness."""

    def __init__(self, app):
        self.app = app
        self.hide_source_id = None
        self.visible = False

        provider = Gtk.CssProvider()
        provider.load_from_data(OSD_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )

        self.window = Gtk.ApplicationWindow(application=app)
        self.window.add_css_class("hw-osd-window")
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.set_can_focus(False)

        Gtk4LayerShell.init_for_window(self.window)
        Gtk4LayerShell.set_namespace(self.window, "hw-osd")
        Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self.window, Gtk4LayerShell.KeyboardMode.NONE)
        Gtk4LayerShell.set_exclusive_zone(self.window, 0)
        Gtk4LayerShell.set_anchor(self.window, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.TOP, TOP_MARGIN)

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        pill.add_css_class("hw-osd-pill")

        self.icon_label = Gtk.Label()
        self.icon_label.add_css_class("hw-osd-icon")
        pill.append(self.icon_label)

        self.bar = Gtk.ProgressBar()
        self.bar.add_css_class("hw-osd-bar")
        self.bar.set_valign(Gtk.Align.CENTER)
        pill.append(self.bar)

        self.text_label = Gtk.Label()
        self.text_label.add_css_class("hw-osd-text")
        self.text_label.set_xalign(1.0)
        pill.append(self.text_label)

        self.window.set_child(pill)
        self.window.connect("realize", self._on_realize)
        self.window.connect("map", self._on_realize)

    def _on_realize(self, widget):
        surface = widget.get_surface()
        if surface is not None:
            surface.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, 0, 0)))

    def _select_monitor(self):
        monitor_name = get_active_monitor()
        if not monitor_name:
            return
        display = Gdk.Display.get_default()
        if display is None:
            return
        monitors = display.get_monitors()
        for i in range(monitors.get_n_items()):
            mon = monitors.get_item(i)
            if mon is not None and mon.get_connector() == monitor_name:
                Gtk4LayerShell.set_monitor(self.window, mon)
                return

    def _set_muted_style(self, muted):
        for widget in (self.icon_label, self.text_label, self.bar):
            if muted:
                widget.add_css_class("muted")
            else:
                widget.remove_css_class("muted")

    def show_osd(self, payload):
        # Only query hyprctl on initial show so held keys stay zero-lag.
        if not self.visible:
            self._select_monitor()

        icon = str(payload.get("icon", ""))
        label = str(payload.get("label", ""))
        muted = bool(payload.get("muted", False))
        value = payload.get("value")

        self.icon_label.set_text(icon)
        self.text_label.set_text(label)
        self._set_muted_style(muted)

        if value is None:
            self.bar.set_visible(False)
        else:
            clamped = max(0.0, min(1.0, float(value) / 100.0))
            self.bar.set_fraction(clamped)
            self.bar.set_visible(True)

        if self.hide_source_id is not None:
            GLib.source_remove(self.hide_source_id)
            self.hide_source_id = None

        if not self.visible:
            self.window.set_visible(True)
            self.window.present()
            self.visible = True

        self.hide_source_id = GLib.timeout_add(HIDE_DELAY_MS, self._hide)
        return GLib.SOURCE_REMOVE

    def _hide(self):
        self.hide_source_id = None
        self.visible = False
        self.window.set_visible(False)
        return GLib.SOURCE_REMOVE


def start_socket_server(osd):
    """Listen on a local Unix stream socket for instant OSD updates."""
    if os.path.exists(SOCK_PATH):
        os.unlink(SOCK_PATH)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    srv.listen(16)

    def worker():
        while True:
            try:
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(1024).decode("utf-8", errors="replace").strip()
                    if not data:
                        continue
                    for line in data.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            payload = json.loads(line)
                            GLib.idle_add(osd.show_osd, payload)
                        except json.JSONDecodeError:
                            pass
            except OSError:
                break

    threading.Thread(target=worker, daemon=True).start()


def main():
    _lock = acquire_single_instance_lock()
    os.environ.setdefault("GDK_BACKEND", "wayland")

    app = Gtk.Application(application_id="dev.local.HardwareOSD")
    holder = {}

    def on_activate(gtk_app):
        if "osd" not in holder:
            osd = HardwareOSD(gtk_app)
            holder["osd"] = osd
            start_socket_server(osd)

    app.connect("activate", on_activate)
    app.hold()
    app.run(None)


if __name__ == "__main__":
    main()
