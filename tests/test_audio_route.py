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
import hud_menu
import monitor_switch


def make_hdmi_card(
    active_profile="HiFi",
    hdmi1_avail="available",
    hdmi1_prod="SAMSUNG",
    hdmi2_avail="not available",
    hdmi2_prod="",
):
    hdmi1_props = {
        "port.type": "hdmi",
        "device.icon_name": "video-display",
        "card.profile.port": "1",
    }
    if hdmi1_prod:
        hdmi1_props["device.product.name"] = hdmi1_prod

    hdmi2_props = {
        "port.type": "hdmi",
        "device.icon_name": "video-display",
        "card.profile.port": "0",
    }
    if hdmi2_prod:
        hdmi2_props["device.product.name"] = hdmi2_prod

    return {
        "index": 157,
        "name": "alsa_card.pci-0000_04_00.1",
        "properties": {
            "object.id": "97",
            "device.name": "alsa_card.pci-0000_04_00.1",
            "device.product.name": "Radeon High Definition Audio Controller",
        },
        "profiles": {
            "off": {"description": "Off", "sinks": 0, "sources": 0, "priority": 0, "available": True},
            "HiFi": {"description": "Play HiFi quality Music", "sinks": 2, "sources": 0, "priority": 10300, "available": True},
            "pro-audio": {"description": "Pro Audio", "sinks": 2, "sources": 0, "priority": 1, "available": True},
        },
        "active_profile": active_profile,
        "ports": {
            "[Out] HDMI2": {
                "description": "HDMI / DisplayPort 2 Output",
                "type": "HDMI",
                "priority": 1200,
                "availability": hdmi2_avail,
                "properties": hdmi2_props,
                "profiles": ["HiFi"],
            },
            "[Out] HDMI1": {
                "description": "HDMI / DisplayPort 1 Output",
                "type": "HDMI",
                "priority": 1100,
                "availability": hdmi1_avail,
                "properties": hdmi1_props,
                "profiles": ["HiFi"],
            },
        },
    }


def make_speaker_sink():
    return {
        "name": "alsa_output.pci-0000_04_00.6.HiFi__Speaker__sink",
        "description": "Built-in Audio Speaker",
        "mute": False,
        "volume": {"front-left": {"value_percent": "62%"}},
        "properties": {
            "device.icon_name": "audio-speakers",
            "device.bus": "pci",
            "device.form_factor": "internal",
            "device.name": "alsa_card.pci-0000_04_00.6",
            "device.id": "96",
            "device.profile.name": "HiFi: Speaker: sink",
        },
        "ports": [
            {
                "name": "[Out] Speaker",
                "description": "Speaker",
                "type": "Speaker",
                "availability": "availability unknown",
            }
        ],
        "active_port": "[Out] Speaker",
    }


def make_hdmi_sink(port_num=1, availability="available", pro=False):
    if pro:
        pcm = 3 if port_num == 1 else 7
        return {
            "name": f"alsa_output.pci-0000_04_00.1.pro-output-{pcm}",
            "description": f"Radeon High Definition Audio Controller Pro {pcm}",
            "mute": False,
            "volume": {"aux0": {"value_percent": "50%"}},
            "properties": {
                "device.icon_name": "audio-card-analog",
                "device.bus": "pci",
                "device.name": "alsa_card.pci-0000_04_00.1",
                "device.id": "97",
                "device.profile.pro": "true",
                "alsa.name": f"HDMI {port_num - 1}",
                "node.nick": f"HDMI {port_num - 1}",
            },
            "ports": [],
            "active_port": None,
        }
    return {
        "name": f"alsa_output.pci-0000_04_00.1.HiFi__HDMI{port_num}__sink",
        "description": f"Radeon High Definition Audio Controller HDMI / DisplayPort {port_num} Output (Stereo)",
        "mute": False,
        "volume": {"front-left": {"value_percent": "27%"}},
        "properties": {
            "device.icon_name": "video-display",
            "device.bus": "pci",
            "device.name": "alsa_card.pci-0000_04_00.1",
            "device.id": "97",
            "device.product.name": "Radeon High Definition Audio Controller",
            "device.profile.name": f"HiFi: HDMI{port_num}: sink",
            "node.nick": f"HDMI {port_num - 1}",
            "alsa.name": f"HDMI {port_num - 1}",
        },
        "ports": [
            {
                "name": f"[Out] HDMI{port_num}",
                "description": f"HDMI / DisplayPort {port_num} Output",
                "type": "HDMI",
                "priority": 1100 if port_num == 1 else 1200,
                "availability": availability,
            }
        ],
        "active_port": f"[Out] HDMI{port_num}",
    }


