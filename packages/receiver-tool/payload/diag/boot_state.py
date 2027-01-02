"""Persist the last-known boot state and archive the state of the previous boot.

Standard library only (Python 3.12 compatible, no third-party imports).

Why: on the head unit the journal is volatile/rotated and often only keeps the
current boot, so ``journalctl -b -1`` has no data after an unexpected reboot.
The netd daemon writes a tiny heartbeat (uptime, load, memory, OOM count,
thermal max, kernel tail) to ``/var/opt/carwith/diagnostics/bootstate`` every
300 s (heartbeat granularity coarser than the old 60 s; the kernel tail
prefers ``dmesg`` with a 60 s cache and falls back to ``journalctl``).
When ``/proc/sys/kernel/random/boot_id`` changes, the previous heartbeat
state and its kernel tail are archived to
``/var/opt/carwith/diagnostics/boots/<oldBootId>/`` (kept: newest 3 archives,
total <= 1 MiB) and a fresh current state is written.

Every helper is best-effort: missing files/commands or write failures never
raise; they return empty values, ``available: False`` or an ``error`` string.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

DEFAULT_DIAG_DIR = Path("/var/opt/carwith/diagnostics")
DEFAULT_STATE_DIR = DEFAULT_DIAG_DIR / "bootstate"
DEFAULT_BOOTS_DIR = DEFAULT_DIAG_DIR / "boots"

STATE_FILE = "current.json"
KERNEL_TAIL_FILE = "kernel-tail.txt"
ARCHIVE_STATE_FILE = "state.json"
ARCHIVE_TAIL_FILE = "kernel-tail.txt"

MAX_KERNEL_TAIL_BYTES = 128 * 1024
MAX_ARCHIVES = 3
MAX_ARCHIVE_BYTES = 1024 * 1024
# read_kernel_tail result cache: heartbeats/other callers within this window
# reuse the last command output instead of re-running dmesg/journalctl.
KERNEL_TAIL_CACHE_S = 60.0
_KERNEL_TAIL_CACHE = {"key": None, "at": 0.0, "text": ""}

STATE_DIR_MODE = 0o750
ARCHIVE_DIR_MODE = 0o750
FILE_MODE = 0o640

BOOT_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_UNSET = object()
_WRITE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# /proc & /sys readers (best-effort, never raise)
# ---------------------------------------------------------------------------

def _read_text(path, limit=None):
    try:
        with open(str(path), "r", encoding="utf-8", errors="replace") as stream:
            return stream.read(limit) if limit else stream.read()
    except (OSError, ValueError):
        return None


def boot_id():
    """Current kernel boot id (/proc/sys/kernel/random/boot_id), "" on failure."""
    text = _read_text("/proc/sys/kernel/random/boot_id", 256)
    return text.strip() if text else ""


def uptime_seconds():
    """Seconds since boot from /proc/uptime, or None when unavailable."""
    text = _read_text("/proc/uptime", 256)
    if not text:
        return None
    try:
        return float(text.split()[0])
    except (ValueError, IndexError):
        return None


def read_loadavg():
    empty = {"one": None, "five": None, "fifteen": None}
    text = _read_text("/proc/loadavg", 256)
    if not text:
        return empty
    parts = text.split()
    try:
        return {"one": float(parts[0]), "five": float(parts[1]), "fifteen": float(parts[2])}
    except (ValueError, IndexError):
        return empty


def read_mem():
    empty = {"memFreeKb": None, "memAvailableKb": None, "swapFreeKb": None, "swapTotalKb": None}
    text = _read_text("/proc/meminfo", 64 * 1024)
    if not text:
        return empty
    values = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            try:
                values[parts[0][:-1]] = int(parts[1])
            except ValueError:
                continue
    return {
        "memFreeKb": values.get("MemFree"),
        "memAvailableKb": values.get("MemAvailable"),
        "swapFreeKb": values.get("SwapFree"),
        "swapTotalKb": values.get("SwapTotal"),
    }


def read_oom_kill():
    text = _read_text("/proc/vmstat", 512 * 1024)
    if not text:
        return None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "oom_kill":
            try:
                return int(parts[1])
            except ValueError:
                return None
    return None


def temp_to_celsius(value):
    """Convert a sysfs thermal temp value (millidegrees) to Celsius (or None).

    Kernel thermal_zone temp is in millidegrees Celsius. Values below 1000 are
    treated as already in Celsius so synthetic/small inputs remain sensible.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        return None
    if abs(number) >= 1000:
        number = number / 1000.0
    return round(number, 1)


