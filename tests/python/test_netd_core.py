import ipaddress
import json
import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from netd.config import ConfigError, DEFAULT_CONFIG, load_config, save_config, validate_config  # noqa: E402
from netd.core import DaemonCore, DriverError  # noqa: E402
from netd.discovery import (  # noqa: E402
    DiscoveryTable,
    parse_broadcast_frame,
    validate_snapshot,
    write_snapshot,
)
from netd.firewall import (  # noqa: E402
    FirewallError,
    FirewallGuard,
    build_lease_transaction,
    parse_rule_handle,
)
from netd.state_machine import Session, StateError  # noqa: E402


def broadcast_frame(address="192.168.43.2", destination="192.168.43.255", payload=b"CarlifeHost", mac=b"\x02\x11\x22\x33\x44\x55"):
    eth = b"\xff" * 6 + mac + b"\x08\x00"
    total = 20 + 8 + len(payload)
    ip = bytes([0x45, 0, 0, total, 0, 0, 0, 0, 64, 17, 0, 0]) + socket.inet_aton(address) + socket.inet_aton(destination)
    udp = struct.pack(">HHHH", 7999, 7999, 8 + len(payload), 0) + payload
    return eth + ip + udp


class FakeRunner:
    def __init__(self, handle="42", fail_install=False):
        self.handle = handle
        self.fail_install = fail_install
        self.calls = []

    def run(self, args, stdin=None, timeout=5):
        self.calls.append((list(args), stdin))
        if args == ["nft", "-f", "-"]:
            if self.fail_install:
                return 1, "", "nft failed"
            return 0, "", ""
        if args[:4] == ["nft", "-a", "list", "chain"]:
            line = 'oifname "wlan_bridge" meta skuid 61010 comment "carwith_0123456789ab" # handle %s\n' % self.handle
            return 0, line, ""
        if args[:2] == ["nft", "delete"]:
            return 0, "", ""
        return 1, "", "unexpected"


class ConfigAndStateTests(unittest.TestCase):
    def test_config_defaults_and_validation(self):
        self.assertEqual(load_config("/nonexistent/carwith/config.json"), DEFAULT_CONFIG)
        config = validate_config({"mode": "direct", "direct": {"enabled": False}})
        self.assertEqual(config["mode"], "direct")
        self.assertFalse(config["direct"]["enabled"])
        self.assertTrue(config["debug"]["capture"] is False)
        with self.assertRaises(ConfigError):
            validate_config({"mode": "bad"})
        with self.assertRaises(ConfigError):
            validate_config({"unknown": 1})
        with self.assertRaises(ConfigError):
            validate_config({"direct": {"controlInterface": "eth0"}})

    def test_display_settings_accepted_by_config(self):
        defaults = {"media": True, "panel": True, "xviewY": 22, "hud": False, "hudProfile": "auto",
                    "hudShowLanes": True, "hudGoalHint": True, "etaOnCluster": False,
                    "etaShowEstimate": False, "etaClusterY": 668}
        config = validate_config({"display": {"media": False, "panel": False, "xviewY": 60}})
        self.assertEqual(config["display"], dict(defaults, media=False, panel=False, xviewY=60))
        self.assertEqual(validate_config({})["display"], defaults)
        full = validate_config({"display": {
            "hud": True, "hudProfile": "half", "hudShowLanes": False, "hudGoalHint": False,
            "etaOnCluster": True, "etaShowEstimate": True, "etaClusterY": 690,
        }})
        self.assertEqual(full["display"], dict(defaults, hud=True, hudProfile="half", hudShowLanes=False,
                                               hudGoalHint=False, etaOnCluster=True, etaShowEstimate=True,
                                               etaClusterY=690))
        self.assertEqual(validate_config({"display": {"hudProfile": "full"}})["display"]["hudProfile"], "full")
        self.assertEqual(validate_config({"display": {"etaClusterY": 600}})["display"]["etaClusterY"], 600)
        # Legacy configs with separate top/bc switches are normalized to panel.
        legacy = validate_config({"display": {"media": False, "top": True, "bc": False}})
        self.assertEqual(legacy["display"], dict(defaults, media=False, panel=False))
        legacy_on = validate_config({"display": {"media": True, "top": True, "bc": True}})
        self.assertEqual(legacy_on["display"], defaults)
        # v0.10.6 migration: the removed etaY key must not make the strict
        # merge fail, and an old bottom-slot xviewY=600 falls back to 22
        # instead of being clamped to 120. etaClusterY is the only valid ETA y.
        migrated = validate_config({"display": {"etaY": 22, "xviewY": 600}})
        self.assertEqual(migrated["display"], defaults)
        self.assertEqual(validate_config({"display": {"etaY": 60}})["display"], defaults)
        self.assertNotIn("etaY", validate_config({"display": {"etaY": 60}})["display"])
        for bad in (
            {"display": []},
            {"display": {"media": "yes"}},
            {"display": {"panel": 1}},
            {"display": {"panel": None}},
            {"display": {"unknown": True}},
            {"display": {"hud": "yes"}},
            {"display": {"hud": 1}},
            {"display": {"hudShowLanes": 0}},
            {"display": {"hudGoalHint": "true"}},
            {"display": {"etaOnCluster": 1}},
            {"display": {"etaShowEstimate": "yes"}},
            {"display": {"hudProfile": "auto2"}},
            {"display": {"hudProfile": 1}},
            {"display": {"etaClusterY": 599}},
            {"display": {"etaClusterY": 691}},
            {"display": {"etaClusterY": True}},
            {"display": {"etaClusterY": "668"}},
            {"display": {"etaClusterY": 668.0}},
        ):
            with self.assertRaises(ConfigError):
                validate_config(bad)
        # Out-of-range xview values are dropped by legacy normalization so a
        # carwith-netd upgrade never fails to start; they use the default 22.
        for fallback in (
            {"display": {"xviewY": 7}},
            {"display": {"xviewY": 121}},
            {"display": {"xviewY": True}},
            {"display": {"xviewY": "60"}},
            {"display": {"xviewY": 600}},
        ):
            self.assertEqual(validate_config(fallback)["display"], defaults)

    def test_config_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            saved = save_config(path, {"mode": "phone_hotspot", "debug": {"capture": True}})
            self.assertEqual(load_config(path), saved)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["mode"], "phone_hotspot")

    def test_state_machine(self):
        session = Session("direct", session_id="0123456789ab", now_ms=100)
        session.transition("PRECHECK", now_ms=101)
        for state in ("BT_WAIT_PHONE", "BT_HANDSHAKE", "P2P_GROUP_CREATE", "DHCP_READY",
                      "PHONE_JOINED", "EGRESS_READY", "TCP_PROBE", "RUNNING"):
            session.transition(state, now_ms=102)
        self.assertEqual(session.state, "RUNNING")
        with self.assertRaises(StateError):
            session.transition("PRECHECK")
        session.fail("TEST_ERROR", "boom", now_ms=103)
        self.assertEqual(session.state, "CLEANUP")
        self.assertEqual(session.error, "TEST_ERROR")
        session.reset(now_ms=104)
        self.assertEqual(session.state, "IDLE")
        self.assertIsNone(session.error)


