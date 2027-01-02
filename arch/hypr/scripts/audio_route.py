#!/usr/bin/env python3
import json
import os
import re
import subprocess
import time

HDMI_TYPES = ("hdmi", "displayport", "dp")
FALLBACK_TIERS = ("wired", "bluetooth", "internal")
GENERIC_MONITOR_WORDS = {
    "company",
    "corp",
    "corporation",
    "display",
    "electric",
    "electronics",
    "inc",
    "limited",
    "ltd",
    "monitor",
    "tech",
    "technology",
}


def run_pactl(args, timeout=4):
    env = dict(os.environ, LC_ALL="C")
    try:
        res = subprocess.run(
            ["pactl"] + list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _list_pactl_json(kind):
    rc, out, _ = run_pactl(["-f", "json", "list", kind])
    if rc != 0 or not out:
        return []
    try:
        data = json.loads(out)
        return data if isinstance(data, list) else []
    except ValueError:
        return []


def list_cards():
    return _list_pactl_json("cards")


def list_sinks():
    return _list_pactl_json("sinks")


def get_default_sink():
    rc, out, _ = run_pactl(["get-default-sink"], timeout=3)
    return out.strip() if rc == 0 else ""


def set_default_sink(sink_name):
    if not sink_name:
        return False
    rc, _, _ = run_pactl(["set-default-sink", sink_name], timeout=4)
    return rc == 0


def set_card_profile(card_name, profile_name):
    if not card_name or not profile_name:
        return False
    rc, _, _ = run_pactl(["set-card-profile", card_name, profile_name], timeout=4)
    return rc == 0


def index_cards(cards):
    by_key = {}
    for card in cards or ():
        if not isinstance(card, dict):
            continue
        name = card.get("name")
        if name:
            by_key[name] = card
        obj_id = (card.get("properties") or {}).get("object.id")
        if obj_id is not None:
            by_key[f"id:{obj_id}"] = card
    return by_key


def _find_card_for_sink(sink, cards_index):
    if not cards_index or not isinstance(sink, dict):
        return None
    props = sink.get("properties") or {}
    dev_name = props.get("device.name")
    if dev_name and dev_name in cards_index:
        return cards_index[dev_name]
    dev_id = props.get("device.id")
    if dev_id is not None and f"id:{dev_id}" in cards_index:
        return cards_index[f"id:{dev_id}"]
    return None


def find_sink_card_port(sink, cards_index):
    card = _find_card_for_sink(sink, cards_index)
    if not card:
        return None
    card_ports = card.get("ports") or {}
    active_port = sink.get("active_port")
    if active_port and isinstance(card_ports.get(active_port), dict):
        return card_ports[active_port]
    for port in sink.get("ports") or ():
        pname = port.get("name") if isinstance(port, dict) else None
        if pname and isinstance(card_ports.get(pname), dict):
            return card_ports[pname]
    return None


def is_hdmi_port(port_name, port_info):
    if not isinstance(port_info, dict):
        return False
    props = port_info.get("properties") or {}
    port_type = str(props.get("port.type") or port_info.get("type") or "").lower()
    if port_type in HDMI_TYPES:
        return True
    if str(props.get("device.icon_name") or "").lower() == "video-display":
        return True
    text = f"{port_name or ''} {port_info.get('description', '')}".lower()
    return "hdmi" in text or "displayport" in text


def is_sink_available(sink, cards_index=None):
    if not isinstance(sink, dict):
        return False
    ports = sink.get("ports") or []
    if ports:
        return any(
            isinstance(p, dict) and p.get("availability") != "not available"
            for p in ports
        )
    card_port = find_sink_card_port(sink, cards_index)
    if card_port is not None:
        return card_port.get("availability") != "not available"
    return True


def _has_hdmi_card_ports(card):
    if not isinstance(card, dict):
        return False
    return any(
        is_hdmi_port(pname, pinfo)
        for pname, pinfo in (card.get("ports") or {}).items()
    )


def classify_sink(sink, cards_index=None):
    if not isinstance(sink, dict):
        return "other"
    name = (sink.get("name") or "").lower()
    props = sink.get("properties") or {}
    bus = str(props.get("device.bus") or "").lower()
    dev_api = str(props.get("device.api") or "").lower()
    icon_name = str(props.get("device.icon_name") or "").lower()
    form_factor = str(props.get("device.form_factor") or "").lower()
    active_port = str(sink.get("active_port") or "").lower()
    alsa_name = str(props.get("alsa.name") or "").lower()
    node_nick = str(props.get("node.nick") or "").lower()
    prof_name = str(props.get("device.profile.name") or "").lower()
    prof_desc = str(props.get("device.profile.description") or "").lower()
    mixer_name = str(props.get("alsa.mixer_name") or "").lower()

    card = _find_card_for_sink(sink, cards_index)
    card_port = find_sink_card_port(sink, cards_index)
    cp_props = (card_port.get("properties") or {}) if card_port else {}
    cp_type = str(cp_props.get("port.type") or (card_port or {}).get("type") or "").lower()
    cp_icon = str(cp_props.get("device.icon_name") or "").lower()
    sink_port_types = {
        str(p.get("type") or "").lower()
        for p in (sink.get("ports") or ())
        if isinstance(p, dict)
    }

    # Bluetooth headsets also carry headphone icons, so classify Bluetooth before wired.
    if (
        name.startswith("bluez_output.")
        or "bluez" in name
        or bus == "bluetooth"
        or dev_api == "bluez5"
    ):
        return "bluetooth"

    head_fields = f"{icon_name} {cp_icon} {active_port} {prof_name} {prof_desc}"
    if (
        bus == "usb"
        or cp_type in ("headphones", "headset")
        or "headphones" in sink_port_types
        or "headset" in sink_port_types
        or "headphone" in head_fields
        or "headset" in head_fields
    ):
        return "wired"

    hdmi_fields = f"{name} {active_port} {alsa_name} {node_nick} {prof_name} {prof_desc} {mixer_name}"
    if (
        cp_type in HDMI_TYPES
        or bool(sink_port_types.intersection(HDMI_TYPES))
        or icon_name == "video-display"
        or cp_icon == "video-display"
        or "hdmi" in hdmi_fields
        or "displayport" in hdmi_fields
        or ("pro-output" in name and _has_hdmi_card_ports(card))
    ):
        return "hdmi"

    if (
        form_factor == "internal"
        or icon_name == "audio-speakers"
        or cp_icon == "audio-speakers"
        or cp_type == "speaker"
        or "speaker" in sink_port_types
        or "speaker" in active_port
        or "speaker" in prof_name
        or "speaker" in name
        or bus == "pci"
    ):
        return "internal"

    return "other"


def audio_icon(item, is_source=False, cards_index=None):
    props = (item.get("properties") or {}) if isinstance(item, dict) else {}
    name = (item.get("name") or "") if isinstance(item, dict) else ""
    if is_source:
        text = f"{props.get('device.icon_name', '')} {name}".lower()
        if "headset" in text or "headphone" in text or "bluez" in text:
            return "󰋋"
        return "󰍬"

    kind = classify_sink(item, cards_index=cards_index)
    if kind == "hdmi":
        return "󰍹"
    if kind == "bluetooth":
        return "󰋋"
    if kind == "wired":
        text = f"{props.get('device.icon_name', '')} {item.get('description', '')} {item.get('active_port', '')}".lower()
        if "speaker" in text and "head" not in text:
            return "󰓃"
        return "󰋋"
    return "󰓃"


def sink_label(sink, cards_index=None):
    props = sink.get("properties") or {}
    desc = sink.get("description") or props.get("node.description") or sink.get("name", "")
    if classify_sink(sink, cards_index=cards_index) != "hdmi":
        return desc

    card_port = find_sink_card_port(sink, cards_index)
    if not card_port:
        return desc
    prod = str((card_port.get("properties") or {}).get("device.product.name") or "").strip()
    if not prod or prod.lower() in desc.lower():
        return desc
    port_name = str(sink.get("active_port") or "").strip()
    short_port = re.sub(r"^\[Out\]\s*", "", port_name)
    return f"{prod} ({short_port})" if short_port else prod


def choose_best_hdmi_profile(card):
    if not isinstance(card, dict):
        return None
    profiles = card.get("profiles") or {}
    avail_ports = [
        (pname, pinfo)
        for pname, pinfo in (card.get("ports") or {}).items()
        if is_hdmi_port(pname, pinfo) and pinfo.get("availability") == "available"
    ]
    if not avail_ports:
        return None

    candidates = []
    for prof_name, prof_info in profiles.items():
        if not isinstance(prof_info, dict):
            continue
        if prof_name in ("off", "pro-audio"):
            continue
        if not prof_info.get("available", True) or prof_info.get("sinks", 1) <= 0:
            continue

        supported_count = 0
        any_port_lists_profiles = any(pinfo.get("profiles") for _, pinfo in avail_ports)
        if any_port_lists_profiles:
            for _, pinfo in avail_ports:
                if prof_name in (pinfo.get("profiles") or ()):
                    supported_count += 1
            if supported_count == 0:
                continue
        else:
            name_low = prof_name.lower()
            if "hifi" not in name_low and "hdmi" not in name_low and "displayport" not in name_low:
                continue

        priority = int(prof_info.get("priority", 0))
        stereo_bonus = 1 if ("hifi" in prof_name.lower() or "stereo" in prof_name.lower()) else 0
        candidates.append((supported_count, priority, stereo_bonus, prof_name))

    if not candidates:
        return None
    candidates.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
    return candidates[0][3]


def _sink_belongs_to_card(sink, card_name):
    props = sink.get("properties") or {}
    if props.get("device.name") == card_name:
        return True
    if card_name.startswith("alsa_card."):
        suffix = card_name[len("alsa_card."):]
        return f".{suffix}." in (sink.get("name") or "")
    return False


def _is_pro_sink(sink):
    props = sink.get("properties") or {}
    return (
        "pro-output" in (sink.get("name") or "").lower()
        or str(props.get("device.profile.pro") or "").lower() == "true"
    )


def _active_profile_covers_available_hdmi(card):
    active_prof = str(card.get("active_profile") or "").strip()
    if active_prof in ("pro-audio", "off", ""):
        return False
    avail_ports = [
        pinfo
        for pname, pinfo in (card.get("ports") or {}).items()
        if is_hdmi_port(pname, pinfo) and pinfo.get("availability") == "available"
    ]
    if not avail_ports:
        return True
    if any(pinfo.get("profiles") for pinfo in avail_ports):
        return any(active_prof in (pinfo.get("profiles") or ()) for pinfo in avail_ports)
    return True


def ensure_hdmi_card_profiles(
    cards,
    list_sinks_fn=None,
    set_profile_fn=None,
    sleep_fn=None,
    wait_timeout=1.0,
):
    list_sinks_fn = list_sinks if list_sinks_fn is None else list_sinks_fn
    set_profile_fn = set_card_profile if set_profile_fn is None else set_profile_fn
    sleep_fn = time.sleep if sleep_fn is None else sleep_fn
    switched_cards = []
    for card in cards or ():
        if not isinstance(card, dict):
            continue
        if _active_profile_covers_available_hdmi(card):
            continue
        target_prof = choose_best_hdmi_profile(card)
        if not target_prof:
            continue
        card_name = card.get("name", "")
        if card_name and set_profile_fn(card_name, target_prof):
            switched_cards.append(card_name)

    if not switched_cards:
        return False

    # PipeWire destroys pro-output nodes and creates HiFi/ACP sinks asynchronously (~100ms).
    deadline = time.monotonic() + wait_timeout
    while True:
        sinks = list_sinks_fn()
        if all(
            any(
                _sink_belongs_to_card(s, cname)
                and not _is_pro_sink(s)
                and is_sink_available(s)
                for s in sinks
            )
            for cname in switched_cards
        ):
            break
        if time.monotonic() >= deadline:
            break
        sleep_fn(0.05)

    return True


def _active_external_monitors(monitors):
    return [
        m for m in (monitors or ())
        if not str(m.get("name", "")).startswith("eDP-") and not m.get("disabled", False)
    ]


def _score_hdmi_sink_for_monitor(sink, monitor, cards_index):
    props = sink.get("properties") or {}
    card_port = find_sink_card_port(sink, cards_index)
    cp_props = (card_port.get("properties") or {}) if card_port else {}

    port_prod = str(cp_props.get("device.product.name") or "").strip().lower()
    model = str(monitor.get("model") or "").strip().lower()
    desc = str(monitor.get("description") or "").strip().lower()

    if port_prod and model:
        if port_prod == model:
            return 100
        if model in port_prod or port_prod in model:
            return 85
    if port_prod and desc and port_prod in desc:
        return 75

    haystack = " ".join(
        str(v or "").lower()
        for v in (
            port_prod,
            sink.get("description"),
            (card_port or {}).get("description"),
            props.get("node.nick"),
            props.get("alsa.name"),
            sink.get("active_port"),
        )
    )
    words = {
        tok
        for tok in re.split(r"[^a-z0-9]+", f"{model} {desc}")
        if len(tok) >= 3 and not tok.startswith("0x") and tok not in GENERIC_MONITOR_WORDS
    }
    return sum(20 for w in words if w in haystack)


def select_hdmi_sink_for_monitors(sinks, monitors, cards_index=None):
    avail_hdmi = [
        s for s in (sinks or ())
        if classify_sink(s, cards_index=cards_index) == "hdmi"
        and is_sink_available(s, cards_index=cards_index)
    ]
    if not avail_hdmi:
        return None

    active_ext = sorted(_active_external_monitors(monitors), key=lambda m: not bool(m.get("focused", False)))

    best_sink = None
    best_score = 0
    for mon in active_ext:
        for sink in avail_hdmi:
            score = _score_hdmi_sink_for_monitor(sink, mon, cards_index)
            if score > best_score:
                best_score = score
                best_sink = sink

    if best_sink is not None:
        return best_sink

    def _fallback_rank(sink):
        card_port = find_sink_card_port(sink, cards_index)
        has_prod = 1 if (card_port and (card_port.get("properties") or {}).get("device.product.name")) else 0
        prio = int((card_port or {}).get("priority", 0))
        return (has_prod, prio)

    avail_hdmi.sort(key=_fallback_rank, reverse=True)
    return avail_hdmi[0]


def select_fallback_sink(sinks, cards_index=None):
    by_tier = {tier: [] for tier in FALLBACK_TIERS}
    for sink in sinks or ():
        if not is_sink_available(sink, cards_index=cards_index):
            continue
        tier = classify_sink(sink, cards_index=cards_index)
        if tier in by_tier:
            by_tier[tier].append(sink)

    for tier in FALLBACK_TIERS:
        if by_tier[tier]:
            return by_tier[tier][0]
    return None


def classify_sink_by_name(sink_name, cards=None, sinks=None):
    cards_data = list_cards() if cards is None else cards
    sinks_data = list_sinks() if sinks is None else sinks
    cards_index = index_cards(cards_data)
    for sink in sinks_data:
        if sink.get("name") == sink_name:
            return classify_sink(sink, cards_index=cards_index)
    return "other"


def sync_audio_for_monitors(
    monitors,
    mode,
    audio_preference="auto",
    retry_hdmi_wait=0.0,
    list_cards_fn=None,
    list_sinks_fn=None,
    get_default_sink_fn=None,
    set_default_sink_fn=None,
    set_card_profile_fn=None,
    sleep_fn=None,
):
    list_cards_fn = list_cards if list_cards_fn is None else list_cards_fn
    list_sinks_fn = list_sinks if list_sinks_fn is None else list_sinks_fn
    get_default_sink_fn = get_default_sink if get_default_sink_fn is None else get_default_sink_fn
    set_default_sink_fn = set_default_sink if set_default_sink_fn is None else set_default_sink_fn
    set_card_profile_fn = set_card_profile if set_card_profile_fn is None else set_card_profile_fn
    sleep_fn = time.sleep if sleep_fn is None else sleep_fn
    cards = list_cards_fn()
    sinks = list_sinks_fn()
    if not sinks:
        return {"changed": False, "target": "", "reason": "no_sinks"}

    cards_index = index_cards(cards)
    default_sink = get_default_sink_fn()
    cur_sink = next((s for s in sinks if s.get("name") == default_sink), None)
    cur_tier = classify_sink(cur_sink, cards_index=cards_index) if cur_sink else "other"

    ext_active = mode != "laptop" and bool(_active_external_monitors(monitors))
    if ext_active:
        if cur_tier in ("wired", "bluetooth"):
            return {"changed": False, "target": default_sink, "reason": "keep_personal"}

        if ensure_hdmi_card_profiles(
            cards,
            list_sinks_fn=list_sinks_fn,
            set_profile_fn=set_card_profile_fn,
            sleep_fn=sleep_fn,
        ):
            cards = list_cards_fn()
            sinks = list_sinks_fn()
            cards_index = index_cards(cards)
            default_sink = get_default_sink_fn()
            cur_sink = next((s for s in sinks if s.get("name") == default_sink), None)
            cur_tier = classify_sink(cur_sink, cards_index=cards_index) if cur_sink else "other"

        if (
            retry_hdmi_wait > 0
            and audio_preference != "internal"
            and select_hdmi_sink_for_monitors(sinks, monitors, cards_index=cards_index) is None
        ):
            # DRM/HDA jack detection and PipeWire sink availability can trail Hyprland modeset.
            deadline = time.monotonic() + retry_hdmi_wait
            while time.monotonic() < deadline:
                sleep_fn(0.05)
                cards = list_cards_fn()
                if ensure_hdmi_card_profiles(
                    cards,
                    list_sinks_fn=list_sinks_fn,
                    set_profile_fn=set_card_profile_fn,
                    sleep_fn=sleep_fn,
                ):
                    cards = list_cards_fn()
                sinks = list_sinks_fn()
                cards_index = index_cards(cards)
                if select_hdmi_sink_for_monitors(sinks, monitors, cards_index=cards_index) is not None:
                    break
            default_sink = get_default_sink_fn()
            cur_sink = next((s for s in sinks if s.get("name") == default_sink), None)
            cur_tier = classify_sink(cur_sink, cards_index=cards_index) if cur_sink else "other"

    elif cur_tier in ("wired", "bluetooth"):
        return {"changed": False, "target": default_sink, "reason": "keep_personal"}

    if ext_active and audio_preference != "internal":
        target_hdmi = select_hdmi_sink_for_monitors(sinks, monitors, cards_index=cards_index)
        if target_hdmi:
            if target_hdmi.get("name") != default_sink and set_default_sink_fn(target_hdmi["name"]):
                return {"changed": True, "target": target_hdmi["name"], "reason": "hdmi_routed"}
            return {"changed": False, "target": default_sink, "reason": "already_hdmi"}

    is_dummy = cur_sink is not None and str(cur_sink.get("name") or "") == "auto_null"
    if cur_tier == "hdmi" or is_dummy or cur_sink is None or not is_sink_available(cur_sink, cards_index):
        fallback = select_fallback_sink(sinks, cards_index=cards_index)
        if fallback and fallback.get("name") != default_sink and set_default_sink_fn(fallback["name"]):
            return {"changed": True, "target": fallback["name"], "reason": "fallback"}

    return {"changed": False, "target": default_sink, "reason": "unchanged"}
