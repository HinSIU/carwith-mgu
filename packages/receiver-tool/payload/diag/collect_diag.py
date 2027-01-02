"""Collect CarWith runtime diagnostics into one tarball for export.

The bundle is best-effort: missing files/commands/symlinks are skipped and
the collector itself never raises because one source failed.
"""

import argparse
from datetime import datetime, timezone
import errno
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading

try:  # package import (diag.collect_diag) and direct-script fallback
    from . import boot_state as boot_state_mod
    from . import system_diag as system_diag_mod
except ImportError:  # pragma: no cover - direct script execution
    import boot_state as boot_state_mod  # type: ignore
    import system_diag as system_diag_mod  # type: ignore

DEFAULT_OUTPUT = Path("/var/opt/carwith/diagnostics/carwith-diag-latest.tgz")
DEFAULT_RUNTIME_DIR = Path("/run/carwith")
DEFAULT_CONFIG_DIR = Path("/var/opt/carwith")
DEFAULT_TOOL_DIR = Path("/var/opt/carwith-receiver/current")
DEFAULT_STATE_DIR = DEFAULT_CONFIG_DIR / "diagnostics" / "bootstate"
DEFAULT_BOOTS_DIR = DEFAULT_CONFIG_DIR / "diagnostics" / "boots"
BOOTSTATE_DIR = DEFAULT_STATE_DIR
BOOTS_DIR = DEFAULT_BOOTS_DIR

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_CAPTURE_TOTAL = 6 * 1024 * 1024
MAX_COMMAND_OUTPUT = 512 * 1024
STATUS_TXT_MAX_BYTES = 64 * 1024
SMALL_JSON_MAX_BYTES = 1024
JOURNAL_FALLBACK_LINES = "600"
JOURNAL_SINCE_FALLBACK_LINES = "600"
PREVIOUS_BOOT_TAIL_MAX_BYTES = 16 * 1024
P2P_PROBE = [sys.executable, str(Path(__file__).resolve().parents[1] / "direct" / "p2p_probe.py")]

# Writing the diagnostics bundle under /var/opt/carwith can hit a read-only
# filesystem (EROFS) or denied access; callers (netd autocollect) use this to
# back off instead of retrying + logging every cycle.
READONLY_FS_ERRNOS = (errno.EROFS, errno.EACCES, errno.EPERM, errno.ENOSPC)


def is_readonly_fs_error(exc):
    """True for OSError caused by a read-only / unwritable diagnostics target."""
    return isinstance(exc, OSError) and getattr(exc, "errno", None) in READONLY_FS_ERRNOS

# Light (automatic, every ~5 min) bundles skip captures/images/config dumps
# and the heavier commands; manual/web bundles keep the full set.
LIGHT_SKIP_FILES = frozenset((
    "media-cover.bin", "nav-icon.png", "nav-icon.jpg",
    "config.json", "media-config.json", "auto-connect.json", "layout.json",
    "display-state.json", "vision-config.json", "hud-tuning.json",
    "hud-maneuver-map.json",
))
LIGHT_SKIP_COMMANDS = frozenset((
    "systemctl-status", "wpa-bus", "bluetooth-bus", "p2p-status",
    "nft-mgu-uplink", "nft-filter-output", "journal-carwith",
))
_ETA_SUMMARY_CACHE = {}
_ETA_SUMMARY_LOCK = threading.Lock()
_ETA_SUMMARY_CACHE_MAX = 32

CARWITH_UNITS = (
    "carwith-netd", "carwith-navd", "carwith-transport", "carwith-mediasource",
    "carwith-cluster", "carwith-vehicle", "carwith-ui", "carwith-hud",
    "carwith-vision", "carwith-cluster-eta",
)
SHOW_PROPERTIES = ("ActiveState,SubState,UnitFileState,LoadState,NRestarts,"
                   "ExecMainStartTimestamp,ExecMainStatus,Result,MainPID,"
                   "ExecMainStartTimestampMonotonic,ActiveEnterTimestampMonotonic,Restart")


def _journal_service_command(unit):
    return ["journalctl", "-u", unit, "-b", "0", "__SINCE__", "-n", "400",
            "--no-pager", "-o", "short-iso"]


def _show_command(unit):
    return ["systemctl", "show", "--no-pager", "-p", SHOW_PROPERTIES, unit]