def make_wired_headphones_sink():
    return {
        "name": "alsa_output.pci-0000_04_00.6.HiFi__Headphones__sink",
        "description": "Built-in Audio Headphones",
        "properties": {
            "device.icon_name": "audio-headphones",
            "device.bus": "pci",
            "device.name": "alsa_card.pci-0000_04_00.6",
            "device.profile.name": "HiFi: Headphones: sink",
        },
        "ports": [
            {"name": "[Out] Headphones", "type": "Headphones", "availability": "available"}
        ],
        "active_port": "[Out] Headphones",
    }


def make_usb_sink():
    return {
        "name": "alsa_output.usb-FiiO_USB_DAC-00.analog-stereo",
        "description": "FiiO USB DAC Analog Stereo",
        "properties": {
            "device.icon_name": "audio-card-usb",
            "device.bus": "usb",
        },
        "ports": [{"name": "analog-output", "availability": "availability unknown"}],
        "active_port": "analog-output",
    }


def make_bluetooth_sink():
    return {
        "name": "bluez_output.AA_BB_CC_DD_EE_FF.1",
        "description": "WH-1000XM5",
        "properties": {
            "device.icon_name": "audio-headset",
            "device.bus": "bluetooth",
            "device.api": "bluez5",
        },
        "ports": [],
        "active_port": None,
    }


def make_monitors(ext_active=True, ext_model="SAMSUNG", ext_desc="Samsung Electric Company SAMSUNG 0x01000E00", laptop_active=False):
    mons = [
        {
            "name": "eDP-1",
            "description": "California Institute of Technology 0x1410",
            "model": "0x1410",
            "disabled": not laptop_active,
            "focused": not ext_active,
        }
    ]
    if ext_active is not None:
        mons.append({
            "name": "DP-2",
            "description": ext_desc,
            "make": "Samsung Electric Company",
            "model": ext_model,
            "disabled": not ext_active,
            "focused": ext_active,
        })
    return mons


