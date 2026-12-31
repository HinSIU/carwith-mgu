"""Configuration handling for carwith-netd."""

import copy
import json
import os
from pathlib import Path
import re
import tempfile

MODES = ("auto", "direct", "phone_hotspot", "car_hotspot")
INTERFACE_CONFIG_RE = re.compile(r"^(?:auto|wlan[0-9]+)$")
GROUP_PREFIX_RE = re.compile(r"^p2p$")
PHONE_CONFIG_RE = re.compile(r"^(?:(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})?$")
XVIEW_Y_MIN = 8
XVIEW_Y_MAX = 120
XVIEW_Y_DEFAULT = 22
ETA_CLUSTER_Y_MIN = 600
ETA_CLUSTER_Y_MAX = 690
ETA_CLUSTER_Y_DEFAULT = 668
HUD_PROFILES = ("auto", "full", "half")

DEFAULT_CONFIG = {
    "version": 1,
    "mode": "phone_hotspot",
    "direct": {
        "enabled": False,
        "controlInterface": "auto",
        "groupPrefix": "p2p",
        "phone": "",
        "requireFactoryBridge": True,
        "frequency": 0,
    },
    "hotspot": {
        "requireDirect": False,
    },
    "display": {
        "media": True,
        "panel": True,
        "xviewY": XVIEW_Y_DEFAULT,
        "hud": False,
        "hudProfile": "auto",
        "hudShowLanes": True,
        "hudGoalHint": True,
        "etaOnCluster": False,
        "etaShowEstimate": False,
        "etaClusterY": ETA_CLUSTER_Y_DEFAULT,
    },
    "debug": {
        "capture": False,
        "logRawFrames": False,
    },
}


class ConfigError(ValueError):
    """Invalid configuration."""


def _merge(base, value):
    if not isinstance(value, dict):
        raise ConfigError("config must be an object")
    unknown = set(value) - set(base)
    if unknown:
        raise ConfigError("unknown config key: " + sorted(unknown)[0])
    result = copy.deepcopy(base)
    for key, item in value.items():
        if isinstance(base[key], dict):
            result[key] = _merge(base[key], item)
        else:
            result[key] = item
    return result


def _normalize_legacy_display(data):
    """Map the old split display.top/display.bc fields to display.panel.

    The top xView and BC card share one cluster-render panel target, so newer
    configs have a single panel switch. Existing configs may still contain the
    two legacy booleans; treat panel as on only when both were on.

    v0.10.6 removed the top ETA and moved xView from the old 520-642 bottom
    slot to the pinned top range 8-120. Drop the legacy etaY key (otherwise the
    strict _merge below rejects old configs and carwith-netd fails to start)
    and drop an out-of-range xviewY so the default 22 is used instead of
    clamping an old 520-642 value to 120.
    """
    if not isinstance(data, dict) or not isinstance(data.get("display"), dict):
        return data
    result = copy.deepcopy(data)
    display = result["display"]
    if "panel" not in display and ("top" in display or "bc" in display):
        display["panel"] = display.get("top", True) is not False and display.get("bc", True) is not False
    display.pop("top", None)
    display.pop("bc", None)
    display.pop("etaY", None)
    if "xviewY" in display:
        value = display.get("xviewY")
        if isinstance(value, bool) or not isinstance(value, int) or not (XVIEW_Y_MIN <= value <= XVIEW_Y_MAX):
            display.pop("xviewY", None)
    return result


def validate_config(data):
    if not isinstance(data, dict):
        raise ConfigError("config must be an object")
    result = _merge(DEFAULT_CONFIG, _normalize_legacy_display(data))
    if result["version"] != 1:
        raise ConfigError("unsupported config version")
    if result["mode"] not in MODES:
        raise ConfigError("invalid mode")
    for section in ("direct", "hotspot", "display", "debug"):
        if not isinstance(result[section], dict):
            raise ConfigError(section + " must be an object")
    if not isinstance(result["direct"]["enabled"], bool):
        raise ConfigError("direct.enabled must be boolean")
    if not isinstance(result["direct"]["controlInterface"], str) or not INTERFACE_CONFIG_RE.fullmatch(
        result["direct"]["controlInterface"]
    ):
        raise ConfigError("direct.controlInterface must be auto or wlanN")
    if not isinstance(result["direct"]["groupPrefix"], str) or not GROUP_PREFIX_RE.fullmatch(
        result["direct"]["groupPrefix"]
    ):
        raise ConfigError("direct.groupPrefix must be p2p")
    if not isinstance(result["direct"]["phone"], str) or not PHONE_CONFIG_RE.fullmatch(
        result["direct"]["phone"]
    ):
        raise ConfigError("direct.phone must be empty or a Bluetooth MAC address")
    if not isinstance(result["direct"]["requireFactoryBridge"], bool):
        raise ConfigError("direct.requireFactoryBridge must be boolean")
    if isinstance(result["direct"]["frequency"], bool) or result["direct"]["frequency"] not in (0, 1):
        raise ConfigError("direct.frequency must be 0 or 1")
    if not isinstance(result["hotspot"]["requireDirect"], bool):
        raise ConfigError("hotspot.requireDirect must be boolean")
    for key in ("media", "panel", "hud", "hudShowLanes", "hudGoalHint", "etaOnCluster", "etaShowEstimate"):
        if not isinstance(result["display"][key], bool):
            raise ConfigError("display." + key + " must be boolean")
    xview_y = result["display"]["xviewY"]
    if isinstance(xview_y, bool) or not isinstance(xview_y, int) or not (XVIEW_Y_MIN <= xview_y <= XVIEW_Y_MAX):
        raise ConfigError("display.xviewY must be an integer from %d to %d" % (XVIEW_Y_MIN, XVIEW_Y_MAX))
    hud_profile = result["display"]["hudProfile"]
    if not isinstance(hud_profile, str) or hud_profile not in HUD_PROFILES:
        raise ConfigError("display.hudProfile must be auto, full or half")
    eta_cluster_y = result["display"]["etaClusterY"]
    if isinstance(eta_cluster_y, bool) or not isinstance(eta_cluster_y, int) or not (
            ETA_CLUSTER_Y_MIN <= eta_cluster_y <= ETA_CLUSTER_Y_MAX):
        raise ConfigError("display.etaClusterY must be an integer from %d to %d" % (
            ETA_CLUSTER_Y_MIN, ETA_CLUSTER_Y_MAX))
    if not isinstance(result["debug"]["capture"], bool):
        raise ConfigError("debug.capture must be boolean")
    if not isinstance(result["debug"]["logRawFrames"], bool):
        raise ConfigError("debug.logRawFrames must be boolean")
    return result


def load_config(path):
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError("cannot read config: " + str(exc)) from None
    return validate_config(data)


def save_config(path, data):
    path = Path(path)
    validated = validate_config(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(validated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, temporary = tempfile.mkstemp(prefix=".config-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, str(path))
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass
    return validated
