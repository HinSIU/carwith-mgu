import copy
import ipaddress
import json
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from common.carlife_protocol import FrameDecoder, encode_frame  # noqa: E402
from netd.config import DEFAULT_CONFIG  # noqa: E402
from transport.carlife_session import CarLifeSession  # noqa: E402
from transport.transportd import (  # noqa: E402
    NavdClient,
    TransportDaemon,
    find_local_for_peer,
    parse_arp,
    parse_ip_addr_output,
    parse_raw_discovery_packet,
)


def nav_status(active):
    return bytes([8, 1, 18, 4, 8, 2, 16, active])


def turn(distance):
    return bytes([8, 2, 16, 4, 26, 4]) + b"Road" + bytes([32, 110, 40, distance])


class TransportHelperTests(unittest.TestCase):
    def test_parse_ip_addr_one_line_and_multiline(self):
        one_line = (
            "3: wlan_bridge    inet 172.16.222.97/27 brd 172.16.222.127 scope global wlan_bridge\n"
            "11: wlan0    inet 10.228.13.249/24 brd 10.228.13.255 scope global wlan0\n"
        )
        parsed = parse_ip_addr_output(one_line)
        self.assertEqual([item["interface"] for item in parsed], ["wlan_bridge", "wlan0"])
        self.assertEqual(parsed[1]["address"], "10.228.13.249")
        multi = "11: wlan0: <BROADCAST,MULTICAST,UP>\n    inet 10.228.13.249/24 brd 10.228.13.255 scope global wlan0\n"
        parsed = parse_ip_addr_output(multi)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["interface"], "wlan0")

    def test_parse_arp_and_find_local(self):
        arp = parse_arp(
            "IP address       HW type     Flags       HW address            Mask     Device\n"
            "10.228.13.191    0x1         0x2         d2:87:90:62:82:d9     *        wlan0\n"
            "172.16.222.100   0x1         0x0         00:00:00:00:00:00     *        wlan_bridge\n"
        )
        self.assertEqual(arp["10.228.13.191"]["mac"], "d2:87:90:62:82:d9")
        self.assertNotIn("172.16.222.100", arp)
        interfaces = parse_ip_addr_output(
            "3: wlan_bridge    inet 172.16.222.97/27 brd 172.16.222.127 scope global wlan_bridge\n"
            "11: wlan0    inet 10.228.13.249/24 brd 10.228.13.255 scope global wlan0\n"
            "12: p2p-wlan0-0    inet 192.168.49.1/24 brd 192.168.49.255 scope global p2p-wlan0-0\n"
        )
        resolved = find_local_for_peer(interfaces, "10.228.13.191")
        self.assertEqual(resolved["interface"], "wlan0")
        self.assertEqual(resolved["local"], "10.228.13.249")
        resolved = find_local_for_peer(interfaces, "172.16.222.100")
        self.assertEqual(resolved["interface"], "wlan_bridge")
        resolved = find_local_for_peer(interfaces, "192.168.49.2")
        self.assertEqual(resolved["interface"], "p2p-wlan0-0")
        self.assertEqual(resolved["local"], "192.168.49.1")

    def test_parse_raw_discovery_frame(self):
        interfaces = parse_ip_addr_output(
            "11: wlan0    inet 10.228.13.249/24 brd 10.228.13.255 scope global wlan0\n"
        )
        payload = b"CarlifeHost"
        eth = b"\xff" * 6 + bytes.fromhex("d287906282d9") + b"\x08\x00"
        total = 20 + 8 + len(payload)
        ip = bytes([0x45, 0, 0, total, 0, 0, 0, 0, 64, 17, 0, 0])
        ip += socket.inet_aton("10.228.13.191") + socket.inet_aton("10.228.13.255")
        udp = struct.pack(">HHHH", 7999, 7999, 8 + len(payload), 0) + payload
        parsed = parse_raw_discovery_packet(eth + ip + udp, "wlan0", interfaces)
        self.assertEqual(parsed["address"], "10.228.13.191")
        self.assertEqual(parsed["mac"], "d2:87:90:62:82:d9")
        self.assertIsNone(parse_raw_discovery_packet(eth + ip + udp, "eth0", interfaces))
        bad = eth[:-1] + b"\x01" + ip + udp
        self.assertIsNone(parse_raw_discovery_packet(bad, "wlan0", interfaces))


