import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / "packages" / "receiver-tool" / "payload"
sys.path.insert(0, str(PAYLOAD))

from netd.config import ConfigError, validate_config  # noqa: E402
from transport.direct_handoff import DirectError, DirectHandoff, resolve_control_interface  # noqa: E402
from transport.transportd import (  # noqa: E402
    DIRECT_RETRY_MS,
    DIRECT_WAITING_RETRY_MS,
    TransportDaemon,
    parse_ip_addr_output,
)

PHONE = "AA:BB:CC:DD:EE:FF"


def write_fake_direct(payload_root, peer_json=None, select_output=None, select_exit=0):
    directory = Path(payload_root) / "direct"
    directory.mkdir(parents=True, exist_ok=True)
    select_output = select_output or json.dumps({"phone": PHONE, "adapterWoke": True})
    (directory / "p18_bluetooth.py").write_text(
        "import json, sys\n"
        "print(" + repr(select_output) + ")\n"
        "raise SystemExit(" + str(select_exit) + ")\n",
        encoding="utf-8",
    )
    peer_json = peer_json or json.dumps({
        "address": "192.168.49.2",
        "interface": "p2p-wlan0-0",
    })
    (directory / "carlife_direct.py").write_text(
        "import sys\n"
        "print('fake direct helper diagnostic', file=sys.stderr)\n"
        "print(" + repr(peer_json) + ", flush=True)\n"
        "if '--hold-for-session' in sys.argv:\n"
        "    sys.stdin.read()\n",
        encoding="utf-8",
    )


class FakeHandoff:
    def __init__(self, peer=None, phone=PHONE, select_error=None, start_error=None):
        self.peer = peer
        self.phone = phone
        self.select_error = select_error
        self.start_error = start_error
        self.select_args = None
        self.start_args = None
        self.released = 0

    def select_phone(self, preferred=None, wake_adapter=False):
        self.select_args = (preferred, wake_adapter)
        if self.select_error is not None:
            raise self.select_error
        return self.phone, False

    def start(self, phone, control_interface, frequency, require_factory_bridge,
              name="", p2p_peer=None, timeout=85):
        self.start_args = (phone, control_interface, frequency, require_factory_bridge,
                           name, p2p_peer, timeout)
        if self.start_error is not None:
            raise self.start_error
        return self.peer

    def release(self):
        self.released += 1


class DirectConfigTests(unittest.TestCase):
    def test_direct_defaults_and_validation(self):
        config = validate_config({})
        self.assertEqual(config["direct"]["phone"], "")
        self.assertIs(config["direct"]["requireFactoryBridge"], True)
        self.assertEqual(config["direct"]["frequency"], 0)
        self.assertEqual(config["direct"]["controlInterface"], "auto")
        for bad in (
            {"direct": {"phone": "not-a-mac"}},
            {"direct": {"phone": "AA:BB:CC:DD:EE"}},
            {"direct": {"requireFactoryBridge": "yes"}},
            {"direct": {"frequency": 2}},
            {"direct": {"frequency": True}},
        ):
            with self.assertRaises(ConfigError):
                validate_config(bad)

    def test_resolve_control_interface(self):
        self.assertEqual(resolve_control_interface("wlan1"), "wlan1")
        self.assertRegex(resolve_control_interface("auto"), r"^(?:wlan[0-9]+)$")


