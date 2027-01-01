#!/usr/bin/env python3
"""CarWith UI control bridge and phone-hotspot debug API.

Runs as root (systemd) and exposes a small whitelisted NDJSON socket for the
CarWith Bridge OAP app:
  /run/carwith/ui.sock

The service relays Wi-Fi requests to mgu-uplink's root-only control socket,
controls transportd manual connect/disconnect, and optionally runs a read-only
HTTP debug API bound only to the head unit's current phone-hotspot address.
"""

import argparse
from datetime import datetime, timezone
import errno
import http.server
import io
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
import tarfile
import threading
import time
import urllib.parse

_PAYLOAD_DIR = str(Path(__file__).resolve().parents[1])
if _PAYLOAD_DIR not in sys.path:
    sys.path.insert(0, _PAYLOAD_DIR)
try:
    from diag.collect_diag import (  # noqa: E402
        DEFAULT_COMMANDS as DIAG_COMMANDS,
        expand_journal_since,
        journal_since_for_file,
    )
except Exception:  # pragma: no cover - isolated script fallback
    DIAG_COMMANDS = ()
    expand_journal_since = lambda args, since: list(args)  # noqa: E731
    journal_since_for_file = lambda transport_path: "-800s"  # noqa: E731
try:
    from diag import boot_state as BOOT_STATE  # noqa: E402
    from diag import system_diag as SYSTEM_DIAG  # noqa: E402
except Exception:  # pragma: no cover - isolated script fallback
    BOOT_STATE = None
    SYSTEM_DIAG = None

DEFAULT_RUNTIME_DIR = "/run/carwith"
DEFAULT_CONFIG_DIR = "/var/opt/carwith"
DEFAULT_DIAG_DIR = "/var/opt/carwith/diagnostics"
DEFAULT_BOOTSTATE_DIR = DEFAULT_DIAG_DIR + "/bootstate"
DEFAULT_BOOTS_DIR = DEFAULT_DIAG_DIR + "/boots"
BOOTSTATE_DIR = DEFAULT_BOOTSTATE_DIR
BOOTS_DIR = DEFAULT_BOOTS_DIR
DEFAULT_OWNER_RUNTIME_DIR = "/run/owner-carlife-wireless"
DEFAULT_UPLINK_CTL = "/run/mgu-uplink/ctl.sock"
DEFAULT_UPLINK_STATUS = "/run/mgu-uplink/status.json"
DEFAULT_UPLINK_LEASE = "/run/mgu-uplink/lease.json"
DEFAULT_UI_SOCKET = "ui.sock"
DEFAULT_DEBUG_PORT = 8787
MIN_DEBUG_PORT = 1024
MAX_DEBUG_PORT = 65535
MAX_REQUEST = 8192
MAX_SSID = 64
MAX_PSK = 128
SERVICE_NAMES = ["carwith-netd", "carwith-navd", "carwith-transport",
                 "carwith-mediasource", "carwith-cluster", "carwith-vehicle",
                 "carwith-ui", "carwith-hud", "carwith-vision", "carwith-cluster-eta"]
LOG_SERVICES = [name + ".service" for name in SERVICE_NAMES]
DEFAULT_STATUS_TXT = "/run/cluster-render/status.txt"
DEFAULT_CALIB_DIR = "/var/opt/carwith/calib"
CALIB_FILE_MAX_BYTES = 2 * 1024 * 1024
CALIB_MAX_LISTED_FILES = 64
CALIB_PNG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.png$")
CALIB_PRIVACY_WARNING = (
    "隐私警告：本数据包显式包含标定材料（calib/：屏幕裁剪图像、车道/ETA 诊断与标定 JSON），\n"
    "可能包含屏幕内容、路名、图标等隐私信息；仅用于本地调试，请勿公开传播，调试结束后删除。\n"
)
SHOW_PROPERTIES = ("Id,ActiveState,SubState,UnitFileState,LoadState,NRestarts,"
                   "ExecMainStartTimestamp,ExecMainStatus,Result,MainPID,"
                   "ExecMainStartTimestampMonotonic,ActiveEnterTimestampMonotonic,Restart")
# Service state files mirrored in /run/carwith for the status.json summary.
SERVICE_STATUS_FILES = (
    ("carwith-netd", ("status.json",)),
    ("carwith-navd", ("nav.json",)),
    ("carwith-transport", ("transport.json",)),
    ("carwith-mediasource", ("mediasource.json",)),
    ("carwith-cluster", ("cluster.json",)),
    ("carwith-vehicle", ("vehicle.json",)),
    ("carwith-ui", ("display.json", "debug-api.json")),
    ("carwith-hud", ("hud.json",)),
    ("carwith-vision", ("vision.json", "lanes.json", "eta.json")),
    ("carwith-cluster-eta", ("cluster-eta.json",)),
)
# Commands selected from collect_diag.DEFAULT_COMMANDS for the debug bundle.
BUNDLE_COMMANDS = (
    "journal-mediasource", "systemctl-mediasource", "systemctl-show-mediasource",
    "journal-hud", "journal-vision", "journal-cluster-eta", "journal-ui",
    "systemctl-show-hud", "systemctl-show-vision", "systemctl-show-cluster-eta",
    "systemctl-is-enabled", "systemctl-list-unit-files",
    "systemctl-status", "systemctl-failed", "ls-mgu-hud", "ls-cluster-render",
)


def log(message):
    print("carwith-ui: " + str(message), file=sys.stderr, flush=True)


