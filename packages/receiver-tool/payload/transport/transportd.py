"""CarWith transport supervisor.

Listens for CarlifeHost discovery broadcasts, starts the privilege-dropping
CarLife worker for a discovered phone, captures control frames and forwards
candidate navigation frames to carwith-navd.
"""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid

PAYLOAD_ROOT = Path(__file__).resolve().parents[1]
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from common.carlife_protocol import CARLIFE_PORTS, SERVICE_NAMES  # noqa: E402
from netd.config import ConfigError, load_config  # noqa: E402
from netd.core import write_json_atomic  # noqa: E402
from netd.discovery import DiscoveryTable, parse_broadcast_frame, write_snapshot  # noqa: E402
from netd.firewall import FirewallError, FirewallGuard  # noqa: E402
from navd.nav_state import decode_module_states, extract_turn_candidate  # noqa: E402
from transport.direct_handoff import DirectError, DirectHandoff, resolve_control_interface  # noqa: E402
from transport.protocol_debug import ProtocolTracker  # noqa: E402

TTL_MS = 8500
NETWORK_INTERFACE_RE = re.compile(r"^(?:wlan[0-9]+|wlan_bridge|p2p[-a-z0-9]{1,12})$")
HOTSPOT_INTERFACE_RE = NETWORK_INTERFACE_RE
DIRECT_GROUP_INTERFACE_RE = re.compile(r"^p2p[-a-z0-9]{1,12}$")
DIRECT_FACTORY_INTERFACE = "wlan_bridge"
DIRECT_FACTORY_TRANSPORT = "factory-p2p-bridge"
DIRECT_INITIAL_DELAY_MS = 12000
DIRECT_WAITING_RETRY_MS = 15000
DIRECT_RETRY_MS = 30000
DIRECT_NEGOTIATION_TIMEOUT = 85
NAV_FORWARD_SERVICES = (0x10026, 0x10030)
NOISY_CAPTURE_SERVICES = (0x10035, 0x10036)
DEFAULT_CONFIG_DIR = Path("/var/opt/carwith")
DEFAULT_RUNTIME_DIR = Path("/run/carwith")
TRANSPORT_UID = 61010
MANUAL_SEARCH_MS = 15000
MAX_CAPTURE_BYTES = 2 * 1024 * 1024 - 1024


def now_ms():
    return int(time.time() * 1000)


def log(message):
    print("carwith-transport: " + str(message), file=sys.stderr, flush=True)