DEFAULT_COMMANDS = (
    ("uname", ["uname", "-a"]),
    ("ip-link", ["ip", "link", "show"]),
    ("ip-link-detail", ["ip", "-d", "link", "show"]),
    ("ip-addr", ["ip", "-4", "addr", "show"]),
    ("ip-route", ["ip", "-4", "route", "show", "table", "all"]),
    ("ip-neigh", ["ip", "-4", "neigh", "show"]),
    ("ip-rule", ["ip", "-4", "rule", "show"]),
    ("p2p-bridge-ports", ["ls", "-l", "/sys/class/net/wlan_bridge/brif"]),
    ("spp-endpoints", ["ls", "-la", "/tmp/spp"]),
    ("p2p-status", P2P_PROBE),
    ("wpa-bus", ["busctl", "--timeout=2", "--no-pager", "list"]),
    ("bluetooth-bus", ["busctl", "--address=unix:path=/var/run/dbus/connectivity_socket",
                       "--timeout=2", "--no-pager", "list"]),
    ("nft-mgu-uplink", ["nft", "list", "table", "inet", "mgu_uplink"]),
    ("nft-filter-output", ["nft", "-a", "list", "chain", "ip", "filter", "output"]),
    ("systemctl-status", ["systemctl", "status", "--no-pager"] + list(CARWITH_UNITS)),
    ("systemctl-status-carlife", ["systemctl", "status", "--no-pager", "carlife.service"]),
    ("journal-carwith", ["journalctl", "-u", "carwith-netd", "-u", "carwith-navd", "-u", "carwith-transport",
                         "-u", "carwith-mediasource", "-u", "carwith-cluster", "-u", "carwith-vehicle",
                         "-u", "carwith-ui", "-u", "carwith-hud", "-u", "carwith-vision",
                         "-u", "carwith-cluster-eta", "-n", "400", "__SINCE__", "--no-pager", "-o", "short-iso"]),
    ("journal-mediasource", ["journalctl", "-u", "carwith-mediasource", "-b", "0", "-n", "400", "__SINCE__",
                             "--no-pager", "-o", "short-iso"]),
    ("journal-mediasource-boot", ["journalctl", "-u", "carwith-mediasource", "-b", "0", "-n", "800",
                                  "--no-pager", "-o", "short-iso"]),
    ("systemctl-mediasource", ["systemctl", "status", "--no-pager", "carwith-mediasource"]),
    ("systemctl-show-mediasource", ["systemctl", "show", "--no-pager", "-p",
                                    "ActiveState,SubState,NRestarts,ExecMainStartTimestamp,ExecMainStatus,Result,MainPID",
                                    "carwith-mediasource"]),
    ("journal-hud", _journal_service_command("carwith-hud")),
    ("journal-vision", _journal_service_command("carwith-vision")),
    ("journal-cluster-eta", _journal_service_command("carwith-cluster-eta")),
    ("journal-ui", _journal_service_command("carwith-ui")),
    ("systemctl-show-hud", _show_command("carwith-hud")),
    ("systemctl-show-vision", _show_command("carwith-vision")),
    ("systemctl-show-cluster-eta", _show_command("carwith-cluster-eta")),
    ("systemctl-is-enabled", ["systemctl", "is-enabled", "carwith-hud", "carwith-vision", "carwith-cluster-eta"]),
    ("systemctl-list-unit-files", ["systemctl", "list-unit-files", "carwith-*", "--no-pager"]),
    ("ls-mgu-hud", ["ls", "-la", "/dev/shm/mgu-hud"]),
    ("ls-cluster-render", ["ls", "-la", "/run/cluster-render"]),
    ("journal-carlife", ["journalctl", "-u", "carlife.service", "-n", "300", "--no-pager", "-o", "short-iso"]),
    ("journal-uplink", ["journalctl", "-u", "mgu-uplink", "-n", "200", "--no-pager", "-o", "short-iso"]),
    ("journal-boots", ["journalctl", "--list-boots", "--no-pager"]),
    ("journal-previous-boot-warnings", ["journalctl", "-b", "-1", "-p", "warning", "-n", "160", "--no-pager", "-o", "short-iso"]),
    ("journal-current-errors", ["journalctl", "-b", "0", "-p", "err", "-n", "120", "--no-pager", "-o", "short-iso"]),
    ("journal-kernel-warnings", ["journalctl", "-k", "-p", "warning", "-n", "120", "--no-pager", "-o", "short-iso"]),
    ("systemctl-failed", ["systemctl", "--failed", "--no-pager"]),
    # Reboot evidence (best-effort; missing journalctl/last/pstore just record
    # the exit status / "command not available" in the command txt).
    ("journal-previous-boot-errors",
     ["journalctl", "-b", "-1", "-p", "err", "-n", "80", "--no-pager", "-o", "short-iso"]),
    ("journal-previous-boot-kernel",
     ["journalctl", "-b", "-1", "-k", "--no-pager", "-n", "200", "-o", "short-iso"]),
    ("journal-previous-boot-critical",
     ["journalctl", "-b", "-1", "-g", system_diag_mod.CRITICAL_GREP, "-n", "120",
      "--no-pager", "-o", "short-iso"]),
    ("journal-current-kernel-tail",
     ["journalctl", "-b", "0", "-k", "--no-pager", "-n", "100", "-o", "short-iso"]),
    ("journal-current-kernel-critical",
     ["journalctl", "-b", "0", "-k", "-g", system_diag_mod.CRITICAL_GREP, "-n", "120",
      "--no-pager", "-o", "short-iso"]),
    ("journal-storage", ["journalctl", "--disk-usage"]),
    ("pstore-list", ["ls", "-la", "/sys/fs/pstore"]),
    ("watchdog-status", ["sh", "-c",
                         "for d in /sys/class/watchdog/watchdog*; do [ -d \"$d\" ] || continue; "
                         "echo \"== $d\"; for f in identity state timeout nowayout bootstatus; do "
                         "echo \"$f: $(cat \"$d/$f\" 2>/dev/null)\"; done; done"]),
    ("thermal-zones", ["sh", "-c",
                       "for z in /sys/class/thermal/thermal_zone*; do [ -d \"$z\" ] || continue; "
                       "echo \"$z $(cat \"$z/type\" 2>/dev/null) $(cat \"$z/temp\" 2>/dev/null)\"; done"]),
    ("power-supply", ["sh", "-c",
                      "for d in /sys/class/power_supply/*; do [ -d \"$d\" ] || continue; "
                      "echo \"== $d\"; for f in type voltage_now capacity status; do "
                      "echo \"$f: $(cat \"$d/$f\" 2>/dev/null)\"; done; done"]),
    ("last-boots", ["last", "-x", "-n", "20"]),
)


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run_command(args, timeout=6):
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
        output = result.stdout or b""
        text = output.decode("utf-8", errors="replace")
        if len(text) > MAX_COMMAND_OUTPUT:
            text = text[:MAX_COMMAND_OUTPUT] + "\n[truncated]\n"
        return result.returncode, text
    except FileNotFoundError:
        return -1, "command not available: " + " ".join(args)
    except subprocess.TimeoutExpired:
        return -2, "command timed out: " + " ".join(args)
    except OSError as exc:
        return -3, "command failed: " + str(exc)


