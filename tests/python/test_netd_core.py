import ipaddress
import json
import socket
import struct
import sys
import tempfile
import unittest
from unittest import mock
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


class DiagSchedulerTests(unittest.TestCase):
    def test_default_diag_and_heartbeat_schedules(self):
        from netd import netd as netd_mod
        self.assertEqual(netd_mod.DIAG_INTERVAL_DEFAULT, 300)
        self.assertEqual(netd_mod.DIAG_DELAY_DEFAULT, 60)
        self.assertEqual(netd_mod.HEARTBEAT_INTERVAL_DEFAULT, 300)
        self.assertEqual(netd_mod.diag_schedule(),
                         {"enabled": True, "firstDelay": 60, "interval": 300})
        self.assertEqual(netd_mod.diag_schedule(120, 0),
                         {"enabled": True, "firstDelay": 0, "interval": 120})
        self.assertEqual(netd_mod.diag_schedule(300, -5),
                         {"enabled": True, "firstDelay": 0, "interval": 300})
        self.assertFalse(netd_mod.diag_schedule(0, 60)["enabled"])
        self.assertFalse(netd_mod.diag_schedule(-1, 60)["enabled"])
        self.assertEqual(netd_mod.heartbeat_schedule(), {"enabled": True, "interval": 300})
        self.assertFalse(netd_mod.heartbeat_schedule(0)["enabled"])

    def test_autocollect_loop_delays_first_run_then_uses_interval(self):
        import threading
        from netd import netd as netd_mod
        collects = []
        waits = []
        stop = threading.Event()

        def wait(seconds):
            waits.append(seconds)
            return len(waits) >= 3

        netd_mod.autocollect_loop(stop, interval=300, delay=60,
                                  collect=lambda: collects.append(1), wait=wait)
        self.assertEqual(collects, [1, 1])
        self.assertEqual(waits, [60, 300, 300])
        # delay=0 collects immediately, then every interval
        collects.clear()
        waits.clear()
        netd_mod.autocollect_loop(stop, interval=180, delay=0,
                                  collect=lambda: collects.append(1), wait=wait)
        self.assertEqual(collects, [1, 1, 1])
        self.assertEqual(waits, [180, 180, 180])
        # interval 0 disables collection entirely
        collects.clear()
        waits.clear()
        netd_mod.autocollect_loop(stop, interval=0, delay=60,
                                  collect=lambda: collects.append(1), wait=wait)
        self.assertEqual(collects, [])
        self.assertEqual(waits, [])

    def test_autocollect_uses_light_collect_bundle(self):
        import threading
        from netd import netd as netd_mod
        calls = []

        def fake_collect_bundle(**kwargs):
            calls.append(kwargs)

        waits = []
        stop = threading.Event()

        def wait(seconds):
            waits.append(seconds)
            return len(waits) >= 2

        with mock.patch("diag.collect_diag.collect_bundle", side_effect=fake_collect_bundle):
            netd_mod.autocollect_loop(stop, interval=300, delay=60, wait=wait)
        self.assertEqual(waits, [60, 300])
        self.assertEqual(calls, [{"quiet": True, "light": True}])

    def test_autocollect_logs_collection_failure(self):
        import threading
        from netd import netd as netd_mod
        logs = []
        waits = []
        stop = threading.Event()

        def wait(seconds):
            waits.append(seconds)
            return len(waits) >= 2

        def boom():
            raise RuntimeError("diag boom")

        netd_mod.autocollect_loop(stop, interval=300, delay=0, collect=boom, wait=wait,
                                  logger=lambda msg: logs.append(msg))
        self.assertTrue(any("diagnostics collection failed" in line and "diag boom" in line
                            for line in logs))

    def test_autocollect_readonly_fs_backoff_and_single_log(self):
        import errno
        import threading
        from netd import netd as netd_mod
        from diag import collect_diag
        self.assertTrue(collect_diag.is_readonly_fs_error(OSError(errno.EROFS, "Read-only file system")))
        self.assertTrue(collect_diag.is_readonly_fs_error(OSError(errno.EACCES, "Permission denied")))
        self.assertFalse(collect_diag.is_readonly_fs_error(OSError(errno.ENOENT, "missing")))
        self.assertFalse(collect_diag.is_readonly_fs_error(RuntimeError("x")))
        logs = []
        waits = []
        stop = threading.Event()

        def wait(seconds):
            waits.append(seconds)
            return len(waits) >= 6

        def readonly_collect():
            raise OSError(errno.EROFS, "Read-only file system")

        netd_mod.autocollect_loop(stop, interval=300, delay=0, collect=readonly_collect,
                                  wait=wait, logger=lambda msg: logs.append(msg))
        # exponential backoff 300 -> 600 -> 1200 -> 2400 -> 3600 (capped)
        self.assertEqual(waits, [300, 600, 1200, 2400, 3600, 3600])
        self.assertEqual(len(logs), 1, "read-only failure is logged once, not every cycle")
        self.assertIn("diagnostics collection skipped", logs[0])
        self.assertIn("read-only", logs[0])
        self.assertFalse(any("collection failed" in line for line in logs))
        # capped at backoff_max and reset to interval after a success
        waits.clear()
        logs.clear()
        states = [OSError(errno.EROFS, "ro")] * 2 + [None, None, None]

        def flaky_collect():
            item = states.pop(0) if states else None
            if item is not None:
                raise item

        def wait5(seconds):
            waits.append(seconds)
            return len(waits) >= 5

        netd_mod.autocollect_loop(stop, interval=300, delay=0, collect=flaky_collect,
                                  wait=wait5, logger=lambda msg: logs.append(msg))
        self.assertEqual(waits, [300, 600, 300, 300, 300],
                         "backoff resets to the normal interval after success")
        self.assertEqual(len(logs), 1, "still logged only once for the failure burst")
        # a very long failure run plateaus at 3600 s
        waits.clear()
        logs.clear()

        def wait_many(seconds):
            waits.append(seconds)
            return len(waits) >= 10

        netd_mod.autocollect_loop(stop, interval=300, delay=0, collect=readonly_collect,
                                  wait=wait_many, logger=lambda msg: logs.append(msg))
        self.assertEqual(waits, [300, 600, 1200, 2400, 3600, 3600, 3600, 3600, 3600, 3600])
        self.assertEqual(len(logs), 1)

    def test_heartbeat_loop_records_and_archives_on_boot_change(self):
        import threading
        from netd import netd as netd_mod
        from diag import boot_state
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "diagnostics" / "bootstate"
            boots_dir = Path(tmp) / "diagnostics" / "boots"
            logs = []
            waits = []

            def wait(seconds):
                waits.append(seconds)
                return len(waits) >= 3

            def record():
                return netd_mod.record_boot_heartbeat(
                    state_dir, boots_dir=boots_dir, now_ms=1_700_000_600_000,
                    kernel_tail_provider=lambda: "kernel tail\n",
                )

            stop = threading.Event()
            with mock.patch("diag.boot_state.boot_id", side_effect=["boot-a", "boot-a", "boot-b"]), \
                    mock.patch("diag.boot_state.uptime_seconds", return_value=42.0), \
                    mock.patch("diag.boot_state.read_loadavg", return_value={"one": 0.1, "five": 0.2, "fifteen": 0.3}), \
                    mock.patch("diag.boot_state.read_mem", return_value={"memFreeKb": 1, "memAvailableKb": 2, "swapFreeKb": 3, "swapTotalKb": 4}), \
                    mock.patch("diag.boot_state.read_oom_kill", return_value=0), \
                    mock.patch("diag.boot_state.read_thermal_max", return_value=45.0):
                netd_mod.heartbeat_loop(stop, interval=60, record=record, wait=wait,
                                        logger=lambda msg: logs.append(msg), immediate=True)
            self.assertEqual(waits, [60, 60, 60])
            current = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["bootId"], "boot-b")
            self.assertEqual(current["uptimeSeconds"], 42.0)
            self.assertEqual(current["bootTimeEpoch"], 1_700_000_600.0 - 42.0)
            self.assertTrue((boots_dir / "boot-a" / "state.json").is_file())
            self.assertTrue((boots_dir / "boot-a" / "kernel-tail.txt").is_file())
            self.assertTrue(any("boot change detected previous=boot-a" in line for line in logs))

    def test_start_heartbeat_bootstraps_synchronously_and_respects_interval(self):
        from netd import netd as netd_mod
        records = []

        def record():
            records.append("beat")
            return {"bootChanged": False}

        stop = netd_mod.start_heartbeat(60, record=record, wait=lambda seconds: True,
                                        logger=None, bootstrap=True)
        self.assertTrue(hasattr(stop, "set") and hasattr(stop, "is_set"))
        self.assertEqual(len(records), 1, "bootstrap heartbeat runs before the thread waits")
        stop.set()
        # interval 0 disables the heartbeat completely (no bootstrap, no thread)
        records.clear()
        netd_mod.start_heartbeat(0, record=record, wait=lambda seconds: True, bootstrap=True)
        self.assertEqual(records, [])
        # bootstrap=False skips the synchronous first beat
        records.clear()
        stop2 = netd_mod.start_heartbeat(60, record=record, wait=lambda seconds: True,
                                         bootstrap=False)
        self.assertEqual(records, [])
        stop2.set()

    def test_record_boot_heartbeat_wrapper(self):
        from netd import netd as netd_mod
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            with mock.patch("diag.boot_state.boot_id", return_value="boot-x"), \
                    mock.patch("diag.boot_state.uptime_seconds", return_value=12.0), \
                    mock.patch("diag.boot_state.read_loadavg", return_value={"one": 0.1, "five": 0.2, "fifteen": 0.3}), \
                    mock.patch("diag.boot_state.read_mem", return_value={"memFreeKb": 1, "memAvailableKb": 2, "swapFreeKb": 3, "swapTotalKb": 4}), \
                    mock.patch("diag.boot_state.read_oom_kill", return_value=1), \
                    mock.patch("diag.boot_state.read_thermal_max", return_value=None):
                result = netd_mod.record_boot_heartbeat(
                    state_dir, now_ms=1_000_000, kernel_tail_provider=lambda: "tail\n")
            self.assertFalse(result["bootChanged"])
            doc = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["bootId"], "boot-x")
            self.assertEqual(doc["capturedAt"], 1_000_000)
            self.assertEqual(doc["uptimeSeconds"], 12.0)
            self.assertEqual(doc["bootTimeEpoch"], 1000.0 - 12.0)
            self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"), "tail\n")


if __name__ == "__main__":
    unittest.main()
