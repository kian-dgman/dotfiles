#!/usr/bin/env python3
"""Floating monochrome Wayland layer-shell OSD for Hyprland workspace switches."""

import json
import os
import socket
import subprocess
import threading
import time

from layer_common import (
    GLib,
    Gtk,
    Gtk4LayerShell,
    acquire_lock,
    disable_input,
    get_active_workspace,
    load_css,
    select_monitor,
)


LOCK_PATH = f"/tmp/hypr-workspace-notify-{os.getuid()}.lock"
HIDE_DELAY_MS = 850
BOTTOM_MARGIN = 36

OSD_CSS = """
window.osd-window,
window.osd-window.background {
    background: transparent;
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}

box.osd-pill {
    background-color: rgba(10, 10, 10, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 16px;
    padding: 8px 12px;
    margin: 4px;
    box-shadow: none;
}

box.ws-item {
    min-width: 34px;
    min-height: 30px;
    border-radius: 10px;
    padding: 2px 8px;
}

box.ws-item.ws-active {
    background-color: #ffffff;
}

box.ws-item.ws-occupied {
    background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.08);
}

box.ws-item.ws-empty {
    background-color: transparent;
}

label.ws-label {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 14px;
    font-weight: 700;
}

box.ws-active label.ws-label {
    color: #0a0a0a;
    font-weight: 800;
}

box.ws-occupied label.ws-label {
    color: #e6edf3;
}

box.ws-empty label.ws-label {
    color: #484f58;
}

box.ws-dot {
    min-width: 4px;
    min-height: 4px;
    border-radius: 99px;
    margin-top: 1px;
}

box.ws-active box.ws-dot {
    background-color: #0a0a0a;
}

box.ws-occupied box.ws-dot {
    background-color: rgba(255, 255, 255, 0.55);
}

box.ws-empty box.ws-dot {
    background-color: transparent;
}
"""


def get_normal_workspaces():
    """Return sorted list of (id, name, windows) for normal workspaces (id > 0)."""
    try:
        out = subprocess.check_output(["hyprctl", "workspaces", "-j"], text=True)
        workspaces = json.loads(out)
        items = [
            (ws["id"], str(ws.get("name", ws["id"])), int(ws.get("windows", 0)))
            for ws in workspaces
            if isinstance(ws.get("id"), int) and ws["id"] > 0
        ]
        items.sort(key=lambda item: item[0])
        return items
    except Exception:
        return []


def socket2_path():
    """Resolve the Hyprland event socket2 path."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    return os.path.join(runtime_dir, "hypr", sig, ".socket2.sock")


class WorkspaceOSD:
    def __init__(self, app):
        self.app = app
        self.hide_source_id = None

        load_css(OSD_CSS)

        self.window = Gtk.ApplicationWindow(application=app)
        self.window.add_css_class("osd-window")
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.set_can_focus(False)

        Gtk4LayerShell.init_for_window(self.window)
        Gtk4LayerShell.set_namespace(self.window, "workspace-osd")
        Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self.window, Gtk4LayerShell.KeyboardMode.NONE)
        Gtk4LayerShell.set_exclusive_zone(self.window, 0)
        Gtk4LayerShell.set_anchor(self.window, Gtk4LayerShell.Edge.BOTTOM, True)
        Gtk4LayerShell.set_margin(self.window, Gtk4LayerShell.Edge.BOTTOM, BOTTOM_MARGIN)

        self.pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.pill.add_css_class("osd-pill")
        self.window.set_child(self.pill)
        self.window.connect("realize", disable_input)
        self.window.connect("map", disable_input)

    def _rebuild_items(self, active_id, active_name, workspaces):
        child = self.pill.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.pill.remove(child)
            child = nxt

        if not workspaces:
            workspaces = [(active_id, active_name, 1)]

        for ws_id, ws_name, win_count in workspaces:
            item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            item.set_valign(Gtk.Align.CENTER)
            item.set_halign(Gtk.Align.CENTER)
            item.add_css_class("ws-item")

            if ws_id == active_id:
                item.add_css_class("ws-active")
            elif win_count > 0:
                item.add_css_class("ws-occupied")
            else:
                item.add_css_class("ws-empty")

            label = Gtk.Label(label=ws_name)
            label.add_css_class("ws-label")
            item.append(label)

            dot = Gtk.Box()
            dot.set_halign(Gtk.Align.CENTER)
            dot.add_css_class("ws-dot")
            item.append(dot)

            self.pill.append(item)

    def show_workspace(self, ws_id, ws_name, monitor_name, workspaces):
        select_monitor(self.window, monitor_name)
        self._rebuild_items(ws_id, ws_name, workspaces)

        if self.hide_source_id is not None:
            GLib.source_remove(self.hide_source_id)
            self.hide_source_id = None

        self.window.set_visible(True)
        self.window.present()
        self.hide_source_id = GLib.timeout_add(HIDE_DELAY_MS, self._hide)
        return GLib.SOURCE_REMOVE

    def _hide(self):
        self.hide_source_id = None
        self.window.set_visible(False)
        return GLib.SOURCE_REMOVE


def start_socket_listener(osd, initial_ws_id):
    """Watch Hyprland socket2 for workspace changes and trigger the OSD."""
    def worker():
        last_ws_id = initial_ws_id
        while True:
            path = socket2_path()
            if not path or not os.path.exists(path):
                time.sleep(1)
                continue

            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.connect(path)
                    buf = ""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        buf += chunk.decode("utf-8", errors="replace")
                        while "\n" in buf:
                            line, buf = buf.split("\n", 1)
                            line = line.strip()
                            ws_id = None
                            ws_name = None
                            monitor_name = None

                            if line.startswith("workspacev2>>"):
                                parts = line[len("workspacev2>>") :].split(",", 1)
                                if len(parts) == 2:
                                    try:
                                        ws_id = int(parts[0])
                                        ws_name = parts[1]
                                    except ValueError:
                                        pass
                            elif line.startswith("focusedmonv2>>"):
                                ws_id, ws_name, monitor_name = get_active_workspace()

                            if isinstance(ws_id, int) and ws_id > 0 and ws_id != last_ws_id:
                                last_ws_id = ws_id
                                if monitor_name is None:
                                    _, _, monitor_name = get_active_workspace()
                                workspaces = get_normal_workspaces()
                                GLib.idle_add(osd.show_workspace, ws_id, ws_name, monitor_name, workspaces)
            except OSError:
                time.sleep(1)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()


def main():
    _lock = acquire_lock(LOCK_PATH)
    os.environ.setdefault("GDK_BACKEND", "wayland")
    initial_ws_id, _, _ = get_active_workspace()

    app = Gtk.Application(application_id="dev.local.WorkspaceOSD")
    osd_holder = {}

    def on_activate(gtk_app):
        if "osd" not in osd_holder:
            osd = WorkspaceOSD(gtk_app)
            osd_holder["osd"] = osd
            start_socket_listener(osd, initial_ws_id)

    app.connect("activate", on_activate)
    app.hold()
    app.run(None)


if __name__ == "__main__":
    main()
