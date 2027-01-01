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
                                debug=FakeDebug(), version="0.11.3")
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


class BootDiagnosticsEvidenceTests(unittest.TestCase):
    SHOW_TEXT = (
        "Id=carwith-hud.service\nActiveState=active\nSubState=running\nUnitFileState=enabled\n"
        "LoadState=loaded\nNRestarts=2\nExecMainStartTimestamp=Fri 2027-01-01 07:00:00 UTC\n"
        "ExecMainStatus=0\nResult=success\nMainPID=123\n"
        "ExecMainStartTimestampMonotonic=123456789\nActiveEnterTimestampMonotonic=123456790\n"
        "Restart=on-failure\n\n"
    )

    def _make_runner(self, calls=None):
        calls = calls if calls is not None else []

        def runner(args, timeout=3.0, limit=65536):
            args = list(args)
            calls.append(args)
            if args and args[0] == "journalctl":
                if "--list-boots" in args:
                    return {"code": 0, "out": " 0 abc Fri 2023-08-18 07:36:46 UTC\n", "err": ""}
                if "--disk-usage" in args:
                    return {"code": 0, "out": "Archived and active journals take up 12.0M in the file system.\n", "err": ""}
                if ("-k" in args and "-p" in args and args[args.index("-p") + 1] == "warning"
                        and "-b" not in args):
                    lines = ["-- Logs begin --"]
                    lines += ["Blocking unknown connection - no IPSec: IN=%d" % i for i in range(3)]
                    lines += ["kernel: keystore: Ignoring secure boot status!"]
                    return {"code": 0, "out": "\n".join(lines) + "\n", "err": ""}
                boot_value = args[args.index("-b") + 1] if "-b" in args else "0"
                if boot_value == "-1":
                    if "-g" in args:
                        return {"code": 1, "out": "", "err": "journalctl: unknown option -g"}
                    if "-p" in args and args[args.index("-p") + 1] == "warning":
                        return {"code": 0, "out": "-- Logs begin at Fri 2023-08-18 07:36:46 UTC --\nprev warning line\n", "err": ""}
                    if "-p" in args and args[args.index("-p") + 1] == "err":
                        return {"code": 1, "out": "", "err": "Failed to look up boot -1: No such boot ID in journal"}
                    if "-k" in args:
                        return {
                            "code": 0,
                            "out": "-- Logs begin at Fri 2023-08-18 07:36:46 UTC --\n"
                                   "kernel panic - not syncing: test\n"
                                   "Blocking unknown connection - no IPSec: IN=1\n"
                                   "Call Trace:\n",
                            "err": "",
                        }
                if boot_value == "0":
                    if "-p" in args and args[args.index("-p") + 1] == "err":
                        return {"code": 0, "out": "current err line\n", "err": ""}
                    if "-k" in args and "-n" in args and args[args.index("-n") + 1] == "400":
                        return {
                            "code": 0,
                            "out": "-- Logs begin --\n"
                                   "Blocking unknown connection - no IPSec: IN=2\n"
                                   "Out of memory: Kill process 123 (foo) score 900\n"
                                   "Call Trace:\n"
                                   "normal kernel line\n",
                            "err": "",
                        }
                    if "-k" in args:
                        return {"code": 0, "out": "-- Logs begin --\ncurrent kernel tail line\n", "err": ""}
            if args[:2] == ["last", "-x"]:
                return {"code": 0, "out": "reboot   system boot  4.14.198-apl  Fri Jan  1 07:00  still running\n", "err": ""}
            if args[:2] == ["who", "-b"]:
                return {"code": 0, "out": "         system boot  2027-01-01 07:00\n", "err": ""}
            return {"code": None, "out": "", "err": "command not available: " + " ".join(args)}

        return runner, calls

    def _bounded(self, args, timeout=2.0, limit=65536):
        if args[:2] == ["systemctl", "show"]:
            return self.SHOW_TEXT
        return None

    def _build_root(self, base):
        root = base / "fs"
        for rel in ("var/log/journal", "sys/fs/pstore", "sys/class/watchdog/watchdog0",
                    "sys/class/thermal/thermal_zone0", "sys/class/thermal/thermal_zone1",
                    "sys/class/power_supply/AC", "proc"):
            (root / rel).mkdir(parents=True, exist_ok=True)
        (root / "sys/fs/pstore/dmesg-ramoops-0").write_text(
            "Oops: test panic snippet\n", encoding="utf-8")
        (root / "sys/fs/pstore/console-ramoops").write_bytes(b"\x00\x01\x02binary")
        wd = root / "sys/class/watchdog/watchdog0"
        (wd / "identity").write_text("iTCO_wdt\n", encoding="utf-8")
        (wd / "state").write_text("active\n", encoding="utf-8")
        (wd / "timeout").write_text("30\n", encoding="utf-8")
        (wd / "nowayout").write_text("0\n", encoding="utf-8")
        (root / "sys/class/thermal/thermal_zone0/type").write_text("x86_pkg_temp\n", encoding="utf-8")
        (root / "sys/class/thermal/thermal_zone0/temp").write_text("45000\n", encoding="utf-8")
        (root / "sys/class/thermal/thermal_zone1/type").write_text("acpitz\n", encoding="utf-8")
        (root / "sys/class/thermal/thermal_zone1/temp").write_text("46000\n", encoding="utf-8")
        psu = root / "sys/class/power_supply/AC"
        (psu / "type").write_text("Mains\n", encoding="utf-8")
        (psu / "voltage_now").write_text("12000000\n", encoding="utf-8")
        (psu / "status").write_text("Charging\n", encoding="utf-8")
        (root / "proc/vmstat").write_text("nr_free_pages 100\noom_kill 7\n", encoding="utf-8")
        (root / "proc/stat").write_text("cpu  1 2 3\nbtime 1700000000\n", encoding="utf-8")
        return root

    def test_boot_diagnostics_collects_reboot_evidence(self):
        import hashlib
        import ui.ui_service as ui_mod
        from diag import boot_state
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = self._build_root(base)
            state_dir = base / "diagnostics" / "bootstate"
            boot_state.record_heartbeat(state_dir, now_ms=1_700_000_000_000, boot_id_value="boot-old",
                                        kernel_tail_provider=lambda: "OLD BOOT KERNEL TAIL\n", uptime=1000.0)
            boot_state.record_heartbeat(state_dir, now_ms=1_700_000_600_000, boot_id_value="boot-current",
                                        kernel_tail_provider=lambda: "current tail\n", uptime=100.0)
            runner, calls = self._make_runner()
            original_read = ui_mod._read_bounded

            def read_bounded(path, limit=8192):
                if path == "/proc/uptime":
                    return "123.5 200.0\n"
                return original_read(path, limit)

            with mock.patch.object(ui_mod.BOOT_STATE, "boot_id", return_value="boot-current"):
                with mock.patch("ui.ui_service._run_bounded", side_effect=self._bounded):
                    with mock.patch("ui.ui_service._read_bounded", side_effect=read_bounded):
                        info = ui_mod.boot_diagnostics(state_dir=state_dir, root=str(root), runner=runner,
                                                       now_ms=1_700_000_600_000)
            self.assertEqual(info["bootId"], "boot-current")
            self.assertEqual(info["uptimeSeconds"], 123.5)
            self.assertEqual(info["bootTimeEpoch"], 1_700_000_600.0 - 123.5)
            self.assertEqual(info["procStatBtime"], 1700000000)
            self.assertEqual(info["vmstatOom"], 7)
            # bootstate archive / previous boot last state
            self.assertEqual(info["previousBootLastState"]["bootId"], "boot-old")
            self.assertEqual(info["previousBootId"], "boot-old")
            self.assertEqual(info["previousBootGapSeconds"], 500.0)
            self.assertEqual(info["currentBootState"]["bootId"], "boot-current")
            self.assertTrue(info["bootstate"]["available"])
            self.assertEqual(info["bootstate"]["archives"][0]["bootId"], "boot-old")
            # previous kernel tail prefers the bootstate archive
            tail = info["previousBootKernelTail"]
            self.assertTrue(tail["available"])
            self.assertEqual(tail["source"], "bootstate-archive")
            self.assertIn("OLD BOOT KERNEL TAIL", tail["lines"])
            self.assertEqual(tail["error"], "")
            # structured previous boot fields
            warn = info["previousBootWarnings"]
            self.assertEqual(set(warn), {"available", "error", "lines"})
            self.assertTrue(warn["available"])
            self.assertEqual(warn["error"], "")
            self.assertEqual(warn["lines"], "prev warning line")
            self.assertNotIn("Logs begin", warn["lines"])
            errs = info["previousBootErrors"]
            self.assertFalse(errs["available"])
            self.assertIn("No such boot ID", errs["error"])
            critical = info["previousBootCritical"]
            self.assertTrue(critical["available"])
            self.assertEqual(critical["mode"], "fallback")
            self.assertEqual(critical["matched"], 2)  # kernel panic + Call Trace
            self.assertIn("kernel panic", critical["lines"])
            self.assertIn("Call Trace", critical["lines"])
            self.assertNotIn("Blocking unknown connection", critical["lines"])
            self.assertIn("unknown option -g", critical["grepError"])
            # current boot kernel tail / critical local filter
            self.assertTrue(info["journalCurrentTail"]["available"])
            self.assertIn("current kernel tail line", info["journalCurrentTail"]["lines"])
            cur_crit = info["journalCurrentCritical"]
            self.assertTrue(cur_crit["available"])
            self.assertEqual(cur_crit["mode"], "filter")
            self.assertEqual(cur_crit["matched"], 2)
            self.assertIn("Out of memory", cur_crit["lines"])
            self.assertIn("Call Trace", cur_crit["lines"])
            self.assertNotIn("Blocking unknown connection", cur_crit["lines"])
            # kernel warnings filter IPSec noise and count it
            self.assertNotIn("Blocking unknown connection", info["kernelWarnings"])
            self.assertIn("keystore", info["kernelWarnings"])
            self.assertEqual(info["kernelWarningsNoise"], {"ipsecBlocked": 3})
            self.assertTrue(info["kernelWarningsFiltered"]["available"])
            self.assertEqual(info["kernelWarningsFiltered"]["ipsecBlocked"], 3)
            self.assertEqual(info["kernelWarningsFiltered"]["rawLines"], 4)
            # journal storage
            storage = info["journalStorage"]
            self.assertTrue(storage["available"])
            self.assertEqual(storage["storage"], "persistent")
            self.assertTrue(storage["varLogJournal"]["present"])
            self.assertFalse(storage["runLogJournal"]["present"])
            self.assertIn("12.0M", storage["diskUsage"]["lines"])
            # pstore
            pstore = info["pstore"]
            self.assertTrue(pstore["available"])
            by_name = {e["name"]: e for e in pstore["entries"]}
            self.assertEqual(set(by_name), {"dmesg-ramoops-0", "console-ramoops"})
            dmesg = by_name["dmesg-ramoops-0"]
            self.assertEqual(dmesg["kind"], "dmesg-ramoops")
            self.assertIn("Oops: test panic snippet", dmesg["tail"])
            raw_pstore = (root / "sys/fs/pstore/dmesg-ramoops-0").read_bytes()
            self.assertEqual(dmesg["sha256"], hashlib.sha256(raw_pstore).hexdigest())
            self.assertGreater(dmesg["mtimeMs"], 0)
            binary = by_name["console-ramoops"]
            self.assertEqual(binary["kind"], "binary")
            self.assertEqual(binary["tail"], "")
            # watchdog
            watchdog = info["watchdog"]
            self.assertTrue(watchdog["available"])
            self.assertEqual(len(watchdog["devices"]), 1)
            dev = watchdog["devices"][0]
            self.assertEqual(dev["name"], "watchdog0")
            self.assertEqual(dev["identity"], "iTCO_wdt")
            self.assertEqual(dev["state"], "active")
            self.assertEqual(dev["timeout"], 30)
            self.assertEqual(dev["nowayout"], 0)
            self.assertIsNone(dev["bootstatus"])
            # thermal / power
            self.assertTrue(info["thermal"]["available"])
            zones = {z["zone"]: z for z in info["thermal"]["zones"]}
            self.assertEqual(zones["thermal_zone0"]["type"], "x86_pkg_temp")
            self.assertEqual(zones["thermal_zone0"]["tempC"], 45.0)
            self.assertEqual(zones["thermal_zone1"]["tempC"], 46.0)
            self.assertTrue(info["power"]["available"])
            supply = info["power"]["supplies"][0]
            self.assertEqual(supply["name"], "AC")
            self.assertEqual(supply["type"], "Mains")
            self.assertEqual(supply["voltageNow"], 12000000)
            self.assertIsNone(supply["capacity"])
            self.assertEqual(supply["status"], "Charging")
            # last / who
            self.assertTrue(info["last"]["available"])
            self.assertIn("reboot", info["last"]["lines"])
            self.assertTrue(info["whoBoot"]["available"])
            # units new properties
            unit = info["units"]["carwith-hud"]
            self.assertEqual(unit["execMainStartTimestampMonotonic"], 123456789)
            self.assertEqual(unit["activeEnterTimestampMonotonic"], 123456790)
            self.assertEqual(unit["restart"], "on-failure")
            self.assertEqual(unit["nRestarts"], 2)
            # an unavailable previous-boot err journal still yields a field
            self.assertTrue(any(args[:5] == ["journalctl", "-b", "-1", "-p", "err"] for args in calls))

    def test_previous_kernel_tail_falls_back_to_journal_without_archive(self):
        import ui.ui_service as ui_mod
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = self._build_root(base)
            runner, _calls = self._make_runner()
            with mock.patch("ui.ui_service._run_bounded", side_effect=self._bounded):
                info = ui_mod.boot_diagnostics(state_dir=base / "nostate", root=str(root),
                                               runner=runner, now_ms=1_700_000_000_000)
            tail = info["previousBootKernelTail"]
            self.assertTrue(tail["available"])
            self.assertEqual(tail["source"], "journalctl")
            self.assertIn("kernel panic", tail["lines"])
            self.assertIsNone(info["previousBootLastState"])
            self.assertFalse(info["bootstate"]["available"])
            self.assertTrue(info["bootstate"]["error"])

    def test_missing_sources_report_available_false(self):
        import ui.ui_service as ui_mod
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            empty_root = base / "empty"
            empty_root.mkdir()

            def runner(args, timeout=3.0, limit=65536):
                return {"code": None, "out": "", "err": "command not available: " + " ".join(args)}

            with mock.patch("ui.ui_service._run_bounded", return_value=None):
                info = ui_mod.boot_diagnostics(state_dir=base / "nostate", root=str(empty_root),
                                               runner=runner, now_ms=1_700_000_000_000)
            self.assertFalse(info["pstore"]["available"])
            self.assertTrue(info["pstore"]["error"])
            self.assertEqual(info["pstore"]["entries"], [])
            self.assertFalse(info["watchdog"]["available"])
            self.assertTrue(info["watchdog"]["error"])
            self.assertFalse(info["thermal"]["available"])
            self.assertTrue(info["thermal"]["error"])
            self.assertFalse(info["power"]["available"])
            self.assertTrue(info["power"]["error"])
            storage = info["journalStorage"]
            self.assertFalse(storage["available"])
            self.assertEqual(storage["storage"], "unknown")
            self.assertTrue(storage["error"])
            self.assertFalse(storage["diskUsage"]["available"])
            self.assertFalse(info["previousBootWarnings"]["available"])
            self.assertIn("command not available", info["previousBootWarnings"]["error"])
            self.assertEqual(info["previousBootWarnings"]["lines"], "")
            self.assertFalse(info["previousBootKernelTail"]["available"])
            self.assertEqual(info["previousBootKernelTail"]["source"], "none")
            self.assertIn("journalctl", info["previousBootKernelTail"]["error"])
            self.assertFalse(info["previousBootCritical"]["available"])
            self.assertEqual(info["previousBootCritical"]["mode"], "none")
            self.assertFalse(info["journalCurrentCritical"]["available"])
            self.assertFalse(info["last"]["available"])
            self.assertEqual(info["kernelWarnings"], "")
            self.assertEqual(info["kernelWarningsNoise"], {"ipsecBlocked": 0})
            self.assertFalse(info["kernelWarningsFiltered"]["available"])
            self.assertIsNone(info["previousBootLastState"])
            self.assertIsNone(info["currentBootState"])
            self.assertEqual(info["bootstate"]["archives"], [])
            self.assertIsNone(info["vmstatOom"])
            self.assertIsNone(info["procStatBtime"])
            self.assertEqual(info["units"], {})


class DebugApiCalibTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name) / "run"
        self.config = Path(self.tmp.name) / "cfg"
        self.calib = Path(self.tmp.name) / "calib"
        self.runtime.mkdir()
        self.config.mkdir()
        self.calib.mkdir()
        self.uplink = FakeUplink("127.0.0.1", "wlan1")
        self.firewall = FakeFirewall()
        self.status = lambda: {"version": "0.11.3-dev", "uplink": self.uplink.snapshot(),
                               "debug": self.api.snapshot()}
        self.api = DebugApi(self.runtime, self.config, self.uplink, self.status,
                            log_provider=lambda lines: ["log"],
                            firewall=self.firewall, calib_dir=str(self.calib))
        self._make_calib()

    def _make_calib(self):
        e1 = self.calib / "20270101-010000-full-lane_eta"
        e1.mkdir()
        (e1 / "calib.json").write_text(json.dumps({"version": 2, "trigger": "lane_eta"}), encoding="utf-8")
        (e1 / "lane-laneFullCard.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"A" * 20)
        (e1 / "eta-F-full.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"B" * 20)
        (e1 / "notes.txt").write_bytes(b"not allowed")
        (e1 / "subdir").mkdir()
        e2 = self.calib / "20270101-020000-full-eta"
        e2.mkdir()
        (e2 / "calib.json").write_text(json.dumps({"version": 2, "trigger": "eta"}), encoding="utf-8")
        (e2 / "eta-F-split.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"C" * 30)
        os.utime(str(e1), (1700000000, 1700000000))
        os.utime(str(e2), (1700000100, 1700000100))
        self.e1 = e1
        self.e2 = e2

    def tearDown(self):
        self.api.close()
        self.tmp.cleanup()

    def _get(self, port, path):
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=4) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            body = exc.read()
            exc.close()
            return exc.code, body, dict(exc.headers)

    def _get_json(self, port, path):
        code, body, headers = self._get(port, path)
        try:
            return code, json.loads(body.decode("utf-8")), headers
        except Exception:
            return code, None, headers

    def test_calib_list_download_and_debug_summary(self):
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        code, doc, headers = self._get_json(port, "/api/calib")
        self.assertEqual(code, 200)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["dir"], str(self.calib))
        self.assertTrue(doc["present"])
        names = [e["name"] for e in doc["entries"]]
        self.assertEqual(names, [self.e2.name, self.e1.name], "newest entry first")
        e1 = [e for e in doc["entries"] if e["name"] == self.e1.name][0]
        self.assertEqual(e1["mtimeMs"], 1700000000000)
        files = {f["name"]: f for f in e1["files"]}
        self.assertEqual(set(files), {"calib.json", "eta-F-full.png", "lane-laneFullCard.png"})
        self.assertEqual(files["calib.json"]["kind"], "json")
        self.assertEqual(files["lane-laneFullCard.png"]["kind"], "png")
        self.assertEqual(files["calib.json"]["size"], (self.e1 / "calib.json").stat().st_size)
        self.assertGreater(e1["size"], 0)
        # download allowed JSON/PNG with no-store and correct content types
        code, body, headers = self._get(port, "/api/calib/" + self.e1.name + "/calib.json")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["trigger"], "lane_eta")
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        self.assertIn("application/json", headers.get("Content-Type", ""))
        code, body, headers = self._get(port, "/api/calib/" + self.e1.name + "/lane-laneFullCard.png")
        self.assertEqual(code, 200)
        self.assertEqual(body, (self.e1 / "lane-laneFullCard.png").read_bytes())
        self.assertIn("image/png", headers.get("Content-Type", ""))
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        # /api/debug includes a calib summary (dir + file names/sizes)
        code, dbg, _ = self._get_json(port, "/api/debug")
        self.assertEqual(code, 200)
        self.assertIn("calib", dbg)
        self.assertEqual(dbg["calib"]["dir"], str(self.calib))
        self.assertTrue(dbg["calib"]["present"])
        entry = dbg["calib"]["entries"][0]
        self.assertEqual(entry["name"], self.e2.name)
        self.assertTrue(all("name" in f and "size" in f for f in entry["files"]))
        # debug page has the calib section with download links
        code, body, _ = self._get(port, "/")
        html = body.decode("utf-8")
        self.assertIn("标定材料", html)
        self.assertIn("隐私", html)
        self.assertIn("/api/calib", html)
        self.assertIn("/api/bundle?calib=1", html)
        # missing calib dir -> empty list + present false
        empty_api = DebugApi(self.runtime, self.config, self.uplink, self.status,
                             log_provider=lambda lines: [], firewall=self.firewall,
                             calib_dir=str(Path(self.tmp.name) / "no-calib"))
        self.empty_port = None
        try:
            empty_api.port = 0
            if empty_api.enable(True)["ok"]:
                code, doc2, _ = self._get_json(empty_api.snapshot()["port"], "/api/calib")
                self.assertEqual(code, 200)
                self.assertEqual(doc2["entries"], [])
                self.assertFalse(doc2["present"])
        finally:
            empty_api.close()

    def test_calib_path_traversal_and_whitelist(self):
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        # non-whitelisted file, extension trick, extra path segments
        for path in (
            "/api/calib/%s/notes.txt" % self.e1.name,
            "/api/calib/%s/subdir" % self.e1.name,
            "/api/calib/%s/calib.json/extra" % self.e1.name,
            "/api/calib/%s" % self.e1.name,
        ):
            code, _body, _ = self._get(port, path)
            self.assertIn(code, (400, 403, 404), path)
        code, _body, _ = self._get(port, "/api/calib/%s/notes.txt" % self.e1.name)
        self.assertEqual(code, 403)
        # traversal in entry / file names (percent-encoded so the client does not normalize)
        traversal = [
            "/api/calib/..%2F..%2Fconfig/calib.json",
            "/api/calib/%2e%2e/calib.json",
            "/api/calib/" + self.e1.name + "/..%2F..%2Fcfg%2Fconfig.json",
            "/api/calib/" + self.e1.name + "/..%2Fcalib.json",
            "/api/calib/" + self.e1.name + "/%2e%2e%2Fcalib.json",
            "/api/calib/" + self.e1.name + "/%2Fetc%2Fpasswd.png",
        ]
        for path in traversal:
            code, body, _ = self._get(port, path)
            self.assertIn(code, (400, 403, 404), path + " -> " + str(code))
            self.assertNotIn(b"root:", body)
        # a secret file outside the calib dir can never be reached
        secret = Path(self.tmp.name) / "secret.png"
        secret.write_bytes(b"SECRET")
        self.assertIsNone(self.api.resolve_calib_file("..", "secret.png"))
        self.assertIsNone(self.api.resolve_calib_file(self.e1.name, "..\\secret.png"))
        self.assertIsNone(self.api.resolve_calib_file(self.e1.name, "../secret.png"))
        # missing allowed file -> 404
        code, _, _ = self._get(port, "/api/calib/%s/missing.png" % self.e1.name)
        self.assertEqual(code, 404)
        code, _, _ = self._get(port, "/api/calib/nope/calib.json")
        self.assertEqual(code, 404)
        # symlink inside calib dir must be rejected (skip if symlink creation is unavailable)
        link = self.e1 / "evil.png"
        try:
            os.symlink(str(secret), str(link))
        except (OSError, NotImplementedError, AttributeError):
            link = None
        if link is not None and link.is_symlink():
            self.assertIsNone(self.api.resolve_calib_file(self.e1.name, "evil.png"))
            code, body, _ = self._get(port, "/api/calib/%s/evil.png" % self.e1.name)
            self.assertEqual(code, 404)
            self.assertNotIn(b"SECRET", body)
            link.unlink()
        # >2MB file is rejected from listing and download
        big = self.e1 / "big.png"
        big.write_bytes(b"\x89PNG" + b"x" * (2 * 1024 * 1024 + 10))
        self.assertIsNone(self.api.resolve_calib_file(self.e1.name, "big.png"))
        code, _, _ = self._get(port, "/api/calib/%s/big.png" % self.e1.name)
        self.assertEqual(code, 404)
        code, doc, _ = self._get_json(port, "/api/calib")
        e1_files = [f["name"] for e in doc["entries"] if e["name"] == self.e1.name for f in e["files"]]
        self.assertNotIn("big.png", e1_files)
        # only GET/HEAD allowed (read-only API)
        req = urllib.request.Request("http://127.0.0.1:%d/api/calib" % port, data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=3)
        self.assertEqual(ctx.exception.code, 405)
        ctx.exception.close()

    def test_bundle_default_excludes_calib_and_explicit_opt_in(self):
        import io
        import tarfile
        # default bundle (direct call and HTTP without query) has no calib/
        data, filename = self.api.make_bundle()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            names = tar.getnames()
            readme = tar.extractfile("README.txt").read().decode("utf-8")
        self.assertFalse(any(n.startswith("calib/") for n in names))
        self.assertNotIn("隐私警告", readme)
        self.assertIn("默认不含", readme)
        self.api.port = 0
        self.assertTrue(self.api.enable(True)["ok"])
        port = self.api.snapshot()["port"]
        code, body, headers = self._get(port, "/api/bundle")
        self.assertEqual(code, 200)
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            self.assertFalse(any(n.startswith("calib/") for n in tar.getnames()))
        # explicit ?calib=1 includes the newest calib dir under calib/ with README warning at top
        code, body, headers = self._get(port, "/api/bundle?calib=1")
        self.assertEqual(code, 200)
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            names = tar.getnames()
            calib_names = sorted(n for n in names if n.startswith("calib/"))
            self.assertEqual(calib_names, ["calib/calib.json", "calib/eta-F-split.png"])
            self.assertIn("calib/eta-F-split.png", names)
            self.assertNotIn("calib/lane-laneFullCard.png", names, "only newest dump is bundled")
            self.assertEqual(tar.extractfile("calib/calib.json").read(),
                             (self.e2 / "calib.json").read_bytes())
            readme = tar.extractfile("README.txt").read().decode("utf-8")
        self.assertTrue(readme.startswith("隐私警告"), "privacy warning at the top of README")
        self.assertIn("calib/", readme.split("\n")[0] + readme.split("\n")[1])
        # explicit entry selector ?calib=<name> packages that entry
        code, body, _ = self._get(port, "/api/bundle?calib=" + self.e1.name)
        self.assertEqual(code, 200)
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            calib_names = sorted(n for n in tar.getnames() if n.startswith("calib/"))
        self.assertEqual(calib_names, ["calib/calib.json", "calib/eta-F-full.png", "calib/lane-laneFullCard.png"])
        # unknown calib selector -> 404 JSON, no bundle
        code, doc, _ = self._get_json(port, "/api/bundle?calib=does-not-exist")
        self.assertEqual(code, 404)
        self.assertFalse(doc["ok"])
        # direct make_bundle(calib=...) also works
        data2, _ = self.api.make_bundle(calib="1")
        with tarfile.open(fileobj=io.BytesIO(data2), mode="r:gz") as tar:
            self.assertIn("calib/calib.json", tar.getnames())
        # notes.txt / big files are never bundled even with calib=1
        self.assertFalse(any(n.endswith("notes.txt") for n in names))


if __name__ == "__main__":
    unittest.main()
