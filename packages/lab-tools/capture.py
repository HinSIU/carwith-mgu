"""NDJSON capture writer and reader for lab tools."""

import hashlib
import json
import os
from pathlib import Path
import threading
import time

from common.carlife_protocol import CHANNEL_BY_INDEX, SERVICE_NAMES


class CaptureWriter:
    def __init__(self, path, payloads_dir=None, redact=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.payloads_dir = Path(payloads_dir) if payloads_dir else self.path.with_suffix(".payloads")
        self.payloads_dir.mkdir(parents=True, exist_ok=True)
        self.redact = bool(redact)
        self._lock = threading.Lock()
        self._sequence = 0
        self._stream = self.path.open("a", encoding="utf-8", newline="\n")

    def _payload_reference(self, payload_path):
        try:
            return payload_path.resolve().relative_to(self.path.parent.resolve()).as_posix()
        except ValueError:
            return payload_path.resolve().as_posix()

    def record(self, direction, channel, frame):
        if direction not in ("phone->car", "car->phone"):
            raise ValueError("invalid direction")
        channel_info = CHANNEL_BY_INDEX[channel]
        with self._lock:
            self._sequence += 1
            payload = bytes(frame.payload)
            name = "{:06d}_ch{}_car2phone_{:08x}.bin".format(self._sequence, channel, frame.service)
            if direction == "phone->car":
                name = "{:06d}_ch{}_phone2car_{:08x}.bin".format(self._sequence, channel, frame.service)
            payload_path = self.payloads_dir / name
            payload_path.write_bytes(payload)
            record = {
                "sequence": self._sequence,
                "ts": round(time.time(), 6),
                "direction": direction,
                "channel": {
                    "index": channel,
                    "port": channel_info["port"],
                    "name": channel_info["name"],
                },
                "service": frame.service,
                "serviceName": SERVICE_NAMES.get(frame.service, "unknown"),
                "length": len(payload),
                "timestamp": frame.timestamp,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "payloadFile": self._payload_reference(payload_path),
                "redacted": self.redact,
            }
            self._stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._stream.flush()
            return record

    def close(self):
        with self._lock:
            if not self._stream.closed:
                self._stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def load_capture(path):
    path = Path(path)
    records = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError as exc:
                raise ValueError("invalid capture line %d: %s" % (line_number, exc)) from None
            if not isinstance(record, dict):
                raise ValueError("capture line %d is not an object" % line_number)
            payload_file = record.get("payloadFile")
            payload = b""
            if payload_file:
                candidate = Path(payload_file)
                if not candidate.is_absolute():
                    candidate = path.parent / candidate
                payload = candidate.read_bytes()
            if "sha256" in record and hashlib.sha256(payload).hexdigest() != record["sha256"]:
                raise ValueError("payload checksum mismatch on line %d" % line_number)
            record = dict(record)
            record["_payload"] = payload
            records.append(record)
    return records