def read_thermal_max():
    """Max thermal zone temperature in Celsius, or None when unavailable."""
    best = None
    try:
        paths = sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp"))
    except OSError:
        return None
    for path in paths[:32]:
        raw = _read_text(path, 64)
        celsius = temp_to_celsius(raw)
        if celsius is not None and (best is None or celsius > best):
            best = celsius
    return round(best, 1) if best is not None else None


def _tail_lines(text, max_lines):
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return ""
    return "\n".join(lines[-max_lines:]) + "\n"


def _run_tail_command(args, max_lines, timeout=3.0):
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    if result.returncode != 0:
        return ""
    text = (result.stdout or b"").decode("utf-8", errors="replace")
    return _tail_lines(text, max_lines)


def clear_kernel_tail_cache():
    """Reset the read_kernel_tail cache (tests / boot change diagnostics)."""
    _KERNEL_TAIL_CACHE.update({"key": None, "at": 0.0, "text": ""})


def read_kernel_tail(max_lines=120, prefer_dmesg=True, now_s=None, use_cache=True):
    """Recent kernel log tail for the current boot.

    Prefers ``dmesg`` (cheap, no journal round-trip) and falls back to
    ``journalctl -b 0 -k`` when dmesg is restricted/unavailable; returns ""
    when both fail. Results are cached for KERNEL_TAIL_CACHE_S seconds per
    (limit, prefer_dmesg) so repeated heartbeats within a minute reuse the
    previous text instead of re-running the command.
    """
    try:
        limit = max(1, int(max_lines))
    except (TypeError, ValueError):
        limit = 120
    key = (limit, bool(prefer_dmesg))
    now = time.time() if now_s is None else float(now_s)
    if use_cache:
        cached = _KERNEL_TAIL_CACHE
        if cached.get("key") == key and 0.0 <= now - float(cached.get("at", 0.0)) < KERNEL_TAIL_CACHE_S:
            return str(cached.get("text") or "")
    text = ""
    if prefer_dmesg:
        text = _run_tail_command(["dmesg"], limit)
    if not text:
        text = _run_tail_command(
            ["journalctl", "-b", "0", "-k", "--no-pager", "-n", str(limit), "-o", "short-iso"],
            limit,
        )
    if use_cache:
        _KERNEL_TAIL_CACHE.update({"key": key, "at": now, "text": text})
    return text


# ---------------------------------------------------------------------------
# Paths & state snapshot
# ---------------------------------------------------------------------------

def state_paths(state_dir=None, boots_dir=None):
    state = Path(state_dir) if state_dir else DEFAULT_STATE_DIR
    boots = Path(boots_dir) if boots_dir else (state.parent / "boots")
    return {
        "stateDir": state,
        "bootsDir": boots,
        "current": state / STATE_FILE,
        "kernelTail": state / KERNEL_TAIL_FILE,
    }


def snapshot(
    now_ms=None,
    boot_id_value=_UNSET,
    uptime=_UNSET,
    loadavg=_UNSET,
    mem=_UNSET,
    oom_kill=_UNSET,
    thermal_max=_UNSET,
):
    """Assemble the heartbeat state document (version 1)."""
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    now_sec = float(now_ms) / 1000.0
    bid = boot_id() if boot_id_value is _UNSET else (boot_id_value or "")
    up = uptime_seconds() if uptime is _UNSET else uptime
    la = read_loadavg() if loadavg is _UNSET else loadavg
    mm = read_mem() if mem is _UNSET else mem
    oom = read_oom_kill() if oom_kill is _UNSET else oom_kill
    thermal = read_thermal_max() if thermal_max is _UNSET else thermal_max
    valid_up = isinstance(up, (int, float)) and not isinstance(up, bool)
    if valid_up:
        boot_time = round(now_sec - float(up), 3)
        uptime_out = round(float(up), 3)
    else:
        # bootTimeEpoch is derived from uptime (monotonic), not from RTC math.
        boot_time = None
        uptime_out = None
    return {
        "version": 1,
        "bootId": bid,
        "bootTimeEpoch": boot_time,
        "capturedAt": int(now_ms),
        "uptimeSeconds": uptime_out,
        "loadavg": la,
        "mem": mm,
        "oomKill": oom,
        "thermalMaxC": thermal,
    }