class DirectHandoffTests(unittest.TestCase):
    def test_select_start_and_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_fake_direct(tmp)
            logs = []
            handoff = DirectHandoff(tmp, logger=logs.append)
            phone, woke = handoff.select_phone(None, wake_adapter=True)
            self.assertEqual(phone, PHONE)
            self.assertTrue(woke)
            peer = handoff.start(PHONE, "wlan0", 0, True, timeout=10)
            self.assertEqual(peer, {"address": "192.168.49.2", "interface": "p2p-wlan0-0"})
            self.assertEqual(handoff.poll(), None)
            handoff.release()
            self.assertIsNone(handoff.process)
            self.assertTrue(any("fake direct helper diagnostic" in line for line in logs))

    def test_invalid_peer_response_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_fake_direct(tmp, peer_json=json.dumps({
                "address": "not-an-ip",
                "interface": "p2p-wlan0-0",
            }))
            handoff = DirectHandoff(tmp)
            with self.assertRaises(DirectError):
                handoff.start(PHONE, "wlan0", 0, False, timeout=10)
            self.assertIsNone(handoff.process)

    def test_bluetooth_selection_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_fake_direct(tmp, select_output="CARLIFE_MULTIPLE_PAIRED_PHONES", select_exit=1)
            handoff = DirectHandoff(tmp)
            with self.assertRaises(DirectError):
                handoff.select_phone(None)


