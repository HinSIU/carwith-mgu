"""CarWith/CarLife discovery packet parsing and snapshot handling."""

import ipaddress
import json
import os
from pathlib import Path
import re
import struct

ANNOUNCEMENT = b"CarlifeHost"
PORT = 7999
TTL_SECONDS = 8.5
MAX_DEVICES = 16
INTERFACE_RE = re.compile(r"^(?:wlan[0-9]+|wlan_bridge|p2p-[a-z0-9_-]{1,20})$")


class DiscoveryError(ValueError):
    """Invalid discovery packet or snapshot."""


def valid_interface(name):
    return isinstance(name, str) and bool(INTERFACE_RE.fullmatch(name))


def parse_broadcast_frame(frame, subnet):
    """Parse a raw Ethernet IPv4 broadcast carrying CarlifeHost UDP 7999.

    Returns {'address', 'mac'} or None. The frame is intentionally parsed
    without third-party packet libraries so it can be unit tested offline.
    """
    if not isinstance(frame, (bytes, bytearray)):
        return None
    data = bytes(frame)
    if not isinstance(subnet, ipaddress.IPv4Network):
        raise DiscoveryError("subnet must be IPv4Network")
    if len(data) < 14 + 20 + 8 + len(ANNOUNCEMENT):
        return None
    if data[12:14] != b"\x08\x00":
        return None
    ip_header = data[14:34]
    version = ip_header[0] >> 4
    ihl = (ip_header[0] & 0x0F) * 4
    if version != 4 or ihl < 20 or len(data) < 14 + ihl + 8 + len(ANNOUNCEMENT):
        return None
    flags_fragment = struct.unpack_from(">H", ip_header, 6)[0]
    if flags_fragment & 0x3FFF:
        return None
    if ip_header[9] != 17:
        return None
    source = ipaddress.IPv4Address(ip_header[12:16])
    destination = ipaddress.IPv4Address(ip_header[16:20])
    if destination != subnet.broadcast_address:
        return None
    if source not in subnet or source in (subnet.network_address, subnet.broadcast_address):
        return None
    udp_offset = 14 + ihl
    source_port, destination_port, udp_length, _checksum = struct.unpack_from(">HHHH", data, udp_offset)
    if destination_port != PORT:
        return None
    if udp_length < 8 + len(ANNOUNCEMENT) or udp_length > len(data) - udp_offset:
        return None
    payload = data[udp_offset + 8:udp_offset + udp_length]
    if payload != ANNOUNCEMENT:
        return None
    source_mac = data[6:12]
    if not any(source_mac) or (source_mac[0] & 1):
        return None
    mac = ":".join("{:02x}".format(octet) for octet in source_mac)
    return {"address": str(source), "mac": mac, "sourcePort": source_port}


class DiscoveryTable:
    def __init__(self, ttl_ms=None, max_devices=MAX_DEVICES):
        self.ttl_ms = int(TTL_SECONDS * 1000) if ttl_ms is None else int(ttl_ms)
        self.max_devices = int(max_devices)
        self._devices = {}

    def prune(self, now_ms):
        expiry = int(now_ms) - self.ttl_ms
        for interface in list(self._devices):
            entries = self._devices[interface]
            for address in list(entries):
                if entries[address]["seenAt"] < expiry:
                    del entries[address]
            if not entries:
                del self._devices[interface]

    def observe(self, interface, address, mac, now_ms):
        if not valid_interface(interface):
            raise DiscoveryError("invalid interface")
        try:
            parsed = ipaddress.IPv4Address(str(address))
        except ValueError:
            raise DiscoveryError("invalid device address") from None
        if not isinstance(mac, str) or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise DiscoveryError("invalid device MAC")
        if parsed.is_multicast or parsed.is_unspecified or parsed.is_loopback:
            raise DiscoveryError("invalid device address")
        now_ms = int(now_ms)
        self.prune(now_ms)
        entries = self._devices.setdefault(interface, {})
        address_text = str(parsed)
        if address_text not in entries and len(entries) >= self.max_devices:
            return False
        entry = entries.get(address_text)
        if entry is None:
            entries[address_text] = {"address": address_text, "mac": mac, "seenAt": now_ms}
        else:
            entry["mac"] = mac if entry["seenAt"] <= now_ms else entry["mac"]
            entry["seenAt"] = max(entry["seenAt"], now_ms)
        return True

    def snapshot(self, interface, now_ms):
        if not valid_interface(interface):
            raise DiscoveryError("invalid interface")
        self.prune(now_ms)
        entries = self._devices.get(interface, {})
        devices = []
        for address in sorted(entries, key=lambda value: int(ipaddress.IPv4Address(value))):
            item = entries[address]
            devices.append({"address": item["address"], "seenAt": item["seenAt"], "mac": item["mac"]})
        return {"version": 2, "interface": interface, "devices": devices}

    def all_snapshots(self, now_ms, interfaces):
        self.prune(now_ms)
        return [self.snapshot(name, now_ms) for name in interfaces if valid_interface(name)]


def validate_snapshot(data):
    if not isinstance(data, dict):
        raise DiscoveryError("snapshot must be an object")
    if data.get("version") != 2:
        raise DiscoveryError("snapshot version must be 2")
    interface = data.get("interface")
    if not valid_interface(interface):
        raise DiscoveryError("invalid snapshot interface")
    devices = data.get("devices")
    if not isinstance(devices, list) or len(devices) > MAX_DEVICES:
        raise DiscoveryError("invalid snapshot devices")
    for item in devices:
        if not isinstance(item, dict):
            raise DiscoveryError("invalid snapshot device")
        try:
            address = ipaddress.IPv4Address(str(item.get("address")))
        except ValueError:
            raise DiscoveryError("invalid snapshot address") from None
        if address.is_multicast or address.is_unspecified or address.is_loopback:
            raise DiscoveryError("invalid snapshot address")
        mac = item.get("mac")
        if not isinstance(mac, str) or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise DiscoveryError("invalid snapshot mac")
        seen_at = item.get("seenAt")
        if not isinstance(seen_at, int) or isinstance(seen_at, bool) or seen_at < 0:
            raise DiscoveryError("invalid snapshot seenAt")
    return True


def write_snapshot(path, snapshot):
    validate_snapshot(snapshot)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    data = (json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        fd = os.open(str(temporary), flags, 0o644)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(str(temporary), str(path))
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise DiscoveryError("cannot write snapshot: " + str(exc)) from None
    return True
