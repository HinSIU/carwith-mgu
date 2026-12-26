import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from transport.display_bridge import (  # noqa: E402
    audio_format,
    navigation_module_info,
    projection_info,
    word,
)


def field_varint(field, value):
    out = bytearray()
    tag = field * 8
    while True:
        byte = tag & 0x7F
        tag >>= 7
        out.append(byte | (0x80 if tag else 0))
        if not tag:
            break
    value_out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        value_out.append(byte | (0x80 if value else 0))
        if not value:
            break
    return bytes(out) + bytes(value_out)


def field_bytes(field, value):
    data = value if isinstance(value, bytes) else value.encode()
    length = bytearray()
    n = len(data)
    while True:
        byte = n & 0x7F
        n >>= 7
        length.append(byte | (0x80 if n else 0))
        if not n:
            break
    return bytes([field * 8 + 2]) + bytes(length) + data


def item(data):
    if isinstance(data, str):
        data = data.encode()
    return word(len(data)) + data + b"\x00"


class DisplayBridgeRecordTests(unittest.TestCase):
    def test_audio_format(self):
        payload = field_varint(1, 48000) + field_varint(2, 2) + field_varint(3, 16)
        self.assertEqual(audio_format(payload), struct.pack(">III", 48000, 2, 16))
        self.assertIsNone(audio_format(field_varint(1, 12345) + field_varint(2, 2) + field_varint(3, 16)))
        self.assertIsNone(audio_format(b""))

    def test_turn_projection_info(self):
        payload = (
            field_varint(1, 1) + field_varint(2, 4) + field_varint(4, 110) + field_varint(5, 100)
            + field_bytes(3, "Road") + field_bytes(7, b"\x89PNG\r\n\x1a\nabc")
        )
        expected = b"".join([
            word(1), word(4), word(110), word(100), item("Road"),
            item(b"\x89PNG\r\n\x1a\nabc"),
        ])
        self.assertEqual(projection_info(0x10030, payload), expected)
        self.assertIsNone(projection_info(0x10030, field_varint(1, 1)))

    def test_media_and_progress_projection_info(self):
        self.assertEqual(projection_info(0x10036, field_varint(1, 43180)), word(43180))
        self.assertIsNone(projection_info(0x10036, b"\x08"))
        record = (
            field_bytes(1, "src") + field_bytes(2, "Song") + field_bytes(3, "Artist")
            + field_bytes(4, "Album") + field_bytes(5, b"\xff\xd8\xffart")
            + field_bytes(8, "idA") + field_varint(6, 90) + field_varint(7, 1) + field_varint(9, 2)
        )
        expected = b"".join([
            item("src"), item("Song"), item("Artist"), item("Album"), item(b"\xff\xd8\xffart"), item("idA"),
            word(90), word(1), word(2),
        ])
        self.assertEqual(projection_info(0x10035, record), expected)
        bad_art = record.replace(b"\xff\xd8\xffart", b"badimg")
        self.assertIn(item(b""), projection_info(0x10035, bad_art))

    def test_navigation_module_info(self):
        payload = bytes([8, 1, 18, 4, 8, 2, 16, 1])
        self.assertEqual(navigation_module_info(payload), word(1))
        payload = bytes([8, 1, 18, 4, 8, 2, 16, 0])
        self.assertEqual(navigation_module_info(payload), word(0))
        self.assertIsNone(navigation_module_info(bytes([8, 1])))

    def test_session_forwards_media_to_bridge(self):
        from common.carlife_protocol import Frame
        from transport.carlife_session import CarLifeSession

        class FakeBridge:
            def __init__(self):
                self.audio = []
                self.video = []
                self.projection = []

            def send_audio(self, service, body, timestamp=0, is_sample=False):
                self.audio.append((service, bytes(body), timestamp, is_sample))

            def send_video(self, data, timestamp):
                self.video.append((bytes(data), timestamp))

            def send_projection(self, service, record):
                self.projection.append((service, bytes(record)))

            def close(self, send_stop=True):
                pass

        bridge = FakeBridge()
        session = CarLifeSession("127.0.0.1", "127.0.0.1", bridge=bridge, emit=lambda event: None)
        fmt = field_varint(1, 48000) + field_varint(2, 2) + field_varint(3, 16)
        session._handle(2, Frame(2, 0x30001, fmt, 0))
        session._handle(2, Frame(2, 0x30006, b"\x01\x02", 7))
        self.assertIn((0x30001, word(48000) + word(2) + word(16), 0, False), bridge.audio)
        self.assertIn((0x30006, b"\x01\x02", 7, True), bridge.audio)
        session._handle(1, Frame(1, 0x20001, b"video", 0))
        self.assertEqual(bridge.video[0][0], b"video")
        session._handle(0, Frame(0, 0x10030, field_varint(1, 1) + field_varint(2, 4) + field_bytes(3, "Road"), 0))
        self.assertEqual(bridge.projection[0][0], 0x10030)
        session._handle(0, Frame(0, 0x10026, bytes([8, 1, 18, 4, 8, 3, 16, 1]), 0))
        self.assertIn((0x10026, word(1), 0, False), bridge.audio)


if __name__ == "__main__":
    unittest.main()