class DirectWorkerTests(unittest.TestCase):
    def make_daemon(self, tmp, handoff, mode="direct", require_factory=True, interfaces=None, now=None):
        config = validate_config({
            "mode": mode,
            "direct": {
                "enabled": True,
                "requireFactoryBridge": require_factory,
            },
        })
        clock = now if now is not None else [100000]
        interfaces = interfaces or parse_ip_addr_output(
            "3: wlan_bridge    inet 172.16.222.97/27 brd 172.16.222.127 scope global wlan_bridge\n"
            "11: wlan0    inet 10.228.13.249/24 brd 10.228.13.255 scope global wlan0\n"
            "12: p2p-wlan0-0    inet 192.168.49.1/24 brd 192.168.49.255 scope global p2p-wlan0-0\n"
        )
        daemon = TransportDaemon(
            config,
            runtime_dir=Path(tmp) / "run",
            config_dir=Path(tmp) / "config",
            clock=lambda: clock[0],
            nav_client=type("Nav", (), {"observe": lambda self, *args: None})(),
            interfaces_reader=lambda: interfaces,
            arp_reader=lambda: {},
            direct_handoff_factory=lambda root, logger=None: handoff,
        )
        daemon.direct_attempt = 1
        return daemon, clock

    def test_factory_bridge_peer_becomes_pending_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = FakeHandoff({
                "address": "172.16.222.100",
                "interface": "wlan_bridge",
                "transport": "factory-p2p-bridge",
            })
            daemon, _clock = self.make_daemon(tmp, handoff)
            daemon._direct_worker(1)
            candidate = daemon.pending_direct
            self.assertIsNotNone(candidate)
            self.assertEqual(candidate["source"], "direct")
            self.assertEqual(candidate["interface"], "wlan_bridge")
            self.assertEqual(candidate["local"], "172.16.222.97")
            self.assertEqual(candidate["peer"], "172.16.222.100")
            self.assertEqual(candidate["transport"], "factory-p2p-bridge")
            self.assertEqual(candidate["bluetoothAddress"], PHONE)
            self.assertIs(candidate["handoff"], handoff)
            self.assertEqual(handoff.start_args, (PHONE, "wlan0", 0, True, "", None, 85))
            self.assertEqual(daemon.direct_state["state"], "peer_ready")
            self.assertEqual(daemon.direct_state["phone"], PHONE)
            status = json.loads((daemon.runtime_dir / "transport.json").read_text(encoding="utf-8"))
            self.assertEqual(status["direct"]["state"], "peer_ready")
            self.assertIn("source", status)
            self.assertIn("transport", status)
            self.assertEqual(handoff.released, 0)
            daemon._cancel_direct("test")
            self.assertEqual(handoff.released, 1)
            self.assertIsNone(daemon.pending_direct)
            self.assertEqual(daemon.direct_state["state"], "idle")

    def test_owned_p2p_group_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = FakeHandoff({
                "address": "192.168.49.2",
                "interface": "p2p-wlan0-0",
            })
            daemon, _clock = self.make_daemon(tmp, handoff, require_factory=False)
            daemon._direct_worker(1)
            candidate = daemon.pending_direct
            self.assertIsNotNone(candidate)
            self.assertEqual(candidate["interface"], "p2p-wlan0-0")
            self.assertEqual(candidate["local"], "192.168.49.1")
            self.assertEqual(candidate["transport"], "")
            self.assertEqual(handoff.start_args[3], False)

    def test_factory_requirement_and_interface_are_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = FakeHandoff({
                "address": "192.168.49.2",
                "interface": "p2p-wlan0-0",
            })
            daemon, clock = self.make_daemon(tmp, handoff, require_factory=True)
            daemon._direct_worker(1)
            self.assertIsNone(daemon.pending_direct)
            self.assertEqual(daemon.direct_state["state"], "error")
            self.assertEqual(daemon.direct_state["error"], "P2P_FACTORY_BRIDGE_NOT_USED")
            self.assertEqual(handoff.released, 1)
            self.assertEqual(daemon.direct_retry_at, clock[0] + DIRECT_RETRY_MS)

            handoff = FakeHandoff({
                "address": "192.168.49.2",
                "interface": "p2p-wlan0-0",
                "transport": "factory-p2p-bridge",
            })
            daemon, _clock = self.make_daemon(tmp, handoff)
            daemon._direct_worker(1)
            self.assertEqual(daemon.direct_state["error"], "P2P_INVALID_FACTORY_INTERFACE")
            self.assertEqual(handoff.released, 1)

    def test_waiting_without_paired_phone(self):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = FakeHandoff(phone=None)
            daemon, clock = self.make_daemon(tmp, handoff)
            daemon._direct_worker(1)
            self.assertIsNone(daemon.pending_direct)
            self.assertEqual(daemon.direct_state["state"], "waiting")
            self.assertEqual(daemon.direct_retry_at, clock[0] + DIRECT_WAITING_RETRY_MS)
            self.assertEqual(handoff.released, 1)

    def test_bluetooth_error_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = FakeHandoff(select_error=DirectError("BLUETOOTH_SELECT_FAILED"))
            daemon, _clock = self.make_daemon(tmp, handoff)
            daemon._direct_worker(1)
            self.assertEqual(daemon.direct_state["state"], "error")
            self.assertEqual(daemon.direct_state["error"], "BLUETOOTH_SELECT_FAILED")
            self.assertEqual(handoff.released, 1)

    def test_direct_session_starts_worker_and_releases_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = Path(tmp) / "fake_worker.py"
            worker.write_text(
                "import json\n"
                "print(json.dumps({'event': 'status', 'stage': 'starting'}), flush=True)\n"
                "print(json.dumps({'event': 'done', 'error': None}), flush=True)\n",
                encoding="utf-8",
            )
            handoff = FakeHandoff({
                "address": "172.16.222.100",
                "interface": "wlan_bridge",
                "transport": "factory-p2p-bridge",
            })
            daemon, _clock = self.make_daemon(tmp, handoff)
            daemon.worker_path = worker
            daemon._direct_worker(1)
            candidate = daemon._take_pending_direct()
            self.assertIsNotNone(candidate)
            self.assertTrue(daemon._start_session(candidate))
            status = {}
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    status = json.loads((daemon.runtime_dir / "transport.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    status = {}
                if daemon.active is None and status.get("message") == "session ended":
                    break
                time.sleep(0.05)
            self.assertIsNone(daemon.active)
            self.assertEqual(handoff.released, 1)
            self.assertEqual(status.get("message"), "session ended")
            self.assertEqual(status["state"], "idle")
            self.assertEqual(status["direct"]["state"], "idle")


class P2pProbeTests(unittest.TestCase):
    def test_probe_prints_json_without_changing_state(self):
        probe = PAYLOAD / "direct" / "p2p_probe.py"
        result = subprocess.run(
            [sys.executable, str(probe)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
            timeout=15,
        )
        data = json.loads(result.stdout)
        self.assertIn("wpaAvailable", data)
        self.assertIn("interfaces", data)
        self.assertIn("groups", data)
        self.assertIn("bridgePorts", data)
        self.assertIn("errors", data)


if __name__ == "__main__":
    unittest.main()
