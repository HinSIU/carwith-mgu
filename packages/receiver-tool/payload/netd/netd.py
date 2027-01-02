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
import time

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


# ThreadingUnixStreamServer is missing from socketserver on Windows (Python
# builds without AF_UNIX servers); fall back only so this module stays
# importable for scheduler unit tests. serve() still refuses non-AF_UNIX hosts.
_UnixServerBase = getattr(socketserver, "ThreadingUnixStreamServer", socketserver.ThreadingTCPServer)


class _UnixServer(_UnixServerBase):
    allow_reuse_address = True
    daemon_threads = True


DEFAULT_BOOTSTATE_DIR = Path("/var/opt/carwith/diagnostics/bootstate")
BOOTSTATE_DIR = DEFAULT_BOOTSTATE_DIR
DIAG_INTERVAL_DEFAULT = 300
DIAG_DELAY_DEFAULT = 60
# 5 min bootstate heartbeat (was 60 s): boot archive/evidence granularity is
# coarser, but the journal/kernel-tail command cost drops 5x.
HEARTBEAT_INTERVAL_DEFAULT = 300
DIAG_BACKOFF_BASE = 300
DIAG_BACKOFF_MAX = 3600
MIN_INTERVAL = 5


def diag_schedule(interval=DIAG_INTERVAL_DEFAULT, delay=DIAG_DELAY_DEFAULT):
    """Resolve the diagnostics schedule: enabled/firstDelay/interval."""
    try:
        interval = int(interval)
    except (TypeError, ValueError):
        interval = 0
    try:
        delay = int(delay)
    except (TypeError, ValueError):
        delay = 0
    if interval <= 0:
        return {"enabled": False, "firstDelay": 0, "interval": 0}
    return {
        "enabled": True,
        "firstDelay": max(0, delay),
        "interval": max(MIN_INTERVAL, interval),
    }


def heartbeat_schedule(interval=HEARTBEAT_INTERVAL_DEFAULT):
    try:
        interval = int(interval)
    except (TypeError, ValueError):
        interval = 0
    if interval <= 0:
        return {"enabled": False, "interval": 0}
    return {"enabled": True, "interval": max(MIN_INTERVAL, interval)}


def autocollect_loop(stop, interval=DIAG_INTERVAL_DEFAULT, delay=DIAG_DELAY_DEFAULT,
                     collect=None, wait=None, logger=None,
                     backoff_base=DIAG_BACKOFF_BASE, backoff_max=DIAG_BACKOFF_MAX):
    """Collect light diagnostics: first after ``delay`` seconds, then every ``interval``.

    Read-only filesystem errors (EROFS/EACCES/EPERM/ENOSPC, e.g. the config
    partition remounted read-only) are logged once and retried with an
    exponential backoff (300 -> 600 -> 1200 -> ... capped at 3600 s) instead
    of failing and logging every cycle; a successful collection resets it.

    ``wait(seconds)`` returns True when the loop should stop (defaults to
    ``stop.wait``); injectable for deterministic tests.
    """
    schedule = diag_schedule(interval, delay)
    if not schedule["enabled"]:
        return
    if wait is None:
        wait = stop.wait
    if collect is None:
        def collect():
            from diag.collect_diag import collect_bundle
            collect_bundle(quiet=True, light=True)
    from diag.collect_diag import is_readonly_fs_error
    first = True
    backoff = 0
    logged_readonly = False
    while not stop.is_set():
        if first:
            timeout = schedule["firstDelay"]
        else:
            timeout = backoff if backoff > 0 else schedule["interval"]
        first = False
        if timeout > 0 and wait(timeout):
            return
        if stop.is_set():
            return
        try:
            collect()
            backoff = 0
            logged_readonly = False
        except OSError as exc:
            if is_readonly_fs_error(exc):
                if backoff <= 0:
                    backoff = max(1, int(backoff_base))
                else:
                    backoff = min(int(backoff_max), backoff * 2)
                if not logged_readonly and logger:
                    logger("diagnostics collection skipped: read-only filesystem (%s); backing off %ds"
                           % (exc, backoff))
                    logged_readonly = True
            elif logger:
                logger("diagnostics collection failed: " + str(exc))
        except Exception as exc:
            if logger:
                logger("diagnostics collection failed: " + str(exc))


def start_autocollect(interval=DIAG_INTERVAL_DEFAULT, logger=None, delay=DIAG_DELAY_DEFAULT,
                      collect=None, wait=None, stop=None):
    stop = stop or threading.Event()
    thread = threading.Thread(
        target=autocollect_loop,
        args=(stop, interval, delay, collect, wait, logger),
        name="carwith-diag",
        daemon=True,
    )
    thread.start()
    return stop


