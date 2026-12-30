import copy
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from netd.config import DEFAULT_CONFIG  # noqa: E402
from transport.transportd import (  # noqa: E402
    MANUAL_SEARCH_MS,
    TransportDaemon,
    start_control_socket,
    stop_control_socket,
)


class FakeProcess:
    def __init__(self):
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class FakeNav:
    def observe(self, *args, **kwargs):
        pass


class ManualControlTests(unittest.TestCase):
    def make_daemon(self, tmp, clock):
        config = copy.deepcopy(DEFAULT_CONFIG)
        daemon = TransportDaemon(
            config, runtime_dir=Path(tmp), config_dir=Path(tmp),
            clock=lambda: clock[0], nav_client=FakeNav(),
            interfaces_reader=lambda: [], arp_reader=lambda: {},
        )
        daemon._write_status(state="idle", message="starting")
        return daemon

    def read_status(self, tmp):
        return json.loads((Path(tmp) / "transport.json").read_text(encoding="utf-8"))

    def test_manual_connect_searches_then_reports_no_phone(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = [1000000]
            daemon = self.make_daemon(tmp, clock)
            protocol = json.loads((Path(tmp) / "protocol.json").read_text(encoding="utf-8"))
            self.assertEqual(protocol["state"], "idle")
            self.assertEqual(protocol["services"], {})
            result = daemon.control_connect()
            self.assertTrue(result["ok"])
            self.assertFalse(daemon.manual_hold)
            self.assertEqual(daemon.manual_search_until, clock[0] + MANUAL_SEARCH_MS)
            status = self.read_status(tmp)
            self.assertEqual(status["state"], "searching")
            self.assertTrue(status["manualSearching"])
            self.assertEqual(status["lastAction"], "connect_requested")

            clock[0] += MANUAL_SEARCH_MS + 1
            daemon._apply_manual_control(clock[0])
            status = self.read_status(tmp)
            self.assertEqual(status["state"], "idle")
            self.assertFalse(status["manualSearching"])
            self.assertEqual(status["lastAction"], "no_phone")
            self.assertEqual(status["lastError"], "NO_PHONE_FOUND")
            self.assertEqual(daemon.manual_search_until, 0)

    def test_disconnect_cancels_search_and_pauses_auto_connect(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = [2000000]
            daemon = self.make_daemon(tmp, clock)
            daemon.control_connect()
            self.assertGreater(daemon.manual_search_until, 0)
            res = daemon.control_disconnect()
            self.assertTrue(res["ok"])
            daemon._apply_manual_control(clock[0])
            status = self.read_status(tmp)
            self.assertEqual(status["state"], "idle")
            self.assertEqual(status["message"], "disconnected by user")
            self.assertTrue(status["manualHold"])
            self.assertFalse(status["manualSearching"])
            self.assertEqual(status["lastAction"], "disconnected")
            self.assertEqual(daemon.manual_search_until, 0)

            # A new manual connect clears the hold again.
            daemon.control_connect()
            self.assertFalse(daemon.manual_hold)
            self.assertGreater(daemon.manual_search_until, 0)

    def test_disconnect_terminates_active_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = [3000000]
            daemon = self.make_daemon(tmp, clock)
            proc = FakeProcess()
            daemon.active = {
                "session": "s1", "source": "discovery", "transport": "",
                "interface": "wlan0", "local": "10.0.0.2", "peer": "10.0.0.3",
                "startedAt": clock[0], "process": proc, "guard": None, "capture": None,
                "captureBytes": 0, "videoFrames": 2, "videoBytes": 100, "controlFrames": 1,
                "bridge": {}, "bridgeUpdates": 0, "phoneName": "Phone", "bluetoothAddress": "",
                "message": "running", "ended": False,
            }
            result = daemon.control_disconnect()
            self.assertTrue(result["ok"])
            daemon._apply_manual_control(clock[0])
            self.assertTrue(proc.terminated)
            self.assertTrue(daemon.manual_hold)
            self.assertEqual(daemon.last_action, "disconnected")
            # While the worker exit is being processed manualHold stays on.
            status = daemon._write_status(state="idle", message="session ended")
            self.assertTrue(status["manualHold"])
            self.assertFalse(status["manualSearching"])

    def test_control_socket_connects_and_disconnects(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            clock = [4000000]
            daemon = self.make_daemon(tmp, clock)
            path = Path(tmp) / "transport.sock"
            server = start_control_socket(daemon, path)
            try:
                def call(payload):
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.settimeout(3)
                        client.connect(str(path))
                        client.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                        data = b""
                        while b"\n" not in data:
                            chunk = client.recv(4096)
                            if not chunk:
                                break
                            data += chunk
                    return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))

                self.assertTrue(call({"cmd": "connect"})["ok"])
                self.assertFalse(daemon.manual_hold)
                self.assertGreater(daemon.manual_search_until, 0)
                self.assertTrue(call({"cmd": "status"})["manualSearching"])
                self.assertTrue(call({"cmd": "disconnect"})["ok"])
                daemon._apply_manual_control(clock[0])
                self.assertTrue(daemon.manual_hold)
                self.assertTrue(call({"cmd": "status"})["manualHold"])
                self.assertFalse(call({"cmd": "nope"})["ok"])
            finally:
                stop_control_socket(server, path)


if __name__ == "__main__":
    unittest.main()
