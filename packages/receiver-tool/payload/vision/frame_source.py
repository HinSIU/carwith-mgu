"""Center-display frame capture for carwith-vision (Python 3.12 stdlib only).

Captures one frame with winston-grabber into a tmpfs shared-memory file,
deletes it right after reading and classifies failures (grabber_missing /
capture_failed) with exponential backoff. Supports an injected fake capture
function for tests.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import time

# byte size -> (width, height, format)
CAPTURE_SIZES = {
    1920 * 720 * 4: (1920, 720, "bgra32"),
    1920 * 720 * 3: (1920, 720, "rgb24"),
    1440 * 540 * 4: (1440, 540, "bgra32"),
    1440 * 540 * 3: (1440, 540, "rgb24"),
    1280 * 480 * 4: (1280, 480, "bgra32"),
    1280 * 480 * 3: (1280, 480, "rgb24"),
}

BACKOFF_MS = (3000, 10000, 30000, 60000)
DEFAULT_TIMEOUT = 2.5
DEFAULT_SHM_DIR = "/run/carwith/vision"
DEFAULT_GRABBER = "/usr/bin/winston-grabber"


class CaptureError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code  # 'grabber_missing' | 'capture_failed'


class Frame:
    """Decoded raw frame with fast pixel access (BGRA32 or RGB24)."""

    __slots__ = ("w", "h", "fmt", "data", "seq", "capture_ms", "channels", "bgra")

    def __init__(self, w, h, fmt, data, seq=0, capture_ms=0):
        self.w = int(w)
        self.h = int(h)
        self.fmt = fmt
        self.data = data if isinstance(data, (bytes, bytearray, memoryview)) else bytes(data)
        self.seq = int(seq)
        self.capture_ms = int(capture_ms)
        self.bgra = fmt == "bgra32"
        self.channels = 4 if self.bgra else 3

    def pixel(self, x, y):
        i = (y * self.w + x) * self.channels
        d = self.data
        if self.bgra:
            return d[i + 2], d[i + 1], d[i]
        return d[i], d[i + 1], d[i + 2]

    def pixel_offset(self, x, y):
        return (y * self.w + x) * self.channels

    def sub_frame(self, rect):
        return Frame(self.w, self.h, self.fmt, self.data, self.seq, self.capture_ms)


def parse_capture_bytes(data, seq=0, capture_ms=0):
    """Validate a raw grabber buffer by byte count and build a Frame."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise CaptureError("capture_failed", "empty capture")
    n = len(data)
    spec = CAPTURE_SIZES.get(n)
    if spec is None:
        raise CaptureError("capture_failed", "unexpected capture size %d" % n)
    w, h, fmt = spec
    return Frame(w, h, fmt, bytes(data) if not isinstance(data, bytes) else data, seq=seq, capture_ms=capture_ms)


def format_for_size(w, h, fmt):
    n = w * h * (4 if fmt == "bgra32" else 3)
    return n


class FrameSource:
    """Runs winston-grabber (with fallback invocation) on demand."""

    def __init__(self, grabber=DEFAULT_GRABBER, shm_dir=DEFAULT_SHM_DIR,
                 timeout=DEFAULT_TIMEOUT, capture_fn=None, clock=time.monotonic,
                 env=None, seq_start=0, fs_exists=None):
        self.grabber = str(grabber)
        self.shm_dir = Path(shm_dir)
        self.timeout = float(timeout)
        self.capture_fn = capture_fn
        self.clock = clock
        self.env = env or {
            "XDG_RUNTIME_DIR": "/run/wayland",
            "WAYLAND_DISPLAY": "wayland-0",
        }
        self.seq = int(seq_start)
        self.fail_streak = 0
        self.backoff_ms = 0
        self.next_capture_at = 0.0  # in clock() seconds
        self.last_error = ""
        self.exists = fs_exists or os.path.exists

    def ready_to_capture(self, now_s=None):
        t = self.clock() if now_s is None else now_s
        return t >= self.next_capture_at

    def note_failure(self, code, message="", now_s=None):
        self.fail_streak += 1
        idx = min(self.fail_streak - 1, len(BACKOFF_MS) - 1)
        self.backoff_ms = BACKOFF_MS[idx]
        t = self.clock() if now_s is None else now_s
        self.next_capture_at = t + self.backoff_ms / 1000.0
        self.last_error = (code + (": " + str(message) if message else ""))[:200]
        return self.backoff_ms

    def note_success(self):
        self.fail_streak = 0
        self.backoff_ms = 0
        self.next_capture_at = 0.0
        self.last_error = ""

    def capture(self):
        """Capture one frame. Raises CaptureError('grabber_missing'|'capture_failed')."""
        t0 = self.clock()
        if self.capture_fn is not None:
            try:
                raw = self.capture_fn()
            except CaptureError:
                raise
            except Exception as exc:  # injected fake errors are capture failures
                raise CaptureError("capture_failed", str(exc))
            if isinstance(raw, Frame):
                frame = raw
                frame.seq = self.seq
                self.seq += 1
                frame.capture_ms = max(0, int(round((self.clock() - t0) * 1000)))
                return frame
            frame = parse_capture_bytes(raw, seq=self.seq, capture_ms=int(round((self.clock() - t0) * 1000)))
            self.seq += 1
            return frame

        # real path
        if not (os.path.isfile(self.grabber) or self.exists(self.grabber)):
            raise CaptureError("grabber_missing", self.grabber)
        try:
            self.shm_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(self.shm_dir), 0o700)
            except OSError:
                pass
        except OSError as exc:
            raise CaptureError("capture_failed", "shm dir: %s" % exc)
        out = self.shm_dir / "center.rgb"
        last_error = ""
        for args in (
            [self.grabber, "-s", "center", "-n", "1", str(out)],
            [self.grabber, "--screen=center", "--geometry=1920x720", "--num-frames=1",
             "--pipeline=rgb,file", str(out)],
        ):
            try:
                if out.exists():
                    try:
                        out.unlink()
                    except OSError:
                        pass
                env = dict(os.environ)
                env.update(self.env)
                proc = subprocess.run(args, env=env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, timeout=self.timeout, check=False)
                if proc.returncode == 0 and out.is_file():
                    data = out.read_bytes()
                    try:
                        out.unlink()
                    except OSError:
                        pass
                    frame = parse_capture_bytes(data, seq=self.seq,
                                                capture_ms=int(round((self.clock() - t0) * 1000)))
                    self.seq += 1
                    return frame
                last_error = "rc=%s %s" % (proc.returncode, (proc.stderr or b"")[:120].decode("utf-8", "replace"))
            except FileNotFoundError:
                raise CaptureError("grabber_missing", self.grabber)
            except subprocess.TimeoutExpired:
                last_error = "timeout %.1fs" % self.timeout
            except OSError as exc:
                last_error = str(exc)
            finally:
                try:
                    if out.exists():
                        out.unlink()
                except OSError:
                    pass
        raise CaptureError("capture_failed", last_error or "capture failed")


def clamp_backoff(ms):
    return max(0, min(int(ms), BACKOFF_MS[-1]))
