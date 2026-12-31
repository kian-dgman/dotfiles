#!/usr/bin/env python3
"""Fast, opaque monochrome Wayland layer-shell OSD for volume, mic, and brightness."""

import os

from layer_common import (
    GLib,
    Gtk,
    Gtk4LayerShell,
    acquire_lock,
    disable_input,
    get_active_monitor,
    load_css,
    select_monitor,
    start_json_socket,
)


UID = os.getuid()
LOCK_PATH = f"/tmp/hypr-hw-osd-{UID}.lock"
SOCK_PATH = f"/tmp/hypr-hw-osd-{UID}.sock"
HIDE_DELAY_MS = 1000
TOP_MARGIN = 12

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


class HardwareOSD:
    def __init__(self, app):
        self.app = app
        self.hide_source_id = None
        self.visible = False

        load_css(OSD_CSS)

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
        self.window.connect("realize", disable_input)
        self.window.connect("map", disable_input)

    def _set_muted_style(self, muted):
        for widget in (self.icon_label, self.text_label, self.bar):
            if muted:
                widget.add_css_class("muted")
            else:
                widget.remove_css_class("muted")

    def show_osd(self, payload):
        # Only query hyprctl on initial show so held keys stay zero-lag.
        if not self.visible:
            select_monitor(self.window, get_active_monitor())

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


def main():
    _lock = acquire_lock(LOCK_PATH)
    os.environ.setdefault("GDK_BACKEND", "wayland")

    app = Gtk.Application(application_id="dev.local.HardwareOSD")
    holder = {}

    def on_activate(gtk_app):
        if "osd" not in holder:
            osd = HardwareOSD(gtk_app)
            holder["osd"] = osd
            start_json_socket(SOCK_PATH, osd.show_osd)

    app.connect("activate", on_activate)
    app.hold()
    app.run(None)


if __name__ == "__main__":
    main()
