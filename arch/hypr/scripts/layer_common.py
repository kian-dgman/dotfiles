import ctypes
import fcntl
import json
import os
import socket
import subprocess
import sys
import threading

# Must set Cairo before Gtk initializes to avoid waking the dGPU on 2D overlays,
# and load libgtk4-layer-shell with RTLD_GLOBAL before libwayland-client.
os.environ.setdefault("GSK_RENDERER", "cairo")
ctypes.CDLL("/usr/lib/libgtk4-layer-shell.so.0", mode=ctypes.RTLD_GLOBAL)

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402


def acquire_lock(lock_path):
    lock_file = open(lock_path, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)
    return lock_file


def get_active_workspace():
    try:
        out = subprocess.check_output(["hyprctl", "activeworkspace", "-j"], text=True, timeout=2)
        data = json.loads(out)
        return data.get("id"), str(data.get("name", "")), data.get("monitor")
    except Exception:
        return None, None, None


def get_active_monitor():
    return get_active_workspace()[2]


def load_css(css_text):
    provider = Gtk.CssProvider()
    provider.load_from_data(css_text.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
    )


def select_monitor(window, monitor_name):
    if not monitor_name:
        return
    display = Gdk.Display.get_default()
    if display is None:
        return
    monitors = display.get_monitors()
    for i in range(monitors.get_n_items()):
        mon = monitors.get_item(i)
        if mon is not None and mon.get_connector() == monitor_name:
            Gtk4LayerShell.set_monitor(window, mon)
            return


def disable_input(widget):
    surface = widget.get_surface()
    if surface is not None:
        surface.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, 0, 0)))


def start_json_socket(sock_path, on_payload):
    if os.path.exists(sock_path):
        os.unlink(sock_path)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    os.chmod(sock_path, 0o600)
    srv.listen(16)

    def worker():
        while True:
            try:
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(1024).decode("utf-8", errors="replace").strip()
                    for line in data.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            payload = json.loads(line)
                            GLib.idle_add(lambda p=payload: (on_payload(p), GLib.SOURCE_REMOVE)[1])
                        except json.JSONDecodeError:
                            pass
            except OSError:
                break

    threading.Thread(target=worker, daemon=True).start()