class FirewallTests(unittest.TestCase):
    def test_transaction_and_handle(self):
        text = build_lease_transaction(
            "wlan_bridge", "172.16.222.1", "172.16.222.2", 61010, "0123456789ab", timeout=45
        )
        self.assertIn('oifname "wlan_bridge" meta skuid 61010', text)
        self.assertIn("ip saddr 172.16.222.1 ip daddr @carwith_0123456789ab", text)
        self.assertIn("7240, 8240, 9240, 9241, 9242, 9340, 9440", text)
        self.assertIn('comment "carwith_0123456789ab"', text)
        self.assertEqual(parse_rule_handle('x comment "carwith_0123456789ab" # handle 77\n', "0123456789ab"), "77")
        for args in (
            ("eth0", "1.1.1.1", "1.1.1.2", 61010, "0123456789ab"),
            ("wlan_bridge", "bad", "1.1.1.2", 61010, "0123456789ab"),
            ("wlan_bridge", "1.1.1.1", "1.1.1.1", 61010, "0123456789ab"),
            ("wlan_bridge", "1.1.1.1", "1.1.1.2", 61010, "BAD"),
        ):
            with self.assertRaises(FirewallError):
                build_lease_transaction(*args)

    def test_guard_install_close_and_failure(self):
        runner = FakeRunner()
        guard = FirewallGuard(
            "wlan_bridge", "172.16.222.1", "172.16.222.2", 61010,
            session="0123456789ab", runner=runner
        )
        guard.install()
        self.assertTrue(guard.installed)
        self.assertTrue(guard.close())
        self.assertFalse(guard.installed)
        calls = [item[0] for item in runner.calls]
        self.assertEqual(calls[0], ["nft", "-f", "-"])
        self.assertIn(["nft", "delete", "rule", "ip", "filter", "output", "handle", "42"], calls)
        self.assertIn(["nft", "delete", "set", "ip", "filter", "carwith_0123456789ab"], calls)
        bad = FirewallGuard(
            "wlan_bridge", "172.16.222.1", "172.16.222.2", 61010,
            session="0123456789ab", runner=FakeRunner(fail_install=True)
        )
        with self.assertRaises(FirewallError):
            bad.install()
        self.assertFalse(bad.installed)


