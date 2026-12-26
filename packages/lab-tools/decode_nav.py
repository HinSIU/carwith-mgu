"""Decode captured CarWith control messages into protobuf trees and candidate NavState."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / "packages" / "receiver-tool" / "payload"
if str(ROOT / "packages" / "lab-tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages" / "lab-tools"))
if str(PAYLOAD) not in sys.path:
    sys.path.insert(0, str(PAYLOAD))

from capture import load_capture  # noqa: E402
from common.carlife_protocol import (  # noqa: E402
    NAVIGATION_CANDIDATE_SERVICES,
    SERVICE_NAMES,
    ProtobufError,
    protobuf_tree,
)
from navd.nav_state import (  # noqa: E402
    MAPPING_VERSION,
    NavTracker,
    decode_module_states,
    extract_turn_candidate,
)


def decode_record(record):
    service = int(record.get("service", 0))
    payload = record.get("_payload", b"")
    result = {
        "sequence": record.get("sequence"),
        "channel": record.get("channel"),
        "direction": record.get("direction"),
        "service": service,
        "serviceName": SERVICE_NAMES.get(service, "unknown"),
        "length": len(payload),
        "mappingVersion": MAPPING_VERSION,
    }
    if service in NAVIGATION_CANDIDATE_SERVICES:
        try:
            result["tree"] = protobuf_tree(payload)
        except ProtobufError as exc:
            result["error"] = str(exc)
        if service == 0x10026:
            modules = decode_module_states(payload)
            if modules is not None:
                result["modules"] = modules
        elif service == 0x10030:
            candidate = extract_turn_candidate(payload)
            if candidate is not None:
                result["candidate"] = {
                    "actionCode": candidate["actionCode"],
                    "modifierCode": candidate["modifierCode"],
                    "field4": candidate["field4"],
                    "distanceToManeuverMeters": candidate["distanceToManeuverMeters"],
                    "roadName": candidate["roadName"],
                    "junctionImage": candidate["junctionImage"] is not None,
                }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--all-services", action="store_true")
    parser.add_argument("--track", action="store_true", help="simulate NavState events in timestamp order")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    records = load_capture(args.capture)
    lines = []
    if args.track:
        records = sorted(
            [item for item in records if item.get("channel", {}).get("name") == "control"],
            key=lambda item: (item.get("ts") or 0, item.get("sequence") or 0),
        )
        tracker = NavTracker()
        now = 0
        for record in records:
            timestamp = record.get("ts")
            now = int(float(timestamp) * 1000) if timestamp else now
            for event in tracker.observe(int(record.get("service", 0)), record.get("_payload", b""), now):
                lines.append({"at": now, "record": record.get("sequence"), "event": event})
            for event in tracker.tick(now):
                lines.append({"at": now, "record": record.get("sequence"), "event": event})
    else:
        for record in records:
            service = int(record.get("service", 0))
            if not args.all_services and service not in NAVIGATION_CANDIDATE_SERVICES:
                continue
            if record.get("direction") not in (None, "phone->car"):
                continue
            lines.append(decode_record(record))
    text = "\n".join(json.dumps(line, ensure_ascii=False, separators=(",", ":")) for line in lines)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + ("\n" if text else ""), encoding="utf-8")
        print("wrote", args.output, "records:", len(lines))
    else:
        if text:
            print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
