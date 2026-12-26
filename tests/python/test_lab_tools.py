import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))
sys.path.insert(0, str(ROOT / "packages" / "lab-tools"))

from capture import CaptureWriter, load_capture  # noqa: E402
from carlife_proxy import ProxyServer  # noqa: E402
from carlife_replay import play_records  # noqa: E402
from common.carlife_protocol import CHANNELS, FrameDecoder, Frame, encode_frame  # noqa: E402
from sanitize import redact_object, redact_text  # noqa: E402


class CaptureAndSanitizeTests(unittest.TestCase):
    def test_capture_roundtrip_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.ndjson"
            writer = CaptureWriter(path)
            frame = Frame(0, 0x10002, b"\x08\x01", 0)
            record = writer.record("phone->car", 0, frame)
            writer.record("car->phone", 0, Frame(0, 0x18027, b"\x08\x01", 0))
            writer.close()
            records = load_capture(path)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0]["service"], 0x10002)
            self.assertEqual(records[0]["_payload"], b"\x08\x01")
            self.assertTrue(record["payloadFile"].endswith(".bin"))

        self.assertEqual(redact_text("aa:bb:cc:dd:ee:ff 13800138000"), "00:00:00:00:00:00 [redacted-phone]")
        data = redact_object({"mac": "aa:bb:cc:dd:ee:ff", "name": "Phone", "nested": {"note": "aa:bb:cc:dd:ee:ff"}})
        self.assertEqual(data["mac"], "[redacted]")
        self.assertEqual(data["name"], "[redacted]")
        self.assertEqual(data["nested"]["note"], "00:00:00:00:00:00")


class ProxyAndReplayTests(unittest.TestCase):
    def test_proxy_forwards_and_captures_both_directions(self):
        phone = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        phone.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        phone.bind(("127.0.0.1", 0))
        phone.listen(1)
        phone_port = phone.getsockname()[1]
        received = []

        def fake_phone():
            try:
                connection, _ = phone.accept()
                try:
                    data = connection.recv(4096)
                    received.append(data)
                    connection.sendall(encode_frame(0, 0x18027, b"\x08\x01"))
                    time.sleep(0.15)
                finally:
                    connection.close()
            finally:
                phone.close()

        phone_thread = threading.Thread(target=fake_phone, daemon=True)
        phone_thread.start()
        with tempfile.TemporaryDirectory() as tmp:
            capture_path = Path(tmp) / "proxy.ndjson"
            writer = CaptureWriter(capture_path)
            proxy = ProxyServer(
                "127.0.0.1",
                listen_host="127.0.0.1",
                channels=[CHANNELS[0]],
                listen_ports={0: 0},
                target_ports={0: phone_port},
                capture=writer,
                connect_timeout=2.0,
            )
            proxy.start()
            try:
                client = socket.create_connection(("127.0.0.1", proxy.listening_ports[0]), timeout=2.0)
                wire = encode_frame(0, 0x10002, b"\x08\x01")
                client.sendall(wire)
                response = client.recv(4096)
                self.assertEqual(response, encode_frame(0, 0x18027, b"\x08\x01"))
                client.close()
            finally:
                proxy.stop()
                writer.close()
                phone_thread.join(timeout=2.0)
            self.assertEqual(received[0], encode_frame(0, 0x10002, b"\x08\x01"))
            records = load_capture(capture_path)
            directions = [item["direction"] for item in records]
            self.assertIn("car->phone", directions)
            self.assertIn("phone->car", directions)
            services = sorted(item["service"] for item in records)
            self.assertEqual(services, [0x10002, 0x18027])

    def test_play_records(self):
        records = [{
            "channel": {"index": 0},
            "service": 0x18027,
            "timestamp": 0,
            "_payload": b"\x08\x01",
        }]

        class Sink:
            def __init__(self):
                self.data = b""

            def sendall(self, value):
                self.data += value

        sink = Sink()
        count = play_records(sink, records)
        self.assertEqual(count, 1)
        frames = FrameDecoder(0).feed(sink.data)
        self.assertEqual(frames[0].service, 0x18027)
        self.assertEqual(frames[0].payload, b"\x08\x01")


if __name__ == "__main__":
    unittest.main()
