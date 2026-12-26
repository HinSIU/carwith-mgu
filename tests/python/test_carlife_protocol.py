import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from common.carlife_protocol import (  # noqa: E402
    CARLIFE_PORTS,
    CHANNELS,
    MAX_PAYLOAD,
    FrameDecoder,
    ProtocolError,
    ProtobufError,
    decode_protobuf,
    encode_frame,
    protobuf_tree,
)


class CarlifeProtocolTests(unittest.TestCase):
    def test_channel_table(self):
        self.assertEqual(tuple(item["port"] for item in CHANNELS), CARLIFE_PORTS)
        self.assertEqual([item["index"] for item in CHANNELS], list(range(7)))
        self.assertTrue(CHANNELS[0]["short"])
        self.assertTrue(CHANNELS[5]["short"])
        self.assertFalse(CHANNELS[1]["short"])

    def test_frame_roundtrip_all_channels(self):
        for index in range(7):
            payload = bytes([index, 1, 2, 3])
            wire = encode_frame(index, 0x10002 + index, payload, timestamp=1234)
            frames = FrameDecoder(index).feed(wire)
            self.assertEqual(len(frames), 1)
            frame = frames[0]
            self.assertEqual(frame.channel, index)
            self.assertEqual(frame.service, 0x10002 + index)
            self.assertEqual(frame.payload, payload)
            if index in (0, 5):
                self.assertEqual(frame.timestamp, 0)
            else:
                self.assertEqual(frame.timestamp, 1234)

    def test_incremental_feed_and_multiple_frames(self):
        wire = encode_frame(1, 0x20001, b"abc", timestamp=7) + encode_frame(1, 0x20002, b"", timestamp=8)
        decoder = FrameDecoder(1)
        frames = []
        for byte in wire:
            frames.extend(decoder.feed(bytes([byte])))
        self.assertEqual([(item.service, item.payload) for item in frames], [(0x20001, b"abc"), (0x20002, b"")])
        self.assertEqual(decoder.buffered, 0)

    def test_packet_limit_rejected(self):
        header = struct.pack(">III", MAX_PAYLOAD + 1, 0, 0x20001)
        with self.assertRaises(ProtocolError):
            FrameDecoder(1).feed(header)
        with self.assertRaises(ProtocolError):
            encode_frame(0, 1, b"x" * (MAX_PAYLOAD + 1))

    def test_invalid_inputs(self):
        with self.assertRaises(ProtocolError):
            encode_frame(99, 1, b"")
        with self.assertRaises(ProtocolError):
            encode_frame(0, -1, b"")
        with self.assertRaises(ProtocolError):
            FrameDecoder(0).feed("not bytes")

    def test_protobuf_wire_types(self):
        # field 1 varint 1, field 2 length "Road", field 3 fixed32, field 4 fixed64
        data = bytes([8, 1, 18, 4]) + b"Road" + bytes([29]) + struct.pack("<I", 42) + bytes([33]) + struct.pack("<Q", 99)
        fields = decode_protobuf(data)
        self.assertEqual([(item.field, item.wire) for item in fields], [(1, 0), (2, 2), (3, 5), (4, 1)])
        self.assertEqual(fields[1].value, b"Road")
        self.assertEqual(fields[2].value, 42)
        self.assertEqual(fields[3].value, 99)
        tree = protobuf_tree(data)
        self.assertEqual(tree[1]["text"], "Road")

    def test_protobuf_rejects_malformed(self):
        for bad in (b"\x00", b"\x08", b"\x12\x05abc", b"\x1b\x00"):
            with self.assertRaises(ProtobufError):
                decode_protobuf(bad)


if __name__ == "__main__":
    unittest.main()
