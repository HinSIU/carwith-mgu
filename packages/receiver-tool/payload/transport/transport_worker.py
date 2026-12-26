"""Privilege-dropping CarLife worker process with OEM display bridge.

Connects to the root-only native display bridge before dropping to the
dedicated transport UID. The bridge socket keeps the authenticated root peer;
phone TCP sockets are created only after the privilege drop so the uplink
firewall allows UID 61010.
"""

import argparse
import json
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAYLOAD_ROOT = HERE.parent
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from transport.carlife_session import CarLifeSession  # noqa: E402
from transport.display_bridge import DisplayBridge  # noqa: E402

DEFAULT_BRIDGE_PATH = "/run/owner-carlife-wireless/bridge.sock"


_WRITE_LOCK = threading.Lock()


def emit(event):
    line = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _WRITE_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


def log(message):
    print("carwith-transport-worker: " + str(message), file=sys.stderr, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", required=True)
    parser.add_argument("--peer", required=True)
    parser.add_argument("--interface", required=True)
    parser.add_argument("--uid", type=int, default=61010)
    parser.add_argument("--bridge", default=DEFAULT_BRIDGE_PATH)
    args = parser.parse_args(argv)
    bridge = None
    try:
        bridge = DisplayBridge(
            args.bridge,
            on_status=lambda status: emit({"event": "bridge", "status": status}),
            logger=log,
        )
        bridge.connect()
    except Exception as exc:
        emit({"event": "done", "error": "BRIDGE_UNAVAILABLE: " + str(exc)})
        if bridge is not None:
            bridge.close(send_stop=False)
        return 2
    try:
        if args.uid:
            if os.getuid() != 0:
                raise RuntimeError("PRIVILEGE_DROP_REQUIRES_ROOT")
            os.setgroups([])
            os.setgid(args.uid)
            os.setuid(args.uid)
    except Exception as exc:
        bridge.close(send_stop=False)
        emit({"event": "done", "error": "PRIVILEGE_DROP_FAILED: " + str(exc)})
        return 2
    session = CarLifeSession(
        args.local, args.peer, drop_uid=None, emit=emit, bridge=bridge,
    )
    bridge.on_touch = session.send_touch
    bridge.on_key = session.send_key
    bridge.on_error = session._finish
    error = session.run()
    try:
        bridge.close(send_stop=True)
    except Exception:
        pass
    return 0 if not error or error == "cancelled" else 1


if __name__ == "__main__":
    raise SystemExit(main())
