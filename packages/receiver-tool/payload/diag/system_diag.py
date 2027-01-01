"""Shared read-only "reboot evidence" collectors for system.json / diagnostics.

Standard library only, best-effort: missing commands/files/directories never
raise; structured collectors report ``{"available": False, "error": ...}``.

Used by ``payload/ui/ui_service.py::boot_diagnostics`` and
``payload/diag/collect_diag.py`` so both the Web debug bundle (system.json) and
the daemon diagnostics bundle share the same parsing/filtering logic.
"""

import hashlib
from pathlib import Path
import re
import subprocess

try:  # package import (diag.system_diag) and direct-script fallback
    from . import boot_state as _boot_state
except ImportError:  # pragma: no cover - direct script execution
    import boot_state as _boot_state  # type: ignore

COMMAND_TIMEOUT = 3.0
MAX_FIELD_BYTES = 64 * 1024
MAX_PSTORE_ENTRIES = 24
MAX_PSTORE_ENTRY_BYTES = 16 * 1024
MAX_PSTORE_TOTAL_BYTES = 128 * 1024
MAX_THERMAL_ZONES = 16
MAX_POWER_SUPPLIES = 8

# Local critical filter (includes BUG: per reboot triage checklist).
CRITICAL_PATTERN = r"panic|oops|watchdog|thermal|\boom\b|out of memory|killed process|call trace|bug:"
CRITICAL_RE = re.compile(CRITICAL_PATTERN, re.IGNORECASE)
# journalctl -g pattern (old journalctl builds reject -g, caller falls back).
CRITICAL_GREP = "panic|Oops|watchdog|thermal|oom|Out of memory|killed process|reboot|Call Trace"
KERNEL_WARNINGS_NOISE_RE = re.compile(r"Blocking unknown connection - no IPSec", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def truncate_text(text, limit=MAX_FIELD_BYTES, keep="head"):
    """Truncate text to roughly ``limit`` UTF-8 bytes with a clear marker."""
    if not isinstance(text, str):
        return ""
    data = text.encode("utf-8", "replace")
    if len(data) <= limit:
        return text
    if keep == "tail":
        cut = data[-limit:].decode("utf-8", "ignore")
        index = cut.find("\n")
        if 0 <= index < len(cut) - 1:
            cut = cut[index + 1:]
        return "[truncated]\n" + cut
    return data[:limit].decode("utf-8", "ignore") + "\n[truncated]"


def run_raw(args, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES):
    """Run a command; returns {code:int|None, out:str, err:str}, never raises."""
    args = [str(arg) for arg in args]
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return {"code": None, "out": "", "err": "command not available: " + " ".join(args)}
    except subprocess.TimeoutExpired:
        return {
            "code": None,
            "out": "",
            "err": "command timed out after %ss: %s" % (timeout, " ".join(args)),
        }
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"code": None, "out": "", "err": "command failed: " + str(exc)}
    return {
        "code": result.returncode,
        "out": truncate_text(result.stdout or "", limit),
        "err": (result.stderr or "").strip()[:500],
    }


def _call_runner(args, timeout, limit, runner):
    """Invoke a command via ``runner`` (test injection) or ``run_raw``."""
    args = [str(arg) for arg in args]
    if runner is None:
        return run_raw(args, timeout=timeout, limit=limit)
    try:
        try:
            result = runner(list(args), timeout=timeout, limit=limit)
        except TypeError:
            result = runner(list(args))
    except Exception as exc:
        return {"code": None, "out": "", "err": "runner failed: " + str(exc)}
    if isinstance(result, dict):
        try:
            code = result.get("code")
        except Exception:
            code = None
        return {
            "code": code,
            "out": truncate_text(str(result.get("out") or ""), limit),
            "err": str(result.get("err") or "")[:500],
        }
    if isinstance(result, tuple) and len(result) == 2:
        return {
            "code": result[0],
            "out": truncate_text(str(result[1] or ""), limit),
            "err": "",
        }
    if result is None:
        return {"code": None, "out": "", "err": "unavailable"}
    return {"code": 0, "out": truncate_text(str(result), limit), "err": ""}


def _journal_entries(text):
    """Split journal output into entries, dropping '-- ... --' header/footer."""
    entries = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("-- ") and stripped.endswith(" --"):
            continue
        entries.append(line)
    return entries