class AudioRouteUnitTests(unittest.TestCase):
    def test_classification_tiers(self):
        cards_idx = audio_route.index_cards([make_hdmi_card()])
        self.assertEqual(audio_route.classify_sink(make_wired_headphones_sink(), cards_idx), "wired")
        self.assertEqual(audio_route.classify_sink(make_usb_sink(), cards_idx), "wired")
        self.assertEqual(audio_route.classify_sink(make_bluetooth_sink(), cards_idx), "bluetooth")
        self.assertEqual(audio_route.classify_sink(make_hdmi_sink(1), cards_idx), "hdmi")
        self.assertEqual(audio_route.classify_sink(make_hdmi_sink(1, pro=True), cards_idx), "hdmi")
        self.assertEqual(audio_route.classify_sink(make_speaker_sink(), cards_idx), "internal")

    def test_availability_and_hud_filtering(self):
        card = make_hdmi_card(hdmi1_avail="available", hdmi2_avail="not available")
        cards_idx = audio_route.index_cards([card])
        s_hdmi1 = make_hdmi_sink(1, availability="available")
        s_hdmi2 = make_hdmi_sink(2, availability="not available")
        s_spk = make_speaker_sink()

        self.assertTrue(audio_route.is_sink_available(s_hdmi1, cards_idx))
        self.assertFalse(audio_route.is_sink_available(s_hdmi2, cards_idx))
        self.assertTrue(audio_route.is_sink_available(s_spk, cards_idx))
        self.assertEqual(audio_route.audio_icon(s_hdmi1, cards_index=cards_idx), "󰍹")
        self.assertEqual(audio_route.sink_label(s_hdmi1, cards_idx), "SAMSUNG (HDMI1)")

        parsed = hud_menu._parse_audio_devices(
            json.dumps([s_spk, s_hdmi2, s_hdmi1]),
            s_spk["name"],
            is_source=False,
            cards_index=cards_idx,
        )
        names = [d["name"] for d in parsed]
        self.assertIn(s_hdmi1["name"], names)
        self.assertIn(s_spk["name"], names)
        self.assertNotIn(s_hdmi2["name"], names)

    def test_pro_audio_upgrades_to_hifi_and_routes_hdmi(self):
        state = {
            "profile": "pro-audio",
            "default": make_speaker_sink()["name"],
            "poll": 0,
        }

        def get_cards():
            return [make_hdmi_card(active_profile=state["profile"])]

        def get_sinks():
            if state["profile"] == "pro-audio":
                return [make_speaker_sink(), make_hdmi_sink(1, pro=True), make_hdmi_sink(2, pro=True)]
            state["poll"] += 1
            if state["poll"] < 2:
                return [make_speaker_sink()]
            return [
                make_speaker_sink(),
                make_hdmi_sink(2, availability="not available"),
                make_hdmi_sink(1, availability="available"),
            ]

        def set_profile(card, prof):
            self.assertEqual(card, "alsa_card.pci-0000_04_00.1")
            self.assertEqual(prof, "HiFi")
            state["profile"] = prof
            return True

        def set_default(sink_name):
            state["default"] = sink_name
            return True

        res = audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=True),
            "external",
            audio_preference="auto",
            list_cards_fn=get_cards,
            list_sinks_fn=get_sinks,
            get_default_sink_fn=lambda: state["default"],
            set_default_sink_fn=set_default,
            set_card_profile_fn=set_profile,
            sleep_fn=lambda _t: None,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(state["profile"], "HiFi")
        self.assertEqual(state["default"], "alsa_output.pci-0000_04_00.1.HiFi__HDMI1__sink")

    def test_acp_profile_choice_and_unavailable_card_untouched(self):
        acp_card = {
            "name": "alsa_card.pci-0000_00_1f.3",
            "active_profile": "off",
            "profiles": {
                "off": {"sinks": 0, "priority": 0, "available": True},
                "pro-audio": {"sinks": 2, "priority": 1, "available": True},
                "output:hdmi-surround": {"sinks": 1, "priority": 5800, "available": True},
                "output:hdmi-stereo": {"sinks": 1, "priority": 5900, "available": True},
                "output:hdmi-stereo-extra1": {"sinks": 1, "priority": 6000, "available": True},
            },
            "ports": {
                "hdmi-output-0": {
                    "type": "HDMI",
                    "availability": "available",
                    "properties": {"port.type": "hdmi"},
                    "profiles": ["output:hdmi-stereo", "output:hdmi-surround"],
                },
                "hdmi-output-1": {
                    "type": "HDMI",
                    "availability": "not available",
                    "properties": {"port.type": "hdmi"},
                    "profiles": ["output:hdmi-stereo-extra1"],
                },
            },
        }
        self.assertEqual(audio_route.choose_best_hdmi_profile(acp_card), "output:hdmi-stereo")

        unplugged_card = make_hdmi_card(active_profile="pro-audio", hdmi1_avail="not available", hdmi2_avail="not available")
        self.assertIsNone(audio_route.choose_best_hdmi_profile(unplugged_card))

    def test_never_steals_from_wired_or_bluetooth(self):
        for personal_sink in (make_wired_headphones_sink(), make_usb_sink(), make_bluetooth_sink()):
            state = {"default": personal_sink["name"], "profile": "pro-audio"}

            def get_cards():
                return [make_hdmi_card(active_profile=state["profile"])]

            def get_sinks():
                if state["profile"] == "pro-audio":
                    return [personal_sink, make_speaker_sink(), make_hdmi_sink(1, pro=True)]
                return [personal_sink, make_speaker_sink(), make_hdmi_sink(1, availability="available")]

            def set_profile(_c, prof):
                state["profile"] = prof
                # Simulate WirePlumber temporarily flipping default on profile creation.
                state["default"] = make_hdmi_sink(1)["name"]
                return True

            def set_default(name):
                state["default"] = name
                return True

            res = audio_route.sync_audio_for_monitors(
                make_monitors(ext_active=True),
                "external",
                list_cards_fn=get_cards,
                list_sinks_fn=get_sinks,
                get_default_sink_fn=lambda: state["default"],
                set_default_sink_fn=set_default,
                set_card_profile_fn=set_profile,
                sleep_fn=lambda _t: None,
            )
            self.assertFalse(res["changed"])
            self.assertEqual(state["default"], personal_sink["name"])

    def test_laptop_fallback_priority_order(self):
        cards = [make_hdmi_card(hdmi1_avail="not available")]
        hdmi = make_hdmi_sink(1, availability="not available")
        spk = make_speaker_sink()
        bt = make_bluetooth_sink()
        usb = make_usb_sink()

        # Wired beats Bluetooth and Internal
        chosen = []
        audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=False, laptop_active=True),
            "laptop",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [hdmi, spk, bt, usb],
            get_default_sink_fn=lambda: hdmi["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertEqual(chosen, [usb["name"]])

        # Bluetooth beats Internal
        chosen = []
        audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=False, laptop_active=True),
            "laptop",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [hdmi, spk, bt],
            get_default_sink_fn=lambda: hdmi["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertEqual(chosen, [bt["name"]])

        # Internal fallback when no wired or Bluetooth
        chosen = []
        audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=False, laptop_active=True),
            "laptop",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [hdmi, spk],
            get_default_sink_fn=lambda: hdmi["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertEqual(chosen, [spk["name"]])

    def test_multi_monitor_product_matching(self):
        cards = [make_hdmi_card(hdmi1_avail="available", hdmi1_prod="SAMSUNG", hdmi2_avail="available", hdmi2_prod="DELL U2723QE")]
        s1 = make_hdmi_sink(1, availability="available")
        s2 = make_hdmi_sink(2, availability="available")
        spk = make_speaker_sink()
        mons = [
            {"name": "eDP-1", "disabled": True, "focused": False},
            {"name": "DP-2", "description": "Dell Inc. DELL U2723QE ABC", "model": "DELL U2723QE", "disabled": False, "focused": False},
            {"name": "HDMI-A-1", "description": "Samsung Electric Company SAMSUNG 0x01000E00", "model": "SAMSUNG", "disabled": False, "focused": True},
        ]
        chosen = []
        audio_route.sync_audio_for_monitors(
            mons,
            "extend",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [spk, s2, s1],
            get_default_sink_fn=lambda: spk["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertEqual(chosen, [s1["name"]])

        # Now focus Dell and disable Samsung -> routes to HDMI2
        mons[1]["focused"] = True
        mons[2]["disabled"] = True
        mons[2]["focused"] = False
        chosen = []
        audio_route.sync_audio_for_monitors(
            mons,
            "external",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [spk, s1, s2],
            get_default_sink_fn=lambda: s1["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertEqual(chosen, [s2["name"]])

    def test_internal_audio_preference_keeps_speakers_and_exits_hdmi(self):
        cards = [make_hdmi_card()]
        s1 = make_hdmi_sink(1, availability="available")
        spk = make_speaker_sink()
        mons = make_monitors(ext_active=True)

        # Already on internal speaker -> unchanged
        chosen = []
        res = audio_route.sync_audio_for_monitors(
            mons,
            "external",
            audio_preference="internal",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [spk, s1],
            get_default_sink_fn=lambda: spk["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertFalse(res["changed"])
        self.assertEqual(chosen, [])

        # Currently on HDMI while pref is internal -> falls back to speaker
        chosen = []
        res = audio_route.sync_audio_for_monitors(
            mons,
            "external",
            audio_preference="internal",
            list_cards_fn=lambda: cards,
            list_sinks_fn=lambda: [spk, s1],
            get_default_sink_fn=lambda: s1["name"],
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(chosen, [spk["name"]])

    def test_pactl_failure_graceful(self):
        with mock.patch("audio_route.subprocess.run", side_effect=FileNotFoundError("no pactl")):
            self.assertEqual(audio_route.list_cards(), [])
            self.assertEqual(audio_route.list_sinks(), [])
            self.assertEqual(audio_route.get_default_sink(), "")
            res = audio_route.sync_audio_for_monitors(make_monitors(ext_active=True), "external")
            self.assertFalse(res["changed"])

    def test_record_audio_preference_persistence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            topo_file = os.path.join(tmpdir, "topology_profiles.json")
            mons_ext = make_monitors(ext_active=True)
            tkey = monitor_switch.topology_key(mons_ext)
            initial_store = {
                "version": 1,
                "topologies": {
                    tkey: {"mode": "external", "outputs": {}},
                },
            }
            monitor_switch.save_json(topo_file, initial_store)

            with (
                mock.patch.object(monitor_switch, "TOPOLOGY_PROFILES_FILE", topo_file),
                mock.patch.object(monitor_switch, "_acquire_sync_lock", return_value=None),
                mock.patch.object(monitor_switch, "_release_sync_lock"),
                mock.patch.object(monitor_switch, "get_monitors_all", return_value=mons_ext),
                mock.patch.object(audio_route, "list_cards", return_value=[make_hdmi_card()]),
                mock.patch.object(
                    audio_route,
                    "list_sinks",
                    return_value=[make_speaker_sink(), make_hdmi_sink(1), make_bluetooth_sink()],
                ),
            ):
                # Selecting internal speaker sets audio_preference="internal"
                monitor_switch.record_audio_preference(make_speaker_sink()["name"])
                store = monitor_switch.load_topology_store()
                self.assertEqual(store["topologies"][tkey]["audio_preference"], "internal")

                # Selecting Bluetooth does NOT overwrite audio_preference
                monitor_switch.record_audio_preference(make_bluetooth_sink()["name"])
                store = monitor_switch.load_topology_store()
                self.assertEqual(store["topologies"][tkey]["audio_preference"], "internal")

                # Selecting HDMI sets audio_preference="external"
                monitor_switch.record_audio_preference(make_hdmi_sink(1)["name"])
                store = monitor_switch.load_topology_store()
                self.assertEqual(store["topologies"][tkey]["audio_preference"], "external")

                # In laptop mode (external disabled), selecting speaker leaves pref untouched
                with mock.patch.object(
                    monitor_switch,
                    "get_monitors_all",
                    return_value=make_monitors(ext_active=False, laptop_active=True),
                ):
                    monitor_switch.record_audio_preference(make_speaker_sink()["name"])
                    store = monitor_switch.load_topology_store()
                    self.assertEqual(store["topologies"][tkey]["audio_preference"], "external")

    def test_dpms_off_and_before_sleep_do_not_touch_audio(self):
        mons = make_monitors(ext_active=True)
        with (
            mock.patch.object(monitor_switch, "get_monitors_all", return_value=mons),
            mock.patch.object(monitor_switch, "apply_dpms"),
            mock.patch.object(audio_route, "sync_audio_for_monitors") as sync_mock,
        ):
            monitor_switch.dpms_off_active()
            monitor_switch.before_sleep()
            sync_mock.assert_not_called()

    def test_sync_monitors_impl_and_nwg_apply_call_audio_sync(self):
        mons_pre = make_monitors(ext_active=False, laptop_active=True)
        mons_post = make_monitors(ext_active=True, laptop_active=False)
        tkey = monitor_switch.topology_key(mons_post)
        store = {
            "version": 1,
            "topologies": {tkey: {"mode": "external", "audio_preference": "internal"}},
        }
        with (
            mock.patch.object(monitor_switch, "is_lid_closed", return_value=False),
            mock.patch.object(monitor_switch, "load_topology_store", return_value=store),
            mock.patch.object(monitor_switch, "state_already_matches", return_value=False),
            mock.patch.object(monitor_switch, "_apply_target_specs"),
            mock.patch.object(monitor_switch, "write_monitors_files"),
            mock.patch.object(monitor_switch, "update_profile_and_cache"),
            mock.patch.object(monitor_switch, "update_topology_store"),
            mock.patch.object(monitor_switch, "update_nwg_active_profile"),
            mock.patch.object(monitor_switch, "_notify_swaync_sync"),
            mock.patch.object(monitor_switch, "get_monitors_all", return_value=mons_post),
            mock.patch.object(audio_route, "sync_audio_for_monitors") as sync_mock,
        ):
            monitor_switch._sync_monitors_impl(mons_pre, mode_override="external")
            sync_mock.assert_called_once_with(
                mons_post,
                "external",
                audio_preference="internal",
                retry_hdmi_wait=0.6,
            )

        status = monitor_switch.build_status_payload(mons_post, store=store, lid_closed=False)
        self.assertEqual(status["audio_preference"], "internal")

        with (
            mock.patch.object(monitor_switch, "_first_line", return_value="# Generated by nwg-displays\n"),
            mock.patch.object(monitor_switch, "_acquire_sync_lock", return_value=None),
            mock.patch.object(monitor_switch, "_release_sync_lock"),
            mock.patch.object(monitor_switch, "get_monitors_all", return_value=mons_post),
            mock.patch.object(monitor_switch, "write_monitors_files"),
            mock.patch.object(monitor_switch, "update_profile_and_cache"),
            mock.patch.object(monitor_switch, "update_topology_store"),
            mock.patch.object(monitor_switch, "update_nwg_active_profile"),
            mock.patch.object(monitor_switch, "_notify_swaync_sync"),
            mock.patch.object(monitor_switch, "resolve_audio_preference", return_value="external"),
            mock.patch.object(audio_route, "sync_audio_for_monitors") as sync_mock,
        ):
            monitor_switch.sync_from_nwg_apply()
            sync_mock.assert_called_once_with(
                mons_post,
                "external",
                audio_preference="external",
                retry_hdmi_wait=0.6,
            )

    def test_mismatched_acp_hdmi_profile_switches_to_available_port_profile(self):
        state = {"profile": "output:hdmi-stereo", "default": make_speaker_sink()["name"]}

        def get_cards():
            return [{
                "name": "alsa_card.pci-0000_01_00.1",
                "active_profile": state["profile"],
                "profiles": {
                    "off": {"sinks": 0, "priority": 0, "available": True},
                    "output:hdmi-stereo": {"sinks": 1, "priority": 5900, "available": True},
                    "output:hdmi-stereo-extra1": {"sinks": 1, "priority": 5700, "available": True},
                },
                "ports": {
                    "hdmi-output-0": {
                        "type": "HDMI",
                        "availability": "not available",
                        "properties": {"port.type": "hdmi"},
                        "profiles": ["output:hdmi-stereo"],
                    },
                    "hdmi-output-1": {
                        "type": "HDMI",
                        "availability": "available",
                        "properties": {"port.type": "hdmi", "device.product.name": "SAMSUNG"},
                        "profiles": ["output:hdmi-stereo-extra1"],
                    },
                },
            }]

        def get_sinks():
            spk = make_speaker_sink()
            if state["profile"] == "output:hdmi-stereo":
                return [spk, make_hdmi_sink(1, availability="not available")]
            return [spk, make_hdmi_sink(2, availability="available")]

        def set_profile(_c, prof):
            state["profile"] = prof
            return True

        def set_default(name):
            state["default"] = name
            return True

        res = audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=True),
            "external",
            list_cards_fn=get_cards,
            list_sinks_fn=get_sinks,
            get_default_sink_fn=lambda: state["default"],
            set_default_sink_fn=set_default,
            set_card_profile_fn=set_profile,
            sleep_fn=lambda _t: None,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(state["profile"], "output:hdmi-stereo-extra1")
        self.assertEqual(state["default"], "alsa_output.pci-0000_04_00.1.HiFi__HDMI2__sink")

    def test_retry_hdmi_wait_waits_for_sink_availability_lag(self):
        state = {"poll": 0, "default": make_speaker_sink()["name"]}
        cards = [make_hdmi_card(hdmi1_avail="available")]

        def get_sinks():
            state["poll"] += 1
            avail = "available" if state["poll"] >= 3 else "not available"
            return [make_speaker_sink(), make_hdmi_sink(1, availability=avail)]

        res = audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=True),
            "external",
            retry_hdmi_wait=0.5,
            list_cards_fn=lambda: cards,
            list_sinks_fn=get_sinks,
            get_default_sink_fn=lambda: state["default"],
            set_default_sink_fn=lambda n: state.__setitem__("default", n) or True,
            set_card_profile_fn=lambda _c, _p: True,
            sleep_fn=lambda _t: None,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(state["default"], make_hdmi_sink(1)["name"])

    def test_auto_null_dummy_sink_falls_back_to_speaker(self):
        dummy = {"name": "auto_null", "description": "Dummy Output", "properties": {}, "ports": []}
        spk = make_speaker_sink()
        chosen = []
        res = audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=False, laptop_active=True),
            "laptop",
            list_cards_fn=lambda: [],
            list_sinks_fn=lambda: [dummy, spk],
            get_default_sink_fn=lambda: "auto_null",
            set_default_sink_fn=lambda n: chosen.append(n) or True,
            set_card_profile_fn=lambda _c, _p: True,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(chosen, [spk["name"]])

    def test_personal_audio_skips_hdmi_retry_wait(self):
        bt = make_bluetooth_sink()
        sleeps = []
        res = audio_route.sync_audio_for_monitors(
            make_monitors(ext_active=True),
            "external",
            retry_hdmi_wait=1.0,
            list_cards_fn=lambda: [make_hdmi_card(active_profile="pro-audio", hdmi1_avail="not available")],
            list_sinks_fn=lambda: [bt, make_speaker_sink()],
            get_default_sink_fn=lambda: bt["name"],
            set_default_sink_fn=lambda _n: True,
            set_card_profile_fn=lambda _c, _p: True,
            sleep_fn=lambda t: sleeps.append(t),
        )
        self.assertFalse(res["changed"])
        self.assertEqual(res["reason"], "keep_personal")
        self.assertEqual(sleeps, [])


if __name__ == "__main__":
    unittest.main()
