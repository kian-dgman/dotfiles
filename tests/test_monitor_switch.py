import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "arch", "hypr", "scripts")
)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import audio_route
import monitor_switch


class FakeCompositor:
    """In-memory Hyprland monitor state machine supporting monitor_switch IPC."""

    def __init__(self, monitors):
        self.monitors = {m["name"]: copy.deepcopy(m) for m in monitors}
        self.eval_calls = []
        self.dpms_calls = []
        self.fail_enable_for = set()
        self.fail_custom_mode_for = set()
        self.latch_dpms_off_until_retry = set()
        self._retry_seen = set()

    def get_all(self):
        return [copy.deepcopy(m) for m in self.monitors.values()]

    def apply_spec(self, spec):
        self.eval_calls.append(copy.deepcopy(spec))
        name = spec["name"]
        m = self.monitors.get(name)
        if not m:
            return False, "error: unknown monitor"

        if not spec.get("active", True):
            m["disabled"] = True
            m["mirrorOf"] = "none"
            return True, "ok"

        if name in self.fail_enable_for:
            return False, "error: failed modeset"

        has_custom = spec.get("physical_width", 0) > 0
        if has_custom and name in self.fail_custom_mode_for:
            return False, "error: invalid mode"

        m["disabled"] = False
        m["x"] = int(spec.get("x", 0))
        m["y"] = int(spec.get("y", 0))
        if has_custom:
            m["width"] = int(spec["physical_width"])
            m["height"] = int(spec["physical_height"])
            m["refreshRate"] = float(spec.get("refresh", 60.0))
        else:
            m["width"] = int(m.get("_native_w", m.get("width") or 1920))
            m["height"] = int(m.get("_native_h", m.get("height") or 1080))
            m["refreshRate"] = float(m.get("_native_r", 60.0))

        scale = spec.get("scale", 1.0)
        m["scale"] = 1.6 if isinstance(scale, str) and name.startswith("eDP-") else (1.0 if isinstance(scale, str) else float(scale))
        m["mirrorOf"] = spec.get("mirror") or "none"
        m["vrr"] = bool(spec.get("adaptive_sync", False))
        return True, "ok"

    def apply_dpms(self, action, name):
        self.dpms_calls.append((action, name))
        m = self.monitors.get(name)
        if not m:
            return False, "error: unknown monitor"
        if action == "off":
            m["dpmsStatus"] = False
            return True, "ok"
        if name in self.latch_dpms_off_until_retry and name not in self._retry_seen:
            self._retry_seen.add(name)
            return True, "ok"
        m["dpmsStatus"] = True
        return True, "ok"


def _laptop_mon(disabled=False, dpms=True):
    return {
        "name": "eDP-1",
        "description": "California Institute of Technology 0x1410",
        "model": "0x1410",
        "x": 0,
        "y": 0,
        "width": 3072,
        "height": 1920,
        "_native_w": 3072,
        "_native_h": 1920,
        "_native_r": 120.0,
        "refreshRate": 120.0,
        "scale": 1.6,
        "transform": 0,
        "disabled": disabled,
        "dpmsStatus": dpms,
        "vrr": False,
        "mirrorOf": "none",
        "colorManagementPreset": "srgb",
        "currentFormat": "XRGB8888",
        "focused": not disabled,
    }


def _tv_mon(disabled=False, dpms=True, name="HDMI-A-1"):
    return {
        "name": name,
        "description": "Samsung Electric Company SAMSUNG 0x01000E00",
        "make": "Samsung Electric Company",
        "model": "SAMSUNG",
        "x": 0,
        "y": 0,
        "width": 3840,
        "height": 2160,
        "_native_w": 3840,
        "_native_h": 2160,
        "_native_r": 60.0,
        "refreshRate": 60.0,
        "scale": 2.0,
        "transform": 0,
        "disabled": disabled,
        "dpmsStatus": dpms,
        "vrr": False,
        "mirrorOf": "none",
        "colorManagementPreset": "srgb",
        "currentFormat": "XRGB8888",
        "focused": not disabled,
    }


class MonitorSwitchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hypr_dir = os.path.join(self.tmp.name, "hypr")
        self.nwg_dir = os.path.join(self.tmp.name, "nwg-displays")
        self.runtime_dir = os.path.join(self.tmp.name, "run")
        os.makedirs(self.hypr_dir, exist_ok=True)
        os.makedirs(self.nwg_dir, exist_ok=True)
        os.makedirs(self.runtime_dir, exist_ok=True)

        self.patches = [
            mock.patch.object(monitor_switch, "HYPR_DIR", self.hypr_dir),
            mock.patch.object(monitor_switch, "MONITORS_LUA", os.path.join(self.hypr_dir, "monitors.lua")),
            mock.patch.object(monitor_switch, "MONITORS_CONF", os.path.join(self.hypr_dir, "monitors.conf")),
            mock.patch.object(monitor_switch, "NWG_DIR", self.nwg_dir),
            mock.patch.object(monitor_switch, "NWG_CONFIG", os.path.join(self.nwg_dir, "config")),
            mock.patch.object(monitor_switch, "NWG_PROFILES_DIR", os.path.join(self.nwg_dir, "profiles")),
            mock.patch.object(monitor_switch, "NWG_ACTIVE_PROFILE", os.path.join(self.nwg_dir, "active_profile.json")),
            mock.patch.object(monitor_switch, "MONITOR_CACHE_FILE", os.path.join(self.nwg_dir, "monitors_cache.json")),
            mock.patch.object(monitor_switch, "TOPOLOGY_PROFILES_FILE", os.path.join(self.nwg_dir, "topology_profiles.json")),
            mock.patch.object(monitor_switch, "MONITOR_BLUETOOTH_FILE", os.path.join(self.nwg_dir, "monitor_bluetooth.json")),
            mock.patch.object(monitor_switch, "get_runtime_dir", return_value=self.runtime_dir),
            mock.patch.object(monitor_switch, "_notify_swaync_sync"),
            mock.patch.object(monitor_switch.time, "sleep"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _wire_compositor(self, comp):
        return (
            mock.patch.object(monitor_switch, "get_monitors_all", side_effect=comp.get_all),
            mock.patch.object(monitor_switch, "apply_monitor_spec", side_effect=comp.apply_spec),
            mock.patch.object(monitor_switch, "apply_dpms", side_effect=comp.apply_dpms),
        )

    def test_unplug_hdmi_when_hyprland_auto_enables_edp_with_dpms_off(self):
        # Switched to TV, then HDMI unplugged and Hyprland auto-enables eDP-1 with dpmsStatus=False.
        comp = FakeCompositor([_laptop_mon(disabled=False, dpms=False)])
        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness") as bright_mock,
            mock.patch.object(audio_route, "sync_audio_for_monitors") as audio_mock,
        ):
            monitor_switch.sync_monitors()

        live = comp.monitors["eDP-1"]
        self.assertFalse(live["disabled"])
        self.assertTrue(live["dpmsStatus"])
        self.assertIn(("on", "eDP-1"), comp.dpms_calls)
        bright_mock.assert_called_once()
        audio_mock.assert_called_once()
        self.assertEqual(audio_mock.call_args[0][1], "laptop")

    def test_unplug_hdmi_when_edp_disabled_retries_preferred_and_dpms(self):
        comp = FakeCompositor([_laptop_mon(disabled=True, dpms=False)])
        comp.fail_custom_mode_for.add("eDP-1")
        comp.latch_dpms_off_until_retry.add("eDP-1")

        # Save a custom mode first so the first apply hits fail_custom_mode_for and triggers preferred fallback.
        monitor_switch.ensure_default_profiles()
        monitor_switch.update_topology_store(
            [_laptop_mon()],
            "laptop",
            [monitor_switch.spec_from_live_monitor(_laptop_mon())],
        )

        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness") as bright_mock,
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
        ):
            monitor_switch.sync_monitors()

        live = comp.monitors["eDP-1"]
        self.assertFalse(live["disabled"])
        self.assertTrue(live["dpmsStatus"])
        self.assertGreaterEqual(len(comp.eval_calls), 2)
        self.assertEqual(comp.eval_calls[-1]["physical_width"], 0)
        self.assertEqual(comp.dpms_calls.count(("on", "eDP-1")), 2)
        bright_mock.assert_called_once()

    def test_external_enable_failure_never_disables_laptop(self):
        comp = FakeCompositor([_laptop_mon(disabled=False, dpms=True), _tv_mon(disabled=True, dpms=False)])
        comp.fail_enable_for.add("HDMI-A-1")
        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
        ):
            monitor_switch.sync_monitors()

        self.assertFalse(comp.monitors["eDP-1"]["disabled"])
        self.assertTrue(comp.monitors["eDP-1"]["dpmsStatus"])
        self.assertNotIn(("off", "eDP-1"), comp.dpms_calls)

    def test_full_switching_round_trip_and_audio_routing(self):
        state = {
            "hdmi_plugged": False,
            "card_profile": "pro-audio",
            "default_sink": "alsa_output.pci-0000_04_00.6.HiFi__Speaker__sink",
        }
        spk_sink = {
            "name": "alsa_output.pci-0000_04_00.6.HiFi__Speaker__sink",
            "description": "Built-in Audio Speaker",
            "properties": {
                "device.icon_name": "audio-speakers",
                "device.bus": "pci",
                "device.form_factor": "internal",
                "device.name": "alsa_card.pci-0000_04_00.6",
            },
            "ports": [{"name": "[Out] Speaker", "type": "Speaker", "availability": "availability unknown"}],
            "active_port": "[Out] Speaker",
        }

        def list_cards():
            avail = "available" if state["hdmi_plugged"] else "not available"
            return [{
                "name": "alsa_card.pci-0000_04_00.1",
                "active_profile": state["card_profile"],
                "profiles": {
                    "off": {"sinks": 0, "priority": 0, "available": True},
                    "pro-audio": {"sinks": 1, "priority": 1, "available": True},
                    "HiFi": {"sinks": 1, "priority": 10300, "available": True},
                },
                "ports": {
                    "[Out] HDMI1": {
                        "type": "HDMI",
                        "availability": avail,
                        "properties": {"port.type": "hdmi", "device.product.name": "SAMSUNG"},
                        "profiles": ["HiFi"],
                    }
                },
            }]

        def list_sinks():
            sinks = [spk_sink]
            if state["card_profile"] == "HiFi":
                avail = "available" if state["hdmi_plugged"] else "not available"
                sinks.append({
                    "name": "alsa_output.pci-0000_04_00.1.HiFi__HDMI1__sink",
                    "description": "HDMI / DisplayPort 1 Output",
                    "properties": {
                        "device.icon_name": "video-display",
                        "device.bus": "pci",
                        "device.name": "alsa_card.pci-0000_04_00.1",
                    },
                    "ports": [{"name": "[Out] HDMI1", "type": "HDMI", "availability": avail}],
                    "active_port": "[Out] HDMI1",
                })
            return sinks

        def set_profile(_c, prof):
            state["card_profile"] = prof
            return True

        def set_default(sink_name):
            state["default_sink"] = sink_name
            return True

        comp = FakeCompositor([_laptop_mon()])
        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "list_cards", side_effect=list_cards),
            mock.patch.object(audio_route, "list_sinks", side_effect=list_sinks),
            mock.patch.object(audio_route, "get_default_sink", side_effect=lambda: state["default_sink"]),
            mock.patch.object(audio_route, "set_default_sink", side_effect=set_default),
            mock.patch.object(audio_route, "set_card_profile", side_effect=set_profile),
            mock.patch.object(audio_route.time, "sleep"),
        ):
            # 1. Boot on laptop
            monitor_switch.sync_monitors()
            self.assertFalse(comp.monitors["eDP-1"]["disabled"])
            self.assertEqual(state["default_sink"], spk_sink["name"])

            # 2. Plug in TV -> external mode + HDMI audio
            state["hdmi_plugged"] = True
            comp.monitors["HDMI-A-1"] = _tv_mon(disabled=True, dpms=False)
            monitor_switch.sync_monitors()
            self.assertTrue(comp.monitors["eDP-1"]["disabled"])
            self.assertFalse(comp.monitors["HDMI-A-1"]["disabled"])
            self.assertTrue(comp.monitors["HDMI-A-1"]["dpmsStatus"])
            self.assertEqual(state["default_sink"], "alsa_output.pci-0000_04_00.1.HiFi__HDMI1__sink")

            # 3. Switch to extend -> both active, HDMI audio stays
            self.assertEqual(monitor_switch.apply_mode("extend"), 0)
            self.assertFalse(comp.monitors["eDP-1"]["disabled"])
            self.assertFalse(comp.monitors["HDMI-A-1"]["disabled"])
            self.assertEqual(comp.monitors["eDP-1"]["mirrorOf"], "none")
            self.assertEqual(state["default_sink"], "alsa_output.pci-0000_04_00.1.HiFi__HDMI1__sink")

            # 4. Switch to mirror -> eDP-1 mirrors HDMI-A-1
            self.assertEqual(monitor_switch.apply_mode("mirror"), 0)
            self.assertEqual(comp.monitors["eDP-1"]["mirrorOf"], "HDMI-A-1")

            # 5. Switch to laptop while TV still connected -> TV disabled, speaker audio
            self.assertEqual(monitor_switch.apply_mode("laptop"), 0)
            self.assertFalse(comp.monitors["eDP-1"]["disabled"])
            self.assertTrue(comp.monitors["HDMI-A-1"]["disabled"])
            self.assertEqual(comp.monitors["eDP-1"]["mirrorOf"], "none")
            self.assertEqual(state["default_sink"], spk_sink["name"])

            # 6. Switch back to external -> TV active, eDP-1 disabled, HDMI audio
            self.assertEqual(monitor_switch.apply_mode("external"), 0)
            self.assertTrue(comp.monitors["eDP-1"]["disabled"])
            self.assertFalse(comp.monitors["HDMI-A-1"]["disabled"])
            self.assertEqual(state["default_sink"], "alsa_output.pci-0000_04_00.1.HiFi__HDMI1__sink")

            # 7. Abruptly unplug HDMI -> eDP-1 returns active + DPMS on, speaker audio restored
            state["hdmi_plugged"] = False
            del comp.monitors["HDMI-A-1"]
            monitor_switch.sync_monitors()
            self.assertFalse(comp.monitors["eDP-1"]["disabled"])
            self.assertTrue(comp.monitors["eDP-1"]["dpmsStatus"])
            self.assertEqual(state["default_sink"], spk_sink["name"])

            # Verify monitors.lua contains only eDP-1 enabled
            with open(monitor_switch.MONITORS_LUA, "r", encoding="utf-8") as f:
                lua_txt = f.read()
            self.assertIn('output = "eDP-1"', lua_txt)
            self.assertNotIn("disabled = true", lua_txt)

    def test_nwg_displays_apply_and_status_payload(self):
        comp = FakeCompositor([
            _tv_mon(disabled=False, dpms=True),
            {**_laptop_mon(disabled=False, dpms=True), "x": 1920, "y": 0},
        ])
        with open(monitor_switch.MONITORS_LUA, "w", encoding="utf-8") as f:
            f.write("-- Generated by nwg-displays\n")

        status = monitor_switch.build_status_payload(comp.get_all(), lid_closed=False)
        self.assertEqual(status["mode"], "extend")
        self.assertEqual(status["available_modes"], ["external", "extend", "mirror", "laptop"])

        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(audio_route, "sync_audio_for_monitors") as audio_mock,
        ):
            monitor_switch.sync_from_nwg_apply()

        with open(monitor_switch.MONITORS_LUA, "r", encoding="utf-8") as f:
            header = f.readline()
        self.assertIn("Generated by monitor_switch.py (profile: extend)", header)
        store = monitor_switch.load_topology_store()
        tkey = monitor_switch.topology_key(comp.get_all())
        self.assertEqual(store["topologies"][tkey]["mode"], "extend")
        audio_mock.assert_called_once()

    def test_daemon_socket_loop_handles_hotplug_and_nwg_reload(self):
        import socket as pysocket

        srv_sock, cli_sock = pysocket.socketpair()
        self.addCleanup(srv_sock.close)
        self.addCleanup(cli_sock.close)

        class FakeSocketWrapper:
            def __init__(self, sock):
                self._sock = sock

            def connect(self, _addr):
                return None

            def fileno(self):
                return self._sock.fileno()

            def recv(self, n):
                return self._sock.recv(n)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        comp = FakeCompositor([_laptop_mon()])
        c1, c2, c3 = self._wire_compositor(comp)
        sync_calls = []

        def record_sync(*args, **kwargs):
            sync_calls.append((len(comp.monitors), kwargs.get("require_dpms_on", True)))
            monitor_switch._sync_monitors_impl(comp.get_all(), *args, **kwargs)
            if len(sync_calls) == 1:
                comp.monitors["HDMI-A-1"] = _tv_mon(disabled=True, dpms=False)
                cli_sock.sendall(b"monitoraddedv2>>2,HDMI-A-1,Samsung\n")
            elif len(sync_calls) == 2:
                del comp.monitors["HDMI-A-1"]
                cli_sock.sendall(b"monitorremovedv2>>2,HDMI-A-1,Samsung\n")
            elif len(sync_calls) >= 3:
                cli_sock.close()

        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "get_socket2_path", return_value="/tmp/fake-sock2"),
            mock.patch.object(monitor_switch, "_start_sleep_watcher", return_value={"proc": None, "stop": False}),
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
            mock.patch.object(monitor_switch, "sync_monitors", side_effect=record_sync),
            mock.patch("socket.socket", return_value=FakeSocketWrapper(srv_sock)),
        ):
            monitor_switch.run_daemon()

        self.assertEqual(len(sync_calls), 3)
        self.assertTrue(all(req_dpms for _cnt, req_dpms in sync_calls))
        self.assertFalse(comp.monitors["eDP-1"]["disabled"])
        self.assertTrue(comp.monitors["eDP-1"]["dpmsStatus"])

    def test_hud_menu_relocates_window_across_monitor_switch(self):
        import hud_menu

        menu = hud_menu.HudMenu.__new__(hud_menu.HudMenu)
        menu.visible = True
        menu.active_view = "display"
        menu.busy = False
        menu._current_monitor = "HDMI-A-1"
        menu._display_available_modes = {"external", "laptop"}

        events = []

        class FakeWin:
            def __init__(self, name):
                self.name = name
                self._visible = True

            def get_visible(self):
                return self._visible

            def set_visible(self, val):
                self._visible = val
                events.append((self.name, "visible", val))

            def present(self):
                events.append((self.name, "present"))

        menu.backdrop = FakeWin("backdrop")
        menu.window = FakeWin("window")
        menu._append_status = lambda *_a, **_k: None
        menu._render_display = lambda *_a, **_k: events.append(("render",))

        def fake_run_async(work_fn, on_done):
            on_done(work_fn())

        menu._run_async = fake_run_async

        with (
            mock.patch.object(hud_menu, "run_cmd", return_value=(0, "", "")),
            mock.patch.object(hud_menu, "query_display_status", return_value=(True, {"mode": "laptop", "available_modes": ["laptop"], "monitors": []}, "")),
            mock.patch.object(hud_menu, "get_active_monitor", return_value="eDP-1", create=True),
            mock.patch.object(hud_menu, "select_monitor", side_effect=lambda w, m: events.append(("select", w.name, m)), create=True),
        ):
            menu._set_display_mode("laptop")

        self.assertEqual(menu._current_monitor, "eDP-1")
        self.assertEqual(
            events,
            [
                ("window", "visible", False),
                ("backdrop", "visible", False),
                ("select", "backdrop", "eDP-1"),
                ("select", "window", "eDP-1"),
                ("render",),
                ("backdrop", "visible", True),
                ("backdrop", "present"),
                ("window", "visible", True),
                ("window", "present"),
            ],
        )

    def test_clamshell_preserves_saved_mode_and_notifies_swaync(self):
        comp = FakeCompositor([_laptop_mon(), _tv_mon()])
        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
            mock.patch.object(monitor_switch, "_notify_swaync_sync") as swaync_mock,
        ):
            with mock.patch.object(monitor_switch, "is_lid_closed", return_value=False):
                self.assertEqual(monitor_switch.apply_mode("extend"), 0)

            swaync_mock.reset_mock()
            with mock.patch.object(monitor_switch, "is_lid_closed", return_value=True):
                monitor_switch.handle_lid_closed()
            self.assertTrue(comp.monitors["eDP-1"]["disabled"])
            self.assertFalse(comp.monitors["HDMI-A-1"]["disabled"])
            swaync_mock.assert_called_once()

            swaync_mock.reset_mock()
            with mock.patch.object(monitor_switch, "is_lid_closed", return_value=False):
                monitor_switch.handle_lid_open()
            self.assertFalse(comp.monitors["eDP-1"]["disabled"])
            self.assertTrue(comp.monitors["eDP-1"]["dpmsStatus"])
            swaync_mock.assert_called_once()

    def test_clamshell_unplugged_triggers_suspend(self):
        comp = FakeCompositor([_laptop_mon()])
        c1, c2, c3 = self._wire_compositor(comp)
        with (
            c1, c2, c3,
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=True),
            mock.patch.object(monitor_switch, "trigger_lid_suspend") as susp_mock,
        ):
            monitor_switch.sync_monitors()
            susp_mock.assert_called_once()

    def test_dpms_on_active_and_multi_backlight_restore(self):
        # 1. All monitors active + DPMS on -> skips _recover_wake, still checks brightness
        with (
            mock.patch.object(monitor_switch, "get_monitors_all", return_value=[_laptop_mon(disabled=False, dpms=True)]),
            mock.patch.object(monitor_switch, "_recover_wake") as rec_mock,
            mock.patch.object(monitor_switch, "ensure_visible_brightness") as bright_mock,
        ):
            monitor_switch.dpms_on_active()
            rec_mock.assert_not_called()
            bright_mock.assert_called_once_with(restore_kbd=True)

        # 2. Zero active monitors (all disabled) -> triggers _recover_wake
        with (
            mock.patch.object(monitor_switch, "get_monitors_all", return_value=[_laptop_mon(disabled=True, dpms=False)]),
            mock.patch.object(monitor_switch, "_recover_wake") as rec_mock,
        ):
            monitor_switch.dpms_on_active()
            rec_mock.assert_called_once()

        # 3. ensure_visible_brightness checks ALL backlight devices (e.g. amdgpu_bl1 > 1, nvidia_wmi_ec_backlight == 0)
        bl_root = os.path.join(self.tmp.name, "backlight")
        dev1 = os.path.join(bl_root, "amdgpu_bl1")
        dev2 = os.path.join(bl_root, "nvidia_wmi_ec_backlight")
        os.makedirs(dev1)
        os.makedirs(dev2)
        with open(os.path.join(dev1, "brightness"), "w") as f:
            f.write("120\n")
        with open(os.path.join(dev2, "brightness"), "w") as f:
            f.write("0\n")

        calls = []

        def fake_bctl(args):
            calls.append(list(args))
            if "-d" in args and "nvidia_wmi_ec_backlight" in args and "-r" in args:
                # Simulate -r leaving value at 0 so 50% fallback triggers.
                with open(os.path.join(dev2, "brightness"), "w") as f:
                    f.write("0\n")
            elif "-d" in args and "nvidia_wmi_ec_backlight" in args and "50%" in args:
                with open(os.path.join(dev2, "brightness"), "w") as f:
                    f.write("128\n")

        with (
            mock.patch.object(monitor_switch, "BACKLIGHT_GLOB", os.path.join(bl_root, "*", "brightness")),
            mock.patch.object(monitor_switch, "KBD_BACKLIGHT_BRIGHTNESS", os.path.join(self.tmp.name, "kbd")),
            mock.patch.object(monitor_switch.shutil, "which", return_value="/usr/bin/brightnessctl"),
            mock.patch.object(monitor_switch, "_run_brightnessctl", side_effect=fake_bctl),
        ):
            monitor_switch.ensure_visible_brightness(restore_kbd=False)

        self.assertEqual(
            calls,
            [
                ["-d", "nvidia_wmi_ec_backlight", "-r"],
                ["-d", "nvidia_wmi_ec_backlight", "set", "50%"],
            ],
        )

    def _write_bt_rules(self, rules):
        path = os.path.join(self.nwg_dir, "monitor_bluetooth.json")
        with open(path, "w") as f:
            json.dump(rules, f)

    def _lg_mon(self, disabled=False, dpms=True, name="DP-2"):
        mon = _tv_mon(disabled=disabled, dpms=dpms, name=name)
        mon["description"] = "LG Electronics LG HDR 4K 0x0004B9B2"
        mon["make"] = "LG Electronics"
        mon["model"] = "LG HDR 4K"
        return mon

    def test_bluetooth_autoconnect_and_disconnect_lifecycle(self):
        mac = "30:FD:38:00:D6:AE"
        self._write_bt_rules([{
            "monitor": "LG Electronics LG HDR 4K 0x0004B9B2",
            "mac": mac.lower(),
            "disconnect_on_unplug": True,
        }])
        bt_state = {"powered": True, "connected": False, "spawned": []}

        def fake_run_bt(args, timeout=3):
            if args == ["show"]:
                return 0, f"Controller AA:BB:CC:DD:EE:FF\n\tPowered: {'yes' if bt_state['powered'] else 'no'}\n"
            if args == ["info", mac]:
                return 0, f"Device {mac}\n\tConnected: {'yes' if bt_state['connected'] else 'no'}\n\tBREDR.Connected: no\n"
            return 1, ""

        def fake_spawn_bt(args):
            bt_state["spawned"].append(list(args))
            if args == ["connect", mac]:
                bt_state["connected"] = True
            elif args == ["disconnect", mac]:
                bt_state["connected"] = False

        now = [100.0]
        with (
            mock.patch.object(monitor_switch.shutil, "which", return_value="/usr/bin/bluetoothctl"),
            mock.patch.object(monitor_switch, "_run_bluetoothctl", side_effect=fake_run_bt),
            mock.patch.object(monitor_switch, "_spawn_bluetoothctl", side_effect=fake_spawn_bt),
            mock.patch.object(monitor_switch.time, "monotonic", side_effect=lambda: now[0]),
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
        ):
            # 1. Away from LG monitor: manually connected speaker is never disconnected.
            bt_state["connected"] = True
            comp = FakeCompositor([_laptop_mon()])
            c1, c2, c3 = self._wire_compositor(comp)
            with c1, c2, c3:
                monitor_switch.sync_monitors()
            self.assertEqual(bt_state["spawned"], [])
            self.assertTrue(bt_state["connected"])

            # 2. Plug LG monitor with BT powered off -> skip connect.
            bt_state["connected"] = False
            bt_state["powered"] = False
            comp = FakeCompositor([_laptop_mon(), self._lg_mon(disabled=True, dpms=False)])
            c1, c2, c3 = self._wire_compositor(comp)
            with c1, c2, c3:
                monitor_switch.sync_monitors()
            self.assertEqual(bt_state["spawned"], [])

            # 3. Wake/hotplug with BT powered on -> connects speaker.
            bt_state["powered"] = True
            with c1, c2, c3:
                monitor_switch.sync_monitors(force_modeset=True)
            self.assertEqual(bt_state["spawned"], [["connect", mac]])
            self.assertTrue(bt_state["connected"])

            # 4. Immediate wake retries / already-connected -> no duplicate connect.
            now[0] = 101.0
            bt_state["connected"] = False  # Simulate connection still settling within cooldown.
            with c1, c2, c3:
                monitor_switch.sync_monitors(force_modeset=True)
            self.assertEqual(bt_state["spawned"], [["connect", mac]])

            # 5. Laptop mode while LG stays physically plugged in -> neither connects nor disconnects.
            bt_state["connected"] = True
            with c1, c2, c3:
                self.assertEqual(monitor_switch.apply_mode("laptop"), 0)
            self.assertEqual(bt_state["spawned"], [["connect", mac]])

            # 6. Immediate unplug (still within connect cooldown) -> disconnects speaker!
            now[0] = 102.0
            comp_unplugged = FakeCompositor([_laptop_mon(disabled=True, dpms=False)])
            u1, u2, u3 = self._wire_compositor(comp_unplugged)
            with u1, u2, u3:
                monitor_switch.sync_monitors()
            self.assertEqual(bt_state["spawned"], [["connect", mac], ["disconnect", mac]])
            self.assertFalse(bt_state["connected"])

            # 7. Subsequent laptop sync when speaker was reconnected manually -> stays connected.
            now[0] = 120.0
            bt_state["connected"] = True
            with u1, u2, u3:
                monitor_switch.sync_monitors()
            self.assertEqual(bt_state["spawned"], [["connect", mac], ["disconnect", mac]])

    def test_bluetooth_rules_validation_dry_run_and_shared_mac(self):
        mac = "30:FD:38:00:D6:AE"
        self._write_bt_rules([
            {"monitor": "LG Electronics LG HDR 4K 0x0004B9B2", "mac": mac},
            {"monitor": "Samsung Electric Company SAMSUNG 0x01000E00", "mac": mac},
            {"monitor": "", "mac": mac},
            {"monitor": "Bad Mac", "mac": "not-a-mac"},
            "invalid-entry",
        ])
        rules = monitor_switch.load_monitor_bluetooth_rules()
        self.assertEqual(len(rules), 2)

        spawned = []
        with (
            mock.patch.object(monitor_switch.shutil, "which", return_value="/usr/bin/bluetoothctl"),
            mock.patch.object(monitor_switch, "_run_bluetoothctl", return_value=(0, f"Powered: yes\nConnected: yes\n")),
            mock.patch.object(monitor_switch, "_spawn_bluetoothctl", side_effect=lambda a: spawned.append(list(a))),
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "ensure_visible_brightness"),
            mock.patch.object(audio_route, "sync_audio_for_monitors"),
        ):
            # Dry-run never triggers Bluetooth actions or state writes.
            comp_both = FakeCompositor([_laptop_mon(), self._lg_mon(name="DP-2"), _tv_mon(name="HDMI-A-1")])
            c1, c2, c3 = self._wire_compositor(comp_both)
            with c1, c2, c3:
                monitor_switch.sync_monitors(dry_run=True)
            self.assertEqual(spawned, [])
            self.assertFalse(os.path.exists(monitor_switch._bt_state_path()))

            # Activate both LG and TV sharing the same MAC.
            with c1, c2, c3:
                monitor_switch.sync_monitors()
            self.assertEqual(spawned, [])  # Already connected.

            # Unplug LG while Samsung TV still shares the same MAC -> must NOT disconnect.
            comp_tv_only = FakeCompositor([_laptop_mon(), _tv_mon(name="HDMI-A-1")])
            t1, t2, t3 = self._wire_compositor(comp_tv_only)
            with t1, t2, t3:
                monitor_switch.sync_monitors()
            self.assertEqual(spawned, [])

            # Unplug Samsung TV too -> now disconnects the shared MAC.
            comp_lap = FakeCompositor([_laptop_mon()])
            l1, l2, l3 = self._wire_compositor(comp_lap)
            with l1, l2, l3:
                monitor_switch.sync_monitors()
            self.assertEqual(spawned, [["disconnect", mac]])


if __name__ == "__main__":
    unittest.main()