class TransportSessionTests(unittest.TestCase):
    def test_handshake_capture_and_nav_frames(self):
        listeners = []
        ports = []
        accepted = {}
        accept_condition = threading.Condition()

        def accept_one(index):
            listener = listeners[index]
            connection, _ = listener.accept()
            connection.settimeout(3.0)
            with accept_condition:
                accepted[index] = connection
                accept_condition.notify_all()

        for index in range(7):
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listeners.append(listener)
            ports.append(listener.getsockname()[1])
            threading.Thread(target=accept_one, args=(index,), daemon=True).start()

        events = []
        event_lock = threading.Lock()

        def emit(event):
            with event_lock:
                events.append(event)

        session = CarLifeSession(
            "127.0.0.1", "127.0.0.1", ports=ports, emit=emit,
            connect_timeout=2.0, heartbeat_interval=0.1,
        )
        runner = threading.Thread(target=session.run, daemon=True)
        runner.start()
        deadline = time.time() + 4.0
        with accept_condition:
            while len(accepted) < 7 and time.time() < deadline:
                accept_condition.wait(timeout=0.1)
        self.assertEqual(len(accepted), 7)

        control = accepted[0]
        control_decoder = FrameDecoder(0)

        def send_control(service, payload=b""):
            control.sendall(encode_frame(0, service, payload))

        def read_services(count):
            seen = []
            deadline = time.time() + 3.0
            while len(seen) < count and time.time() < deadline:
                during = control.recv(4096)
                self.assertTrue(during, "control connection closed")
                for frame in control_decoder.feed(during):
                    seen.append(frame.service)
            return seen

        try:
            self.assertIn(0x18001, read_services(1))
            send_control(0x10002, b"\x08\x01")
            self.assertIn(0x18027, read_services(1))
            send_control(0x10051)
            self.assertIn(0x18052, read_services(1))
            send_control(0x10004)
            self.assertEqual(read_services(2), [0x18003, 0x18007])
            send_control(0x10008)
            self.assertEqual(read_services(2), [0x18009, 0x18045])
            send_control(0x1004b, b"\x08\x01")
            self.assertIn(0x1804c, read_services(1))
            send_control(0x10026, nav_status(1))
            send_control(0x10030, turn(120))
            deadline = time.time() + 2.0
            while time.time() < deadline:
                with event_lock:
                    services = [item.get("service") for item in events if item.get("event") == "frame"]
                if 0x10026 in services and 0x10030 in services:
                    break
                time.sleep(0.02)
            with event_lock:
                services = [item.get("service") for item in events if item.get("event") == "frame"]
                done_before = [item for item in events if item.get("event") == "done"]
            self.assertIn(0x10026, services)
            self.assertIn(0x10030, services)
            self.assertEqual(done_before, [])
        finally:
            for connection in accepted.values():
                try:
                    connection.close()
                except OSError:
                    pass
            for listener in listeners:
                try:
                    listener.close()
                except OSError:
                    pass
            session.cancel()
            runner.join(timeout=3.0)
        self.assertFalse(runner.is_alive())
        with event_lock:
            done = [item for item in events if item.get("event") == "done"]
        self.assertTrue(done)


class SessionWatchdogTests(unittest.TestCase):
    class FakeBridge:
        def __init__(self):
            self.close_calls = []
            self.video = []

        def begin(self, width, height):
            pass

        def send_video(self, data, timestamp):
            self.video.append(bytes(data))

        def send_audio(self, *args, **kwargs):
            pass

        def send_projection(self, *args, **kwargs):
            pass

        def close(self, send_stop=True):
            self.close_calls.append(send_stop)

    def start_listeners(self):
        listeners = []
        ports = []
        accepted = {}
        condition = threading.Condition()

        def accept_one(index):
            connection, _ = listeners[index].accept()
            connection.settimeout(2.0)
            with condition:
                accepted[index] = connection
                condition.notify_all()

        for index in range(7):
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listeners.append(listener)
            ports.append(listener.getsockname()[1])
            threading.Thread(target=accept_one, args=(index,), daemon=True).start()
        return listeners, ports, accepted, condition

    def cleanup(self, listeners, accepted):
        for connection in accepted.values():
            try:
                connection.close()
            except OSError:
                pass
        for listener in listeners:
            try:
                listener.close()
            except OSError:
                pass

    def test_first_video_timeout_stops_bridge(self):
        listeners, ports, accepted, condition = self.start_listeners()
        events = []
        bridge = self.FakeBridge()
        session = CarLifeSession(
            "127.0.0.1", "127.0.0.1", ports=ports, emit=events.append, bridge=bridge,
            first_video_timeout=0.25, video_timeout=0.25, heartbeat_interval=0.1,
        )
        runner = threading.Thread(target=session.run, daemon=True)
        runner.start()
        try:
            deadline = time.time() + 3.0
            with condition:
                while len(accepted) < 7 and time.time() < deadline:
                    condition.wait(timeout=0.05)
            self.assertEqual(len(accepted), 7)
            runner.join(timeout=3.0)
            self.assertFalse(runner.is_alive())
            self.assertEqual(session._error, "FIRST_VIDEO_TIMEOUT")
            self.assertEqual(bridge.close_calls, [True])
            done = [event for event in events if event.get("event") == "done"]
            self.assertEqual(done[-1]["error"], "FIRST_VIDEO_TIMEOUT")
        finally:
            session.cancel()
            self.cleanup(listeners, accepted)

    def test_video_timeout_after_stream_stops(self):
        listeners, ports, accepted, condition = self.start_listeners()
        bridge = self.FakeBridge()
        session = CarLifeSession(
            "127.0.0.1", "127.0.0.1", ports=ports, emit=lambda event: None, bridge=bridge,
            first_video_timeout=2.0, video_timeout=0.25, heartbeat_interval=0.1,
        )
        runner = threading.Thread(target=session.run, daemon=True)
        runner.start()
        try:
            deadline = time.time() + 3.0
            with condition:
                while len(accepted) < 7 and time.time() < deadline:
                    condition.wait(timeout=0.05)
            self.assertEqual(len(accepted), 7)
            accepted[1].sendall(encode_frame(1, 0x20001, b"video"))
            deadline = time.time() + 2.0
            while time.time() < deadline and not bridge.video:
                time.sleep(0.02)
            self.assertEqual(bridge.video, [b"video"])
            runner.join(timeout=3.0)
            self.assertFalse(runner.is_alive())
            self.assertEqual(session._error, "VIDEO_TIMEOUT")
            self.assertEqual(bridge.close_calls, [True])
        finally:
            session.cancel()
            self.cleanup(listeners, accepted)