def record_boot_heartbeat(state_dir=None, boots_dir=None, now_ms=None,
                          kernel_tail_provider=None):
    """Best-effort wrapper around diag.boot_state.record_heartbeat."""
    from diag import boot_state
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    return boot_state.record_heartbeat(
        state_dir or DEFAULT_BOOTSTATE_DIR,
        now_ms,
        kernel_tail_provider=kernel_tail_provider,
        boots_dir=boots_dir,
    )


def _heartbeat_once(record=None, logger=None, loader=None):
    result = None
    try:
        result = record() if record is not None else record_boot_heartbeat()
        if isinstance(result, dict) and result.get("bootChanged") and logger:
            extra = ""
            if loader is not None:
                try:
                    previous = loader()
                    if isinstance(previous, dict) and previous.get("gapSeconds") is not None:
                        extra = " gapSeconds=%s" % previous.get("gapSeconds")
                except Exception:
                    pass
            logger(
                "boot change detected previous=%s archived=%s%s"
                % (result.get("previousBootId") or "", result.get("archivedTo") or "", extra)
            )
    except Exception as exc:
        if logger:
            logger("boot heartbeat failed: " + str(exc))
    return result


def heartbeat_loop(stop, interval=HEARTBEAT_INTERVAL_DEFAULT, record=None, wait=None,
                   logger=None, loader=None, immediate=True):
    """Write a bootstate heartbeat immediately (optional) and every ``interval``."""
    schedule = heartbeat_schedule(interval)
    if not schedule["enabled"]:
        return
    if wait is None:
        wait = stop.wait
    if immediate and not stop.is_set():
        _heartbeat_once(record, logger, loader)
    while not stop.is_set():
        if wait(schedule["interval"]):
            return
        if stop.is_set():
            return
        _heartbeat_once(record, logger, loader)


def start_heartbeat(interval=HEARTBEAT_INTERVAL_DEFAULT, state_dir=None, boots_dir=None,
                    logger=None, record=None, loader=None, wait=None, stop=None,
                    kernel_tail_provider=None, bootstrap=True):
    """Synchronous first heartbeat (archive previous boot before loops) + 60s thread."""
    stop = stop or threading.Event()
    schedule = heartbeat_schedule(interval)
    if not schedule["enabled"]:
        return stop
    if record is None:
        target_dir = state_dir or DEFAULT_BOOTSTATE_DIR

        def record():
            return record_boot_heartbeat(
                target_dir, boots_dir=boots_dir, kernel_tail_provider=kernel_tail_provider,
            )
    if loader is None:
        target_dir = state_dir or DEFAULT_BOOTSTATE_DIR

        def loader():
            from diag import boot_state
            return boot_state.load_previous_boot(target_dir, boots_dir=boots_dir)
    if bootstrap and not stop.is_set():
        _heartbeat_once(record, logger, loader)
    thread = threading.Thread(
        target=heartbeat_loop,
        args=(stop, interval, record, wait, logger, loader, False),
        name="carwith-bootstate",
        daemon=True,
    )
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
    parser.add_argument("--diag-interval", type=int, default=DIAG_INTERVAL_DEFAULT,
                        help="seconds between light diagnostics bundles; 0 disables")
    parser.add_argument("--diag-delay", type=int, default=DIAG_DELAY_DEFAULT,
                        help="seconds before the first diagnostics bundle; 0 disables the delay")
    parser.add_argument("--heartbeat-interval", type=int, default=HEARTBEAT_INTERVAL_DEFAULT,
                        help="seconds between bootstate heartbeats; 0 disables")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_BOOTSTATE_DIR,
                        help="bootstate directory (default /var/opt/carwith/diagnostics/bootstate)")
    parser.add_argument("--boots-dir", type=Path, default=None,
                        help="previous-boot archive directory (default <state-dir>/../boots)")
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
    if not args.no_diag_auto:
        # Bootstate heartbeat first: archives the previous boot synchronously
        # before the delayed light diagnostics loop starts.
        if args.heartbeat_interval > 0:
            start_heartbeat(args.heartbeat_interval, state_dir=args.state_dir,
                            boots_dir=args.boots_dir, logger=log)
        if args.diag_interval > 0:
            start_autocollect(args.diag_interval, logger=log, delay=args.diag_delay)
    socket_path = args.socket or (args.runtime_dir / "netd.sock")
    if not hasattr(socket, "AF_UNIX"):
        print("carwith-netd: AF_UNIX sockets are unavailable on this platform", file=sys.stderr)
        return 2
    log("starting control socket " + str(socket_path))
    serve(socket_path, core)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
