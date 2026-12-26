"""Prepare the OEM CarLife bridge runtime directory before carlife.service starts."""

import os
from pathlib import Path
import stat
import sys

RUNTIME_DIR = Path("/run/owner-carlife-wireless")
BRIDGE_SOCKET = RUNTIME_DIR / "bridge.sock"
CARLIFE_UID = 13005


def prepare():
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chown(str(RUNTIME_DIR), 0, CARLIFE_UID)
    except OSError:
        pass
    try:
        os.chmod(str(RUNTIME_DIR), 0o770)
    except OSError:
        pass
    try:
        info = BRIDGE_SOCKET.lstat()
    except FileNotFoundError:
        return 0
    except OSError:
        return 1
    if not stat.S_ISSOCK(info.st_mode):
        print("carwith-display-prepare: bridge path is not a socket", file=sys.stderr)
        return 1
    try:
        BRIDGE_SOCKET.unlink()
    except OSError as exc:
        print("carwith-display-prepare: cannot remove stale socket: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(prepare())
