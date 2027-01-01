from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import socket
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from ui.ui_service import (  # noqa: E402
    DebugApi,
    DisplaySettings,
    HotspotRecovery,
    NftFirewall,
    TransportControl,
    UiService,
    UplinkClient,
    XviewKnobAdjuster,
    default_logs_provider,
    translate_uplink_error,
)


class FakeFirewall:
    def __init__(self):
        self.calls = []

    def ensure(self, ifname, ip, port):
        self.calls.append(("ensure", ifname, ip, port))
        return "active"

    def clear(self):
        self.calls.append(("clear",))
        return ""


def free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class FakeUplink:
    def __init__(self, ip=None, iface=None):
        self.ip = ip
        self.iface = iface
        self.calls = []
        self.next = {}

    def current_ip(self):
        return self.ip

    def current_interface(self):
        return self.iface

    def snapshot(self):
        return {
            "available": True,
            "state": "online" if self.ip else "searching",
            "online": bool(self.ip),
            "ip": self.ip,
            "wifi": {"available": True, "enabled": True, "link": "online" if self.ip else "idle"},
        }

    def request(self, payload):
        self.calls.append(dict(payload))
        return dict(self.next.get(payload.get("op"), {"ok": True}))


class FakeTransport:
    def __init__(self):
        self.calls = []

    def snapshot(self):
        return {"available": True, "state": "idle", "active": False, "manualHold": False}

    def request(self, command):
        self.calls.append(command)
        return {"ok": True, "message": "ok"}


class FakeDebug:
    def __init__(self):
        self.calls = []
        self.state = {"requested": False, "listening": False, "port": 8787, "ip": "", "url": "", "error": ""}

    def snapshot(self):
        return dict(self.state)

    def enable(self, on, port=None):
        self.calls.append(("enable", on, port))
        self.state.update(requested=bool(on), listening=bool(on), error="",
                          ip="172.20.10.2" if on else "", url="http://172.20.10.2:8787" if on else "")
        return {"ok": True, "debug": self.snapshot()}

    def set_port(self, port):
        self.calls.append(("port", port))
        self.state["port"] = port
        return {"ok": True, "debug": self.snapshot()}