def _exit_detail(result):
    detail = (result.get("err") or "").strip() or (result.get("out") or "").strip()
    if not detail:
        return "exit %s" % result.get("code")
    return "exit %s: %s" % (
        result.get("code"),
        truncate_text(detail, 300, keep="tail").replace("\n", " ").strip(),
    )


def command_field(args, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES, runner=None):
    """Run a command into a structured ``{available, error, lines}`` field.

    - unavailable/timeout/nonzero exit -> available False with error text
    - success with no entries -> available True, error "empty output", lines ""
    - success -> available True, error "", lines (journal headers stripped)
    """
    result = _call_runner(args, timeout, limit, runner)
    code = result.get("code")
    if code is None:
        return {
            "available": False,
            "error": result.get("err") or "command unavailable",
            "lines": "",
        }
    out = (result.get("out") or "").strip()
    entries = _journal_entries(out)
    if code != 0:
        return {"available": False, "error": _exit_detail(result), "lines": ""}
    if not entries:
        return {"available": True, "error": "empty output", "lines": ""}
    return {
        "available": True,
        "error": "",
        "lines": truncate_text("\n".join(entries), limit),
    }


def filter_critical_lines(text, regex=None):
    matcher = regex or CRITICAL_RE
    matched = []
    for line in _journal_entries(text):
        if matcher.search(line):
            matched.append(line)
    return matched


def _sys_path(root, absolute):
    """Join root (filesystem sandbox for tests) and an absolute /sys or /proc path."""
    base = Path(root) if root and str(root) not in ("", "/", "\\") else Path("/")
    return base / str(absolute).lstrip("/\\")


def _read_small(path, limit=256):
    try:
        with open(str(path), "r", encoding="utf-8", errors="replace") as stream:
            return stream.read(limit).strip()
    except (OSError, ValueError):
        return None