def journal_since_for_file(transport_path):
    """Prefer the current CarWith session start, then a relative window.

    journalctl's --since @epoch is far cheaper than dumping thousands of
    boot-time lines, but old journalctl versions may reject it, so the
    collector retries without --since when needed.
    """
    try:
        data = json.loads(Path(transport_path).read_text(encoding="utf-8"))
        started = data.get("startedAt")
        if isinstance(started, (int, float)) and not isinstance(started, bool) and started > 0:
            return "@%d" % int(started / 1000 - 120)
    except (OSError, ValueError, TypeError):
        pass
    return "-800s"


def expand_journal_since(args, since):
    expanded = []
    for arg in args:
        if arg == "__SINCE__":
            expanded.extend(["--since", since])
        else:
            expanded.append(arg)
    return expanded


class DiagCollector:
    def __init__(
        self,
        root="/",
        runtime_dir=DEFAULT_RUNTIME_DIR,
        config_dir=DEFAULT_CONFIG_DIR,
        tool_dir=DEFAULT_TOOL_DIR,
        output=DEFAULT_OUTPUT,
        commands=None,
        runner=None,
        clock=None,
        light=False,
        state_dir=None,
        boots_dir=None,
    ):
        self.root = Path(root)
        self.runtime_dir = Path(runtime_dir)
        self.config_dir = Path(config_dir)
        self.tool_dir = Path(tool_dir)
        self.output = Path(output)
        self.commands = DEFAULT_COMMANDS if commands is None else tuple(commands)
        self.runner = runner or _run_command
        self.clock = clock or _now_iso
        self.light = bool(light)
        self.state_dir = Path(state_dir) if state_dir else (self.config_dir / "diagnostics" / "bootstate")
        self.boots_dir = Path(boots_dir) if boots_dir else (self.config_dir / "diagnostics" / "boots")
        self.files = {}
        self.skipped = []

    def _resolve(self, logical):
        text = str(logical).replace("\\", "/")
        if text.startswith("/"):
            relative = Path(*[part for part in text.split("/") if part])
        else:
            relative = Path(logical)
        return self.root / relative

    def _add_bytes(self, arcname, data):
        self.files[arcname] = data

    def _add_file(self, logical, arcname=None, max_bytes=MAX_FILE_BYTES, truncate=False):
        path = self._resolve(logical)
        try:
            info = path.lstat()
        except OSError:
            self.skipped.append(str(logical))
            return
        if not os.path.isfile(str(path)) or os.path.islink(str(path)):
            self.skipped.append(str(logical))
            return
        if info.st_size > max_bytes and not truncate:
            self.skipped.append(str(logical) + " (too large)")
            return
        try:
            if info.st_size > max_bytes:
                with path.open("rb") as stream:
                    data = stream.read(max_bytes) + b"\n[truncated]\n"
            else:
                data = path.read_bytes()
        except OSError:
            self.skipped.append(str(logical))
            return
        if arcname is None:
            try:
                relative = path.relative_to(self.root)
            except ValueError:
                relative = Path(*[part for part in str(path).replace("\\", "/").split("/") if part])
            arcname = "files/" + relative.as_posix()
        self._add_bytes(arcname, data)

    def _add_glob(self, logical_dir, pattern, max_bytes=MAX_FILE_BYTES, limit=64):
        directory = self._resolve(logical_dir)
        if not directory.is_dir():
            return
        count = 0
        for path in sorted(directory.glob(pattern)):
            if count >= limit:
                break
            logical = logical_dir / path.name
            self._add_file(logical, max_bytes=max_bytes)
            count += 1

    def _collect_files(self):
        single = [
            self.config_dir / "config.json",
            self.config_dir / "media-config.json",
            self.config_dir / "auto-connect.json",
            self.config_dir / "layout.json",
            self.runtime_dir / "status.json",
            self.runtime_dir / "knob.json",
            self.runtime_dir / "nav.json",
            self.runtime_dir / "nav-icon.png",
            self.runtime_dir / "nav-icon.jpg",
            self.runtime_dir / "protocol.json",
            self.runtime_dir / "transport.json",
            self.runtime_dir / "media.json",
            self.runtime_dir / "media-cover.bin",
            self.runtime_dir / "vehicle.json",
            self.runtime_dir / "vehicle-extra.json",
            self.runtime_dir / "mediasource.json",
            self.runtime_dir / "debug-api.json",
            self.runtime_dir / "hud.json",
            self.runtime_dir / "lanes.json",
            self.runtime_dir / "eta.json",
            self.runtime_dir / "vision.json",
            self.runtime_dir / "cluster-eta.json",
            self.runtime_dir / "someip" / "generator.json",
            self.config_dir / "display-state.json",
            self.config_dir / "vision-config.json",
            self.config_dir / "hud-tuning.json",
            self.config_dir / "hud-maneuver-map.json",
            Path("/etc/systemd/system/carlife.service.d/99-carwith-display.conf"),
            Path("/run/owner-carlife-wireless/trace.log"),
            Path("/run/mgu-uplink/status.json"),
            Path("/proc/net/arp"),
            Path("/proc/net/dev"),
            Path("/proc/net/route"),
            self.tool_dir / "component.json",
        ]
        for item in single:
            if self.light and Path(str(item)).name in LIGHT_SKIP_FILES:
                self.skipped.append(str(item) + " (light)")
                continue
            self._add_file(item)
        self._add_file(Path("/run/cluster-render/status.txt"),
                       max_bytes=STATUS_TXT_MAX_BYTES, truncate=True)
        self._add_glob(self.runtime_dir / "discovery", "*.json")
        self._add_glob(self.runtime_dir, "*.log")
        self._add_glob(Path("/dev/shm/mgu-hud"), "*.json", max_bytes=SMALL_JSON_MAX_BYTES)
        self._add_eta_templates_summary()
        self._add_glob(Path("/var/opt/mgu-uplink/uids.d"), "*", max_bytes=4096)
        captures = self._resolve(self.config_dir / "captures")
        if self.light:
            if captures.is_dir():
                self.skipped.append(str(self.config_dir / "captures") + " (light)")
        elif captures.is_dir():
            total = 0
            for path in sorted(captures.rglob("*")):
                if not path.is_file() or total >= MAX_CAPTURE_TOTAL:
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                if size > MAX_FILE_BYTES and not path.name.startswith("transport-"):
                    continue
                logical = self.config_dir / "captures" / path.relative_to(captures)
                self._add_file(logical, max_bytes=MAX_FILE_BYTES, truncate=True)
                total += min(size, MAX_FILE_BYTES)

    def _eta_templates_file_summary(self, logical, path):
        """File-derived part of the eta-templates summary, cached by (mtime_ns, size)."""
        summary = {"path": str(logical), "present": False, "note": "template data not collected"}
        try:
            info = path.lstat()
        except OSError:
            summary["skipped"] = "missing"
            return summary
        if not (os.path.isfile(str(path)) and not os.path.islink(str(path)) and info.st_size <= 4 * 1024 * 1024):
            summary["skipped"] = "missing, symlink or too large"
            return summary
        try:
            cache_key = (int(info.st_mtime_ns), int(info.st_size))
        except (AttributeError, OSError, ValueError):
            cache_key = None
        path_key = str(path)
        if cache_key is not None:
            with _ETA_SUMMARY_LOCK:
                cached = _ETA_SUMMARY_CACHE.get(path_key)
            if cached is not None and cached.get("key") == cache_key:
                return dict(cached.get("summary") or {})
        try:
            raw = path.read_bytes()
        except OSError:
            summary["skipped"] = "missing"
            return summary
        summary["present"] = True
        summary["bytes"] = len(raw)
        summary["sha256"] = hashlib.sha256(raw).hexdigest()
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            doc = None
        if isinstance(doc, dict):
            chars = doc.get("chars")
            templates = doc.get("templates")
            summary["version"] = doc.get("version")
            summary["width"] = doc.get("width")
            summary["height"] = doc.get("height")
            summary["charsCount"] = len(chars) if isinstance(chars, list) else 0
            summary["templatesCount"] = len(templates) if isinstance(templates, dict) else 0
            summary["docHash"] = doc.get("hash") if isinstance(doc.get("hash"), str) else ""
        else:
            summary["parseError"] = "invalid json"
        if cache_key is not None:
            with _ETA_SUMMARY_LOCK:
                if len(_ETA_SUMMARY_CACHE) >= _ETA_SUMMARY_CACHE_MAX:
                    try:
                        _ETA_SUMMARY_CACHE.pop(next(iter(_ETA_SUMMARY_CACHE)))
                    except (StopIteration, KeyError):
                        pass
                _ETA_SUMMARY_CACHE[path_key] = {"key": cache_key, "summary": dict(summary)}
        return summary

    def _add_eta_templates_summary(self):
        """Summary of eta-templates.json only (never the template data)."""
        logical = self.config_dir / "eta-templates.json"
        path = self._resolve(logical)
        summary = self._eta_templates_file_summary(logical, path)
        vision_path = self._resolve(self.runtime_dir / "vision.json")
        try:
            vision = json.loads(vision_path.read_text(encoding="utf-8"))
            eta = vision.get("eta") if isinstance(vision, dict) and isinstance(vision.get("eta"), dict) else {}
            summary["runtime"] = {
                "templatesLoaded": bool(eta.get("templatesLoaded")),
                "templatesSource": str(eta.get("templatesSource") or ""),
                "templatesError": str(eta.get("templatesError") or ""),
                "lastDetail": str(eta.get("lastDetail") or "")[:160],
            }
        except (OSError, ValueError):
            summary["runtime"] = None
        arcname = "files/" + str(self.config_dir / "eta-templates.summary.json").replace("\\", "/").lstrip("/")
        self._add_bytes(arcname, (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def _journal_since(self):
        """Prefer the current CarWith session start, then a relative window.

        journalctl's --since @epoch is far cheaper than dumping thousands of
        boot-time lines, but old journalctl versions may reject it, so the
        caller retries with -n 3000 (or 600 when the command already limits
        lines with -n 400).
        """
        return journal_since_for_file(self._resolve(self.runtime_dir / "transport.json"))

    def _with_journal_since(self, args):
        return expand_journal_since(args, self._journal_since())

    def _collect_bootstate(self):
        """Bootstate heartbeat/archive summary + previous-boot state/tail files."""
        state_resolved = self._resolve(self.state_dir)
        boots_resolved = self._resolve(self.boots_dir)
        current = boot_state_mod.load_current(state_resolved)
        previous = boot_state_mod.load_previous_boot(state_resolved, boots_dir=boots_resolved)
        archives = boot_state_mod.boots_index(state_resolved, boots_dir=boots_resolved)
        previous_summary = {
            "available": bool(previous.get("available")),
            "error": previous.get("error") or "",
            "bootId": previous.get("bootId") or "",
            "gapSeconds": previous.get("gapSeconds"),
            "archivedAt": previous.get("archivedAt"),
            "state": previous.get("state"),
            "kernelTailBytes": len((previous.get("kernelTail") or "").encode("utf-8", "replace")),
            "kernelTailTruncated": False,
        }
        tail = previous.get("kernelTail")
        if isinstance(tail, str) and tail.strip():
            tail_out = system_diag_mod.truncate_text(tail, PREVIOUS_BOOT_TAIL_MAX_BYTES, keep="tail")
            previous_summary["kernelTailTruncated"] = tail_out != tail
            self._add_bytes("previous-boot-kernel-tail.txt", tail_out.encode("utf-8", "replace"))
        self._add_bytes(
            "previous-boot-state.json",
            (json.dumps(previous_summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8", "replace"),
        )
        bootstate_doc = {
            "available": current is not None or bool(previous.get("available")),
            "error": "" if (current is not None or previous.get("available")) else (
                "no bootstate data: " + str(previous.get("error") or "missing")
            ),
            "stateDir": str(self.state_dir),
            "bootsDir": str(self.boots_dir),
            "currentPresent": current is not None,
            "current": current,
            "previousBootId": previous.get("bootId") or "",
            "gapSeconds": previous.get("gapSeconds"),
            "archives": archives,
        }
        self._add_bytes(
            "bootstate.json",
            (json.dumps(bootstate_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8", "replace"),
        )

    def _collect_commands(self):
        for name, args in self.commands:
            if self.light and name in LIGHT_SKIP_COMMANDS:
                self.skipped.append("commands/" + name + " (light)")
                continue
            run_args = list(args)
            used_since = "__SINCE__" in run_args
            if used_since:
                run_args = self._with_journal_since(run_args)
            code, text = self.runner(run_args)
            if used_since and code != 0:
                fallback = []
                skip = False
                for arg in run_args:
                    if skip:
                        skip = False
                        continue
                    if arg == "--since":
                        skip = True
                        continue
                    fallback.append(arg)
                if "-n" in fallback:
                    idx = fallback.index("-n")
                    if idx + 1 < len(fallback):
                        fallback[idx + 1] = JOURNAL_SINCE_FALLBACK_LINES
                    else:
                        fallback.append(JOURNAL_SINCE_FALLBACK_LINES)
                else:
                    fallback.extend(["-n", JOURNAL_FALLBACK_LINES])
                code, fallback_text = self.runner(fallback)
                text = text + "\n$ " + " ".join(fallback) + "\n[exit {}]\n{}\n".format(code, fallback_text)
            body = "$ {}\n[exit {}]\n{}\n".format(" ".join(run_args), code, text)
            self._add_bytes("commands/{}.txt".format(name), body.encode("utf-8", errors="replace"))

    def _metadata(self):
        version = "unknown"
        component = self._resolve(self.tool_dir / "component.json")
        try:
            version = json.loads(component.read_text(encoding="utf-8")).get("version", "unknown")
        except Exception:
            pass
        return {
            "generator": "carwith-receiver/diag",
            "generatedAt": self.clock(),
            "toolVersion": version,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "root": str(self.root),
            "files": sorted(self.files),
            "skipped": sorted(set(self.skipped)),
        }

    def collect(self, light=None):
        self.files = {}
        self.skipped = []
        if light is not None:
            self.light = bool(light)
        self._collect_files()
        self._collect_bootstate()
        self._collect_commands()
        readme = (
            "CarWith diagnostics bundle\n"
            "Contents: config/status/nav/protocol/discovery/media/vehicle files, network/firewall/systemd output and logs.\n"
            "Also includes hud.json/lanes.json/eta.json/vision.json/cluster-eta.json diagnostics, "
            "cluster-render status.txt, vision-config.json, hud-tuning.json, hud-maneuver-map.json, "
            "/dev/shm/mgu-hud claim files and an eta-templates.json summary (sha256/chars/loaded only).\n"
            "Reboot evidence: bootstate.json, previous-boot-state.json (last heartbeat of the previous boot), "
            "previous-boot-kernel-tail.txt (<=16 KiB), plus commands for previous/current boot critical kernel "
            "lines, journal storage, pstore, watchdog, thermal zones, power supply and last -x.\n"
            "Raw screen frames, calibration crops (calib/) and full OCR template data are not collected.\n"
            "pstore entries (/sys/fs/pstore) may contain fragments of kernel memory; treat the whole bundle as private.\n"
            "May contain road names, media metadata, device addresses or MAC addresses.\n"
            "Treat as private and delete after debugging.\n"
        )
        self.files["README.txt"] = readme.encode("utf-8")
        meta = self._metadata()
        meta["files"] = sorted(self.files) + ["README.txt", "meta.json"]
        self.files["meta.json"] = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

        self.output.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(str(self.output.parent), 0o700)
        except OSError:
            pass
        temporary = self.output.with_name(self.output.name + ".tmp-" + str(os.getpid()))
        try:
            with temporary.open("wb") as raw:
                with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
                    with tarfile_open(gz) as archive:
                        for name in sorted(self.files):
                            data = self.files[name]
                            info = tarfile_info(name, data)
                            archive.addfile(info, io.BytesIO(data))
                raw.flush()
                os.fsync(raw.fileno())
            try:
                os.chmod(str(temporary), 0o600)
            except OSError:
                pass
            os.replace(str(temporary), str(self.output))
        finally:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass
        return self.output


def tarfile_open(fileobj):
    import tarfile
    return tarfile.open(fileobj=fileobj, mode="w", format=tarfile.USTAR_FORMAT)


def tarfile_info(name, data):
    import tarfile
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o644
    info.uid = 0
    info.gid = 0
    info.mtime = 0
    return info


def collect_bundle(output=None, root="/", runtime_dir=DEFAULT_RUNTIME_DIR,
                   config_dir=DEFAULT_CONFIG_DIR, tool_dir=DEFAULT_TOOL_DIR,
                   commands=None, runner=None, quiet=False, light=False,
                   state_dir=None, boots_dir=None):
    collector = DiagCollector(
        root=root,
        runtime_dir=runtime_dir,
        config_dir=config_dir,
        tool_dir=tool_dir,
        output=output or DEFAULT_OUTPUT,
        commands=commands,
        runner=runner,
        light=light,
        state_dir=state_dir,
        boots_dir=boots_dir,
    )
    result = collector.collect()
    if not quiet:
        print(str(result))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--root", default="/")
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG_DIR)
    parser.add_argument("--tool-dir", type=Path, default=DEFAULT_TOOL_DIR)
    parser.add_argument("--state-dir", type=Path, default=None,
                        help="bootstate dir (default: <config-dir>/diagnostics/bootstate)")
    parser.add_argument("--boots-dir", type=Path, default=None,
                        help="boots archive dir (default: <config-dir>/diagnostics/boots)")
    parser.add_argument("--light", action="store_true",
                        help="light bundle: skip captures/images/configs and heavy commands")
    parser.add_argument("--no-commands", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    collector = DiagCollector(
        root=args.root,
        runtime_dir=args.runtime_dir,
        config_dir=args.config_dir,
        tool_dir=args.tool_dir,
        output=args.output,
        commands=() if args.no_commands else None,
        light=args.light,
        state_dir=args.state_dir,
        boots_dir=args.boots_dir,
    )
    try:
        path = collector.collect()
    except Exception as exc:
        print("carwith-diag: " + str(exc), file=sys.stderr)
        return 1
    if not args.quiet:
        print(str(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