def write_bytes_atomic(path, data, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(temporary, mode)
        except OSError:
            pass
        os.replace(temporary, str(path))
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass


def parse_ip_addr_output(text):
    result = []
    found_one_line = False
    for line in str(text).splitlines():
        match = re.match(r"^\s*\d+:\s+(\S+)\s+inet\s+([0-9.]+)/(\d+)", line)
        if not match:
            continue
        found_one_line = True
        name, address, prefix = match.group(1), match.group(2), int(match.group(3))
        if "@" in name:
            name = name.split("@", 1)[0]
        try:
            interface = ipaddress.IPv4Interface("{}/{}".format(address, prefix))
        except ValueError:
            continue
        result.append({
            "interface": name,
            "address": str(interface.ip),
            "prefixlen": prefix,
            "interfaceObject": interface,
        })
    if found_one_line:
        return result
    current = None
    for line in str(text).splitlines():
        header = re.match(r"^\d+:\s+([^:\s]+):?", line)
        if header:
            current = header.group(1).split("@", 1)[0].rstrip(":")
            continue
        if not current:
            continue
        match = re.match(r"^\s+inet\s+([0-9.]+)/(\d+)", line)
        if not match:
            continue
        address, prefix = match.group(1), int(match.group(2))
        try:
            interface = ipaddress.IPv4Interface("{}/{}".format(address, prefix))
        except ValueError:
            continue
        result.append({
            "interface": current,
            "address": str(interface.ip),
            "prefixlen": prefix,
            "interfaceObject": interface,
        })
    return result


def read_ipv4_interfaces():
    for command in (["ip", "-4", "-o", "addr", "show"], ["ip", "-4", "addr", "show"]):
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=3, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout:
            parsed = parse_ip_addr_output(result.stdout.decode("utf-8", errors="replace"))
            if parsed:
                return parsed
    return []


def parse_arp(text):
    entries = {}
    for line in str(text).splitlines()[1:]:
        fields = line.split()
        if len(fields) < 6:
            continue
        address, hw_type, flags, mac, mask, interface = fields[:6]
        try:
            if int(flags, 16) & 0x2 == 0:
                continue
        except ValueError:
            continue
        if mac == "00:00:00:00:00:00":
            continue
        entries[address] = {"mac": mac.lower(), "interface": interface}
    return entries


def read_arp():
    try:
        return parse_arp(Path("/proc/net/arp").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def find_local_for_peer(interfaces, peer_address, required_interface=None):
    try:
        peer = ipaddress.IPv4Address(str(peer_address))
    except ValueError:
        return None
    matches = []
    for item in interfaces:
        name = item.get("interface")
        if not HOTSPOT_INTERFACE_RE.fullmatch(name or ""):
            continue
        if required_interface and name != required_interface:
            continue
        local = item["interfaceObject"]
        if peer not in local.network:
            continue
        if peer in (local.ip, local.network.network_address, local.network.broadcast_address):
            continue
        matches.append({
            "interface": name,
            "local": str(local.ip),
            "peer": str(peer),
            "prefixlen": int(item.get("prefixlen", 0)),
        })
    if not matches:
        return None
    matches.sort(key=lambda entry: entry["prefixlen"], reverse=True)
    return matches[0]


def parse_raw_discovery_packet(frame, interface, interfaces):
    if not HOTSPOT_INTERFACE_RE.fullmatch(interface or ""):
        return None
    item = None
    for candidate in interfaces:
        if candidate.get("interface") == interface:
            item = candidate
            break
    if item is None:
        return None
    try:
        return parse_broadcast_frame(frame, item["interfaceObject"].network)
    except Exception:
        return None


class RawDiscoveryListener(threading.Thread):
    def __init__(self, on_packet, interfaces_reader):
        super().__init__(name="carwith-discovery", daemon=True)
        self.on_packet = on_packet
        self.interfaces_reader = interfaces_reader
        self._stop = threading.Event()
        self.raw_packets = 0
        self.carlife_packets = 0
        self.socket = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
        self.socket.settimeout(0.5)

    def run(self):
        while not self._stop.is_set():
            try:
                frame, address = self.socket.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            interface = address[0] if address else None
            if not HOTSPOT_INTERFACE_RE.fullmatch(interface or ""):
                continue
            self.raw_packets += 1
            try:
                interfaces = self.interfaces_reader()
                parsed = parse_raw_discovery_packet(frame, interface, interfaces)
            except Exception as exc:
                log("raw discovery parse failed: " + str(exc))
                continue
            if not parsed:
                continue
            self.carlife_packets += 1
            try:
                self.on_packet(parsed["address"], interface, parsed["mac"])
            except Exception as exc:
                log("raw discovery callback failed: " + str(exc))

    def stop(self):
        self._stop.set()
        try:
            self.socket.close()
        except OSError:
            pass


class NavdClient:
    def __init__(self, socket_path):
        self.socket_path = Path(socket_path)
        self._warned = False

    def observe(self, service, payload_hex, timestamp_ms):
        request = {
            "cmd": "observe",
            "service": service,
            "payloadHex": payload_hex,
            "now": timestamp_ms,
        }
        self._send(request)

    def clear(self, reason="session_ended", timestamp_ms=None):
        """Tell navd to drop the guidance immediately (session end/disconnect)."""
        request = {
            "cmd": "clear",
            "reason": str(reason or "session_ended"),
            "now": timestamp_ms if timestamp_ms is not None else now_ms(),
        }
        self._send(request)

    def _send(self, request):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(1.0)
                client.connect(str(self.socket_path))
                client.sendall((json.dumps(request, separators=(",", ":")) + "\n").encode("utf-8"))
                client.recv(4096)
        except OSError as exc:
            if not self._warned:
                self._warned = True
                log("navd unavailable: " + str(exc))


class TransportDaemon:
    def __init__(self, config, runtime_dir=DEFAULT_RUNTIME_DIR, config_dir=DEFAULT_CONFIG_DIR,
                 worker_path=None, uid=TRANSPORT_UID, clock=None, nav_client=None,
                 interfaces_reader=None, arp_reader=None, direct_handoff_factory=None):
        self.config = config
        self.runtime_dir = Path(runtime_dir)
        self.config_dir = Path(config_dir)
        self.worker_path = Path(worker_path) if worker_path else Path(__file__).with_name("transport_worker.py")
        self.uid = int(uid)
        self.clock = clock or now_ms
        self.nav_client = nav_client or NavdClient(self.runtime_dir / "nav.sock")
        self.interfaces_reader = interfaces_reader or read_ipv4_interfaces
        self.arp_reader = arp_reader or read_arp
        self.direct_handoff_factory = direct_handoff_factory or DirectHandoff
        self.protocol_path = self.runtime_dir / "protocol.json"
        self.protocol = ProtocolTracker()
        self._write_protocol()
        self.direct_enabled = bool(config["direct"]["enabled"]) and config["mode"] in ("auto", "direct")
        self.discovery_enabled = config["mode"] != "direct"
        self.discovery = DiscoveryTable()
        self.sightings = {}
        self.lock = threading.RLock()
        self.active = None
        self.retry_at = 0
        self.last_error = None
        self.status_path = self.runtime_dir / "transport.json"
        self.media_path = self.runtime_dir / "media.json"
        self.media_cover_path = self.runtime_dir / "media-cover.bin"
        self.media_log_key = None
        self.stop_event = threading.Event()
        self.listener = None
        self.direct_lock = threading.RLock()
        self.direct_state = {
            "state": "idle" if self.direct_enabled else "disabled",
            "phone": None,
            "error": None,
            "updatedAt": self.clock(),
        }
        self.direct_handoff = None
        self.direct_thread = None
        self.pending_direct = None
        self.direct_attempt = 0
        self.direct_retry_at = self.clock() + DIRECT_INITIAL_DELAY_MS
        # UI manual control: disconnect pauses automatic connection until a
        # manual connect (or restart); connect searches for MANUAL_SEARCH_MS.
        self.manual_hold = False
        self.manual_search_until = 0
        self.last_action = ""
        self._pending_disconnect = False

    def _write_protocol(self):
        try:
            write_json_atomic(self.protocol_path, self.protocol.snapshot(), mode=0o600)
        except OSError:
            pass

    def _write_media_state(self, state, cover_bytes=None):
        try:
            if cover_bytes is not None:
                write_bytes_atomic(self.media_cover_path, cover_bytes, mode=0o600)
            write_json_atomic(self.media_path, state, mode=0o600)
        except OSError as exc:
            log("cannot write media.json: " + str(exc))

    def _write_media_inactive(self):
        self.media_log_key = None
        self._write_media_state({
            "version": 1,
            "active": False,
            "source": "",
            "title": "",
            "artist": "",
            "album": "",
            "songId": "",
            "durationMs": 0,
            "positionMs": 0,
            "lyrics": [],
            "cover": {"present": False, "sha256": "", "mime": ""},
            "mappingVersion": "carwith-media-v0",
            "timestamp": self.clock(),
            "raw": {},
        })

    def _set_direct_state(self, state, phone=None, error=None):
        with self.direct_lock:
            previous = self.direct_state.get("state")
            self.direct_state["state"] = state
            if phone is not None:
                self.direct_state["phone"] = phone
            self.direct_state["error"] = error
            self.direct_state["updatedAt"] = self.clock()
            changed = previous != state
        if changed and state not in ("idle",):
            log("direct state " + state + (" (" + str(error) + ")" if error else ""))
        self._write_status()

    def _write_status(self, state=None, message=None):
        with self.lock:
            active = self.active
            with self.direct_lock:
                direct = dict(self.direct_state)
            manual_hold = self.manual_hold
            manual_searching = bool(self.manual_search_until and active is None)
            last_action = self.last_action
            data = {
                "version": 1,
                "state": state or ("running" if active else "idle"),
                "message": message,
                "manualHold": manual_hold,
                "manualSearching": manual_searching,
                "lastAction": last_action,
                "source": active.get("source") if active else None,
                "transport": active.get("transport") if active else None,
                "session": active["session"] if active else None,
                "interface": active["interface"] if active else None,
                "local": active["local"] if active else None,
                "peer": active["peer"] if active else None,
                "startedAt": active["startedAt"] if active else None,
                "updatedAt": self.clock(),
                "videoFrames": active["videoFrames"] if active else 0,
                "videoBytes": active["videoBytes"] if active else 0,
                "controlFrames": active["controlFrames"] if active else 0,
                "bridge": active.get("bridge", {}) if active else {},
                "bridgeUpdates": active.get("bridgeUpdates", 0) if active else 0,
                "phoneName": active.get("phoneName", "") if active else "",
                "bluetoothAddress": active.get("bluetoothAddress", "") if active else "",
                "rawDiscoveryPackets": getattr(self.listener, "raw_packets", 0) if self.listener else 0,
                "carlifeDiscoveryPackets": getattr(self.listener, "carlife_packets", 0) if self.listener else 0,
                "direct": direct,
                "lastError": self.last_error,
            }
        try:
            write_json_atomic(self.status_path, data)
        except OSError as exc:
            log("cannot write transport.json: " + str(exc))
        return data

    def _on_discovery(self, peer_address, interface=None, mac=None):
        if not self.discovery_enabled:
            return
        interfaces = self.interfaces_reader()
        resolved = find_local_for_peer(interfaces, peer_address, interface)
        if not resolved:
            return
        now = self.clock()
        if not mac:
            arp = self.arp_reader()
            mac = (arp.get(peer_address) or {}).get("mac")
        key = (resolved["interface"], peer_address)
        with self.lock:
            previous = self.sightings.get(key)
            self.sightings[key] = {
                "interface": resolved["interface"],
                "local": resolved["local"],
                "peer": resolved["peer"],
                "seenAt": now,
                "mac": mac or (previous["mac"] if previous else None),
            }
            if not previous or now - previous.get("loggedAt", 0) > 30000:
                self.sightings[key]["loggedAt"] = now
                log("discovered phone {} on {} local {}".format(
                    resolved["peer"], resolved["interface"], resolved["local"]))
        with MAC_LOCK:
            if mac and self.discovery.observe(resolved["interface"], peer_address, mac, now):
                self._write_discovery_snapshot(resolved["interface"], now)

    def _write_discovery_snapshot(self, interface, now):
        try:
            snapshot = self.discovery.snapshot(interface, now)
        except Exception:
            return
        path = self.runtime_dir / "discovery" / ("phones-" + interface + ".json")
        try:
            write_snapshot(path, snapshot)
        except Exception as exc:
            log("cannot write discovery snapshot: " + str(exc))

    def _prune_sightings(self, now):
        with self.lock:
            for key in list(self.sightings):
                if now - self.sightings[key]["seenAt"] > TTL_MS:
                    del self.sightings[key]
        with MAC_LOCK:
            self.discovery.prune(now)

    def _candidate(self, now):
        with self.lock:
            items = [dict(value, key=key) for key, value in self.sightings.items()
                     if now - value["seenAt"] <= TTL_MS]
        if not items:
            return None
        items.sort(key=lambda item: item["seenAt"], reverse=True)
        interfaces = self.interfaces_reader()
        for item in items:
            resolved = find_local_for_peer(interfaces, item["peer"], item["interface"])
            if resolved:
                resolved["mac"] = item.get("mac")
                return resolved
        return None

    def _has_recent_sighting(self, now):
        with self.lock:
            return any(now - value["seenAt"] <= TTL_MS for value in self.sightings.values())

    def _direct_busy(self):
        with self.direct_lock:
            if self.direct_handoff is not None or self.pending_direct is not None:
                return True
            thread = self.direct_thread
        return bool(thread is not None and thread.is_alive())

    def _take_pending_direct(self):
        with self.direct_lock:
            candidate = self.pending_direct
            self.pending_direct = None
            return candidate

    def _cancel_direct(self, reason=None):
        with self.direct_lock:
            self.direct_attempt += 1
            handoff = self.direct_handoff
            self.direct_handoff = None
            pending = self.pending_direct
            self.pending_direct = None
            if pending and pending.get("handoff") is not None:
                handoff = pending["handoff"]
        if handoff is not None:
            try:
                handoff.release()
            except Exception as exc:
                log("direct cleanup failed: " + str(exc))
        if pending is not None or handoff is not None:
            log("direct attempt cancelled" + (": " + str(reason) if reason else ""))
            self._set_direct_state("idle")

    def _maybe_start_direct(self, now):
        if not self.direct_enabled:
            return
        if self.config["mode"] == "auto" and self._has_recent_sighting(now):
            return
        with self.lock:
            if self.active is not None:
                return
        if now < self.direct_retry_at:
            return
        with self.direct_lock:
            if self.direct_handoff is not None or self.pending_direct is not None:
                return
            if self.direct_thread is not None and self.direct_thread.is_alive():
                return
            self.direct_attempt += 1
            attempt = self.direct_attempt
            self.direct_thread = threading.Thread(
                target=self._direct_worker, args=(attempt,),
                name="carwith-direct", daemon=True)
            self.direct_thread.start()

    def _direct_worker(self, attempt):
        handoff = None
        phone = None
        try:
            handoff = self.direct_handoff_factory(
                PAYLOAD_ROOT, logger=lambda message: log("direct: " + str(message)))
            self._set_direct_state("selecting")
            configured_phone = self.config["direct"].get("phone") or None
            require_factory = bool(self.config["direct"]["requireFactoryBridge"])
            phone, woke = handoff.select_phone(configured_phone, wake_adapter=require_factory)
            if woke:
                log("direct: woke the factory Bluetooth adapter")
            if not phone:
                self._set_direct_state("waiting")
                log("direct: waiting for an eligible paired phone")
                with self.direct_lock:
                    self.direct_retry_at = self.clock() + DIRECT_WAITING_RETRY_MS
                handoff.release()
                return
            with self.direct_lock:
                if attempt != self.direct_attempt or self.stop_event.is_set():
                    raise DirectError("P2P_CANCELLED")
                self.direct_handoff = handoff
            self._set_direct_state("negotiating", phone=phone)
            control = resolve_control_interface(self.config["direct"]["controlInterface"])
            peer = handoff.start(
                phone, control, self.config["direct"]["frequency"], require_factory,
                name="", p2p_peer=None, timeout=DIRECT_NEGOTIATION_TIMEOUT,
            )
            address = peer["address"]
            interface = peer["interface"]
            transport = peer.get("transport") or ""
            if transport == DIRECT_FACTORY_TRANSPORT:
                if interface != DIRECT_FACTORY_INTERFACE:
                    raise DirectError("P2P_INVALID_FACTORY_INTERFACE")
            elif not DIRECT_GROUP_INTERFACE_RE.fullmatch(interface):
                raise DirectError("P2P_INVALID_GROUP_INTERFACE")
            if require_factory and transport != DIRECT_FACTORY_TRANSPORT:
                raise DirectError("P2P_FACTORY_BRIDGE_NOT_USED")
            resolved = find_local_for_peer(self.interfaces_reader(), address, interface)
            if not resolved:
                raise DirectError("P2P_LOCAL_ADDRESS_UNAVAILABLE")
            candidate = {
                "interface": interface,
                "local": resolved["local"],
                "peer": address,
                "prefixlen": resolved["prefixlen"],
                "mac": None,
                "source": "direct",
                "transport": transport,
                "bluetoothAddress": phone,
                "handoff": handoff,
            }
            with self.direct_lock:
                if attempt != self.direct_attempt or self.stop_event.is_set():
                    raise DirectError("P2P_CANCELLED")
                self.direct_handoff = None
                self.pending_direct = candidate
            self._set_direct_state("peer_ready", phone=phone)
            log("direct: peer ready {} on {} local {} transport={}".format(
                address, interface, resolved["local"], transport or "group"))
            return
        except Exception as exc:
            code = str(getattr(exc, "code", "") or exc)
            if not re.fullmatch(r"[A-Z0-9_]{2,96}", code):
                code = "P2P_FAILED"
            if code != "P2P_CANCELLED":
                self.last_error = code
                log("direct: attempt failed: " + code)
                with self.direct_lock:
                    self.direct_retry_at = self.clock() + DIRECT_RETRY_MS
                self._set_direct_state("error", phone=phone, error=code)
            else:
                log("direct: attempt cancelled")
            if handoff is not None:
                with self.direct_lock:
                    if self.direct_handoff is handoff:
                        self.direct_handoff = None
                    pending = self.pending_direct
                    if pending is not None and pending.get("handoff") is handoff:
                        self.pending_direct = None
                try:
                    handoff.release()
                except Exception:
                    pass

    def _start_session(self, candidate):
        session_id = uuid.uuid4().hex[:12]
        interface = candidate["interface"]
        source = candidate.get("source") or "discovery"
        transport = candidate.get("transport") or ""
        handoff = candidate.get("handoff")
        if source != "direct":
            self._cancel_direct("phone hotspot discovery")
        guard = None
        # A factory-p2p-bridge direct session already installed its bounded
        # egress lease inside the direct helper (owner_carlife_*). Owned P2P
        # group interfaces do not pass through the car hotspot bridge rule.
        if source != "direct" and interface == "wlan_bridge":
            guard = FirewallGuard(
                interface, candidate["local"], candidate["peer"], self.uid,
                session=session_id, timeout=45, ports=CARLIFE_PORTS,
            )
            try:
                guard.install()
            except FirewallError as exc:
                self.last_error = "FIREWALL_LEASE_FAILED"
                log("firewall lease failed: " + str(exc))
                self.retry_at = self.clock() + 10000
                if handoff is not None:
                    handoff.release()
                return False
        captures_dir = self.config_dir / "captures"
        capture_stream = None
        try:
            captures_dir.mkdir(parents=True, exist_ok=True)
            capture_stream = (captures_dir / "transport-latest.ndjson").open(
                "w", encoding="utf-8", newline="\n")
        except OSError as exc:
            log("capture disabled: " + str(exc))
            capture_stream = None
        command = [
            sys.executable, str(self.worker_path),
            "--local", candidate["local"],
            "--peer", candidate["peer"],
            "--interface", interface,
            "--uid", str(self.uid),
        ]
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                errors="replace", bufsize=1,
            )
        except OSError as exc:
            self.last_error = "WORKER_START_FAILED"
            log("worker start failed: " + str(exc))
            if guard:
                guard.close()
            if capture_stream:
                capture_stream.close()
            if handoff is not None:
                handoff.release()
            if source == "direct":
                with self.direct_lock:
                    self.direct_retry_at = self.clock() + DIRECT_RETRY_MS
                self._set_direct_state("error", error="WORKER_START_FAILED")
            self.retry_at = self.clock() + 10000
            return False
        active = {
            "session": session_id,
            "source": source,
            "transport": transport,
            "handoff": handoff,
            "interface": interface,
            "local": candidate["local"],
            "peer": candidate["peer"],
            "startedAt": self.clock(),
            "process": process,
            "guard": guard,
            "capture": capture_stream,
            "captureBytes": 0,
            "videoFrames": 0,
            "videoBytes": 0,
            "controlFrames": 0,
            "bridge": {},
            "bridgeUpdates": 0,
            "phoneName": "",
            "bluetoothAddress": candidate.get("bluetoothAddress") or "",
            "message": "starting worker",
            "ended": False,
        }
        with self.lock:
            self.active = active
            self.last_error = None
            self.manual_search_until = 0
            self.last_action = "connecting"
        if source == "direct":
            self._set_direct_state("connected", phone=candidate.get("bluetoothAddress"))
        self.protocol.reset(session_id, "", self.clock(), state="running")
        self._write_protocol()
        self._write_media_inactive()
        log("session {} starting {} -> {} via {} source={} transport={}".format(
            session_id, candidate["local"], candidate["peer"], interface, source,
            transport or "discovery"))
        self._write_status(state="connecting", message="starting worker")
        thread = threading.Thread(target=self._read_worker, args=(active,),
                                  name="carwith-transport-reader", daemon=True)
        thread.start()
        return True

    def _capture_frame(self, active, frame):
        if int(frame.get("service") or 0) in NOISY_CAPTURE_SERVICES:
            return
        stream = active.get("capture")
        if not stream or active["captureBytes"] >= MAX_CAPTURE_BYTES:
            if stream and active["captureBytes"] >= MAX_CAPTURE_BYTES:
                try:
                    stream.close()
                except OSError:
                    pass
                active["capture"] = None
                log("capture limit reached")
            return
        record = {
            "ts": round(time.time(), 6),
            "direction": "phone->car",
            "channel": 0,
            "service": frame.get("service"),
            "serviceName": SERVICE_NAMES.get(frame.get("service"), "unknown"),
            "length": frame.get("length"),
            "timestamp": frame.get("timestamp"),
            "payloadHex": frame.get("payloadHex", ""),
        }
        line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            stream.write(line.decode("utf-8"))
            stream.flush()
            active["captureBytes"] += len(line)
        except OSError:
            pass

    def _handle_event(self, active, event):
        kind = event.get("event")
        now = self.clock()
        if kind == "status":
            stage = event.get("stage") or "status"
            active["message"] = str(stage)
            log("session {} {}".format(active["session"], stage))
            self._write_status(state="running", message=str(stage))
        elif kind == "frame":
            active["controlFrames"] += 1
            service = int(event.get("service") or 0)
            self._capture_frame(active, event)
            payload_hex = event.get("payloadHex") or ""
            payload_bytes = bytes.fromhex(payload_hex) if payload_hex else b""
            self.protocol.observe(service, payload_bytes, now, event.get("timestamp") or 0)
            self._write_protocol()
            if service in NAV_FORWARD_SERVICES and payload_hex:
                self.nav_client.observe(service, payload_hex, now)
                if service == 0x10026:
                    modules = decode_module_states(payload_bytes)
                    if modules is not None:
                        log("session {} projection modules {}".format(
                            active["session"], ",".join(
                                "{}={}".format(key, modules[key]) for key in sorted(modules))))
                elif service == 0x10030:
                    candidate = extract_turn_candidate(payload_bytes)
                    if candidate is not None:
                        log("session {} nav 0x10030 action={} modifier={} distance={} total={} road={!r}".format(
                            active["session"], candidate["actionCode"], candidate["modifierCode"],
                            candidate["distanceToManeuverMeters"], candidate["totalDistanceMeters"],
                            candidate["roadName"]))
            elif service not in NOISY_CAPTURE_SERVICES:
                log("session {} control service 0x{:x} length={}".format(
                    active["session"], service, event.get("length")))
            self._write_status(state="running", message=active["message"])
        elif kind == "video":
            active["videoFrames"] = int(event.get("frames") or 0)
            active["videoBytes"] = int(event.get("bytes") or 0)
            if event.get("stage") == "first_frame":
                log("session {} first video frame received".format(active["session"]))
            else:
                log("session {} video frames={} bytes={}".format(
                    active["session"], active["videoFrames"], active["videoBytes"]))
            self._write_status(state="running", message=active["message"])
        elif kind == "audio":
            log("session {} audio {} packets={} bytes={}".format(
                active["session"], event.get("channel"), event.get("packets"), event.get("bytes")))
        elif kind == "bridge":
            status = event.get("status")
            if isinstance(status, dict):
                active["bridge"] = dict(status)
                active["bridgeUpdates"] = active.get("bridgeUpdates", 0) + 1
                key = tuple(status.get(name) for name in (
                    "audioBridge", "projectionInfoBridge", "nativeReady", "active",
                    "musicRouteState", "musicConfigured", "musicFocusRequested",
                    "musicPaused", "musicAnnounced", "musicLastDrop",
                ))
                if key != active.get("bridgeKey"):
                    active["bridgeKey"] = key
                    log("session {} bridge audioBridge={} projection={} nativeReady={} active={} "
                        "musicRoute={} configured={} focus={} paused={} announced={} lastDrop={}".format(
                            active["session"], status.get("audioBridge"), status.get("projectionInfoBridge"),
                            status.get("nativeReady"), status.get("active"),
                            status.get("musicRouteState"), status.get("musicConfigured"),
                            status.get("musicFocusRequested"), status.get("musicPaused"),
                            status.get("musicAnnounced"), status.get("musicLastDrop")))
                self._write_status(state="running", message=active["message"])
        elif kind == "media":
            state = event.get("state")
            if isinstance(state, dict):
                cover_hex = event.get("coverHex")
                cover_bytes = None
                if isinstance(cover_hex, str) and cover_hex:
                    try:
                        cover_bytes = bytes.fromhex(cover_hex)
                    except ValueError:
                        cover_bytes = None
                self._write_media_state(state, cover_bytes)
                key = (state.get("title"), state.get("artist"), tuple(state.get("lyrics") or []))
                if key != self.media_log_key:
                    self.media_log_key = key
                    log("session {} media title={!r} artist={!r} lyrics={!r}".format(
                        active["session"], state.get("title"), state.get("artist"),
                        state.get("lyrics")))
        elif kind == "phone":
            active["phoneName"] = event.get("name") or active.get("phoneName", "")
            active["bluetoothAddress"] = event.get("bluetoothAddress") or active.get("bluetoothAddress", "")
            self.protocol.set_phone_name(active["phoneName"], now)
            self._write_protocol()
            if active["phoneName"] or active["bluetoothAddress"]:
                log("session {} phone name={!r} bluetooth={}".format(
                    active["session"], active["phoneName"], active["bluetoothAddress"]))
            self._write_status(state="running", message=active["message"])
        elif kind == "done":
            error = event.get("error")
            active["message"] = "worker done: " + str(error)
            if error:
                self.last_error = str(error)
            log("session {} worker done error={}".format(active["session"], error))
            self._write_status(state="running", message=active["message"])

    def _read_worker(self, active):
        process = active["process"]
        try:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    log("invalid worker line: " + line[:160])
                    continue
                self._handle_event(active, event)
        except Exception as exc:
            log("worker reader failed: " + str(exc))
        try:
            code = process.wait(timeout=5)
        except Exception:
            code = process.poll()
        try:
            if process.stdout is not None:
                process.stdout.close()
        except Exception:
            pass
        if active.get("capture"):
            try:
                active["capture"].close()
            except OSError:
                pass
            active["capture"] = None
        if active.get("guard"):
            try:
                if not active["guard"].close():
                    log("session {} firewall cleanup unconfirmed".format(active["session"]))
            except Exception as exc:
                log("session {} firewall cleanup failed: {}".format(active["session"], exc))
        handoff = active.get("handoff")
        if handoff is not None:
            try:
                handoff.release()
            except Exception as exc:
                log("session {} direct handoff cleanup failed: {}".format(active["session"], exc))
        log("session {} ended exit={} error={}".format(active["session"], code, self.last_error))
        # Transport session ended/disconnected: clear navd guidance so the HUD
        # cannot show held guidance from an ended session.
        try:
            clear_fn = getattr(self.nav_client, "clear", None)
            if callable(clear_fn):
                clear_fn("session_ended", self.clock())
        except Exception as exc:
            log("navd clear failed: " + str(exc))
        with self.lock:
            if self.active is active:
                self.active = None
                self.protocol.set_state("ended", self.clock())
                self._write_protocol()
            self.retry_at = self.clock() + 5000
            if not self.manual_hold:
                self.last_action = "session_ended"
        self._write_media_inactive()
        if active.get("source") == "direct":
            with self.direct_lock:
                self.direct_retry_at = self.clock() + DIRECT_RETRY_MS
            self._set_direct_state("idle")
        self._write_status(state="idle", message="session ended")

    def control_connect(self):
        with self.lock:
            self.manual_hold = False
            self._pending_disconnect = False
            active = self.active
            if active is None:
                self.manual_search_until = self.clock() + MANUAL_SEARCH_MS
                self.retry_at = 0
                self.last_error = None
                self.last_action = "connect_requested"
            else:
                self.manual_search_until = 0
                self.last_action = "connected"
        if active is None:
            self._write_status(state="searching", message="waiting for phone")
            return {"ok": True, "message": "正在查找手机"}
        self._write_status()
        return {"ok": True, "message": "CarWith 已连接"}

    def control_disconnect(self):
        with self.lock:
            self._pending_disconnect = True
        return {"ok": True, "message": "正在断开"}

    def _apply_manual_control(self, now):
        """Apply pending UI disconnect and expire a manual connect search."""
        terminate = None
        status_state = None
        status_message = None
        pending = False
        with self.lock:
            pending = self._pending_disconnect
            self._pending_disconnect = False
            active = self.active
            if pending:
                self.manual_hold = True
                self.manual_search_until = 0
                self.last_action = "disconnected"
                if active is not None:
                    terminate = active
                status_state = "idle"
                status_message = "disconnected by user"
            elif self.manual_search_until and active is None and now >= self.manual_search_until:
                self.manual_search_until = 0
                self.last_action = "no_phone"
                self.last_error = "NO_PHONE_FOUND"
                status_state = "idle"
                status_message = "no phone found"
            elif active is not None and self.manual_search_until:
                self.manual_search_until = 0
            if active is not None and status_state is not None:
                # The worker's reader thread will write the final idle state.
                status_state = None
                status_message = None
        if pending:
            self._cancel_direct("manual disconnect")
            if terminate is not None:
                try:
                    terminate["process"].terminate()
                except (OSError, ProcessLookupError):
                    pass
        if status_state is not None:
            self._write_status(state=status_state, message=status_message)
        return pending

    def run(self):
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        (self.runtime_dir / "discovery").mkdir(parents=True, exist_ok=True)
        self._write_status(state="idle", message="starting")
        try:
            self.listener = RawDiscoveryListener(self._on_discovery, self.interfaces_reader)
            self.listener.start()
            log("raw discovery listener started")
        except (OSError, AttributeError) as exc:
            self.last_error = "DISCOVERY_BIND_FAILED"
            log("raw discovery listener failed: " + str(exc))
            self.listener = None

        def stop_handler(_signum, _frame):
            self.stop_event.set()

        try:
            signal.signal(signal.SIGTERM, stop_handler)
            signal.signal(signal.SIGINT, stop_handler)
        except (AttributeError, ValueError):
            pass
        log("starting discovery/transport supervisor")
        try:
            while not self.stop_event.is_set():
                now = self.clock()
                self._apply_manual_control(now)
                self._prune_sightings(now)
                with self.lock:
                    active = self.active
                    retry_at = self.retry_at
                    manual_hold = self.manual_hold
                if active is None and not manual_hold:
                    pending = self._take_pending_direct()
                    if pending is not None:
                        self._start_session(pending)
                    elif self._has_recent_sighting(now) and self._direct_busy():
                        self._cancel_direct("phone hotspot discovery")
                    elif now >= retry_at:
                        candidate = self._candidate(now)
                        if candidate:
                            candidate["source"] = "discovery"
                            self._start_session(candidate)
                    with self.lock:
                        active = self.active
                    if active is None and not self.stop_event.is_set() and not manual_hold:
                        self._maybe_start_direct(now)
                self.stop_event.wait(0.2)
        finally:
            self._cancel_direct("shutdown")
            if self.listener:
                self.listener.stop()
            with self.lock:
                active = self.active
            if active:
                try:
                    active["process"].terminate()
                except OSError:
                    pass
                try:
                    active["process"].wait(timeout=3)
                except Exception:
                    try:
                        active["process"].kill()
                    except OSError:
                        pass
                if active.get("capture"):
                    try:
                        active["capture"].close()
                    except OSError:
                        pass
                if active.get("guard"):
                    active["guard"].close()
                handoff = active.get("handoff")
                if handoff is not None:
                    try:
                        handoff.release()
                    except Exception:
                        pass
                with self.lock:
                    if self.active is active:
                        self.active = None
                self.protocol.set_state("stopped", self.clock())
                self._write_protocol()
            self._write_status(state="stopped", message="stopped")
        return 0


MAC_LOCK = threading.Lock()


def start_control_socket(daemon, socket_path):
    """Serve UI manual connect/disconnect commands on runtime_dir/transport.sock."""
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists() or socket_path.is_symlink():
        info = socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode):
            raise OSError("transport control socket path is not a socket: " + str(socket_path))
        socket_path.unlink()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            raw = self.rfile.readline(4096)
            if not raw:
                return
            try:
                request = json.loads(raw.decode("utf-8"))
                if not isinstance(request, dict):
                    raise ValueError("not an object")
            except (ValueError, UnicodeDecodeError):
                response = {"ok": False, "error": "REQUEST_INVALID"}
            else:
                command = request.get("cmd")
                if command == "connect":
                    response = self.server.daemon.control_connect()
                elif command in ("disconnect", "cancel"):
                    response = self.server.daemon.control_disconnect()
                elif command == "status":
                    with self.server.daemon.lock:
                        response = {
                            "ok": True,
                            "manualHold": self.server.daemon.manual_hold,
                            "manualSearching": bool(self.server.daemon.manual_search_until and self.server.daemon.active is None),
                            "lastAction": self.server.daemon.last_action,
                        }
                else:
                    response = {"ok": False, "error": "REQUEST_INVALID"}
            try:
                self.wfile.write((json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
                self.wfile.flush()
            except OSError:
                pass

    class Server(socketserver.ThreadingUnixStreamServer):
        allow_reuse_address = True
        daemon_threads = True

    server = Server(str(socket_path), Handler)
    server.daemon = daemon
    try:
        os.chmod(str(socket_path), 0o660)
    except OSError:
        pass
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                              name="carwith-transport-control", daemon=True)
    thread.start()
    server.control_thread = thread
    return server


def stop_control_socket(server, socket_path):
    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
    try:
        Path(socket_path).unlink()
    except OSError:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR / "config.json")
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG_DIR)
    parser.add_argument("--uid", type=int, default=TRANSPORT_UID)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--probe", help="connect to one peer immediately (lab use)")
    parser.add_argument("--local", help="local IP for --probe")
    parser.add_argument("--interface", default="wlan0", help="interface for --probe")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        log(str(exc))
        return 2
    daemon = TransportDaemon(
        config,
        runtime_dir=args.runtime_dir,
        config_dir=args.config_dir,
        worker_path=args.worker,
        uid=args.uid,
    )
    if args.probe:
        if not args.local:
            log("--probe requires --local")
            return 2
        # (probe mode does not start the UI control socket)
        resolved = find_local_for_peer(
            [{"interface": args.interface, "address": args.local, "prefixlen": 24,
              "interfaceObject": ipaddress.IPv4Interface(args.local + "/24")}],
            args.probe,
            args.interface,
        )
        if not resolved:
            log("probe peer is not on the same subnet")
            return 2
        resolved["mac"] = None
        daemon._start_session(resolved)
        try:
            while daemon.active is not None:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        return 0
    control_path = args.runtime_dir / "transport.sock"
    control_server = None
    try:
        control_server = start_control_socket(daemon, control_path)
        log("manual control socket " + str(control_path))
    except OSError as exc:
        log("manual control socket failed: " + str(exc))
    try:
        return daemon.run()
    finally:
        stop_control_socket(control_server, control_path)


if __name__ == "__main__":
    raise SystemExit(main())
