"""Entry point for carwith-netd.

Currently exposes the local NDJSON control socket and the in-process state
machine. Real direct/hotspot drivers are added in WP2 and injected here.
"""

import argparse
import json
import os
from pathlib import Path
import socket
import socketserver
import sys

PAYLOAD_ROOT = Path(__file__).resolve().parents[1]
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from netd.config import ConfigError, load_config  # noqa: E402
from netd.core import DaemonCore  # noqa: E402


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        core = self.server.core
        for raw in self.rfile:
            try:
                request = json.loads(raw.decode("utf-8"))
            except Exception:
                response = {"ok": False, "error": "INVALID_JSON"}
            else:
                response = core.handle(request)
            self.wfile.write((json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
            self.wfile.flush()


class _UnixServer(socketserver.ThreadingUnixStreamServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(socket_path, core):
    import stat

    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists() or socket_path.is_symlink():
        info = socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode):
            raise SystemExit("socket path exists and is not a socket: " + str(socket_path))
        socket_path.unlink()
    server = _UnixServer(str(socket_path), _Handler)
    server.core = core
    try:
        os.chmod(str(socket_path), 0o660)
    except OSError:
        pass
    try:
        server.serve_forever()
    finally:
        server.server_close()
        try:
            socket_path.unlink()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/var/opt/carwith/config.json"))
    parser.add_argument("--runtime-dir", type=Path, default=Path("/run/carwith"))
    parser.add_argument("--socket", type=Path)
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print("carwith-netd: " + str(exc), file=sys.stderr)
        return 2
    core = DaemonCore(config)
    socket_path = args.socket or (args.runtime_dir / "netd.sock")
    if not hasattr(socket, "AF_UNIX"):
        print("carwith-netd: AF_UNIX sockets are unavailable on this platform", file=sys.stderr)
        return 2
    serve(socket_path, core)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