# ---------------------------------------------------------------------------
# Atomic file helpers
# ---------------------------------------------------------------------------

def _ensure_dir(path, mode=STATE_DIR_MODE):
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(str(path), mode)
        except OSError:
            pass
    except OSError:
        pass


def _fsync_dir(path):
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _atomic_write_bytes(path, data, mode=FILE_MODE):
    path = Path(path)
    _ensure_dir(path.parent)
    temporary = path.with_name(
        path.name + ".tmp-" + str(os.getpid()) + "-" + str(threading.get_ident())
    )
    try:
        with _WRITE_LOCK:
            with open(str(temporary), "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.chmod(str(temporary), mode)
            except OSError:
                pass
            os.replace(str(temporary), str(path))
        _fsync_dir(path.parent)
        return True
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return False


def _write_json(path, document):
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    return _atomic_write_bytes(path, text.encode("utf-8", "replace"))


def read_json_file(path):
    """Read a JSON object from path; None when missing or invalid."""
    try:
        with open(str(path), "r", encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def truncate_tail_text(text, max_bytes=MAX_KERNEL_TAIL_BYTES):
    """Keep the last max_bytes of text (UTF-8 safe, drops a partial first line)."""
    if not isinstance(text, str) or not text:
        return ""
    raw = text.encode("utf-8", "replace")
    if len(raw) <= max_bytes:
        return text
    raw = raw[-max_bytes:]
    cut = raw.decode("utf-8", "ignore")
    index = cut.find("\n")
    if 0 <= index < len(cut) - 1:
        cut = cut[index + 1:]
    return cut


# ---------------------------------------------------------------------------
# Current / previous boot state
# ---------------------------------------------------------------------------

def load_current(state_dir=None):
    paths = state_paths(state_dir)
    return read_json_file(paths["current"])


def load_current_kernel_tail(state_dir=None):
    paths = state_paths(state_dir)
    return _read_text(paths["kernelTail"])


def _archive_name(boot_id_value):
    raw = str(boot_id_value or "")
    name = BOOT_ID_SAFE_RE.sub("_", raw).strip("._-")
    if not name:
        digest = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:12]
        name = "unknown-" + digest
    return name[:128]


def _dir_size(path):
    total = 0
    try:
        for base, _dirs, files in os.walk(str(path)):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _boot_archives(boots_root):
    """Archive directories under boots_root sorted oldest -> newest by mtime."""
    items = []
    try:
        entries = list(Path(boots_root).iterdir())
    except OSError:
        return items
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        items.append({"path": entry, "bootId": entry.name, "mtime": mtime})
    items.sort(key=lambda item: (item["mtime"], item["bootId"]))
    return items


def _rotate_boots(boots_root, keep=MAX_ARCHIVES, max_total=MAX_ARCHIVE_BYTES):
    """Keep the newest ``keep`` archives and bound total bytes to ``max_total``."""
    try:
        keep = max(1, int(keep))
        max_total = max(0, int(max_total))
    except (TypeError, ValueError):
        return
    archives = _boot_archives(boots_root)
    while len(archives) > 1:
        total = sum(_dir_size(item["path"]) for item in archives)
        if len(archives) <= keep and total <= max_total:
            break
        oldest = archives.pop(0)
        try:
            shutil.rmtree(str(oldest["path"]))
        except OSError:
            pass


def _archive_previous(current, old_tail, boots_root, result):
    """Archive ``current``/``old_tail`` under boots/<oldBootId>/ (idempotent)."""
    old_id = str(current.get("bootId") or "")
    if not old_id:
        return False
    target = boots_root / _archive_name(old_id)
    result["previousBootId"] = old_id
    result["previousBootLastState"] = current
    result["previousBootKernelTail"] = old_tail if old_tail is not None else None
    result["archivedTo"] = str(target)
    existing = read_json_file(target / ARCHIVE_STATE_FILE)
    if existing is None:
        _ensure_dir(target, ARCHIVE_DIR_MODE)
        if not _write_json(target / ARCHIVE_STATE_FILE, current):
            result["error"] = "failed to archive previous boot state"
        if old_tail:
            if not _atomic_write_bytes(target / ARCHIVE_TAIL_FILE, old_tail.encode("utf-8", "replace")):
                result["error"] = (
                    (result["error"] + "; ") if result["error"] else ""
                ) + "failed to archive previous boot kernel tail"
    else:
        # Already archived (e.g. crash after archiving but before current.json
        # was rewritten): keep the existing archive and report its state.
        result["previousBootLastState"] = existing
        existing_tail = _read_text(target / ARCHIVE_TAIL_FILE)
        if existing_tail is not None:
            result["previousBootKernelTail"] = existing_tail
    return True


def record_heartbeat(
    state_dir=None,
    now_ms=None,
    kernel_tail_provider=None,
    rotate=True,
    boots_dir=None,
    boot_id_value=None,
    uptime=None,
):
    """Record the current boot heartbeat and archive a previous boot if changed.

    Returns a dict with:
      bootChanged, previousBootId, previousBootLastState,
      previousBootKernelTail, archivedTo, error
    """
    result = {
        "bootChanged": False,
        "previousBootId": "",
        "previousBootLastState": None,
        "previousBootKernelTail": None,
        "archivedTo": None,
        "error": "",
    }
    try:
        paths = state_paths(state_dir, boots_dir)
        state_path = paths["stateDir"]
        boots_root = paths["bootsDir"]
        if now_ms is None:
            now_ms = int(time.time() * 1000)
        if boot_id_value is None:
            boot_id_value = boot_id()
        _ensure_dir(state_path, STATE_DIR_MODE)
        old_state = read_json_file(paths["current"])
        old_tail = _read_text(paths["kernelTail"])
        boot_changed = False
        if (
            isinstance(old_state, dict)
            and old_state.get("bootId")
            and boot_id_value
            and str(old_state["bootId"]) != str(boot_id_value)
        ):
            boot_changed = _archive_previous(old_state, old_tail, boots_root, result)
            if boot_changed:
                result["bootChanged"] = True
                if rotate:
                    _rotate_boots(boots_root)
        snap_kwargs = {"now_ms": now_ms, "boot_id_value": boot_id_value}
        if uptime is not None:
            snap_kwargs["uptime"] = uptime
        current_state = snapshot(**snap_kwargs)
        if not _write_json(paths["current"], current_state):
            result["error"] = (
                (result["error"] + "; ") if result["error"] else ""
            ) + "failed to write current boot state"
        new_tail = None
        try:
            if kernel_tail_provider is not None:
                new_tail = kernel_tail_provider()
            else:
                new_tail = read_kernel_tail(120)
        except Exception:
            new_tail = None
        if isinstance(new_tail, str) and new_tail.strip():
            new_tail = truncate_tail_text(new_tail)
            if new_tail != old_tail or not paths["kernelTail"].exists():
                if not _atomic_write_bytes(paths["kernelTail"], new_tail.encode("utf-8", "replace")):
                    result["error"] = (
                        (result["error"] + "; ") if result["error"] else ""
                    ) + "failed to write kernel tail"
        elif boot_changed and old_tail:
            # New boot has no kernel tail yet: do not leave the old boot's tail
            # next to the new current.json.
            _atomic_write_bytes(paths["kernelTail"], b"")
        return result
    except Exception as exc:  # pragma: no cover - defensive
        result["error"] = (
            (result["error"] + "; ") if result["error"] else ""
        ) + (str(exc) or exc.__class__.__name__)
        return result


def boots_index(state_dir=None, boots_dir=None):
    """Index of archived previous boots, newest first."""
    paths = state_paths(state_dir, boots_dir)
    items = []
    for archive in reversed(_boot_archives(paths["bootsDir"])):
        directory = archive["path"]
        state_obj = read_json_file(directory / ARCHIVE_STATE_FILE)
        try:
            state_bytes = (directory / ARCHIVE_STATE_FILE).stat().st_size
        except OSError:
            state_bytes = 0
        tail_path = directory / ARCHIVE_TAIL_FILE
        try:
            tail_bytes = tail_path.stat().st_size
        except OSError:
            tail_bytes = 0
        items.append({
            "bootId": archive["bootId"],
            "mtimeMs": int(archive["mtime"] * 1000),
            "statePresent": isinstance(state_obj, dict),
            "stateBytes": int(state_bytes),
            "kernelTailBytes": int(tail_bytes),
            "capturedAt": state_obj.get("capturedAt") if isinstance(state_obj, dict) else None,
            "bootIdInState": state_obj.get("bootId") if isinstance(state_obj, dict) else None,
            "path": str(directory),
        })
    return items


def _gap_seconds(state_dir, prev_state, current_boot_id, uptime, now_sec):
    """Seconds between previous heartbeat capture and the new boot time.

    New bootTimeEpoch is derived from the monotonic uptime (now - uptime), so
    RTC jumps do not create huge/negative gaps; the result is clamped to >= 0.
    """
    if not isinstance(prev_state, dict):
        return None
    captured = prev_state.get("capturedAt")
    if not isinstance(captured, (int, float)) or isinstance(captured, bool) or captured <= 0:
        return None
    if current_boot_id is _UNSET:
        current_boot_id = boot_id()
    new_boot_time = None
    current = load_current(state_dir)
    if (
        isinstance(current, dict)
        and current.get("bootId")
        and current_boot_id
        and str(current.get("bootId")) == str(current_boot_id)
    ):
        value = current.get("bootTimeEpoch")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            new_boot_time = float(value)
    if new_boot_time is None:
        up = uptime_seconds() if uptime is _UNSET else uptime
        now = time.time() if now_sec is _UNSET else now_sec
        if (
            isinstance(up, (int, float))
            and not isinstance(up, bool)
            and isinstance(now, (int, float))
            and not isinstance(now, bool)
        ):
            new_boot_time = float(now) - float(up)
    if new_boot_time is None:
        return None
    gap = new_boot_time - float(captured) / 1000.0
    return round(max(0.0, gap), 3)


def load_previous_boot(
    state_dir=None,
    boots_dir=None,
    current_boot_id=_UNSET,
    uptime=_UNSET,
    now_sec=_UNSET,
):
    """Load the newest archived previous-boot state.

    Returns {available, error, bootId, state, kernelTail, gapSeconds, archivedAt}.
    """
    result = {
        "available": False,
        "error": "",
        "bootId": "",
        "state": None,
        "kernelTail": None,
        "gapSeconds": None,
        "archivedAt": None,
    }
    try:
        paths = state_paths(state_dir, boots_dir)
        archives = _boot_archives(paths["bootsDir"])
        if not archives:
            result["error"] = "no archived previous boot under " + str(paths["bootsDir"])
            return result
        latest = archives[-1]
        state_obj = read_json_file(latest["path"] / ARCHIVE_STATE_FILE)
        tail = _read_text(latest["path"] / ARCHIVE_TAIL_FILE)
        result["bootId"] = latest["bootId"]
        result["state"] = state_obj
        result["kernelTail"] = tail
        result["archivedAt"] = int(latest["mtime"] * 1000)
        result["available"] = state_obj is not None or tail is not None
        if not result["available"]:
            result["error"] = "newest archive is empty: " + str(latest["path"])
        result["gapSeconds"] = _gap_seconds(
            paths["stateDir"], state_obj, current_boot_id, uptime, now_sec
        )
        return result
    except Exception as exc:  # pragma: no cover - defensive
        result["error"] = str(exc) or exc.__class__.__name__
        return result


__all__ = [
    "DEFAULT_DIAG_DIR",
    "DEFAULT_STATE_DIR",
    "DEFAULT_BOOTS_DIR",
    "boot_id",
    "uptime_seconds",
    "read_loadavg",
    "read_mem",
    "read_oom_kill",
    "read_thermal_max",
    "read_kernel_tail",
    "clear_kernel_tail_cache",
    "KERNEL_TAIL_CACHE_S",
    "snapshot",
    "record_heartbeat",
    "load_previous_boot",
    "load_current",
    "load_current_kernel_tail",
    "boots_index",
    "state_paths",
    "truncate_tail_text",
    "temp_to_celsius",
]