def read_json(path):
    try:
        data = Path(path).read_text(encoding="utf-8")
        value = json.loads(data)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def write_json_atomic(path, data, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = str(path) + "." + str(os.getpid()) + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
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


def read_component_version():
    try:
        path = Path(__file__).resolve().parents[2] / "component.json"
        return str(json.loads(path.read_text(encoding="utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def int_or(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def is_true(value):
    return value is True or value == 1 or value == "1"


def clean_text(value, limit):
    if value is None:
        return ""
    return str(value)[:limit]


def translate_uplink_error(raw):
    """Turn mgu-uplink English refusals into short Chinese UI messages."""
    text = str(raw or "").lower()
    if "wrong password" in text or "4-way" in text or "handshake" in text:
        return "密码错误，请重新输入"
    if "not found" in text:
        return "未找到该网络"
    if "timed out" in text or "timeout" in text:
        return "连接超时，请重试"
    if "not saved" in text:
        return "该网络未保存"
    if "association rejected" in text or "authentication rejected" in text:
        return "连接被拒绝，请检查密码或路由器设置"
    if "not ready" in text or "switched off" in text or "unavailable" in text:
        return "Wi-Fi 不可用，请检查无线网络"
    if "network name" in text or "passphrase" in text or "password" in text or "psk" in text:
        return "网络名称或密码格式无效"
    if "busy" in text:
        return "网络正忙，请稍后重试"
    if "not supported" in text or "unsupported" in text:
        return "当前 Wi-Fi 不支持该操作"
    return "操作失败，请稍后重试"


def unix_request(socket_path, request, timeout=5.0, max_response=1024 * 1024):
    """One JSON line out, one JSON line back over a Unix stream socket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        payload = (json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        client.sendall(payload)
        buffer = bytearray()
        while b"\n" not in buffer and len(buffer) < max_response:
            chunk = client.recv(65536)
            if not chunk:
                break
            buffer.extend(chunk)
    line = bytes(buffer).split(b"\n", 1)[0]
    if not line:
        raise ValueError("empty response")
    value = json.loads(line.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("invalid response")
    return value


class UplinkClient:
    def __init__(self, ctl_path, status_path, lease_path):
        self.ctl_path = Path(ctl_path)
        self.status_path = Path(status_path)
        self.lease_path = Path(lease_path)

    def current_ip(self):
        status = read_json(self.status_path) or {}
        lease = read_json(self.lease_path)
        if status.get("state") == "online" and isinstance(lease, dict):
            ip = clean_text(lease.get("ip"), 64).strip()
            if ip:
                return ip
        return None

    def current_interface(self):
        status = read_json(self.status_path) or {}
        lease = read_json(self.lease_path)
        if status.get("state") == "online" and isinstance(lease, dict):
            return clean_text(lease.get("interface"), 24).strip()
        return ""

    def snapshot(self):
        status = read_json(self.status_path) or {}
        lease = read_json(self.lease_path)
        wifi = status.get("wifi") if isinstance(status.get("wifi"), dict) else {}
        networks = []
        seen = set()
        raw_networks = wifi.get("networks") if isinstance(wifi.get("networks"), list) else []
        for item in raw_networks:
            if not isinstance(item, dict):
                continue
            ssid = clean_text(item.get("ssid"), MAX_SSID)
            if not ssid or ssid in seen:
                continue
            seen.add(ssid)
            networks.append({
                "ssid": ssid,
                "signal": int_or(item.get("signal")),
                "secure": bool(item.get("secure")),
                "saved": bool(item.get("saved")),
                "current": bool(item.get("current")),
            })
            if len(networks) >= 20:
                break
        saved = []
        for name in (wifi.get("saved") if isinstance(wifi.get("saved"), list) else []):
            ssid = clean_text(name, MAX_SSID)
            if ssid and ssid not in saved:
                saved.append(ssid)
        for item in networks:
            if item["saved"] and item["ssid"] not in saved:
                saved.append(item["ssid"])
        online = status.get("state") == "online" or (
            wifi.get("link") in ("online", "connected") and bool(wifi.get("ip")))
        ip = self.current_ip() or (clean_text(wifi.get("ip"), 64) or None if online else None)
        device = status.get("device") if isinstance(status.get("device"), dict) else {}
        return {
            "available": bool(status),
            "state": clean_text(status.get("state"), 32) or "searching",
            "online": online,
            "kind": clean_text(device.get("kind"), 16),
            "name": clean_text(device.get("name"), 120),
            "ip": ip,
            "lease": {
                "ip": clean_text(lease.get("ip"), 64) if isinstance(lease, dict) else "",
                "interface": clean_text(lease.get("interface"), 32) if isinstance(lease, dict) else "",
            } if isinstance(lease, dict) else None,
            "wifi": {
                "available": bool(wifi),
                "enabled": bool(wifi.get("enabled")),
                "link": clean_text(wifi.get("link"), 24),
                "ssid": clean_text(wifi.get("ssid"), MAX_SSID),
                "ip": clean_text(wifi.get("ip"), 64),
                "signal": int_or(wifi.get("signal")),
                "scanning": bool(wifi.get("scanning")),
                "allow5ghz": bool(wifi.get("allow5ghz")),
                "error": translate_uplink_error(wifi.get("error")) if wifi.get("error") else "",
                "networks": networks,
                "saved": saved,
            },
        }

    def request(self, payload):
        try:
            reply = unix_request(self.ctl_path, payload, timeout=8.0)
        except (OSError, ValueError) as exc:
            log("uplink request failed: " + str(exc))
            return {"ok": False, "error": "Wi-Fi 服务暂不可用，请稍后重试"}
        if reply.get("ok"):
            return {"ok": True}
        log("uplink refused " + str(payload.get("op")) + ": " + str(reply.get("error") or ""))
        return {"ok": False, "error": translate_uplink_error(reply.get("error"))}


class DisplaySettings:
    """Persisted display switches.

    Boolean switches (media / panel / HUD / HUD lanes / goal hint / bottom ETA
    / ETA estimate) are writable through the UI; xviewY, hudProfile and
    etaClusterY are config-file items that are still loaded/saved here so a UI
    toggle never wipes them. The runtime mirror /run/carwith/display.json is
    polled by the cluster / hud / vision / cluster-eta services.
    """

    KEYS = ("media", "panel", "hud", "hudShowLanes", "hudGoalHint", "etaOnCluster", "etaShowEstimate")
    XVIEW_Y_MIN = 8
    XVIEW_Y_MAX = 120
    XVIEW_Y_DEFAULT = 22
    HUD_PROFILES = ("auto", "full", "half")
    ETA_CLUSTER_Y_MIN = 600
    ETA_CLUSTER_Y_MAX = 690
    ETA_CLUSTER_Y_DEFAULT = 668

    def __init__(self, runtime_dir, config_dir):
        self.runtime_path = Path(runtime_dir) / "display.json"
        self.config_path = Path(config_dir) / "config.json"
        self._lock = threading.RLock()
        self.state = {
            "media": True,
            "panel": True,
            "xviewY": self.XVIEW_Y_DEFAULT,
            "hud": False,
            "hudProfile": "auto",
            "hudShowLanes": True,
            "hudGoalHint": True,
            "etaOnCluster": False,
            "etaShowEstimate": False,
            "etaClusterY": self.ETA_CLUSTER_Y_DEFAULT,
        }
        self.load()
        if self.runtime_path.parent.exists():
            self.write_runtime()

    def _position_value(self, value, low, high, default):
        if isinstance(value, bool) or not isinstance(value, int):
            return default
        return value if low <= value <= high else default

    def load(self):
        with self._lock:
            cfg = read_json(self.config_path) or {}
            raw = cfg.get("display") if isinstance(cfg.get("display"), dict) else {}
            media = raw.get("media") is not False
            if "panel" in raw:
                panel = raw.get("panel") is not False
            elif "top" in raw or "bc" in raw:
                panel = raw.get("top", True) is not False and raw.get("bc", True) is not False
            else:
                panel = True
            hud_profile = raw.get("hudProfile")
            if not isinstance(hud_profile, str) or hud_profile not in self.HUD_PROFILES:
                hud_profile = "auto"
            self.state = {
                "media": media,
                "panel": panel,
                "xviewY": self._position_value(raw.get("xviewY"), self.XVIEW_Y_MIN,
                                                 self.XVIEW_Y_MAX, self.XVIEW_Y_DEFAULT),
                "hud": raw.get("hud") is True,
                "hudProfile": hud_profile,
                "hudShowLanes": raw.get("hudShowLanes") is not False,
                "hudGoalHint": raw.get("hudGoalHint") is not False,
                "etaOnCluster": raw.get("etaOnCluster") is True,
                "etaShowEstimate": raw.get("etaShowEstimate") is True,
                "etaClusterY": self._position_value(raw.get("etaClusterY"), self.ETA_CLUSTER_Y_MIN,
                                                    self.ETA_CLUSTER_Y_MAX, self.ETA_CLUSTER_Y_DEFAULT),
            }

    def snapshot(self):
        with self._lock:
            return dict(self.state)

    def write_runtime(self):
        with self._lock:
            try:
                payload = {"version": 1}
                payload.update(self.state)
                payload["updatedAt"] = int(time.time() * 1000)
                write_json_atomic(self.runtime_path, payload, mode=0o644)
            except OSError as exc:
                log("display settings runtime write failed: " + str(exc))

    def _save_locked(self):
        cfg = read_json(self.config_path)
        if not isinstance(cfg, dict):
            cfg = {"version": 1}
        cfg["display"] = dict(self.state)
        try:
            write_json_atomic(self.config_path, cfg, mode=0o600)
        except OSError as exc:
            log("display settings save failed: " + str(exc))
            return False
        self.write_runtime()
        return True

    def _save(self):
        with self._lock:
            return self._save_locked()

    def set(self, key, on):
        # Accept old app builds that still send top/bc; both map to panel.
        if key in ("top", "bc"):
            key = "panel"
        if key not in self.KEYS:
            return {"ok": False, "error": "未知显示项目"}
        with self._lock:
            self.state[key] = bool(on)
            if not self._save_locked():
                return {"ok": False, "error": "显示设置保存失败，请稍后重试"}
            return {"ok": True, "display": dict(self.state)}

    def set_xview_y(self, value):
        if isinstance(value, bool) or not isinstance(value, int):
            return {"ok": False, "error": "垂直位置应为整数"}
        if not (self.XVIEW_Y_MIN <= value <= self.XVIEW_Y_MAX):
            return {"ok": False, "error": "垂直位置范围应为 %d-%d" % (self.XVIEW_Y_MIN, self.XVIEW_Y_MAX)}
        with self._lock:
            self.state["xviewY"] = value
            if not self._save_locked():
                return {"ok": False, "error": "显示设置保存失败，请稍后重试"}
            return {"ok": True, "display": dict(self.state)}


class XviewKnobAdjuster:
    """Consume iDrive rotary/push events from /run/carwith/knob.json.

    The OAP app toggles an "adjusting" mode via the xview-adjust command. While
    active, this daemon thread polls knob.json every 100 ms, applies rotations
    (±8 px within 8-120), flushes the position at ~10 Hz, and exits on a push
    (after a short guard), on 10 s without events, or on an explicit off.
    """

    STEP = 8
    SESSION_MS = 10000
    GUARD_MS = 600
    POLL_SECONDS = 0.1
    SAVE_MS = 100

    def __init__(self, display, runtime_dir, clock=time.time, log_fn=log):
        self.display = display
        self.knob_path = Path(runtime_dir) / "knob.json"
        self.clock = clock
        self.log = log_fn
        self.active = False
        self.deadline = 0.0
        self.guard_until = 0.0
        self.last_seq = None
        self.last_save = 0.0
        self.pending_y = None
        self.limit = ""
        self._lock = threading.RLock()
        self._thread = None
        self._stop = threading.Event()

    def _now_ms(self):
        return int(self.clock() * 1000)

    def adjusting(self):
        return bool(self.active)

    def snapshot(self):
        return {"adjusting": self.adjusting(), "adjustLimit": self.limit}

    def set(self, on):
        if on:
            with self._lock:
                self.active = True
                now = self._now_ms()
                self.deadline = now + self.SESSION_MS
                self.guard_until = now + self.GUARD_MS
                self.last_seq = self._read_seq()
                self.last_save = 0
                self.pending_y = None
                self.limit = ""
            self._ensure_thread()
            self.log("xView adjust mode on (knob rotation/push)")
            return {"ok": True, "display": self._status()}
        return self._end("requested")

    def _status(self):
        value = self.display.snapshot()
        value.update(self.snapshot())
        return value

    def _read_seq(self):
        knob = read_json(self.knob_path)
        if not isinstance(knob, dict):
            return None
        try:
            return int(knob.get("seq"))
        except (TypeError, ValueError):
            return None

    def _ensure_thread(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="carwith-xview-knob", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.wait(self.POLL_SECONDS):
            try:
                self.tick()
            except Exception as exc:  # keep the daemon alive
                self.log("xView adjust failed: " + str(exc))

    def close(self):
        self._stop.set()

    def tick(self):
        with self._lock:
            if not self.active:
                return
            now = self._now_ms()
            knob = read_json(self.knob_path)
            if not isinstance(knob, dict):
                if now >= self.deadline:
                    self._end("timeout")
                return
            events = knob.get("events") if isinstance(knob.get("events"), list) else []
            seq = knob.get("seq")
            try:
                seq = int(seq)
            except (TypeError, ValueError):
                seq = None
            if self.last_seq is None:
                self.last_seq = seq
                events = []
            elif seq is not None and self.last_seq is not None and seq < self.last_seq:
                # vehicle_bridge restarted and reset its event counter.
                self.last_seq = seq - 1
            for event in events:
                if not isinstance(event, dict):
                    continue
                try:
                    event_seq = int(event.get("seq"))
                except (TypeError, ValueError):
                    continue
                if event_seq <= (self.last_seq if self.last_seq is not None else -1):
                    continue
                self.last_seq = event_seq
                if event.get("op") == "press":
                    try:
                        at = int(event.get("at"))
                    except (TypeError, ValueError):
                        at = now
                    if at > self.guard_until:
                        self._end("press")
                        return
                elif event.get("op") == "rotate":
                    direction = str(event.get("dir") or "")
                    if direction == "right":
                        step = self.STEP
                    elif direction == "left":
                        step = -self.STEP
                    else:
                        delta = int_or(event.get("delta"), 0) or 0
                        step = self.STEP if delta > 0 else (-self.STEP if delta < 0 else 0)
                    if step == 0:
                        continue
                    value = self.pending_y if self.pending_y is not None else \
                        self.display.snapshot().get("xviewY", self.display.XVIEW_Y_DEFAULT)
                    target = value + step
                    self.limit = ""
                    if target < self.display.XVIEW_Y_MIN:
                        target = self.display.XVIEW_Y_MIN
                        self.limit = "min"
                    elif target > self.display.XVIEW_Y_MAX:
                        target = self.display.XVIEW_Y_MAX
                        self.limit = "max"
                    self.pending_y = target
                    self.deadline = now + self.SESSION_MS
                    self._flush(now, force=False)
            if self.pending_y is not None:
                self._flush(now, force=False)
            if now >= self.deadline:
                self._end("timeout")

    def _flush(self, now, force):
        if self.pending_y is None:
            return
        if not force and self.last_save and now - self.last_save < self.SAVE_MS:
            return
        value = self.pending_y
        self.pending_y = None
        self.last_save = now
        result = self.display.set_xview_y(value)
        if not result.get("ok"):
            self.log("xView position save failed: " + str(result.get("error") or ""))

    def _end(self, reason):
        with self._lock:
            if not self.active:
                return {"ok": True, "display": self._status()}
            # Force a final write so the last rotation is never lost.
            if self.pending_y is not None:
                value = self.pending_y
                self.pending_y = None
                self.display.set_xview_y(value)
            self.active = False
            self.limit = ""
        self.log("xView adjust mode off (" + reason + ")")
        return {"ok": True, "display": self._status()}


class HotspotRecovery:
    """Keep trying to find/join the saved phone hotspot after boot.

    mgu-uplink may scan once before the phone hotspot is ready. While offline,
    periodically rescan and auto-join the first saved network that appears.
    """

    def __init__(self, uplink, clock=time.time, scan_gap=8.0, connect_gap=12.0, log_fn=None):
        self.uplink = uplink
        self.clock = clock
        self.scan_gap = scan_gap
        self.connect_gap = connect_gap
        self.log = log_fn or log
        self.last_scan = 0.0
        self.last_enable = 0.0
        self.last_connect = {}

    def tick(self, snapshot=None):
        snap = snapshot if isinstance(snapshot, dict) else self.uplink.snapshot()
        if snap.get("online"):
            self.last_connect.clear()
            return
        wifi = snap.get("wifi") if isinstance(snap.get("wifi"), dict) else {}
        if not wifi.get("available"):
            return
        now = self.clock()
        if not wifi.get("enabled"):
            # Respect an explicit Wi-Fi off choice from the app; recovery only
            # rescans/rejoins saved networks while Wi-Fi is enabled.
            return
        link = str(wifi.get("link") or "")
        if wifi.get("scanning") or link in ("scanning", "connecting"):
            return
        saved = [str(name) for name in (wifi.get("saved") if isinstance(wifi.get("saved"), list) else []) if name]
        if not saved:
            return
        saved_set = set(saved)
        target = None
        for item in (wifi.get("networks") if isinstance(wifi.get("networks"), list) else []):
            if not isinstance(item, dict):
                continue
            ssid = clean_text(item.get("ssid"), MAX_SSID)
            if not ssid:
                continue
            if item.get("saved") or item.get("current") or ssid in saved_set:
                target = ssid
                break
        if target:
            if now - self.last_connect.get(target, 0.0) >= self.connect_gap:
                self.last_connect[target] = now
                result = self.uplink.request({"op": "wifi-connect", "ssid": target})
                if isinstance(result, dict) and not result.get("ok"):
                    self.log("auto recovery: reconnect " + target + " failed: " + str(result.get("error") or ""))
                else:
                    self.log("auto recovery: reconnecting saved hotspot " + target)
            return
        if now - self.last_scan >= self.scan_gap:
            self.last_scan = now
            self.uplink.request({"op": "wifi-scan"})
            self.log("auto recovery: rescanning hotspot networks")


class TransportControl:
    def __init__(self, socket_path, status_path):
        self.socket_path = Path(socket_path)
        self.status_path = Path(status_path)

    def snapshot(self):
        status = read_json(self.status_path) or {}
        state = clean_text(status.get("state"), 32) or "idle"
        active = bool(status.get("session"))
        video_frames = int_or(status.get("videoFrames"), 0) or 0
        raw_bridge = status.get("bridge") if isinstance(status.get("bridge"), dict) else {}
        bridge = {
            "audioBridge": int_or(raw_bridge.get("audioBridge"), 0) or 0,
            "projectionInfoBridge": int_or(raw_bridge.get("projectionInfoBridge"), 0) or 0,
            "nativeReady": bool(raw_bridge.get("nativeReady")),
            "active": bool(raw_bridge.get("active")),
            "musicRouteState": int_or(raw_bridge.get("musicRouteState"), -1),
            "musicConfigured": bool(raw_bridge.get("musicConfigured")),
            "musicFocusRequested": bool(raw_bridge.get("musicFocusRequested")),
            "musicPaused": bool(raw_bridge.get("musicPaused")),
            "musicAnnounced": bool(raw_bridge.get("musicAnnounced")),
            "musicLastDrop": clean_text(raw_bridge.get("musicLastDrop"), 32),
            "videoFrames": int_or(raw_bridge.get("videoFrames"), 0) or 0,
        }
        connected = active and (
            video_frames > 0 or bridge["active"] or bridge["nativeReady"] or bridge["videoFrames"] > 0)
        return {
            "available": bool(status),
            "state": state,
            "message": clean_text(status.get("message"), 120),
            "session": clean_text(status.get("session"), 40),
            "active": active,
            "connected": connected,
            "peer": clean_text(status.get("peer"), 64),
            "phoneName": clean_text(status.get("phoneName"), 120),
            "source": clean_text(status.get("source"), 32),
            "manualHold": bool(status.get("manualHold")),
            "manualSearching": bool(status.get("manualSearching")),
            "lastAction": clean_text(status.get("lastAction"), 32),
            "lastError": clean_text(status.get("lastError"), 80),
            "videoFrames": video_frames,
            "bridge": bridge,
        }

    def request(self, command):
        try:
            reply = unix_request(self.socket_path, {"cmd": command}, timeout=4.0)
        except (OSError, ValueError) as exc:
            log("transport control failed: " + str(exc))
            return {"ok": False, "error": "连接服务暂不可用，请稍后重试"}
        if reply.get("ok"):
            return {"ok": True, "message": clean_text(reply.get("message"), 80)}
        return {"ok": False, "error": clean_text(reply.get("error"), 80) or "操作失败，请稍后重试"}


def carwith_app_log_files():
    # The projection app writes next to its own package folder; cover the
    # common OAP deployment roots used by different firmware images.
    found = []
    for root in (Path("/var/opt/public/oap"), Path("/opt/oap"), Path("/var/opt/oap")):
        try:
            found.extend(path for path in root.glob("oap_*/data/carwith-ui.log") if path.is_file())
        except OSError:
            continue
    unique = {str(path): path for path in found}
    try:
        files = sorted(unique.values(), key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        return []
    return files[:2]


_LOG_TIMESTAMP_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2}T[^\]]+?)\]")


def log_line_epoch(line):
    """Parse the leading ISO timestamp written by the OAP projection app."""
    match = _LOG_TIMESTAMP_RE.search(line or "")
    if not match:
        return None
    raw = match.group(1).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def app_log_cutoff(runtime_dir=DEFAULT_RUNTIME_DIR):
    transport = read_json(Path(runtime_dir) / "transport.json")
    if isinstance(transport, dict):
        started = transport.get("startedAt")
        if isinstance(started, (int, float)) and not isinstance(started, bool) and started > 0:
            return started / 1000.0 - 120.0
    # No active session metadata: drop clearly stale logs from older days.
    return time.time() - 24 * 3600.0


def filter_app_log_lines(lines, cutoff):
    kept = []
    for line in lines:
        epoch = log_line_epoch(line)
        if epoch is None or epoch >= cutoff:
            kept.append(line)
    return kept


def carwith_app_logs(lines=100, since_epoch=None):
    out = []
    limit = max(1, int(lines))
    cutoff = time.time() - 24 * 3600.0 if since_epoch is None else since_epoch
    for path in carwith_app_log_files():
        try:
            content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        label = path.parent.parent.name
        content = filter_app_log_lines(content, cutoff)
        for line in content[-limit:]:
            out.append("[" + label + "] " + line)
    return out


def _read_bounded(path, limit=8192):
    try:
        data = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return data[:limit]


def _run_bounded(args, timeout=2.0, limit=65536):
    try:
        result = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, text=True, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    return text[:limit] if text else None


def _run_bundle_command(args, timeout=4.0, limit=131072):
    try:
        result = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    text = result.stdout or ""
    if len(text) > limit:
        text = text[:limit] + "\n[truncated]\n"
    body = "$ {}\n[exit {}]\n{}\n".format(" ".join(args), result.returncode, text)
    return body


def _diag_command(name):
    for item_name, args in DIAG_COMMANDS:
        if item_name == name:
            return list(args)
    return None


SENSITIVE_CONFIG_KEYS = {
    "psk", "password", "passwd", "token", "secret", "wifi", "apikey",
    "api_key", "authorization", "credential", "credentials",
}


def sanitize_bundle_config(value):
    if isinstance(value, dict):
        return {
            key: sanitize_bundle_config(item)
            for key, item in value.items()
            if str(key).lower() not in SENSITIVE_CONFIG_KEYS
        }
    if isinstance(value, list):
        return [sanitize_bundle_config(item) for item in value]
    return value


def read_tail_bytes(path, limit):
    try:
        with Path(path).open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - limit))
            return stream.read(limit)
    except OSError:
        return None


def parse_systemctl_show(text):
    """Parse `systemctl show` property blocks into {unit: summary}."""
    blocks = []
    cur = {}

    def flush():
        if cur and cur.get("Id"):
            uid = str(cur["Id"])
            blocks.append((uid, dict(cur)))

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            flush()
            cur = {}
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key == "Id" and "Id" in cur:
            flush()
            cur = {}
        cur[key] = value.strip()
    flush()
    units = {}
    for uid, props in blocks:
        short = uid[:-len(".service")] if uid.endswith(".service") else uid
        units[short] = {
            "id": uid,
            "activeState": props.get("ActiveState", ""),
            "subState": props.get("SubState", ""),
            "unitFileState": props.get("UnitFileState", ""),
            "loadState": props.get("LoadState", ""),
            "nRestarts": int_or(props.get("NRestarts"), 0),
            "execMainStartTimestamp": props.get("ExecMainStartTimestamp", ""),
            "execMainStatus": props.get("ExecMainStatus", ""),
            "result": props.get("Result", ""),
            "mainPid": int_or(props.get("MainPID"), 0),
            "execMainStartTimestampMonotonic": int_or(props.get("ExecMainStartTimestampMonotonic"), 0),
            "activeEnterTimestampMonotonic": int_or(props.get("ActiveEnterTimestampMonotonic"), 0),
            "restart": props.get("Restart", ""),
        }
    return units


def _diag_field_unavailable(message):
    return {"available": False, "error": str(message), "lines": ""}


def _diag_command_field(args, timeout=3.0, limit=65536, runner=None):
    sd = SYSTEM_DIAG
    if sd is None:
        return _diag_field_unavailable("diag module unavailable")
    try:
        return sd.command_field(args, timeout=timeout, limit=limit, runner=runner)
    except Exception as exc:
        return _diag_field_unavailable(str(exc) or exc.__class__.__name__)


def boot_diagnostics(state_dir=None, boots_dir=None, runner=None, root="/", now_ms=None):
    """Best-effort reboot diagnostics for the debug bundle (system.json).

    A debug download taken after an unexpected head-unit reboot needs evidence
    about the previous boot (kernel errors, OOM/watchdog, systemd failures).
    The regular service log only shows the current boot, and on the head unit
    the journal is volatile/rotated, so this combines:

    * bootstate archive (previous heartbeat state + kernel tail, see
      ``diag/boot_state.py``),
    * journalctl previous/current boot queries (structured fields),
    * pstore, watchdog, thermal, power, vmstat OOM, last -x,
    * systemd unit state (``units`` with monotonic timestamps/restart props).

    All new fields are best-effort: failures report ``available: False`` with
    an ``error`` string (and never raise); single commands time out <= 3 s and
    outputs are truncated to <= 64 KiB per field.
    """
    sd = SYSTEM_DIAG
    bs = BOOT_STATE
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    info = {"collectedAt": now_ms}
    uptime_value = None
    uptime = _read_bounded("/proc/uptime", 256)
    if uptime:
        try:
            uptime_value = round(float(uptime.split()[0]), 3)
            info["uptimeSeconds"] = uptime_value
        except (ValueError, IndexError):
            info["uptimeRaw"] = uptime.strip()
    for key, path in (
        ("kernelVersion", "/proc/sys/kernel/osrelease"),
        ("loadavg", "/proc/loadavg"),
        ("meminfo", "/proc/meminfo"),
    ):
        value = _read_bounded(path)
        if value:
            info[key] = value.strip() if key != "meminfo" else value
    # Legacy string fields kept for compatibility.
    for key, command in (
        ("boots", ["journalctl", "--list-boots", "--no-pager"]),
        ("currentBootErrors", ["journalctl", "-b", "0", "-p", "err", "-n", "80", "--no-pager", "-o", "short-iso"]),
        ("failedUnits", ["systemctl", "--failed", "--no-pager"]),
    ):
        output = _run_bounded(command)
        if output:
            info[key] = output

    # --- bootstate archive (previous boot heartbeat state) -----------------
    state_path = Path(state_dir) if state_dir else Path(DEFAULT_BOOTSTATE_DIR)
    boots_path = Path(boots_dir) if boots_dir else None
    previous = None
    bootstate_error = ""
    if bs is not None:
        try:
            previous = bs.load_previous_boot(state_path, boots_dir=boots_path)
        except Exception as exc:
            previous = None
            bootstate_error = str(exc) or exc.__class__.__name__
    else:
        bootstate_error = "boot_state module unavailable"
    current_state = None
    archives = []
    if bs is not None:
        try:
            current_state = bs.load_current(state_path)
        except Exception:
            current_state = None
        try:
            archives = bs.boots_index(state_path, boots_dir=boots_path)
        except Exception:
            archives = []
    info["previousBootLastState"] = previous.get("state") if isinstance(previous, dict) else None
    info["previousBootId"] = (previous.get("bootId") or "") if isinstance(previous, dict) else ""
    info["previousBootGapSeconds"] = previous.get("gapSeconds") if isinstance(previous, dict) else None
    info["currentBootState"] = current_state
    previous_available = bool(isinstance(previous, dict) and previous.get("available"))
    info["bootstate"] = {
        "available": previous_available or current_state is not None,
        "error": bootstate_error or (
            "" if (previous_available or current_state is not None)
            else ((previous.get("error") if isinstance(previous, dict) else "") or "no bootstate heartbeats recorded yet")
        ),
        "stateDir": str(state_path),
        "bootsDir": str(boots_path or (state_path.parent / "boots")),
        "currentPresent": current_state is not None,
        "previousBootId": info["previousBootId"],
        "gapSeconds": info["previousBootGapSeconds"],
        "archives": archives,
    }

    # --- structured previous/current boot evidence -------------------------
    if sd is not None:
        info["previousBootWarnings"] = _diag_command_field(
            ["journalctl", "-b", "-1", "-p", "warning", "-n", "120", "--no-pager", "-o", "short-iso"],
            runner=runner,
        )
        info["previousBootErrors"] = _diag_command_field(
            ["journalctl", "-b", "-1", "-p", "err", "-n", "80", "--no-pager", "-o", "short-iso"],
            runner=runner,
        )
        archive_tail = None
        archive_note = ""
        if not isinstance(previous, dict) or not previous_available:
            archive_note = "bootstate archive unavailable: " + (
                (previous.get("error") if isinstance(previous, dict) else bootstate_error) or "missing"
            )
        elif not (previous.get("kernelTail") or "").strip():
            archive_note = "bootstate archive has no kernel tail"
        else:
            archive_tail = previous.get("kernelTail")
        try:
            info["previousBootKernelTail"] = sd.collect_previous_boot_kernel(
                runner=runner, archive_tail=archive_tail, archive_note=archive_note,
            )
        except Exception as exc:
            info["previousBootKernelTail"] = {
                "available": False, "error": str(exc), "lines": "", "source": "none",
            }
        try:
            info["previousBootCritical"] = sd.collect_previous_boot_critical(runner=runner)
        except Exception as exc:
            info["previousBootCritical"] = {
                "available": False, "error": str(exc), "lines": "", "mode": "none", "matched": 0,
            }
        info["journalCurrentTail"] = _diag_command_field(
            ["journalctl", "-b", "0", "-k", "--no-pager", "-n", "100", "-o", "short-iso"],
            runner=runner,
        )
        try:
            info["journalCurrentCritical"] = sd.collect_current_critical(runner=runner)
        except Exception as exc:
            info["journalCurrentCritical"] = {
                "available": False, "error": str(exc), "lines": "", "mode": "filter",
                "sourceLines": 0, "matched": 0,
            }
        try:
            warnings = sd.collect_kernel_warnings(runner=runner)
        except Exception as exc:
            warnings = {
                "available": False, "error": str(exc), "lines": "", "rawLines": 0,
                "keptLines": 0, "filteredLines": 0, "ipsecBlocked": 0,
            }
        info["kernelWarnings"] = warnings.get("lines", "")
        info["kernelWarningsFiltered"] = warnings
        info["kernelWarningsNoise"] = {"ipsecBlocked": int(warnings.get("ipsecBlocked") or 0)}
        try:
            info["journalStorage"] = sd.collect_journal_storage(runner=runner, root=root)
        except Exception as exc:
            info["journalStorage"] = _diag_field_unavailable(str(exc))
        try:
            info["pstore"] = sd.collect_pstore(root=root)
        except Exception as exc:
            info["pstore"] = {"available": False, "error": str(exc), "entries": []}
        try:
            info["watchdog"] = sd.collect_watchdog(root=root)
        except Exception as exc:
            info["watchdog"] = {"available": False, "error": str(exc), "devices": []}
        try:
            info["thermal"] = sd.collect_thermal(root=root)
        except Exception as exc:
            info["thermal"] = {"available": False, "error": str(exc), "zones": []}
        try:
            info["power"] = sd.collect_power(root=root)
        except Exception as exc:
            info["power"] = {"available": False, "error": str(exc), "supplies": []}
        try:
            info["vmstatOom"] = sd.read_vmstat_oom(root=root)
        except Exception:
            info["vmstatOom"] = None
        try:
            info["procStatBtime"] = sd.read_proc_stat_btime(root=root)
        except Exception:
            info["procStatBtime"] = None
        try:
            info["last"] = sd.collect_last(runner=runner)
        except Exception as exc:
            info["last"] = _diag_field_unavailable(str(exc))
        info["whoBoot"] = _diag_command_field(["who", "-b"], limit=4096, runner=runner)
    else:  # pragma: no cover - isolated script fallback
        for key in ("previousBootWarnings", "previousBootErrors", "journalCurrentTail", "whoBoot"):
            info[key] = _diag_field_unavailable(bootstate_error or "diag module unavailable")
        info["previousBootKernelTail"] = {
            "available": False, "error": bootstate_error or "diag module unavailable",
            "lines": "", "source": "none",
        }
        info["previousBootCritical"] = {
            "available": False, "error": bootstate_error or "diag module unavailable",
            "lines": "", "mode": "none", "matched": 0,
        }
        info["journalCurrentCritical"] = {
            "available": False, "error": bootstate_error or "diag module unavailable",
            "lines": "", "mode": "filter", "sourceLines": 0, "matched": 0,
        }
        info["journalStorage"] = _diag_field_unavailable(bootstate_error or "diag module unavailable")
        info["pstore"] = {"available": False, "error": "diag module unavailable", "entries": []}
        info["watchdog"] = {"available": False, "error": "diag module unavailable", "devices": []}
        info["thermal"] = {"available": False, "error": "diag module unavailable", "zones": []}
        info["power"] = {"available": False, "error": "diag module unavailable", "supplies": []}
        info["last"] = _diag_field_unavailable("diag module unavailable")
        info["kernelWarnings"] = ""
        info["kernelWarningsFiltered"] = {
            "available": False, "error": "diag module unavailable", "lines": "",
            "rawLines": 0, "keptLines": 0, "filteredLines": 0, "ipsecBlocked": 0,
        }
        info["kernelWarningsNoise"] = {"ipsecBlocked": 0}
        info["vmstatOom"] = None
        info["procStatBtime"] = None

    # --- boot identity / time base -----------------------------------------
    if bs is not None:
        try:
            info["bootId"] = bs.boot_id() or ""
        except Exception:
            info["bootId"] = (_read_bounded("/proc/sys/kernel/random/boot_id", 128) or "").strip()
    else:
        info["bootId"] = (_read_bounded("/proc/sys/kernel/random/boot_id", 128) or "").strip()
    if uptime_value is not None:
        info["bootTimeEpoch"] = round(now_ms / 1000.0 - uptime_value, 3)
    else:
        info["bootTimeEpoch"] = None

    # Per-service state summary beyond `systemctl --failed`.
    show = _run_bounded(["systemctl", "show", "--no-pager", "-p", SHOW_PROPERTIES] + SERVICE_NAMES,
                        timeout=4.0, limit=131072)
    info["units"] = parse_systemctl_show(show or "")
    return info


def collect_services_status(runtime_dir=DEFAULT_RUNTIME_DIR, now_ms=None):
    """updatedAt/ageMs summary of /run/carwith status files per service."""
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    out = {}
    try:
        base = Path(runtime_dir)
        for service, names in SERVICE_STATUS_FILES:
            entry = {}
            for name in names:
                path = base / name
                try:
                    st = path.stat()
                except OSError:
                    entry[name] = {"present": False}
                    continue
                value = read_json(path)
                updated = None
                if isinstance(value, dict) and isinstance(value.get("updatedAt"), (int, float)) \
                        and not isinstance(value.get("updatedAt"), bool):
                    updated = int(value["updatedAt"])
                if updated is None:
                    updated = int(st.st_mtime * 1000)
                entry[name] = {
                    "present": True,
                    "updatedAt": updated,
                    "ageMs": max(0, now - updated),
                    "bytes": int(st.st_size),
                }
            out[service] = entry
        return out
    except Exception:
        return {}


def default_logs_provider(lines, runtime_dir=DEFAULT_RUNTIME_DIR):
    try:
        limit = int(lines)
    except (TypeError, ValueError):
        limit = 100
    per_service = min(300, max(20, limit))
    since = journal_since_for_file(Path(runtime_dir) / "transport.json")
    app_logs = carwith_app_logs(min(120, max(20, limit)),
                                since_epoch=app_log_cutoff(runtime_dir))

    def run_journal(command):
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=5, text=True, encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        rows = [line for line in result.stdout.splitlines() if line]
        return rows or None

    rows = []
    for service in LOG_SERVICES:
        tail = ["-b", "0", "-n", str(per_service), "--no-pager", "-o", "short-iso"]
        base = ["journalctl", "-u", service]
        got = run_journal(base + ["--since", since] + tail)
        if got is None:
            got = run_journal(base + tail)
        if got:
            rows.extend(got)
    if not rows:
        return app_logs or None
    return rows + app_logs


class NftFirewall:
    """Open only the debug port in both inbound firewalls.

    Two base chains drop inbound traffic on the uplink interface:
      * mgu-uplink's own ``inet mgu_uplink`` input chain (only DHCP and the
        phone page's port 8470 at the lease address are accepted);
      * the head unit's ``ip filter input`` chain (firewalldz), which drops
        everything its input chain does not accept and logs
        "Blocking unknown connection".
    An accept in one base chain does not stop another base chain from dropping
    the packet, so the debug API inserts one tagged rule at the top of each.
    Both chains may be rebuilt by their owners, so ensure() is idempotent and
    the monitor keeps the rules in place while the API listens.
    """

    COMMENT = "carwith-debug"
    TABLE = "mgu_uplink"
    UNIT_FAMILY = "ip"
    UNIT_TABLE = "filter"
    UNIT_CHAIN = "input"

    def __init__(self, nft="nft", runner=None):
        self.nft = nft
        self.runner = runner or self._default_run
        self.state = ""
        self.last_error = ""
        self._warned = False

    def _default_run(self, args):
        try:
            result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=3, text=True, encoding="utf-8", errors="replace")
            return result.returncode, result.stdout, result.stderr
        except (OSError, subprocess.SubprocessError) as exc:
            return 127, "", str(exc)

    def _run(self, args):
        code, out, err = self.runner([self.nft] + args)
        return code, out or "", err or ""

    def _list_chain(self, family, table, chain):
        code, out, err = self._run(["-a", "list", "chain", family, table, chain])
        if code != 0:
            low = err.lower()
            if "no such file" in low or "no such chain" in low or ("not found" in low and "nft" in low):
                return None, "table-missing", err
            return None, "unavailable", err
        marker = 'comment "' + self.COMMENT + '"'
        rules = []
        for line in out.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("table ", "chain ", "}")):
                continue
            match = re.search(r"# handle (\d+)\s*$", line)
            if match:
                rules.append((match.group(1), stripped, marker in stripped))
        return rules, "ok", ""

    def _delete_tagged(self, family, table, chain, rules):
        for handle, _line, tagged in rules:
            if tagged:
                self._run(["delete", "rule", family, table, chain, "handle", handle])

    def _ensure_chain(self, family, table, chain, parts):
        rules, state, err = self._list_chain(family, table, chain)
        if rules is None:
            return state, err.strip(), "missing"
        tagged = [r for r in rules if r[2]]
        if (len(tagged) == 1 and rules and tagged[0][0] == rules[0][0]
                and all(part in tagged[0][1] for part in parts)):
            return "active", "", "kept"
        self._delete_tagged(family, table, chain, rules)
        code, _out, err = self._run([
            "insert", "rule", family, table, chain,
        ] + parts + ["accept", "comment", '"' + self.COMMENT + '"'])
        if code != 0:
            return "unavailable", err.strip(), "failed"
        return "active", "", "inserted"

    def ensure(self, ifname, ip, port):
        if not ifname or not ip or not port:
            self.state = ""
            return self.state
        try:
            if not re.match(r"^[A-Za-z0-9_.-]{1,15}$", str(ifname)):
                raise ValueError("invalid interface")
            if ipaddress.ip_address(str(ip)).version != 4:
                raise ValueError("not an IPv4 address")
            port = int(port)
            if not (1024 <= port <= 65535):
                raise ValueError("invalid port")
        except (ValueError, TypeError) as exc:
            self.last_error = str(exc)
            return self.state
        parts = [
            "iifname", '"' + str(ifname) + '"',
            "ip", "daddr", str(ip),
            "tcp", "dport", str(port),
        ]
        state, err, action = self._ensure_chain("inet", self.TABLE, "input", parts)
        if state != "active":
            self.state = state
            self.last_error = err
            if state == "unavailable" and not self._warned:
                self._warned = True
                log("nft firewall unavailable: " + self.last_error)
            return self.state
        if action == "inserted":
            self._warned = False
            log("debug firewall rule active for " + str(ifname) + " " + str(ip) + ":" + str(port))
        unit_state, unit_err, unit_action = self._ensure_chain(
            self.UNIT_FAMILY, self.UNIT_TABLE, self.UNIT_CHAIN, parts)
        if unit_state == "unavailable":
            self.state = "unavailable"
            self.last_error = unit_err
            if not self._warned:
                self._warned = True
                log("debug firewall unit rule failed: " + self.last_error)
            return self.state
        if unit_action == "inserted":
            log("debug firewall rule active in ip filter input for " + str(ifname) + " tcp dport " + str(port))
        elif unit_state == "table-missing":
            # A unit without ip filter input has only mgu-uplink's chain.
            self.last_error = ""
        self.state = "active"
        self.last_error = ""
        return self.state

    def clear(self):
        for family, table, chain in (("inet", self.TABLE, "input"),
                                     (self.UNIT_FAMILY, self.UNIT_TABLE, self.UNIT_CHAIN)):
            rules, state, err = self._list_chain(family, table, chain)
            if rules:
                self._delete_tagged(family, table, chain, rules)
            elif state == "unavailable":
                self.last_error = err.strip()
        self.state = ""


class DebugApi:
    """Opt-in read-only HTTP API on the phone-hotspot address only."""

    def __init__(self, runtime_dir, config_dir, uplink, status_provider, log_provider=None, firewall=None,
                 command_runner=None, owner_runtime_dir=None, status_path=None, calib_dir=None):
        self.runtime_dir = Path(runtime_dir)
        self.config_dir = Path(config_dir)
        self.uplink = uplink
        self.status_provider = status_provider
        self.log_provider = log_provider or (lambda lines: default_logs_provider(lines, self.runtime_dir))
        self.command_runner = command_runner or _run_bundle_command
        self.owner_runtime_dir = Path(owner_runtime_dir or DEFAULT_OWNER_RUNTIME_DIR)
        self.status_path = Path(status_path or DEFAULT_STATUS_TXT)
        self.calib_dir = Path(calib_dir) if calib_dir else Path(DEFAULT_CALIB_DIR)
        self.page_path = Path(__file__).with_name("debug_page.html")
        self.firewall = firewall if firewall is not None else NftFirewall()
        self.firewall_state = ""
        self.lock = threading.RLock()
        self.auto = False
        self.requested = False
        self.port = DEFAULT_DEBUG_PORT
        self.server = None
        self.thread = None
        self.ip = None
        self.listening = False
        self.error = ""

    def snapshot(self):
        with self.lock:
            return {
                "requested": self.requested,
                "listening": self.listening,
                "port": self.port,
                "ip": self.ip or "",
                "url": ("http://" + self.ip + ":" + str(self.port)) if self.listening and self.ip else "",
                "error": self.error,
                "firewall": self.firewall_state,
            }

    def _ensure_firewall_locked(self):
        if not self.firewall or not self.listening or not self.ip:
            return
        ifname = ""
        try:
            ifname = self.uplink.current_interface()
        except AttributeError:
            ifname = ""
        if not ifname:
            self.firewall_state = ""
            return
        self.firewall_state = self.firewall.ensure(ifname, self.ip, self.port) or ""

    def _clear_firewall_locked(self):
        if self.firewall:
            try:
                self.firewall.clear()
            except Exception as exc:
                log("firewall clear failed: " + str(exc))
        self.firewall_state = ""

    def _stop_locked(self):
        server = self.server
        thread = self.thread
        self.server = None
        self.thread = None
        self.listening = False
        self.ip = None
        self._clear_firewall_locked()
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)

    def _make_handler(self):
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "CarWithDebug/1.0"
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                api._handle_http(self, head=False)

            def do_HEAD(self):
                api._handle_http(self, head=True)

            def _reject_write(self):
                # Drain a small request body first so Windows does not reset
                # the connection before the 405 response is read.
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if 0 < length <= 65536:
                        self.rfile.read(length)
                except Exception:
                    pass
                api._send_json(self, 405, {"ok": False, "error": "只支持只读查询"}, head=False)

            def do_POST(self):
                self._reject_write()

            def do_PUT(self):
                self._reject_write()

            def do_DELETE(self):
                self._reject_write()

        return Handler

    def _send_bytes(self, handler, status, body, content_type, head=False, headers=None):
        try:
            handler.send_response(status)
            handler.send_header("Content-Type", content_type)
            handler.send_header("Cache-Control", "no-store")
            for key, value in (headers or {}).items():
                handler.send_header(key, value)
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            if not head:
                handler.wfile.write(body)
        except OSError:
            pass

    def _send_json(self, handler, status, payload, head=False):
        body = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        self._send_bytes(handler, status, body, "application/json; charset=utf-8", head)

    # ---- local calibration materials (read-only, privacy sensitive) ----
    @staticmethod
    def _calib_safe_name(name):
        if not isinstance(name, str) or not name or len(name) > 128:
            return False
        if name in (".", ".."):
            return False
        if "/" in name or "\\" in name or "\x00" in name:
            return False
        return True

    @classmethod
    def _calib_file_allowed(cls, name):
        if not cls._calib_safe_name(name):
            return False
        if name == "calib.json":
            return True
        return bool(CALIB_PNG_RE.match(name))

    def _within(self, root_real, target):
        try:
            target_real = os.path.realpath(str(target))
            return os.path.commonpath([root_real, target_real]) == root_real
        except (OSError, ValueError):
            return False

    def calib_entries(self):
        """List local calib dump directories (name/mtimeMs/size/files)."""
        root = self.calib_dir
        entries = []
        try:
            root_real = os.path.realpath(str(root))
            children = list(root.iterdir())
        except OSError:
            return entries
        for child in children:
            if not self._calib_safe_name(child.name):
                continue
            try:
                if child.is_symlink() or not child.is_dir():
                    continue
            except OSError:
                continue
            if not self._within(root_real, child):
                continue
            files = []
            total = 0
            try:
                for item in child.iterdir():
                    if not self._calib_file_allowed(item.name):
                        continue
                    try:
                        info = item.lstat()
                    except OSError:
                        continue
                    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                        continue
                    if info.st_size > CALIB_FILE_MAX_BYTES:
                        continue
                    files.append({
                        "name": item.name,
                        "size": int(info.st_size),
                        "kind": "json" if item.name.endswith(".json") else "png",
                    })
                    total += int(info.st_size)
            except OSError:
                continue
            files.sort(key=lambda f: f["name"])
            files = files[:CALIB_MAX_LISTED_FILES]
            try:
                mtime = int(child.stat().st_mtime * 1000)
            except OSError:
                mtime = 0
            entries.append({"name": child.name, "mtimeMs": mtime, "size": int(total), "files": files})
        entries.sort(key=lambda e: (e["mtimeMs"], e["name"]), reverse=True)
        return entries

    def resolve_calib_file(self, entry_name, file_name):
        """Return (Path, kind) for an allowed calib file inside the calib dir."""
        if not self._calib_safe_name(entry_name) or not self._calib_file_allowed(file_name):
            return None
        root = self.calib_dir
        try:
            root_real = os.path.realpath(str(root))
        except OSError:
            return None
        entry_dir = root / entry_name
        try:
            if entry_dir.is_symlink() or not entry_dir.is_dir():
                return None
        except OSError:
            return None
        if not self._within(root_real, entry_dir):
            return None
        target = entry_dir / file_name
        try:
            info = target.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            return None
        if info.st_size > CALIB_FILE_MAX_BYTES:
            return None
        if not self._within(root_real, target):
            return None
        return target, ("json" if file_name.endswith(".json") else "png")

    def calib_summary(self):
        entries = self.calib_entries()
        warnings = []
        if entries:
            warnings.append("标定材料可能包含屏幕内容与路名等隐私信息，请勿公开传播")
        return {
            "dir": str(self.calib_dir),
            "present": self.calib_dir.is_dir(),
            "entries": entries,
            "warnings": warnings,
        }

    def _bundle_calib_files(self, calib):
        """Resolve the explicit bundle calib selector: '1' -> newest entry, or name."""
        entries = self.calib_entries()
        if not entries:
            return None
        selector = str(calib)
        if selector in ("1", "true", "yes", "latest"):
            entry = entries[0]
        else:
            entry = next((e for e in entries if e["name"] == selector), None)
        if entry is None:
            return None
        out = []
        for item in entry["files"]:
            resolved = self.resolve_calib_file(entry["name"], item["name"])
            if not resolved:
                continue
            path, _kind = resolved
            try:
                data = path.read_bytes()
            except OSError:
                continue
            out.append(("calib/" + item["name"], data))
        return out

    def make_bundle(self, calib=None):
        """Build a read-only debug tarball for download from the web page.

        calib: None (default: no calib materials) | "1" (newest calib dump) |
               "<entry>" (explicit calib dump directory name).
        """
        now = int(time.time())
        buf = io.BytesIO()
        calib_files = self._bundle_calib_files(calib) if calib not in (None, "", False) else None
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            def add_bytes(name, data):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mtime = now
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(data))

            readme = ""
            if calib_files:
                readme += CALIB_PRIVACY_WARNING + "\n"
            readme += (
                "CarWith 调试数据包\n"
                "包含当前状态、transport/nav/media/vehicle/protocol 快照、媒体封面与导航图标（如有）、\n"
                "应用日志、最近日志，以及 system.json（开机时长、内核/内存摘要、上电与上次启动的 systemd/内核告警，\n"
                "以及各 carwith 服务的 systemctl show 状态摘要 units，用于分析重启）。\n"
                "重启证据（system.json）：bootstate 归档的上一 boot 最后状态 previousBootLastState / "
                "上一 boot 内核尾部 previousBootKernelTail（归档优先，≤16KiB）/ previousBootCritical / "
                "previousBootWarnings/Errors（结构化 available/error/lines）/ bootId/bootTimeEpoch/procStatBtime/"
                "journalStorage / pstore / watchdog / thermal / power / vmstatOom / last / "
                "journalCurrentTail/journalCurrentCritical / kernelWarningsNoise（IPSec 噪声过滤计数）。\n"
                "pstore 文本可能包含内核内存片段，调试包整体仍属隐私数据，请勿公开传播。\n"
                "protocol.json 记录当前会话收到的各控制服务计数、最近一次 JSON 安全 protobuf 字段摘要与短 hex 预览；\n"
                "另有 commands/ 下按服务独立的 journal/systemctl 输出（mediasource/hud/vision/cluster-eta/ui）、\n"
                "status.txt（cluster-render 状态，<=64KiB）、vision-config.json、hud-tuning.json、hud-maneuver-map.json、\n"
                "knob.json、media-config.json、脱敏 config.json 与 trace.log 尾部；\n"
                "以及 hud.json / lanes.json / eta.json / vision.json / cluster-eta.json 诊断信息。\n"
                "默认不含原始抓帧、标定裁剪（calib/）与完整 OCR 模板数据；仅在请求显式带 ?calib=1 时附带 calib/。\n"
                "可能包含路名、媒体信息、设备地址等隐私数据，调试结束后请删除。\n"
            )
            add_bytes("README.txt", readme.encode("utf-8"))
            if calib_files:
                for name, data in calib_files:
                    add_bytes(name, data)
            try:
                snapshot = {"ok": True, "time": int(time.time() * 1000)}
                snapshot.update(self.status_provider())
            except Exception as exc:
                snapshot = {"ok": False, "error": "状态读取失败", "detail": str(exc)}
            add_bytes("status.json", (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            try:
                system = boot_diagnostics()
            except Exception as exc:
                system = {"error": str(exc)}
            add_bytes("system.json", (json.dumps(system, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            netd = read_json(self.runtime_dir / "status.json")
            if netd is not None:
                add_bytes("netd-status.json", (json.dumps(netd, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            for name in ("transport", "nav", "media", "vehicle", "vehicle-extra", "mediasource", "debug-api", "display", "protocol", "hud", "lanes", "eta", "vision", "cluster-eta"):
                value = read_json(self.runtime_dir / (name + ".json"))
                if value is not None:
                    add_bytes(name + ".json", (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            knob = read_json(self.runtime_dir / "knob.json")
            if knob is not None:
                add_bytes("knob.json", (json.dumps(knob, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            config = read_json(self.config_dir / "config.json")
            if config is not None:
                safe_config = sanitize_bundle_config(config)
                add_bytes("config.json", (json.dumps(safe_config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            media_config = read_json(self.config_dir / "media-config.json")
            if media_config is not None:
                add_bytes("media-config.json", (json.dumps(media_config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            for config_name in ("vision-config.json", "hud-tuning.json", "hud-maneuver-map.json"):
                value = read_json(self.config_dir / config_name)
                if value is not None:
                    add_bytes(config_name, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            status_tail = read_tail_bytes(self.status_path, 64 * 1024)
            if status_tail:
                add_bytes("status.txt", status_tail)
            trace_tail = read_tail_bytes(self.owner_runtime_dir / "trace.log", 64 * 1024)
            if trace_tail:
                add_bytes("trace.log", trace_tail)
            since = journal_since_for_file(self.runtime_dir / "transport.json")
            for command_name in BUNDLE_COMMANDS:
                args = _diag_command(command_name)
                if not args:
                    continue
                args = expand_journal_since(args, since)
                try:
                    output = self.command_runner(args)
                except Exception as exc:
                    output = "$ {}\n[error] {}\n".format(" ".join(args), exc)
                if output:
                    add_bytes("commands/" + command_name + ".txt",
                              output.encode("utf-8", errors="replace"))
            for icon_name in ("nav-icon.png", "nav-icon.jpg"):
                icon = self.runtime_dir / icon_name
                try:
                    if icon.is_file() and icon.stat().st_size <= 512 * 1024:
                        add_bytes(icon_name, icon.read_bytes())
                except OSError:
                    pass
            generator = read_json(self.runtime_dir / "someip" / "generator.json")
            if generator is not None:
                add_bytes("someip-generator.json", (json.dumps(generator, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            app_log = next((path for path in carwith_app_log_files() if path.is_file()), None)
            if app_log is not None:
                try:
                    if app_log.stat().st_size <= 512 * 1024:
                        raw_log = app_log.read_bytes().decode("utf-8", errors="replace").splitlines()
                        cutoff = app_log_cutoff(self.runtime_dir)
                        kept = filter_app_log_lines(raw_log, cutoff)
                        if kept:
                            add_bytes("carwith-ui.log", ("\n".join(kept) + "\n").encode("utf-8"))
                except OSError:
                    pass
            cover = self.runtime_dir / "media-cover.bin"
            try:
                if cover.is_file() and cover.stat().st_size <= 2 * 1024 * 1024:
                    add_bytes("media-cover.bin", cover.read_bytes())
            except OSError:
                pass
            try:
                rows = self.log_provider(300)
            except Exception:
                rows = None
            if rows:
                add_bytes("logs.txt", ("\n".join(rows) + "\n").encode("utf-8"))
        filename = "carwith-debug-" + time.strftime("%Y%m%d-%H%M%S") + ".tgz"
        return buf.getvalue(), filename

    def _handle_http(self, handler, head=False):
        parsed = urllib.parse.urlsplit(handler.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            try:
                page = self.page_path.read_bytes()
            except OSError:
                page = "<!doctype html><meta charset='utf-8'><h1>CarWith 调试</h1><p>调试页面文件缺失</p>".encode("utf-8")
            self._send_bytes(handler, 200, page, "text/html; charset=utf-8", head)
            return
        if path == "/api/bundle":
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            calib_param = (query.get("calib") or [""])[0]
            calib_arg = None
            if calib_param not in (None, ""):
                entries = self.calib_entries()
                selector = "1" if str(calib_param) in ("1", "true", "yes", "latest") else str(calib_param)
                if selector == "1":
                    found = entries[0] if entries else None
                else:
                    found = next((e for e in entries if e["name"] == selector), None)
                if found is None:
                    self._send_json(handler, 404, {"ok": False, "error": "未找到标定材料"}, head)
                    return
                calib_arg = calib_param
            try:
                data, filename = self.make_bundle(calib=calib_arg)
            except Exception as exc:
                log("bundle failed: " + str(exc))
                self._send_json(handler, 500, {"ok": False, "error": "调试数据包生成失败"}, head)
                return
            self._send_bytes(handler, 200, data, "application/gzip", head,
                             {"Content-Disposition": 'attachment; filename="' + filename + '"'})
            return
        if path == "/api/calib":
            payload = {"ok": True, "time": int(time.time() * 1000)}
            payload.update(self.calib_summary())
            self._send_json(handler, 200, payload, head)
            return
        if path.startswith("/api/calib/"):
            raw_parts = path.split("/")
            if len(raw_parts) != 5:
                self._send_json(handler, 400, {"ok": False, "error": "无效的标定文件路径"}, head)
                return
            entry_name = urllib.parse.unquote(raw_parts[3])
            file_name = urllib.parse.unquote(raw_parts[4])
            if not entry_name or not file_name:
                self._send_json(handler, 400, {"ok": False, "error": "无效的标定文件路径"}, head)
                return
            resolved = self.resolve_calib_file(entry_name, file_name)
            if resolved is None:
                # distinguish a forbidden whitelist/name from a missing file
                if not self._calib_safe_name(entry_name) or not self._calib_file_allowed(file_name):
                    self._send_json(handler, 403, {"ok": False, "error": "不允许的文件名"}, head)
                else:
                    self._send_json(handler, 404, {"ok": False, "error": "标定文件不存在"}, head)
                return
            file_path, kind = resolved
            try:
                data = file_path.read_bytes()
            except OSError:
                self._send_json(handler, 404, {"ok": False, "error": "标定文件不存在"}, head)
                return
            content_type = "application/json; charset=utf-8" if kind == "json" else "image/png"
            self._send_bytes(handler, 200, data, content_type, head)
            return
        if path == "/api/status":
            try:
                status = self.status_provider()
            except Exception as exc:
                log("debug status failed: " + str(exc))
                self._send_json(handler, 500, {"ok": False, "error": "状态读取失败"}, head)
                return
            payload = {"ok": True, "time": int(time.time() * 1000)}
            payload.update(status)
            self._send_json(handler, 200, payload, head)
            return
        if path == "/api/debug":
            payload = {"ok": True, "time": int(time.time() * 1000)}
            try:
                payload.update(self.status_provider())
            except Exception as exc:
                log("debug status failed: " + str(exc))
                payload["statusError"] = "状态读取失败"
            files = {}
            for name in ("status", "transport", "nav", "media", "vehicle", "mediasource", "display", "protocol", "hud", "lanes", "eta", "vision", "cluster-eta"):
                files[name] = read_json(self.runtime_dir / (name + ".json"))
            payload["files"] = files
            payload["debug"] = self.snapshot()
            payload["calib"] = self.calib_summary()
            self._send_json(handler, 200, payload, head)
            return
        if path == "/api/protocol":
            value = read_json(self.runtime_dir / "protocol.json")
            self._send_json(handler, 200, {
                "ok": True,
                "time": int(time.time() * 1000),
                "protocol": value,
            }, head)
            return
        if path == "/api/logs":
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            raw = (query.get("lines") or ["100"])[0]
            lines = int_or(raw, 100)
            if lines is None or lines < 1:
                lines = 100
            lines = min(lines, 300)
            rows = self.log_provider(lines)
            if rows is None:
                self._send_json(handler, 503, {"ok": False, "error": "日志暂不可用"}, head)
                return
            self._send_json(handler, 200, {"ok": True, "count": len(rows), "lines": rows}, head)
            return
        self._send_json(handler, 404, {"ok": False, "error": "接口不存在"}, head)

    def _try_start_locked(self):
        if not self.requested:
            return
        ip = self.uplink.current_ip()
        if not ip:
            self._stop_locked()
            self.error = ""
            return
        if (self.server is not None and self.ip == ip and
                self.server.server_address[1] == self.port):
            return
        self._stop_locked()
        try:
            server = http.server.ThreadingHTTPServer((ip, self.port), self._make_handler())
            server.daemon_threads = True
            server.block_on_close = False
        except OSError as exc:
            self.requested = False
            self.listening = False
            self.ip = None
            if exc.errno == errno.EADDRINUSE:
                self.error = "端口 " + str(self.port) + " 已被占用，请更换端口"
            elif exc.errno == errno.EACCES:
                self.error = "端口 " + str(self.port) + " 无权限使用，请更换端口"
            elif exc.errno == errno.EADDRNOTAVAIL:
                self.error = "手机热点地址不可用，请稍后重试"
            else:
                self.error = "调试接口启动失败，请重试"
            log("debug api bind " + ip + ":" + str(self.port) + " failed: " + str(exc))
            return
        if self.port == 0:
            self.port = server.server_address[1]
        self.server = server
        self.ip = ip
        self.listening = True
        self.error = ""
        self.thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                                       name="carwith-debug-api", daemon=True)
        self.thread.start()
        self._ensure_firewall_locked()
        log("debug api listening on http://" + ip + ":" + str(self.port))

    def auto_start(self):
        """Start on boot (when the hotspot appears) until the user turns it off."""
        with self.lock:
            self.auto = True
            self.error = ""
            self.requested = True
            self._try_start_locked()
            return self.snapshot()

    def enable(self, on, port=None):
        with self.lock:
            self.auto = False
            if port is not None:
                if not (MIN_DEBUG_PORT <= port <= MAX_DEBUG_PORT):
                    return {"ok": False, "error": "端口范围应为 1024-65535", "debug": self.snapshot()}
                self.port = port
            if on:
                ip = self.uplink.current_ip()
                if not ip:
                    self._stop_locked()
                    self.requested = False
                    self.error = "请先连接手机热点"
                    return {"ok": False, "error": self.error, "debug": self.snapshot()}
            self.error = ""
            self.requested = bool(on)
            if not self.requested:
                self._stop_locked()
                return {"ok": True, "debug": self.snapshot()}
            self._try_start_locked()
            snap = self.snapshot()
            if not snap["listening"] or snap["error"]:
                return {"ok": False, "error": snap["error"] or "调试接口启动失败，请重试", "debug": snap}
            return {"ok": True, "debug": snap}

    def set_port(self, port):
        with self.lock:
            if not (MIN_DEBUG_PORT <= port <= MAX_DEBUG_PORT):
                return {"ok": False, "error": "端口范围应为 1024-65535", "debug": self.snapshot()}
            self.port = port
            self.error = ""
            if not self.requested and self.auto and self.uplink.current_ip():
                # Changing the port after an auto-start bind failure retries
                # the boot auto-start with the new port.
                self.requested = True
            if self.requested:
                self._stop_locked()
                self._try_start_locked()
            snap = self.snapshot()
            if snap["error"]:
                return {"ok": False, "error": snap["error"], "debug": snap}
            return {"ok": True, "debug": snap}

    def tick(self):
        with self.lock:
            if not self.requested:
                if self.auto and not self.error and self.uplink.current_ip():
                    self.requested = True
                    self._try_start_locked()
                return
            ip = self.uplink.current_ip()
            if not ip:
                if self.server is not None or self.listening:
                    self._stop_locked()
                    log("debug api stopped: hotspot offline")
                self.error = ""
                return
            if self.server is None or self.ip != ip:
                if self.server is not None:
                    self._stop_locked()
                self.error = ""
                self._try_start_locked()
            elif self.listening:
                # mgu-uplink can rebuild its nft table when the network changes;
                # keep our one accept rule present while the API is on.
                self._ensure_firewall_locked()

    def close(self):
        with self.lock:
            self.requested = False
            self._stop_locked()


class UiService:
    def __init__(self, runtime_dir, config_dir, uplink=None, transport=None, debug=None,
                 version=None, display=None, hotspot=None):
        self.runtime_dir = Path(runtime_dir)
        self.config_dir = Path(config_dir)
        self.version = version if version is not None else read_component_version()
        self.uplink = uplink or UplinkClient(
            DEFAULT_UPLINK_CTL, DEFAULT_UPLINK_STATUS, DEFAULT_UPLINK_LEASE)
        self.transport = transport or TransportControl(
            self.runtime_dir / "transport.sock", self.runtime_dir / "transport.json")
        self.debug = debug or DebugApi(
            self.runtime_dir, self.config_dir, self.uplink, self.collect_status)
        self.display = display or DisplaySettings(self.runtime_dir, self.config_dir)
        self.adjust = XviewKnobAdjuster(self.display, self.runtime_dir)
        self.hotspot = hotspot or HotspotRecovery(self.uplink)

    def collect_status(self):
        display = self.display.snapshot()
        display.update(self.adjust.snapshot())
        return {
            "version": self.version,
            "uplink": self.uplink.snapshot(),
            "transport": self.transport.snapshot(),
            "debug": self.debug.snapshot(),
            "display": display,
            "services": collect_services_status(self.runtime_dir),
        }

    def tick(self):
        try:
            self.hotspot.tick()
        except Exception as exc:
            log("hotspot recovery failed: " + str(exc))

    def _wifi_command(self, request):
        cmd = request.get("cmd")
        if cmd == "wifi-enable":
            return self.uplink.request({"op": "wifi-enable", "on": bool(request.get("on"))})
        if cmd == "wifi-5ghz":
            return self.uplink.request({"op": "wifi-5ghz", "on": bool(request.get("on"))})
        if cmd == "wifi-scan":
            return self.uplink.request({"op": "wifi-scan"})
        if cmd == "wifi-connect":
            ssid = clean_text(request.get("ssid"), MAX_SSID + 1)
            if not ssid or len(ssid.encode("utf-8")) > MAX_SSID:
                return {"ok": False, "error": "网络名称格式无效"}
            payload = {"op": "wifi-connect", "ssid": ssid}
            if request.get("psk") not in (None, ""):
                psk = str(request.get("psk"))
                if len(psk) > MAX_PSK or any(ord(ch) < 0x20 or ord(ch) > 0x7e for ch in psk):
                    return {"ok": False, "error": "网络名称或密码格式无效"}
                payload["psk"] = psk
            return self.uplink.request(payload)
        if cmd == "wifi-forget":
            ssid = clean_text(request.get("ssid"), MAX_SSID + 1)
            if not ssid:
                return {"ok": False, "error": "网络名称格式无效"}
            return self.uplink.request({"op": "wifi-forget", "ssid": ssid})
        return None

    def handle(self, request):
        if not isinstance(request, dict):
            return {"ok": False, "error": "请求格式错误"}
        cmd = request.get("cmd")
        if cmd == "status":
            return {"ok": True, "status": self.collect_status()}
        if cmd in ("connect", "disconnect"):
            result = self.transport.request(cmd)
            result["status"] = self.collect_status()
            return result
        wifi = self._wifi_command(request)
        if wifi is not None:
            wifi["status"] = self.collect_status()
            return wifi
        if cmd == "debug-enable":
            port = request.get("port")
            if port is not None:
                port = int_or(port)
                if port is None or not (MIN_DEBUG_PORT <= port <= MAX_DEBUG_PORT):
                    return {"ok": False, "error": "端口范围应为 1024-65535"}
            result = self.debug.enable(is_true(request.get("on")), port=port)
            result["status"] = self.collect_status()
            return result
        if cmd == "debug-port":
            port = int_or(request.get("port"))
            if port is None or not (MIN_DEBUG_PORT <= port <= MAX_DEBUG_PORT):
                return {"ok": False, "error": "端口范围应为 1024-65535"}
            result = self.debug.set_port(port)
            result["status"] = self.collect_status()
            return result
        if cmd == "display-set":
            key = clean_text(request.get("key"), 16)
            on = is_true(request.get("on"))
            result = self.display.set(key, on)
            if result.get("ok"):
                log("display-set ok key=%s on=%s" % (key, "true" if on else "false"))
            result["status"] = self.collect_status()
            return result
        if cmd == "xview-y":
            result = self.display.set_xview_y(request.get("y"))
            result["status"] = self.collect_status()
            return result
        if cmd == "xview-adjust":
            result = self.adjust.set(is_true(request.get("on")))
            result["status"] = self.collect_status()
            return result
        return {"ok": False, "error": "未知指令"}


def serve_unix(service, socket_path):
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists() or socket_path.is_symlink():
        info = socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode):
            raise SystemExit("ui socket path exists and is not a socket: " + str(socket_path))
        socket_path.unlink()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if not raw:
                return
            if len(raw) > MAX_REQUEST:
                response = {"ok": False, "error": "请求过大"}
            else:
                try:
                    request = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    response = {"ok": False, "error": "请求格式错误"}
                else:
                    try:
                        response = service.handle(request)
                    except Exception as exc:
                        log("request failed: " + str(exc))
                        response = {"ok": False, "error": "内部错误，请稍后重试"}
            try:
                self.wfile.write((json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
                self.wfile.flush()
            except OSError:
                pass

    class Server(socketserver.ThreadingUnixStreamServer):
        allow_reuse_address = True
        daemon_threads = True

    server = Server(str(socket_path), Handler)
    try:
        os.chmod(str(socket_path), 0o666)
    except OSError:
        pass
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        try:
            socket_path.unlink()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-dir", type=Path, default=Path(DEFAULT_RUNTIME_DIR))
    parser.add_argument("--config-dir", type=Path, default=Path(DEFAULT_CONFIG_DIR))
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--uplink-ctl", type=Path, default=Path(DEFAULT_UPLINK_CTL))
    parser.add_argument("--uplink-status", type=Path, default=Path(DEFAULT_UPLINK_STATUS))
    parser.add_argument("--uplink-lease", type=Path, default=Path(DEFAULT_UPLINK_LEASE))
    parser.add_argument("--debug-port", type=int, default=DEFAULT_DEBUG_PORT)
    parser.add_argument("--no-auto-debug", action="store_true",
                        help="do not start the read-only debug API/Web page automatically on boot")
    args = parser.parse_args(argv)

    if not hasattr(socket, "AF_UNIX"):
        print("carwith-ui: AF_UNIX sockets are unavailable on this platform", file=sys.stderr)
        return 2
    uplink = UplinkClient(args.uplink_ctl, args.uplink_status, args.uplink_lease)
    service = UiService(args.runtime_dir, args.config_dir, uplink=uplink)
    if not (MIN_DEBUG_PORT <= args.debug_port <= MAX_DEBUG_PORT):
        print("carwith-ui: invalid --debug-port", file=sys.stderr)
        return 2
    service.debug.port = args.debug_port
    status_file = Path(args.runtime_dir) / "debug-api.json"

    def write_debug_state():
        try:
            write_json_atomic(status_file, service.debug.snapshot(), mode=0o644)
        except Exception as exc:
            log("debug state write failed: " + str(exc))

    if not args.no_auto_debug:
        state = service.debug.auto_start()
        log("debug API auto-start: " + ("listening " + state["url"] if state["listening"] else
                                        (state["error"] or "waiting for phone hotspot")))
    write_debug_state()
    stop = threading.Event()

    def monitor():
        while not stop.wait(1.0):
            try:
                service.tick()
                service.debug.tick()
                write_debug_state()
            except Exception as exc:
                log("debug monitor failed: " + str(exc))

    watcher = threading.Thread(target=monitor, name="carwith-ui-monitor", daemon=True)
    watcher.start()

    def stop_handler(_signum, _frame):
        stop.set()
        service.adjust.close()
        service.debug.close()
        write_debug_state()
        os._exit(0)

    try:
        signal.signal(signal.SIGTERM, stop_handler)
        signal.signal(signal.SIGINT, stop_handler)
    except (AttributeError, ValueError):
        pass
    socket_path = args.socket or (args.runtime_dir / DEFAULT_UI_SOCKET)
    log("starting UI control socket " + str(socket_path))
    try:
        serve_unix(service, socket_path)
    finally:
        stop.set()
        service.debug.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