class UplinkTranslationTests(unittest.TestCase):
    def test_translate_common_uplink_errors_to_chinese(self):
        self.assertIn("密码错误", translate_uplink_error("could not join x (wrong password)"))
        self.assertIn("未找到", translate_uplink_error("not found"))
        self.assertIn("超时", translate_uplink_error("timed out"))
        self.assertIn("未保存", translate_uplink_error("x is not saved"))
        self.assertIn("Wi-Fi 不可用", translate_uplink_error("wifi unavailable"))
        self.assertIn("密码格式", translate_uplink_error("network name: 1 to 32 bytes"))
        self.assertEqual(translate_uplink_error("something strange"), "操作失败，请稍后重试")

    def _serve_ctl(self, tmp, handler):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX unavailable")
        path = Path(tmp) / "ctl.sock"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen(4)
        server.settimeout(3)
        seen = []
        stop = threading.Event()

        def loop():
            while not stop.is_set():
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    raw = conn.recv(4096).split(b"\n", 1)[0]
                    request = json.loads(raw.decode("utf-8"))
                    seen.append(request)
                    conn.sendall((json.dumps(handler(request)) + "\n").encode("utf-8"))

        thread = threading.Thread(target=loop, daemon=True)
        thread.start()
        return path, seen, stop, server, thread

    def test_uplink_client_snapshot_and_request_relay(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            status = tmp / "status.json"
            lease = tmp / "lease.json"
            status.write_text(json.dumps({
                "state": "online", "device": {"kind": "wifi", "name": "PhoneAP"},
                "wifi": {
                    "enabled": True, "link": "online", "ssid": "PhoneAP", "ip": "172.20.10.2",
                    "signal": -45, "scanning": False, "allow5ghz": False, "error": None,
                    "networks": [
                        {"ssid": "PhoneAP", "signal": -40, "secure": True, "saved": True, "current": True},
                        {"ssid": "Coffee", "signal": -70, "secure": True, "saved": False, "current": False},
                    ],
                    "saved": ["PhoneAP", "OldNet"],
                },
            }), encoding="utf-8")
            lease.write_text(json.dumps({"ip": "172.20.10.2", "interface": "wlan1"}), encoding="utf-8")

            def handler(req):
                if req["op"] == "wifi-connect" and req.get("psk") == "badpass1":
                    return {"ok": False, "error": "could not join Coffee (wrong password)"}
                return {"ok": True}

            ctl, seen, stop, server, thread = self._serve_ctl(tmp, handler)
            try:
                client = UplinkClient(ctl, status, lease)
                snap = client.snapshot()
                self.assertEqual(client.current_ip(), "172.20.10.2")
                self.assertTrue(snap["online"])
                self.assertEqual(snap["wifi"]["ssid"], "PhoneAP")
                self.assertEqual(len(snap["wifi"]["networks"]), 2)
                self.assertEqual(snap["wifi"]["saved"], ["PhoneAP", "OldNet"])
                self.assertTrue(snap["wifi"]["networks"][0]["current"])
                self.assertFalse(snap["wifi"]["allow5ghz"])
                self.assertTrue(client.request({"op": "wifi-connect", "ssid": "Coffee", "psk": "goodpass1"})["ok"])
                refused = client.request({"op": "wifi-connect", "ssid": "Coffee", "psk": "badpass1"})
                self.assertFalse(refused["ok"])
                self.assertIn("密码错误", refused["error"])
                self.assertNotIn("badpass1", json.dumps(refused, ensure_ascii=False))
                self.assertEqual(seen[0]["op"], "wifi-connect")
                self.assertEqual(seen[0]["psk"], "goodpass1")
                lease.unlink()
                self.assertIsNone(client.current_ip())
            finally:
                stop.set()
                server.close()
                thread.join(timeout=2)

    def test_transport_control_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            ctl, seen, stop, server, thread = self._serve_ctl(
                tmp, lambda req: {"ok": True, "message": "done:" + req.get("cmd", "")})
            try:
                status = tmp / "transport.json"
                status.write_text(json.dumps({
                    "state": "running", "session": "abc", "peer": "172.20.10.9",
                    "phoneName": "Xiaomi", "manualHold": False, "manualSearching": False,
                    "lastAction": "connecting", "videoFrames": 3,
                }), encoding="utf-8")
                control = TransportControl(ctl, status)
                snap = control.snapshot()
                self.assertTrue(snap["active"])
                self.assertEqual(snap["phoneName"], "Xiaomi")
                self.assertEqual(snap["videoFrames"], 3)
                self.assertTrue(control.request("connect")["ok"])
                self.assertEqual(seen[0]["cmd"], "connect")
            finally:
                stop.set()
                server.close()
                thread.join(timeout=2)


class UiServiceTests(unittest.TestCase):
    def test_status_and_command_whitelist(self):
        uplink = FakeUplink("172.20.10.2")
        transport = FakeTransport()
        debug = FakeDebug()
        service = UiService(Path("/tmp/run-unused"), Path("/tmp/cfg-unused"), uplink=uplink,
                            transport=transport, debug=debug, version="0.7.0")
        status = service.handle({"cmd": "status"})
        self.assertTrue(status["ok"])
        self.assertEqual(status["status"]["version"], "0.7.0")
        self.assertEqual(status["status"]["uplink"]["ip"], "172.20.10.2")

        self.assertTrue(service.handle({"cmd": "wifi-enable", "on": True})["ok"])
        self.assertEqual(uplink.calls[-1], {"op": "wifi-enable", "on": True})
        service.handle({"cmd": "wifi-5ghz", "on": True})
        self.assertEqual(uplink.calls[-1], {"op": "wifi-5ghz", "on": True})
        service.handle({"cmd": "wifi-scan"})
        self.assertEqual(uplink.calls[-1], {"op": "wifi-scan"})
        service.handle({"cmd": "wifi-connect", "ssid": "PhoneAP", "psk": "goodpass1"})
        self.assertEqual(uplink.calls[-1], {"op": "wifi-connect", "ssid": "PhoneAP", "psk": "goodpass1"})
        service.handle({"cmd": "wifi-connect", "ssid": "OpenNet"})
        self.assertEqual(uplink.calls[-1], {"op": "wifi-connect", "ssid": "OpenNet"})
        service.handle({"cmd": "wifi-forget", "ssid": "OldNet"})
        self.assertEqual(uplink.calls[-1], {"op": "wifi-forget", "ssid": "OldNet"})
        bad_psk = service.handle({"cmd": "wifi-connect", "ssid": "PhoneAP", "psk": "x" * 200})
        self.assertFalse(bad_psk["ok"])
        self.assertIn("格式无效", bad_psk["error"])

        self.assertTrue(service.handle({"cmd": "connect"})["ok"])
        self.assertEqual(transport.calls[-1], "connect")
        self.assertTrue(service.handle({"cmd": "disconnect"})["ok"])
        self.assertEqual(transport.calls[-1], "disconnect")

        res = service.handle({"cmd": "debug-enable", "on": True})
        self.assertTrue(res["ok"])
        self.assertEqual(debug.calls[-1], ("enable", True, None))
        res = service.handle({"cmd": "debug-port", "port": 9000})
        self.assertTrue(res["ok"])
        self.assertEqual(debug.calls[-1], ("port", 9000))
        res = service.handle({"cmd": "debug-port", "port": 80})
        self.assertFalse(res["ok"])
        self.assertIn("1024-65535", res["error"])
        self.assertFalse(service.handle({"cmd": "unknown"})["ok"])
        self.assertFalse(service.handle("not a dict")["ok"])


class DisplayAndHotspotTests(unittest.TestCase):
    def test_transport_snapshot_reports_connected_and_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            status = Path(tmp) / "transport.json"
            status.write_text(json.dumps({
                "state": "running", "session": "s1", "videoFrames": 0,
                "bridge": {"active": True, "nativeReady": True, "musicRouteState": 4},
            }), encoding="utf-8")
            snap = TransportControl(Path(tmp) / "transport.sock", status).snapshot()
            self.assertTrue(snap["active"])
            self.assertTrue(snap["connected"])
            self.assertTrue(snap["bridge"]["active"])
            self.assertEqual(snap["bridge"]["musicRouteState"], 4)

    def test_display_settings_persist_and_ui_commands(self):
        base = {"media": True, "panel": True, "xviewY": 22, "hud": False, "hudProfile": "auto",
                "hudShowLanes": True, "hudGoalHint": True, "etaOnCluster": False,
                "etaShowEstimate": False, "etaClusterY": 668}

        def snap(**over):
            d = dict(base)
            d.update(over)
            return d

        def status_display(**over):
            d = snap(**over)
            d.update({"adjusting": False, "adjustLimit": ""})
            return d

        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            cfg_path = config / "config.json"
            cfg_path.write_text(json.dumps({"version": 1, "mode": "phone_hotspot"}), encoding="utf-8")
            uplink = FakeUplink("172.20.10.2")
            service = UiService(runtime, config, uplink=uplink, transport=FakeTransport(),
                                debug=FakeDebug(), version="0.10.0")
            self.assertEqual(service.handle({"cmd": "status"})["status"]["display"],
                             status_display())
            res = service.handle({"cmd": "display-set", "key": "media", "on": False})
            self.assertTrue(res["ok"])
            self.assertEqual(service.handle({"cmd": "status"})["status"]["display"],
                             status_display(media=False))
            res = service.handle({"cmd": "display-set", "key": "panel", "on": False})
            self.assertTrue(res["ok"])
            self.assertEqual(service.handle({"cmd": "status"})["status"]["display"],
                             status_display(media=False, panel=False))
            # New boolean switches: HUD, lanes, goal hint, bottom ETA, estimate.
            for key, default in (("hud", False), ("hudShowLanes", True), ("hudGoalHint", True),
                                 ("etaOnCluster", False), ("etaShowEstimate", False)):
                res = service.handle({"cmd": "display-set", "key": key, "on": not default})
                self.assertTrue(res["ok"], key)
                self.assertIs(res["display"][key], not default, key)
                res = service.handle({"cmd": "display-set", "key": key, "on": default})
                self.assertTrue(res["ok"], key)
                self.assertIs(res["display"][key], default, key)
            # Keys longer than 16 chars or non-boolean/config-only keys are rejected.
            self.assertFalse(service.handle({"cmd": "display-set", "key": "hudProfile", "on": True})["ok"])
            self.assertFalse(service.handle({"cmd": "display-set", "key": "etaClusterY", "on": True})["ok"])
            self.assertFalse(service.handle({"cmd": "display-set", "key": "etaShowEstimateLongKey", "on": True})["ok"])
            res = service.handle({"cmd": "xview-y", "y": 60})
            self.assertTrue(res["ok"])
            self.assertEqual(res["display"]["xviewY"], 60)
            # The removed eta-y command is rejected, not silently accepted.
            self.assertFalse(service.handle({"cmd": "eta-y", "y": 60})["ok"])
            disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(disk["mode"], "phone_hotspot", "existing config keys preserved")
            self.assertEqual(disk["display"], snap(media=False, panel=False, xviewY=60))
            run_display = json.loads((runtime / "display.json").read_text(encoding="utf-8"))
            self.assertIs(run_display["media"], False)
            self.assertIs(run_display["panel"], False)
            self.assertEqual(run_display["xviewY"], 60)
            self.assertIs(run_display["hud"], False)
            self.assertEqual(run_display["hudProfile"], "auto")
            self.assertEqual(run_display["etaClusterY"], 668)
            self.assertNotIn("etaY", run_display)
            self.assertNotIn("adjustedAt", run_display)
            # Legacy app command names still map to the unified panel switch.
            res = service.handle({"cmd": "display-set", "key": "top", "on": True})
            self.assertTrue(res["ok"])
            self.assertEqual(res["display"], snap(media=False, panel=True, xviewY=60))
            res = service.handle({"cmd": "display-set", "key": "bc", "on": False})
            self.assertTrue(res["ok"])
            self.assertEqual(res["display"], snap(media=False, panel=False, xviewY=60))
            for bad_y in (7, 121, 600, "60", True, None):
                res = service.handle({"cmd": "xview-y", "y": bad_y})
                self.assertFalse(res["ok"], bad_y)
            # A fresh service reloads persisted switches from config.json.
            again = DisplaySettings(runtime, config)
            self.assertEqual(again.snapshot(), snap(media=False, panel=False, xviewY=60))
            bad = service.handle({"cmd": "display-set", "key": "weather", "on": True})
            self.assertFalse(bad["ok"])
            self.assertIn("未知", bad["error"])

    def test_display_settings_legacy_top_bc_config_migrates_to_panel(self):
        base = {"media": False, "panel": False, "xviewY": 22, "hud": False, "hudProfile": "auto",
                "hudShowLanes": True, "hudGoalHint": True, "etaOnCluster": False,
                "etaShowEstimate": False, "etaClusterY": 668}
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            (config / "config.json").write_text(json.dumps({
                "version": 1, "mode": "phone_hotspot",
                "display": {"media": False, "top": True, "bc": False, "etaY": 60, "xviewY": 600},
            }), encoding="utf-8")
            settings = DisplaySettings(runtime, config)
            self.assertEqual(settings.snapshot(), base)
            runtime_display = json.loads((runtime / "display.json").read_text(encoding="utf-8"))
            self.assertIs(runtime_display["media"], False)
            self.assertIs(runtime_display["panel"], False)
            self.assertEqual(runtime_display["xviewY"], 22)
            self.assertEqual(runtime_display["etaClusterY"], 668)
            self.assertNotIn("etaY", runtime_display)

    def test_display_settings_config_file_keys_persist_and_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            cfg_path = config / "config.json"
            cfg_path.write_text(json.dumps({
                "version": 1, "mode": "phone_hotspot",
                "display": {
                    "media": True, "panel": True, "xviewY": 22,
                    "hud": True, "hudProfile": "half", "hudShowLanes": False, "hudGoalHint": False,
                    "etaOnCluster": True, "etaShowEstimate": True, "etaClusterY": 620,
                },
            }), encoding="utf-8")
            settings = DisplaySettings(runtime, config)
            snap = settings.snapshot()
            self.assertIs(snap["hud"], True)
            self.assertEqual(snap["hudProfile"], "half")
            self.assertIs(snap["hudShowLanes"], False)
            self.assertIs(snap["hudGoalHint"], False)
            self.assertIs(snap["etaOnCluster"], True)
            self.assertIs(snap["etaShowEstimate"], True)
            self.assertEqual(snap["etaClusterY"], 620)
            # Toggling a boolean switch through the UI keeps config-file keys intact.
            res = settings.set("etaOnCluster", False)
            self.assertTrue(res["ok"])
            self.assertEqual(res["display"]["hudProfile"], "half")
            self.assertEqual(res["display"]["etaClusterY"], 620)
            self.assertIs(res["display"]["etaOnCluster"], False)
            self.assertIs(res["display"]["hud"], True)
            disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(disk["display"]["hudProfile"], "half")
            self.assertEqual(disk["display"]["etaClusterY"], 620)
            self.assertIs(disk["display"]["etaOnCluster"], False)
            runtime_display = json.loads((runtime / "display.json").read_text(encoding="utf-8"))
            self.assertEqual(runtime_display["hudProfile"], "half")
            self.assertEqual(runtime_display["etaClusterY"], 620)
            # Invalid/missing values fall back to defaults, booleans only accept true.
            cfg_path.write_text(json.dumps({
                "version": 1, "mode": "phone_hotspot",
                "display": {"hud": 1, "hudProfile": "weird", "hudShowLanes": 0, "hudGoalHint": "no",
                            "etaOnCluster": "yes", "etaShowEstimate": 1,
                            "etaClusterY": 599, "xviewY": 600, "unknown": True},
            }), encoding="utf-8")
            fallback = DisplaySettings(runtime, config).snapshot()
            self.assertEqual(fallback, {
                "media": True, "panel": True, "xviewY": 22, "hud": False, "hudProfile": "auto",
                "hudShowLanes": True, "hudGoalHint": True, "etaOnCluster": False,
                "etaShowEstimate": False, "etaClusterY": 668,
            })
            cfg_path.write_text(json.dumps({
                "version": 1, "mode": "phone_hotspot", "display": {"etaClusterY": 691},
            }), encoding="utf-8")
            self.assertEqual(DisplaySettings(runtime, config).snapshot()["etaClusterY"], 668)

    def test_xview_knob_adjuster_consumes_events_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            display = DisplaySettings(runtime, config)
            clock = {"now": 1000.0}
            adjuster = XviewKnobAdjuster(display, runtime, clock=lambda: clock["now"])

            def write_knob(seq, events, available=True):
                (runtime / "knob.json").write_text(json.dumps({
                    "seq": seq, "at": int(clock["now"] * 1000), "op": events[-1]["op"] if events else "",
                    "delta": events[-1].get("delta", 0) if events else 0,
                    "dir": events[-1].get("dir", "") if events else "",
                    "pressed": events[-1].get("op") == "press" if events else False,
                    "available": available, "updatedAt": int(clock["now"] * 1000), "events": events,
                }), encoding="utf-8")

            try:
                write_knob(0, [])
                res = adjuster.set(True)
                self.assertTrue(res["ok"])
                self.assertTrue(res["display"]["adjusting"])
                # Two +8 rotations in one poll: 22 -> 30, second is flushed on
                # the next 100 ms save tick -> 38.
                clog = int(clock["now"] * 1000)
                write_knob(2, [
                    {"seq": 1, "at": clog, "op": "rotate", "delta": 1, "dir": "right", "pressed": False},
                    {"seq": 2, "at": clog, "op": "rotate", "delta": 1, "dir": "right", "pressed": False},
                ])
                adjuster.tick()
                self.assertEqual(display.snapshot()["xviewY"], 30)
                clock["now"] += 0.2
                adjuster.tick()
                self.assertEqual(display.snapshot()["xviewY"], 38)
                # Same seq is not consumed twice.
                adjuster.tick()
                self.assertEqual(display.snapshot()["xviewY"], 38)
                # Upper limit is clamped and reported.
                clock["now"] += 0.2
                clog = int(clock["now"] * 1000)
                write_knob(12, [{"seq": 3 + i, "at": clog, "op": "rotate", "delta": 1, "dir": "right", "pressed": False}
                                for i in range(12)])
                adjuster.tick()
                clock["now"] += 0.2
                adjuster.tick()
                self.assertEqual(display.snapshot()["xviewY"], 120)
                self.assertEqual(adjuster.snapshot()["adjustLimit"], "max")
                # A press after the guard exits the mode and flushes.
                clock["now"] += 0.2
                clog = int(clock["now"] * 1000)
                write_knob(15, [{"seq": 15, "at": clog, "op": "press", "delta": 0, "dir": "", "pressed": True}])
                adjuster.tick()
                self.assertFalse(adjuster.snapshot()["adjusting"])
                self.assertEqual(json.loads((runtime / "display.json").read_text(encoding="utf-8"))["xviewY"], 120)
                # 10 s without events exits automatically.
                adjuster.set(True)
                clock["now"] += 10.1
                adjuster.tick()
                self.assertFalse(adjuster.snapshot()["adjusting"])
            finally:
                adjuster.close()

    def test_hotspot_recovery_rescans_and_reconnects_saved_network(self):
        class Uplink:
            def __init__(self):
                self.calls = []
                self.snap = {
                    "online": False,
                    "wifi": {
                        "available": True, "enabled": True, "link": "idle", "scanning": False,
                        "saved": ["HHHHH"], "networks": [],
                    },
                }

            def snapshot(self):
                return self.snap

            def request(self, payload):
                self.calls.append(dict(payload))
                return {"ok": True}

        uplink = Uplink()
        now = [100.0]
        recovery = HotspotRecovery(uplink, clock=lambda: now[0], scan_gap=8.0, connect_gap=12.0,
                                   log_fn=lambda _m: None)
        recovery.tick()
        self.assertEqual(uplink.calls, [{"op": "wifi-scan"}])
        now[0] += 3.0
        recovery.tick()
        self.assertEqual(len(uplink.calls), 1, 'scan throttled')
        # Saved network appears in scan results -> reconnect saved SSID (no psk).
        uplink.snap["wifi"]["networks"] = [
            {"ssid": "Other", "saved": False},
            {"ssid": "HHHHH", "saved": True},
        ]
        now[0] += 6.0
        recovery.tick()
        self.assertEqual(uplink.calls[-1], {"op": "wifi-connect", "ssid": "HHHHH"})
        now[0] += 1.0
        recovery.tick()
        self.assertEqual(len(uplink.calls), 2, 'connect throttled')
        # Wi-Fi explicitly disabled by user: recovery must not touch it.
        uplink.snap["wifi"]["enabled"] = False
        now[0] += 20.0
        recovery.tick()
        self.assertEqual(len(uplink.calls), 2)
        # Online clears reconnect tracking.
        uplink.snap["online"] = True
        recovery.tick()
        self.assertEqual(len(uplink.calls), 2)


class NftFirewallTests(unittest.TestCase):
    UPLINK = "inet mgu_uplink input"
    UNIT = "ip filter input"

    class Runner:
        def __init__(self):
            self.missing = False
            self.unit_missing = False
            self.chains = {NftFirewallTests.UPLINK: {}, NftFirewallTests.UNIT: {}}
            self.next_handle = 10
            self.commands = []

        @property
        def rules(self):
            return self.chains[NftFirewallTests.UPLINK]

        def __call__(self, args):
            self.commands.append(args)
            if args[1:4] == ["-a", "list", "chain"]:
                key = " ".join(args[4:7])
                if (key == NftFirewallTests.UPLINK and self.missing) or (key == NftFirewallTests.UNIT and self.unit_missing):
                    return 1, "", "Error: No such file or directory"
                family, table = args[4], args[5]
                lines = ["table %s %s {" % (family, table), "  chain input {"]
                for handle, rule in sorted(self.chains[key].items()):
                    lines.append("    " + rule + " # handle " + handle)
                if key == NftFirewallTests.UPLINK:
                    lines.append('    iifname "wlan1" counter drop # handle 999')
                else:
                    lines.append('    iifname "wlan1" log prefix "Blocking unknown connection" counter drop # handle 998')
                lines.append("  }")
                lines.append("}")
                return 0, "\n".join(lines) + "\n", ""
            if args[1] == "delete":
                key = " ".join(args[3:6])
                handle = args[-1]
                self.chains.get(key, {}).pop(handle, None)
                return 0, "", ""
            if args[1] == "insert":
                key = " ".join(args[3:6])
                handle = str(self.next_handle)
                self.next_handle += 1
                # nft prints a normalized rule; join the arguments after 'input'
                self.chains[key][handle] = " ".join(args[6:])
                return 0, "", ""
            return 1, "", "unexpected"

    def test_ensure_idempotent_replaces_port_and_clears(self):
        runner = self.Runner()
        fw = NftFirewall(runner=runner)
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 8787), "active")
        inserts = [c for c in runner.commands if c[1] == "insert"]
        self.assertEqual(len(inserts), 2, "one rule in mgu_uplink and one in the unit ip filter input")
        uplink_insert, unit_insert = inserts
        self.assertEqual(uplink_insert[:6], ["nft", "insert", "rule", "inet", "mgu_uplink", "input"])
        self.assertEqual(unit_insert[:6], ["nft", "insert", "rule", "ip", "filter", "input"])
        for insert in inserts:
            self.assertIn('iifname', insert)
            self.assertIn('"wlan1"', insert)
            self.assertIn("172.20.10.2", insert)
            self.assertIn("8787", insert)
            self.assertIn('"carwith-debug"', insert)
        self.assertEqual(fw.state, "active")
        # Second ensure finds both rules and does not insert again.
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 8787), "active")
        self.assertEqual(len([c for c in runner.commands if c[1] == "insert"]), 2)
        self.assertEqual(len(runner.chains[self.UPLINK]), 1)
        self.assertEqual(len(runner.chains[self.UNIT]), 1)
        # A new port replaces the old rules instead of stacking rules.
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 9000), "active")
        self.assertEqual(len(runner.chains[self.UPLINK]), 1)
        self.assertEqual(len(runner.chains[self.UNIT]), 1)
        self.assertIn("9000", list(runner.chains[self.UPLINK].values())[0])
        self.assertIn("9000", list(runner.chains[self.UNIT].values())[0])
        # A rebuilt mgu-uplink table loses only its rule; next ensure restores it.
        runner.chains[self.UPLINK].clear()
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 9000), "active")
        self.assertEqual(len(runner.chains[self.UPLINK]), 1)
        self.assertEqual(len(runner.chains[self.UNIT]), 1)
        # A rebuilt unit firewall (ip filter input dropped) is repaired too.
        runner.chains[self.UNIT].clear()
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 9000), "active")
        self.assertEqual(len(runner.chains[self.UNIT]), 1)
        fw.clear()
        self.assertEqual(runner.chains[self.UPLINK], {})
        self.assertEqual(runner.chains[self.UNIT], {})
        self.assertEqual(fw.state, "")

    def test_missing_table_and_bad_inputs(self):
        runner = self.Runner()
        runner.missing = True
        fw = NftFirewall(runner=runner)
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 8787), "table-missing")
        self.assertEqual(runner.chains[self.UPLINK], {})
        self.assertEqual(fw.ensure("bad ifname", "172.20.10.2", 8787), "table-missing")
        self.assertEqual(fw.ensure("wlan1", "not-an-ip", 8787), "table-missing")
        # A unit without ip filter input only needs the mgu-uplink rule.
        runner.missing = False
        runner.unit_missing = True
        self.assertEqual(fw.ensure("wlan1", "172.20.10.2", 8787), "active")
        self.assertEqual(len(runner.chains[self.UPLINK]), 1)
        self.assertEqual(runner.chains[self.UNIT], {})
        fw.clear()
        self.assertEqual(runner.chains[self.UPLINK], {})


class DebugApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "run"
        self.config = Path(self.tmp.name) / "cfg"
        self.runtime.mkdir()
        self.config.mkdir()
        self.uplink = FakeUplink("127.0.0.1", "wlan1")
        self.firewall = FakeFirewall()
        self.status = lambda: {"version": "0.7.0", "uplink": self.uplink.snapshot(), "debug": self.api.snapshot()}
        self.api = DebugApi(self.runtime, self.config, self.uplink, self.status,
                            log_provider=lambda lines: ["line1-" + str(lines), "line2"],
                            firewall=self.firewall)

    def tearDown(self):
        self.api.close()
        self.tmp.cleanup()

    def _get_json(self, port, path):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_requires_hotspot_and_handles_port_in_use(self):
        self.uplink.ip = None
        res = self.api.enable(True)
        self.assertFalse(res["ok"])
        self.assertIn("请先连接手机热点", res["error"])
        self.assertFalse(self.api.snapshot()["listening"])

        self.uplink.ip = "127.0.0.1"
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        occupied = blocker.getsockname()[1]
        try:
            self.api.port = occupied
            res = self.api.enable(True)
            self.assertFalse(res["ok"])
            if os.name != "nt":
                self.assertIn("已被占用", res["error"])
            self.assertIn("更换端口", res["error"])
            snap = self.api.snapshot()
            self.assertFalse(snap["listening"])
            self.assertFalse(snap["requested"])
            self.assertIn(str(occupied), snap["error"])
        finally:
            blocker.close()

        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        snap = self.api.snapshot()
        port = snap["port"]
        self.assertGreater(port, 0)
        self.assertTrue(snap["listening"])
        self.assertEqual(snap["url"], "http://127.0.0.1:" + str(port))
        self.assertEqual(self.api.enable(True)["ok"], True)
        self.assertFalse(self.api.set_port(80)["ok"])
        self.assertTrue(self.api.enable(False)["ok"])
        self.assertFalse(self.api.snapshot()["listening"])

    def test_http_endpoints_and_read_only(self):
        (self.runtime / "nav.json").write_text(json.dumps({"active": True, "road": "测试路"}), encoding="utf-8")
        (self.runtime / "transport.json").write_text(json.dumps({"state": "idle"}), encoding="utf-8")
        (self.runtime / "protocol.json").write_text(json.dumps({"session": "s1", "services": {"0x10030": {"count": 2}}}), encoding="utf-8")
        for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
            (self.runtime / (name + ".json")).write_text(json.dumps({"probe": name}), encoding="utf-8")
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        code, status = self._get_json(port, "/api/status")
        self.assertEqual(code, 200)
        self.assertTrue(status["ok"])
        self.assertEqual(status["version"], "0.7.0")

        code, debug = self._get_json(port, "/api/debug")
        self.assertEqual(code, 200)
        self.assertEqual(debug["files"]["nav"]["road"], "测试路")
        self.assertEqual(debug["files"]["protocol"]["services"]["0x10030"]["count"], 2)
        for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
            self.assertEqual(debug["files"][name], {"probe": name})
        self.assertNotIn("weather", debug["files"])
        self.assertTrue(debug["debug"]["listening"])

        code, protocol = self._get_json(port, "/api/protocol")
        self.assertEqual(code, 200)
        self.assertEqual(protocol["protocol"]["session"], "s1")

        code, logs = self._get_json(port, "/api/logs?lines=500")
        self.assertEqual(code, 200)
        self.assertEqual(logs["lines"], ["line1-300", "line2"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get_json(port, "/api/unknown")
        self.assertEqual(ctx.exception.code, 404)
        self.assertIn("接口不存在", json.loads(ctx.exception.read().decode("utf-8"))["error"])

        req = urllib.request.Request("http://127.0.0.1:%d/api/status" % port, data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 405)
        self.assertIn("只读", json.loads(ctx.exception.read().decode("utf-8"))["error"])

    def test_web_page_and_debug_bundle_download(self):
        (self.runtime / "nav.json").write_text(json.dumps({"active": True, "roadName": "测试路"}), encoding="utf-8")
        (self.runtime / "transport.json").write_text(json.dumps({"state": "idle"}), encoding="utf-8")
        (self.runtime / "media-cover.bin").write_bytes(b"\x89PNG\r\n")
        (self.runtime / "protocol.json").write_text(json.dumps({"session": "s1", "services": {"0x10030": {"count": 2}}}), encoding="utf-8")
        (self.runtime / "nav-icon.png").write_bytes(b"\x89PNG\r\n\x1a\nicon")
        for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
            (self.runtime / (name + ".json")).write_text(json.dumps({"probe": name}), encoding="utf-8")
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("text/html", response.headers.get("Content-Type"))
            html = response.read().decode("utf-8")
        self.assertIn("CarWith 调试", html)
        self.assertIn("下载调试数据包", html)
        self.assertIn("/api/status", html)
        self.assertIn("/api/debug", html)
        self.assertIn("/api/protocol", html)
        self.assertIn("setInterval(refreshStatus, 2000)", html)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))  # no external assets

        with urllib.request.urlopen("http://127.0.0.1:%d/api/bundle" % port, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("application/gzip", response.headers.get("Content-Type"))
            disposition = response.headers.get("Content-Disposition") or ""
            self.assertIn("attachment", disposition)
            self.assertIn("carwith-debug-", disposition)
            self.assertTrue(disposition.strip('"').endswith('.tgz"') or ".tgz" in disposition)
            data = response.read()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            names = set(archive.getnames())
            self.assertIn("README.txt", names)
            self.assertIn("status.json", names)
            self.assertIn("system.json", names)
            self.assertIn("nav.json", names)
            self.assertIn("transport.json", names)
            self.assertIn("media-cover.bin", names)
            self.assertIn("protocol.json", names)
            self.assertIn("nav-icon.png", names)
            for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
                self.assertIn(name + ".json", names)
            self.assertIn("logs.txt", names)
            self.assertNotIn("weather.json", names)  # missing file omitted
            status = json.loads(archive.extractfile("status.json").read().decode("utf-8"))
            self.assertEqual(status["version"], "0.7.0")
            self.assertTrue(status["debug"]["listening"])
            system = json.loads(archive.extractfile("system.json").read().decode("utf-8"))
            self.assertIn("collectedAt", system)
            nav = json.loads(archive.extractfile("nav.json").read().decode("utf-8"))
            self.assertEqual(nav["roadName"], "测试路")
            protocol = json.loads(archive.extractfile("protocol.json").read().decode("utf-8"))
            self.assertEqual(protocol["services"]["0x10030"]["count"], 2)
            self.assertEqual(archive.extractfile("nav-icon.png").read(), b"\x89PNG\r\n\x1a\nicon")
            logs = archive.extractfile("logs.txt").read().decode("utf-8")
            self.assertIn("line1-300", logs)

    def test_bundle_includes_mediasource_commands_configs_and_trace(self):
        (self.runtime / "mediasource.json").write_text(json.dumps({
            "version": 1, "session": "s1",
            "previousSessions": [{"session": "s0", "targetReason": "btRows=0"}],
        }), encoding="utf-8")
        (self.runtime / "knob.json").write_text(json.dumps({"seq": 3, "events": []}), encoding="utf-8")
        (self.runtime / "transport.json").write_text(json.dumps({
            "state": "running", "startedAt": 1700000000000,
        }), encoding="utf-8")
        (self.config / "media-config.json").write_text(json.dumps({"uniqueRowFallback": False}), encoding="utf-8")
        (self.config / "vision-config.json").write_text(json.dumps({"lane": {"borderInset": 6}}), encoding="utf-8")
        (self.config / "hud-tuning.json").write_text(json.dumps({"statusParse": "strict"}), encoding="utf-8")
        (self.config / "hud-maneuver-map.json").write_text(json.dumps({"codes": {"5": "left"}}), encoding="utf-8")
        status_txt = Path(self.tmp.name) / "status.txt"
        status_txt.write_text("slot 0x323 state 1 content 0x01000201 map 2\n", encoding="utf-8")
        (self.config / "config.json").write_text(json.dumps({
            "version": 1, "mode": "phone_hotspot",
            "wifi": {"ssid": "PhoneAP", "psk": "secret"},
            "token": "topsecret",
            "direct": {"phone": "AA:BB:CC:DD:EE:FF", "psk": "nested"},
            "debug": {"capture": False},
        }), encoding="utf-8")
        owner = Path(self.tmp.name) / "owner-carlife-wireless"
        owner.mkdir()
        trace_tail = b"TAIL-LINE\n"
        (owner / "trace.log").write_bytes(b"x" * 70000 + trace_tail)
        calls = []

        def fake_runner(args):
            calls.append(list(args))
            return "$ " + " ".join(args) + "\n[exit 0]\nfake output for " + args[0] + "\n"

        api = DebugApi(self.runtime, self.config, self.uplink, self.status,
                       log_provider=lambda lines: ["log-line"], firewall=self.firewall,
                       command_runner=fake_runner, owner_runtime_dir=owner,
                       status_path=status_txt)
        data, filename = api.make_bundle()
        self.assertIn("carwith-debug-", filename)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            names = set(archive.getnames())
            for name in ("commands/journal-mediasource.txt", "commands/systemctl-mediasource.txt",
                         "commands/systemctl-show-mediasource.txt",
                         "commands/journal-hud.txt", "commands/journal-vision.txt",
                         "commands/journal-cluster-eta.txt", "commands/journal-ui.txt",
                         "commands/systemctl-show-hud.txt", "commands/systemctl-show-vision.txt",
                         "commands/systemctl-show-cluster-eta.txt", "commands/systemctl-is-enabled.txt",
                         "commands/systemctl-list-unit-files.txt", "commands/systemctl-status.txt",
                         "commands/systemctl-failed.txt", "commands/ls-mgu-hud.txt",
                         "commands/ls-cluster-render.txt",
                         "knob.json", "media-config.json", "config.json", "trace.log",
                         "mediasource.json", "status.txt", "vision-config.json",
                         "hud-tuning.json", "hud-maneuver-map.json"):
                self.assertIn(name, names)
            journal = archive.extractfile("commands/journal-mediasource.txt").read().decode("utf-8")
            self.assertIn("--since @1699999880", journal)
            self.assertIn("-b 0", journal)
            journal_hud = archive.extractfile("commands/journal-hud.txt").read().decode("utf-8")
            self.assertIn("-u carwith-hud", journal_hud)
            self.assertIn("--since @1699999880", journal_hud)
            self.assertIn("-n 400", journal_hud)
            status_cmd = archive.extractfile("commands/systemctl-mediasource.txt").read().decode("utf-8")
            self.assertIn("systemctl status --no-pager carwith-mediasource", status_cmd)
            show_cmd = archive.extractfile("commands/systemctl-show-mediasource.txt").read().decode("utf-8")
            self.assertIn("-p ActiveState,SubState,NRestarts,ExecMainStartTimestamp,ExecMainStatus,Result,MainPID",
                          show_cmd)
            show_hud = archive.extractfile("commands/systemctl-show-hud.txt").read().decode("utf-8")
            self.assertIn("-p ActiveState,SubState,UnitFileState,LoadState,NRestarts", show_hud)
            enabled_cmd = archive.extractfile("commands/systemctl-is-enabled.txt").read().decode("utf-8")
            self.assertIn("carwith-vision", enabled_cmd)
            self.assertIn("carwith-cluster-eta", enabled_cmd)
            config = json.loads(archive.extractfile("config.json").read().decode("utf-8"))
            self.assertEqual(config["mode"], "phone_hotspot")
            self.assertEqual(config["direct"]["phone"], "AA:BB:CC:DD:EE:FF")
            self.assertNotIn("wifi", config)
            self.assertNotIn("token", config)
            self.assertNotIn("psk", config["direct"])
            self.assertEqual(json.loads(archive.extractfile("media-config.json").read().decode("utf-8")),
                             {"uniqueRowFallback": False})
            self.assertEqual(json.loads(archive.extractfile("vision-config.json").read().decode("utf-8")),
                             {"lane": {"borderInset": 6}})
            self.assertEqual(json.loads(archive.extractfile("hud-tuning.json").read().decode("utf-8")),
                             {"statusParse": "strict"})
            self.assertEqual(json.loads(archive.extractfile("hud-maneuver-map.json").read().decode("utf-8")),
                             {"codes": {"5": "left"}})
            self.assertIn("slot 0x323", archive.extractfile("status.txt").read().decode("utf-8"))
            self.assertEqual(json.loads(archive.extractfile("knob.json").read().decode("utf-8"))["seq"], 3)
            media = json.loads(archive.extractfile("mediasource.json").read().decode("utf-8"))
            self.assertEqual(media["previousSessions"][0]["session"], "s0")
            trace = archive.extractfile("trace.log").read()
            self.assertTrue(trace.endswith(trace_tail))
            self.assertEqual(len(trace), 64 * 1024, "trace.log keeps only the tail")
            self.assertEqual(len(calls), 16)
            self.assertIn("-u carwith-mediasource", " ".join(calls[0]))
            readme = archive.extractfile("README.txt").read().decode("utf-8")
            self.assertIn("status.txt", readme)
            self.assertIn("vision-config.json", readme)
            self.assertIn("hud-tuning.json", readme)
        # Without transport.startedAt the journal falls back to --since -800s.
        (self.runtime / "transport.json").unlink()
        calls.clear()
        api.make_bundle()
        journal_tail = calls[0]
        self.assertIn("--since", journal_tail)
        self.assertEqual(journal_tail[journal_tail.index("--since") + 1], "-800s")

    def test_default_logs_provider_filters_old_app_logs_and_prefers_session_since(self):
        now = time.time()
        old_stamp = datetime.fromtimestamp(now - 3 * 86400, timezone.utc).isoformat().replace("+00:00", "Z")
        recent_stamp = datetime.fromtimestamp(now - 30, timezone.utc).isoformat().replace("+00:00", "Z")
        app_dir = Path(self.tmp.name) / "oap_12345" / "data"
        app_dir.mkdir(parents=True)
        app_log = app_dir / "carwith-ui.log"
        app_log.write_text("\n".join([
            "[" + old_stamp + "] CarWith UI: old OAP stack message",
            "[" + recent_stamp + "] CarWith UI: current session message",
        ]) + "\n", encoding="utf-8")
        (self.runtime / "transport.json").write_text(json.dumps({
            "state": "running", "startedAt": int((now - 300) * 1000),
        }), encoding="utf-8")
        calls = []

        def fake_run(command, **kwargs):
            calls.append(list(command))
            return type("Result", (), {"returncode": 0, "stdout": "journal current line\n"})

        with mock.patch("ui.ui_service.carwith_app_log_files", return_value=[app_log]):
            with mock.patch("ui.ui_service.subprocess.run", side_effect=fake_run):
                rows = default_logs_provider(100, self.runtime)
        self.assertEqual(rows[0], "journal current line")
        joined = "\n".join(rows)
        self.assertIn("current session message", joined)
        self.assertNotIn("old OAP stack message", joined)
        self.assertIn("--since", calls[0])
        since_value = calls[0][calls[0].index("--since") + 1]
        self.assertTrue(since_value.startswith("@"), since_value)
        # journal is collected per service independently (no shared 300-line pool)
        from ui.ui_service import LOG_SERVICES
        self.assertEqual(len(calls), len(LOG_SERVICES))
        seen_units = []
        for cmd in calls:
            self.assertIn("-u", cmd)
            seen_units.append(cmd[cmd.index("-u") + 1])
            self.assertEqual(cmd[cmd.index("-b") + 1], "0")
            self.assertEqual(cmd[cmd.index("-n") + 1], "100")
        self.assertEqual(len(set(seen_units)), len(LOG_SERVICES))
        self.assertIn("carwith-hud.service", seen_units)
        self.assertIn("carwith-vision.service", seen_units)
        self.assertIn("carwith-cluster-eta.service", seen_units)
        self.assertIn("carwith-ui.service", seen_units)

    def test_display_settings_concurrent_set_keeps_all_keys(self):
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            settings = DisplaySettings(runtime, config)
            keys = list(DisplaySettings.KEYS)
            for target in (True, False, True):
                barrier = threading.Barrier(len(keys))
                errors = []

                def worker(key, value, bar):
                    try:
                        bar.wait(timeout=5)
                        for _ in range(5):
                            res = settings.set(key, value)
                            if not res.get("ok"):
                                errors.append(res)
                    except Exception as exc:  # pragma: no cover
                        errors.append(str(exc))

                threads = [threading.Thread(target=worker, args=(k, target, barrier)) for k in keys]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=10)
                self.assertEqual(errors, [])
                disk = json.loads((config / "config.json").read_text(encoding="utf-8"))
                for key in keys:
                    self.assertIs(disk["display"][key], target, "lost update for " + key)
                runtime_display = json.loads((runtime / "display.json").read_text(encoding="utf-8"))
                for key in keys:
                    self.assertIs(runtime_display[key], target, "runtime lost update for " + key)
                self.assertEqual(settings.snapshot()["hudProfile"], "auto")

    def test_display_set_success_logs_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            config = Path(tmp) / "cfg"
            runtime.mkdir()
            config.mkdir()
            service = UiService(runtime, config, uplink=FakeUplink("172.20.10.2"), transport=FakeTransport(),
                                debug=FakeDebug(), version="0.11.2")
            with mock.patch("ui.ui_service.log") as log_fn:
                res = service.handle({"cmd": "display-set", "key": "hud", "on": True})
                self.assertTrue(res["ok"])
                logged = [str(c.args[0]) for c in log_fn.call_args_list]
                self.assertIn("display-set ok key=hud on=true", logged)
            with mock.patch("ui.ui_service.log") as log_fn:
                res = service.handle({"cmd": "display-set", "key": "weather", "on": True})
                self.assertFalse(res["ok"])
                logged = [str(c.args[0]) for c in log_fn.call_args_list]
                self.assertFalse(any("display-set ok" in line for line in logged))

    def test_service_names_and_services_status_summary(self):
        import ui.ui_service as ui_mod
        for unit in ("carwith-ui", "carwith-hud", "carwith-vision", "carwith-cluster-eta",
                     "carwith-netd", "carwith-navd", "carwith-transport", "carwith-mediasource",
                     "carwith-cluster", "carwith-vehicle"):
            self.assertIn(unit, ui_mod.SERVICE_NAMES)
            self.assertIn(unit + ".service", ui_mod.LOG_SERVICES)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            runtime.mkdir()
            (runtime / "hud.json").write_text(json.dumps({"updatedAt": 1000000}), encoding="utf-8")
            (runtime / "lanes.json").write_text(json.dumps({"updatedAt": 1000500}), encoding="utf-8")
            (runtime / "protocol.json").write_text(json.dumps({"updatedAt": 1000100}), encoding="utf-8")
            summary = ui_mod.collect_services_status(runtime, now_ms=1001000)
            self.assertEqual(summary["carwith-hud"]["hud.json"]["ageMs"], 1000)
            self.assertEqual(summary["carwith-hud"]["hud.json"]["updatedAt"], 1000000)
            self.assertTrue(summary["carwith-hud"]["hud.json"]["present"])
            self.assertEqual(summary["carwith-vision"]["lanes.json"]["ageMs"], 500)
            self.assertFalse(summary["carwith-vision"]["eta.json"]["present"])
            self.assertFalse(summary["carwith-cluster-eta"]["cluster-eta.json"]["present"])
            self.assertFalse(summary["carwith-cluster"]["cluster.json"]["present"])
            # status.json (netd) age uses updatedAt when present
            (runtime / "status.json").write_text(json.dumps({"updatedAt": 1000900}), encoding="utf-8")
            summary = ui_mod.collect_services_status(runtime, now_ms=1001000)
            self.assertEqual(summary["carwith-netd"]["status.json"]["ageMs"], 100)
            # failing summary returns a dict (never raises)
            self.assertIsInstance(ui_mod.collect_services_status(Path(tmp) / "missing", now_ms=1), dict)

    def test_boot_diagnostics_units_and_parser(self):
        import ui.ui_service as ui_mod
        text = (
            "Id=carwith-hud.service\nActiveState=active\nSubState=running\nUnitFileState=enabled\n"
            "LoadState=loaded\nNRestarts=0\nExecMainStatus=0\nResult=success\nMainPID=123\n\n"
            "Id=carwith-vision.service\nActiveState=failed\nSubState=failed\nUnitFileState=enabled\n"
            "LoadState=loaded\nNRestarts=3\nExecMainStatus=1\nResult=exit-code\nMainPID=0\n"
        )
        units = ui_mod.parse_systemctl_show(text)
        self.assertEqual(units["carwith-hud"]["activeState"], "active")
        self.assertEqual(units["carwith-hud"]["subState"], "running")
        self.assertEqual(units["carwith-hud"]["unitFileState"], "enabled")
        self.assertEqual(units["carwith-hud"]["loadState"], "loaded")
        self.assertEqual(units["carwith-hud"]["mainPid"], 123)
        self.assertEqual(units["carwith-vision"]["activeState"], "failed")
        self.assertEqual(units["carwith-vision"]["nRestarts"], 3)
        self.assertEqual(units["carwith-vision"]["result"], "exit-code")

        def fake_run(args, timeout=2.0, limit=65536):
            if args[:2] == ["systemctl", "show"]:
                for unit in ("carwith-netd", "carwith-navd", "carwith-transport", "carwith-mediasource",
                             "carwith-cluster", "carwith-vehicle", "carwith-ui", "carwith-hud",
                             "carwith-vision", "carwith-cluster-eta"):
                    self.assertIn(unit, args)
                return text
            return None

        with mock.patch("ui.ui_service._run_bounded", side_effect=fake_run):
            info = ui_mod.boot_diagnostics()
        self.assertEqual(info["units"]["carwith-hud"]["activeState"], "active")
        self.assertEqual(info["units"]["carwith-vision"]["unitFileState"], "enabled")
        self.assertIn("collectedAt", info)

    def test_auto_start_waits_for_hotspot_and_user_can_turn_it_off(self):
        self.uplink.ip = None
        self.api.port = 0
        snap = self.api.auto_start()
        self.assertTrue(snap["requested"])
        self.assertFalse(snap["listening"])
        self.assertEqual(snap["error"], "")
        self.uplink.ip = "127.0.0.1"
        self.api.tick()
        snap = self.api.snapshot()
        self.assertTrue(snap["listening"])
        self.assertTrue(snap["url"].startswith("http://127.0.0.1:"))
        self.assertTrue(self.firewall.calls[-1][0] == "ensure")
        # Turning the switch off in the app disables the boot auto-start too.
        self.assertTrue(self.api.enable(False)["ok"])
        self.assertFalse(self.api.auto)
        self.uplink.ip = None
        self.uplink.ip = "127.0.0.1"
        self.api.tick()
        self.assertFalse(self.api.snapshot()["listening"])
        self.assertFalse(self.api.snapshot()["requested"])

    def test_auto_start_port_in_use_can_be_fixed_by_changing_port(self):
        self.uplink.ip = "127.0.0.1"
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        occupied = blocker.getsockname()[1]
        try:
            self.api.port = occupied
            snap = self.api.auto_start()
            self.assertFalse(snap["listening"])
            self.assertFalse(snap["requested"])
            self.assertIn("更换端口", snap["error"])
            self.assertTrue(self.api.auto)
            blocker.close()
            res = self.api.set_port(occupied)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["debug"]["listening"])
            self.assertEqual(res["debug"]["url"], "http://127.0.0.1:" + str(occupied))
        finally:
            blocker.close()

    def test_hotspot_loss_stops_and_recovery_rebinds(self):
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        self.assertTrue(self.api.snapshot()["listening"])
        self.uplink.ip = None
        self.api.tick()
        snap = self.api.snapshot()
        self.assertFalse(snap["listening"])
        self.assertTrue(snap["requested"])
        self.assertEqual(snap["url"], "")
        self.uplink.ip = "127.0.0.1"
        self.api.tick()
        snap = self.api.snapshot()
        self.assertTrue(snap["listening"])
        self.assertEqual(snap["ip"], "127.0.0.1")
        self.assertTrue(snap["url"].endswith(":" + str(port)))

    def test_logs_unavailable_returns_503(self):
        api = DebugApi(self.runtime, self.config, self.uplink, self.status, log_provider=lambda lines: None)
        api.port = 0
        try:
            self.assertTrue(api.enable(True)["ok"])
            port = api.snapshot()["port"]
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._get_json(port, "/api/logs")
            self.assertEqual(ctx.exception.code, 503)
        finally:
            api.close()


if __name__ == "__main__":
    unittest.main()
