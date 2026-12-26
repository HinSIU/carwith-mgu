"""Read-only Wi-Fi Direct / wpa_supplicant state probe for diagnostics.

The probe never changes wpa_supplicant, Bluetooth, interfaces or firewall
state. Every failure is reported as JSON so the diagnostics collector can
include it on firmware where busctl or wpa_supplicant P2P is unavailable.
"""

import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

SERVICE = "fi.w1.wpa_supplicant1"
ROOT = "/fi/w1/wpa_supplicant1"
INTERFACE = SERVICE + ".Interface"
P2P = INTERFACE + ".P2PDevice"
GROUP = SERVICE + ".Group"
GROUP_NAME = re.compile(r"p2p[-a-z0-9]{1,12}")
FACTORY_BRIDGE = Path("/sys/class/net/wlan_bridge/brif")


def _busctl(*arguments, timeout=4):
    try:
        result = subprocess.run(
            ["busctl", "--timeout=2", "--no-pager", *arguments],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "").strip()
        return None, message[:240] or "exit " + str(result.returncode)
    return result.stdout.strip(), None


def _tokens(text):
    try:
        return shlex.split(text)
    except ValueError:
        return []


def _get_property(path, interface, name):
    text, error = _busctl("get-property", SERVICE, path, interface, name)
    if text is None:
        return None, error
    return _tokens(text), None


def _string_list(value):
    if not value or len(value) < 2 or value[0] != "ao":
        return []
    return [item for item in value[2:] if item.startswith("/")]


def _string(value):
    if value and len(value) == 2 and value[0] == "s":
        return value[1]
    return None


def _object(value):
    if value and len(value) == 2 and value[0] == "o":
        return value[1]
    return None


def _count(value):
    if value and len(value) == 2 and value[0] in ("u", "i", "t", "x", "q"):
        try:
            return int(value[1])
        except ValueError:
            return None
    return None


def probe():
    result = {
        "wpaAvailable": False,
        "interfaces": [],
        "groups": [],
        "bridgePorts": [],
        "errors": [],
    }
    try:
        result["bridgePorts"] = sorted(path.name for path in FACTORY_BRIDGE.iterdir())
    except OSError:
        pass
    interfaces_text, error = _busctl("get-property", SERVICE, ROOT, SERVICE, "Interfaces")
    if interfaces_text is None:
        result["errors"].append("Interfaces: " + str(error))
        return result
    result["wpaAvailable"] = True
    paths = _string_list(_tokens(interfaces_text))
    for path in paths:
        name_value, name_error = _get_property(path, INTERFACE, "Ifname")
        name = _string(name_value)
        if name is None:
            if name_error:
                result["errors"].append(path + " Ifname: " + name_error)
            continue
        entry = {"name": name, "path": path}
        role, role_error = _get_property(path, P2P, "Role")
        if role is not None:
            entry["role"] = _string(role) or " ".join(role[:2])
        elif role_error and role_error not in result["errors"]:
            result["errors"].append(path + " Role: " + role_error)
        peers, _ = _get_property(path, P2P, "Peers")
        if peers is not None:
            entry["peers"] = len(_string_list(peers))
        result["interfaces"].append(entry)
        if GROUP_NAME.fullmatch(name):
            group_path, _ = _get_property(path, P2P, "Group")
            group_path = _object(group_path)
            if group_path and group_path != "/":
                group = {"interface": name, "path": group_path}
                for prop, key, parser in (
                    ("Frequency", "frequency", lambda value: int(value[1]) if _count(value) is not None else None),
                    ("Members", "members", lambda value: len(_string_list(value)) if value and value[0] == "ao" else None),
                ):
                    value, prop_error = _get_property(group_path, GROUP, prop)
                    if value is not None:
                        group[key] = parser(value)
                    elif prop_error:
                        result["errors"].append(group_path + " " + prop + ": " + prop_error)
                result["groups"].append(group)
    return result


def main():
    print(json.dumps(probe(), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