class DiscoveryTests(unittest.TestCase):
    def test_parse_broadcast_frame(self):
        subnet = ipaddress.IPv4Network("192.168.43.0/24")
        parsed = parse_broadcast_frame(broadcast_frame(), subnet)
        self.assertEqual(parsed["address"], "192.168.43.2")
        self.assertEqual(parsed["mac"], "02:11:22:33:44:55")
        self.assertIsNone(parse_broadcast_frame(broadcast_frame(destination="192.168.43.2"), subnet))
        self.assertIsNone(parse_broadcast_frame(broadcast_frame(payload=b"CarlifeFake"), subnet))
        self.assertIsNone(parse_broadcast_frame(broadcast_frame(address="10.0.0.2"), subnet))
        self.assertIsNone(parse_broadcast_frame(broadcast_frame(mac=b"\x01\x22\x33\x44\x55\x66"), subnet))

    def test_discovery_table_ttl_limit_and_snapshot(self):
        table = DiscoveryTable(ttl_ms=8500, max_devices=2)
        self.assertTrue(table.observe("wlan1", "192.168.43.2", "02:11:22:33:44:55", 1000))
        self.assertTrue(table.observe("wlan1", "192.168.43.3", "02:11:22:33:44:66", 1000))
        self.assertFalse(table.observe("wlan1", "192.168.43.4", "02:11:22:33:44:77", 1000))
        snapshot = table.snapshot("wlan1", 2000)
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual(snapshot["interface"], "wlan1")
        self.assertEqual([item["address"] for item in snapshot["devices"]], ["192.168.43.2", "192.168.43.3"])
        self.assertTrue(validate_snapshot(snapshot))
        self.assertEqual(table.snapshot("wlan1", 10000)["devices"], [])
        with self.assertRaises(Exception):
            table.observe("eth0", "192.168.43.2", "02:11:22:33:44:55", 1000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "phones-wlan1.json"
            write_snapshot(path, snapshot)
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded, snapshot)


class DaemonCoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = [1000]
        self.config = validate_config({"mode": "direct"})

    def test_status_and_null_driver(self):
        core = DaemonCore(self.config, clock=lambda: self.clock[0])
        response = core.handle({"id": 1, "cmd": "status"})
        self.assertEqual(response["id"], 1)
        self.assertTrue(response["ok"])
        self.assertEqual(response["status"]["state"], "IDLE")
        failed = core.handle({"id": 2, "cmd": "connect", "mode": "direct"})
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"], "NETWORK_DRIVER_NOT_IMPLEMENTED")
        self.assertEqual(core.handle({"cmd": "status"})["status"]["state"], "IDLE")
        self.assertEqual(core.handle({"cmd": "bogus"})["error"], "UNKNOWN_COMMAND")

    def test_connect_with_fake_driver_and_cancel(self):
        events = []
        clock = self.clock

        class FakeDriver:
            def start(self, session, request, emit):
                events.append(("start", session.session_id, request.get("mac")))
                emit(session, "TCP_PROBE", message="testing")
                emit(session, "RUNNING", local="192.168.49.1", peer="192.168.49.2")

            def cancel(self, session):
                events.append(("cancel", session.session_id))

        core = DaemonCore(self.config, driver=FakeDriver(), clock=lambda: clock[0])
        response = core.handle({"id": 3, "cmd": "connect", "mode": "direct", "mac": "02:11:22:33:44:55"})
        self.assertTrue(response["ok"])
        self.assertEqual(response["session"]["state"], "RUNNING")
        self.assertEqual(response["session"]["data"]["peer"], "192.168.49.2")
        self.assertEqual(core.handle({"cmd": "connect"})["error"], "SESSION_ACTIVE")
        cancelled = core.handle({"cmd": "cancel", "session": response["session"]["session"]})
        self.assertTrue(cancelled["ok"])
        self.assertEqual(events[-1][0], "cancel")
        self.assertEqual(core.status()["state"], "IDLE")

    def test_discover_returns_snapshots(self):
        core = DaemonCore(self.config, clock=lambda: self.clock[0])
        core.discovery.observe("wlan1", "192.168.43.2", "02:11:22:33:44:55", 1000)
        response = core.handle({"cmd": "discover", "interfaces": ["wlan1"]})
        self.assertTrue(response["ok"])
        self.assertEqual(len(response["snapshots"]), 1)
        self.assertEqual(response["snapshots"][0]["interface"], "wlan1")
        self.assertEqual(response["snapshots"][0]["devices"][0]["address"], "192.168.43.2")

    def test_status_file_written(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            core = DaemonCore(self.config, clock=lambda: self.clock[0], status_path=path)
            core.handle({"cmd": "status"})
            self.assertTrue(path.is_file())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["state"], "IDLE")
            self.assertEqual(data["mode"], "direct")


if __name__ == "__main__":
    unittest.main()
