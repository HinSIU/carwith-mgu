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
import threading

PAYLOAD_ROOT = Path(__file__).resolve().parents[1]
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from netd.config import ConfigError, load_config  # noqa: E402
from netd.core import DaemonCore  # noqa: E402


def log(message):
    print("carwith-netd: " + str(message), file=sys.stderr, flush=True)


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        core = self.server.core
        for raw in self.rfile:
            try:
                request = json.loads(raw.decode("utf-8"))
            except Exception:
                response = {"ok": False, "error": "INVALID_JSON"}
            else:
                if isinstance(request, dict) and request.get("cmd") in ("connect", "cancel", "disconnect"):
                    log("command " + str(request.get("cmd")))
                response = core.handle(request)
            self.wfile.write((json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
            self.wfile.flush()


class _UnixServer(socketserver.ThreadingUnixStreamServer):
    allow_reuse_address = True
    daemon_threads = True


def start_autocollect(interval=60, logger=None):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                from diag.collect_diag import collect_bundle
                collect_bundle(quiet=True)
            except Exception as exc:
                if logger:
                    logger("diagnostics collection failed: " + str(exc))
            stop.wait(max(5, int(interval)))

    thread = threading.Thread(target=loop, name="carwith-diag", daemon=True)
    thread.start()
    return stop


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
    parser.add_argument("--diag-interval", type=int, default=60, help="seconds between diagnostics bundles; 0 disables")
    parser.add_argument("--no-diag-auto", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print("carwith-netd: " + str(exc), file=sys.stderr)
        return 2
    core = DaemonCore(config, logger=log)
    core.status_path = args.runtime_dir / "status.json"
    core.write_status()
    if not args.no_diag_auto and args.diag_interval > 0:
        start_autocollect(args.diag_interval, logger=log)
    socket_path = args.socket or (args.runtime_dir / "netd.sock")
    if not hasattr(socket, "AF_UNIX"):
        print("carwith-netd: AF_UNIX sockets are unavailable on this platform", file=sys.stderr)
        return 2
    log("starting control socket " + str(socket_path))
    serve(socket_path, core)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
