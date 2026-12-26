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
import subprocess
import sys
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

TTL_MS = 8500
HOTSPOT_INTERFACE_RE = re.compile(r"^(?:wlan[0-9]+|wlan_bridge)$")
NAV_FORWARD_SERVICES = (0x10026, 0x10030)
NOISY_CAPTURE_SERVICES = (0x10035, 0x10036)
DEFAULT_CONFIG_DIR = Path("/var/opt/carwith")
DEFAULT_RUNTIME_DIR = Path("/run/carwith")
TRANSPORT_UID = 61010
MAX_CAPTURE_BYTES = 2 * 1024 * 1024 - 1024


def now_ms():
    return int(time.time() * 1000)


def log(message):
    print("carwith-transport: " + str(message), file=sys.stderr, flush=True)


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
                 interfaces_reader=None, arp_reader=None):
        self.config = config
        self.runtime_dir = Path(runtime_dir)
        self.config_dir = Path(config_dir)
        self.worker_path = Path(worker_path) if worker_path else Path(__file__).with_name("transport_worker.py")
        self.uid = int(uid)
        self.clock = clock or now_ms
        self.nav_client = nav_client or NavdClient(self.runtime_dir / "nav.sock")
        self.interfaces_reader = interfaces_reader or read_ipv4_interfaces
        self.arp_reader = arp_reader or read_arp
        self.discovery = DiscoveryTable()
        self.sightings = {}
        self.lock = threading.RLock()
        self.active = None
        self.retry_at = 0
        self.last_error = None
        self.status_path = self.runtime_dir / "transport.json"
        self.stop_event = threading.Event()
        self.listener = None

    def _write_status(self, state=None, message=None):
        with self.lock:
            active = self.active
            data = {
                "version": 1,
                "state": state or ("running" if active else "idle"),
                "message": message,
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
                "lastError": self.last_error,
            }
        try:
            write_json_atomic(self.status_path, data)
        except OSError as exc:
            log("cannot write transport.json: " + str(exc))
        return data

    def _on_discovery(self, peer_address, interface=None, mac=None):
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

    def _start_session(self, candidate):
        session_id = uuid.uuid4().hex[:12]
        interface = candidate["interface"]
        guard = None
        if interface == "wlan_bridge":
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
            self.retry_at = self.clock() + 10000
            return False
        active = {
            "session": session_id,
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
            "bluetoothAddress": "",
            "message": "starting worker",
            "ended": False,
        }
        with self.lock:
            self.active = active
        log("session {} starting {} -> {} via {}".format(
            session_id, candidate["local"], candidate["peer"], interface))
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
                        log("session {} nav 0x10030 action={} modifier={} distance={} road={!r}".format(
                            active["session"], candidate["actionCode"], candidate["modifierCode"],
                            candidate["distanceToManeuverMeters"], candidate["roadName"]))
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
        elif kind == "phone":
            active["phoneName"] = event.get("name") or active.get("phoneName", "")
            active["bluetoothAddress"] = event.get("bluetoothAddress") or active.get("bluetoothAddress", "")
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
        log("session {} ended exit={} error={}".format(active["session"], code, self.last_error))
        with self.lock:
            if self.active is active:
                self.active = None
            self.retry_at = self.clock() + 5000
        self._write_status(state="idle", message="session ended")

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
                self._prune_sightings(now)
                with self.lock:
                    active = self.active
                    retry_at = self.retry_at
                if active is None and now >= retry_at:
                    candidate = self._candidate(now)
                    if candidate:
                        self._start_session(candidate)
                self.stop_event.wait(0.2)
        finally:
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
                with self.lock:
                    if self.active is active:
                        self.active = None
            self._write_status(state="stopped", message="stopped")
        return 0


MAC_LOCK = threading.Lock()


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
    return daemon.run()


if __name__ == "__main__":
    raise SystemExit(main())