def _int_or_none(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _is_dir(path):
    try:
        return Path(path).is_dir()
    except OSError:
        return False


# ---------------------------------------------------------------------------
# journal evidence
# ---------------------------------------------------------------------------

def collect_previous_boot_kernel(runner=None, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES,
                                 archive_tail=None, archive_note=""):
    """Previous boot kernel log tail.

    Prefers the boot_state archive tail (survives volatile journal rotation),
    then falls back to ``journalctl -b -1 -k -n 200``.
    """
    field = {"available": False, "error": "", "lines": "", "source": "none"}
    if isinstance(archive_tail, str) and archive_tail.strip():
        field.update({
            "available": True,
            "lines": truncate_text(archive_tail, min(limit, 16 * 1024), keep="tail"),
            "source": "bootstate-archive",
        })
        return field
    journal = command_field(
        ["journalctl", "-b", "-1", "-k", "--no-pager", "-n", "200", "-o", "short-iso"],
        timeout=timeout,
        limit=limit,
        runner=runner,
    )
    if journal["available"] and journal["lines"]:
        field.update({
            "available": True,
            "lines": truncate_text(journal["lines"], limit),
            "source": "journalctl",
        })
        return field
    reasons = []
    if archive_note:
        reasons.append(str(archive_note))
    else:
        reasons.append("bootstate archive has no previous kernel tail")
    if journal["error"]:
        reasons.append("journalctl -b -1 -k: " + journal["error"])
    elif not journal["lines"]:
        reasons.append("journalctl -b -1 -k: empty output")
    field["error"] = "; ".join(reasons)
    return field


def collect_previous_boot_critical(runner=None, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES):
    """Critical keywords in the previous boot (panic/Oops/watchdog/thermal/OOM...).

    Tries ``journalctl -b -1 -g '<pattern>'`` first; if journalctl rejects -g
    (non-zero exit) falls back to ``-b -1 -k -n 400`` and filters locally,
    marking ``mode: "fallback"``.
    """
    field = {
        "available": False,
        "error": "",
        "lines": "",
        "mode": "none",
        "matched": 0,
    }
    grep_args = [
        "journalctl", "-b", "-1", "-g", CRITICAL_GREP, "-n", "120",
        "--no-pager", "-o", "short-iso",
    ]
    result = _call_runner(grep_args, timeout, limit, runner)
    code = result.get("code")
    if code == 0:
        entries = _journal_entries(result.get("out"))
        field.update({
            "available": True,
            "mode": "grep",
            "matched": len(entries),
            "lines": truncate_text("\n".join(entries), limit),
        })
        return field
    if code is None:
        grep_error = result.get("err") or "journalctl unavailable"
    else:
        grep_error = _exit_detail(result)
    fallback_args = [
        "journalctl", "-b", "-1", "-k", "-n", "400", "--no-pager", "-o", "short-iso",
    ]
    fallback = _call_runner(fallback_args, timeout, limit, runner)
    fb_code = fallback.get("code")
    if fb_code is None:
        field["error"] = "grep: %s; fallback: %s" % (
            grep_error, fallback.get("err") or "command unavailable",
        )
        return field
    if fb_code != 0:
        field["error"] = "grep: %s; fallback %s" % (grep_error, _exit_detail(fallback))
        return field
    entries = _journal_entries(fallback.get("out"))
    matched = filter_critical_lines("\n".join(entries))
    field.update({
        "available": True,
        "mode": "fallback",
        "matched": len(matched),
        "sourceLines": len(entries),
        "grepError": grep_error,
        "lines": truncate_text("\n".join(matched[-200:]), limit, keep="tail") if matched else "",
    })
    return field


def collect_current_critical(runner=None, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES):
    """Critical keywords in the current boot kernel log (local filter, -k -n 400)."""
    field = {
        "available": False,
        "error": "",
        "lines": "",
        "mode": "filter",
        "sourceLines": 0,
        "matched": 0,
    }
    result = _call_runner(
        ["journalctl", "-b", "0", "-k", "-n", "400", "--no-pager", "-o", "short-iso"],
        timeout,
        limit,
        runner,
    )
    code = result.get("code")
    if code is None:
        field["error"] = result.get("err") or "journalctl unavailable"
        return field
    if code != 0:
        field["error"] = _exit_detail(result)
        return field
    entries = _journal_entries(result.get("out"))
    matched = filter_critical_lines("\n".join(entries))
    field.update({
        "available": True,
        "sourceLines": len(entries),
        "matched": len(matched),
        "lines": truncate_text("\n".join(matched[-200:]), limit, keep="tail") if matched else "",
    })
    return field


def filter_kernel_warnings(text, keep_lines=80):
    """Remove 'Blocking unknown connection - no IPSec' noise, keep newest lines."""
    entries = _journal_entries(text)
    blocked = 0
    kept = []
    for line in entries:
        if KERNEL_WARNINGS_NOISE_RE.search(line):
            blocked += 1
        else:
            kept.append(line)
    filtered = kept[-keep_lines:] if keep_lines else kept
    return {
        "lines": "\n".join(filtered),
        "rawLines": len(entries),
        "keptLines": len(kept),
        "filteredLines": len(filtered),
        "ipsecBlocked": blocked,
    }


def collect_kernel_warnings(runner=None, timeout=COMMAND_TIMEOUT, limit=MAX_FIELD_BYTES,
                            keep_lines=80, raw_lines=300):
    """Current kernel warnings with IPSec 'Blocking unknown connection' removed."""
    field = {
        "available": False,
        "error": "",
        "lines": "",
        "rawLines": 0,
        "keptLines": 0,
        "filteredLines": 0,
        "ipsecBlocked": 0,
    }
    result = _call_runner(
        [
            "journalctl", "-k", "-p", "warning", "-n", str(raw_lines),
            "--no-pager", "-o", "short-iso",
        ],
        timeout,
        limit,
        runner,
    )
    code = result.get("code")
    if code is None:
        field["error"] = result.get("err") or "journalctl unavailable"
        return field
    if code != 0:
        field["error"] = _exit_detail(result)
        return field
    stats = filter_kernel_warnings(result.get("out"), keep_lines=keep_lines)
    field.update({
        "available": True,
        "lines": truncate_text(stats["lines"], limit),
        "rawLines": stats["rawLines"],
        "keptLines": stats["keptLines"],
        "filteredLines": stats["filteredLines"],
        "ipsecBlocked": stats["ipsecBlocked"],
    })
    if stats["rawLines"] == 0:
        field["error"] = "empty output"
    return field


def collect_journal_storage(runner=None, root="/", timeout=COMMAND_TIMEOUT):
    """journalctl --disk-usage + /var/log/journal & /run/log/journal presence."""
    var_path = "/var/log/journal"
    run_path = "/run/log/journal"
    var_present = _is_dir(_sys_path(root, var_path))
    run_present = _is_dir(_sys_path(root, run_path))
    if var_present:
        storage = "persistent"
    elif run_present:
        storage = "volatile"
    else:
        storage = "unknown"
    usage = command_field(
        ["journalctl", "--disk-usage"], timeout=timeout, limit=4096, runner=runner,
    )
    field = {
        "available": storage != "unknown",
        "error": "" if storage != "unknown" else "journal directories not found (/var/log/journal, /run/log/journal)",
        "storage": storage,
        "varLogJournal": {"path": var_path, "present": var_present},
        "runLogJournal": {"path": run_path, "present": run_present},
        "diskUsage": usage,
    }
    return field


# ---------------------------------------------------------------------------
# /proc, /sys and pstore collectors
# ---------------------------------------------------------------------------

def read_proc_stat_btime(root="/"):
    text = _read_small(_sys_path(root, "/proc/stat"), 64 * 1024)
    if not text:
        return None
    for line in text.splitlines():
        if line.startswith("btime "):
            parts = line.split()
            if len(parts) >= 2:
                try:
                    return int(parts[1])
                except ValueError:
                    return None
    return None


def read_vmstat_oom(root="/"):
    text = _read_small(_sys_path(root, "/proc/vmstat"), 512 * 1024)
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


def _sha256_file(path):
    digest = hashlib.sha256()
    try:
        with open(str(path), "rb") as stream:
            while True:
                chunk = stream.read(64 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return ""


def _pstore_kind(name):
    stem = re.sub(r"[-.]\d+$", "", str(name or ""))
    return stem or str(name or "file")


def collect_pstore(root="/", max_entries=MAX_PSTORE_ENTRIES,
                   max_entry_bytes=MAX_PSTORE_ENTRY_BYTES,
                   max_total_bytes=MAX_PSTORE_TOTAL_BYTES):
    """List /sys/fs/pstore entries with sha256 and a text tail (privacy: may
    contain kernel memory fragments)."""
    field = {"available": False, "error": "", "entries": [], "truncated": 0}
    directory = _sys_path(root, "/sys/fs/pstore")
    try:
        if not _is_dir(directory):
            field["error"] = "not present: " + str(directory)
            return field
        files = []
        try:
            for path in sorted(directory.iterdir(), key=lambda item: item.name):
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                except OSError:
                    continue
                files.append(path)
        except OSError as exc:
            field["error"] = "list failed: " + str(exc)
            return field
        field["available"] = True
        total_tail = 0
        for path in files[:max_entries]:
            try:
                stat = path.stat()
            except OSError:
                continue
            kind = _pstore_kind(path.name)
            tail_text = ""
            remaining = max_total_bytes - total_tail
            if remaining > 0:
                try:
                    size = int(stat.st_size)
                    read_len = min(size, max_entry_bytes, remaining)
                    with open(str(path), "rb") as stream:
                        if size > read_len:
                            stream.seek(size - read_len)
                        data = stream.read(read_len)
                    if b"\x00" in data:
                        tail_text = ""
                        kind = "binary"
                    else:
                        tail_text = data.decode("utf-8", "replace")
                        total_tail += len(data)
                except OSError:
                    tail_text = ""
            field["entries"].append({
                "name": path.name,
                "size": int(stat.st_size),
                "mtimeMs": int(stat.st_mtime * 1000),
                "kind": kind,
                "sha256": _sha256_file(path),
                "tail": tail_text,
            })
        if len(files) > max_entries:
            field["truncated"] = len(files) - max_entries
        if not files:
            field["error"] = "empty: no pstore entries"
        return field
    except Exception as exc:  # pragma: no cover - defensive
        field["available"] = False
        field["error"] = str(exc) or exc.__class__.__name__
        return field


def collect_watchdog(root="/"):
    """Read /sys/class/watchdog/watchdog*/{identity,state,timeout,nowayout,bootstatus}."""
    field = {"available": False, "error": "", "devices": []}
    base = _sys_path(root, "/sys/class/watchdog")
    if not _is_dir(base):
        field["error"] = "not present: " + str(base)
        return field
    try:
        entries = sorted(base.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        field["error"] = "list failed: " + str(exc)
        return field
    for entry in entries:
        if not entry.name.startswith("watchdog"):
            continue
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        devices = field["devices"]
        item = {"name": entry.name}
        item["identity"] = _read_small(entry / "identity")
        item["state"] = _read_small(entry / "state")
        item["timeout"] = _int_or_none(_read_small(entry / "timeout"))
        item["nowayout"] = _int_or_none(_read_small(entry / "nowayout"))
        item["bootstatus"] = _int_or_none(_read_small(entry / "bootstatus"))
        devices.append(item)
    field["available"] = True
    if not field["devices"]:
        field["error"] = "no watchdog devices"
    return field


def collect_thermal(root="/", max_zones=MAX_THERMAL_ZONES):
    """Snapshot /sys/class/thermal/thermal_zone*/{type,temp}."""
    field = {"available": False, "error": "", "zones": []}
    base = _sys_path(root, "/sys/class/thermal")
    if not _is_dir(base):
        field["error"] = "not present: " + str(base)
        return field
    try:
        entries = sorted(base.glob("thermal_zone*"), key=lambda item: item.name)
    except OSError as exc:
        field["error"] = "list failed: " + str(exc)
        return field
    for entry in entries[:max_zones]:
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        zone_type = _read_small(entry / "type")
        temp_c = _boot_state.temp_to_celsius(_read_small(entry / "temp"))
        field["zones"].append({"zone": entry.name, "type": zone_type, "tempC": temp_c})
    field["available"] = True
    if not field["zones"]:
        field["error"] = "no thermal zones"
    return field


def collect_power(root="/", max_supplies=MAX_POWER_SUPPLIES):
    """Snapshot /sys/class/power_supply/*/{type,voltage_now,capacity,status}."""
    field = {"available": False, "error": "", "supplies": []}
    base = _sys_path(root, "/sys/class/power_supply")
    if not _is_dir(base):
        field["error"] = "not present: " + str(base)
        return field
    try:
        entries = sorted(base.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        field["error"] = "list failed: " + str(exc)
        return field
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        if len(field["supplies"]) >= max_supplies:
            break
        field["supplies"].append({
            "name": entry.name,
            "type": _read_small(entry / "type"),
            "voltageNow": _int_or_none(_read_small(entry / "voltage_now")),
            "capacity": _int_or_none(_read_small(entry / "capacity")),
            "status": _read_small(entry / "status"),
        })
    field["available"] = True
    if not field["supplies"]:
        field["error"] = "no power supplies"
    return field


def collect_last(runner=None, timeout=COMMAND_TIMEOUT):
    """`last -x -n 20` (available False when the command or wtmp is missing)."""
    field = command_field(
        ["last", "-x", "-n", "20"], timeout=timeout, limit=16 * 1024, runner=runner,
    )
    if field["available"]:
        low = (field.get("lines") or "").lower()
        if "cannot open" in low or "no such file" in low:
            return {
                "available": False,
                "error": "wtmp unavailable: " + (field.get("lines") or "").strip()[:200],
                "lines": "",
            }
    return field


class SystemDiag:
    """Namespace grouping the collectors for callers that prefer an object."""

    run_raw = staticmethod(run_raw)
    command_field = staticmethod(command_field)
    truncate_text = staticmethod(truncate_text)
    filter_critical_lines = staticmethod(filter_critical_lines)
    filter_kernel_warnings = staticmethod(filter_kernel_warnings)
    collect_previous_boot_kernel = staticmethod(collect_previous_boot_kernel)
    collect_previous_boot_critical = staticmethod(collect_previous_boot_critical)
    collect_current_critical = staticmethod(collect_current_critical)
    collect_kernel_warnings = staticmethod(collect_kernel_warnings)
    collect_journal_storage = staticmethod(collect_journal_storage)
    collect_pstore = staticmethod(collect_pstore)
    collect_watchdog = staticmethod(collect_watchdog)
    collect_thermal = staticmethod(collect_thermal)
    collect_power = staticmethod(collect_power)
    collect_last = staticmethod(collect_last)
    read_proc_stat_btime = staticmethod(read_proc_stat_btime)
    read_vmstat_oom = staticmethod(read_vmstat_oom)
