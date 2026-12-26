"""Best-effort redaction helpers for captured metadata before sharing."""

import argparse
import json
from pathlib import Path
import re

MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def redact_text(value):
    if not isinstance(value, str):
        return value
    value = MAC_RE.sub("00:00:00:00:00:00", value)
    value = MOBILE_RE.sub("[redacted-phone]", value)
    value = UUID_RE.sub("[redacted-uuid]", value)
    return value


def redact_object(value, key=None):
    if isinstance(value, dict):
        result = {}
        for name, item in value.items():
            if name in ("mac", "bluetoothAddress", "address", "phone", "name", "deviceName"):
                result[name] = "[redacted]" if item is not None else item
            else:
                result[name] = redact_object(item, name)
        return result
    if isinstance(value, list):
        return [redact_object(item, key) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    with args.source.open("r", encoding="utf-8") as src, args.destination.open("w", encoding="utf-8", newline="\n") as dst:
        for line in src:
            line = line.strip()
            if not line:
                continue
            record = redact_object(json.loads(line))
            dst.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("wrote", args.destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