class _DoneProcess:
    def __init__(self):
        self.stdout = iter(())

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


class _RecordingNav:
    def __init__(self):
        self.observed = []
        self.cleared = []

    def observe(self, service, payload_hex, timestamp_ms):
        self.observed.append((service, payload_hex, timestamp_ms))

    def clear(self, reason="session_ended", timestamp_ms=None):
        self.cleared.append((reason, timestamp_ms))


class NavSessionClearTests(unittest.TestCase):
    def test_read_worker_session_end_calls_navd_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            nav = _RecordingNav()
            daemon = TransportDaemon(
                copy.deepcopy(DEFAULT_CONFIG), runtime_dir=Path(tmp), config_dir=Path(tmp),
                clock=lambda: 123456, nav_client=nav,
                interfaces_reader=lambda: [], arp_reader=lambda: {},
            )
            active = {
                "session": "s1", "source": "discovery", "transport": "raw", "handoff": None,
                "interface": "wlan0", "local": "127.0.0.1", "peer": "127.0.0.1",
                "startedAt": 1, "process": _DoneProcess(), "guard": None, "capture": None,
                "captureBytes": 0, "videoFrames": 0, "videoBytes": 0, "controlFrames": 0,
                "bridge": {}, "bridgeUpdates": 0, "phoneName": "", "bluetoothAddress": "",
                "message": "running", "ended": False,
            }
            daemon.active = active
            daemon._read_worker(active)
            self.assertEqual(nav.cleared, [("session_ended", 123456)])
            status = json.loads((Path(tmp) / "transport.json").read_text(encoding="utf-8"))
            self.assertEqual(status["state"], "idle")

    def test_navd_client_clear_sends_command(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / "nav.sock"
            received = []
            ready = threading.Event()
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                server.bind(str(sock_path))
                server.listen(2)
                ready.set()

                def serve():
                    for _ in range(2):
                        try:
                            conn, _addr = server.accept()
                        except OSError:
                            return
                        with conn:
                            data = b""
                            while b"\n" not in data:
                                chunk = conn.recv(4096)
                                if not chunk:
                                    break
                                data += chunk
                            received.append(json.loads(data.decode("utf-8").splitlines()[0]))
                            conn.sendall(b'{"ok":true}\n')

                thread = threading.Thread(target=serve, daemon=True)
                thread.start()
                client = NavdClient(sock_path)
                client.clear("session_ended", 4242)
                client.observe(0x10030, "0802", 5000)
                thread.join(timeout=2.0)
            finally:
                try:
                    server.close()
                except OSError:
                    pass
            self.assertEqual(received[0], {"cmd": "clear", "reason": "session_ended", "now": 4242})
            self.assertEqual(received[1]["cmd"], "observe")
            self.assertEqual(received[1]["service"], 0x10030)
            self.assertEqual(received[1]["payloadHex"], "0802")
            self.assertEqual(received[1]["now"], 5000)

    def test_navd_client_clear_silent_when_socket_missing(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            client = NavdClient(Path(tmp) / "missing.sock")
            client.clear("session_ended", 1)  # no exception
            self.assertTrue(client._warned)


if __name__ == "__main__":
    unittest.main()
