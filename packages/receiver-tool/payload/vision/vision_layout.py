"""Center-display layout detection (full vs split) and nav-only state mapping.

The four v2.2 state names stay in the enum (S1..S4), but this release is
navigation-only: state_for(layout, navActive=False) must return None.
"""

from __future__ import annotations

STATES = ("S1", "S2", "S3", "S4")
LAYOUT_FULL = "full"
LAYOUT_SPLIT = "split"
LAYOUT_UNKNOWN = "unknown"

# v3: candidate seam columns as percentage of width: [34,42], [58,66], [74,79]
SEAM_PCT_RANGES = ((34.0, 42.0), (58.0, 66.0), (74.0, 79.0))

SEAM_DIST_MIN = 24
SEAM_ROW_RATIO = 0.60
SEAM_MIN_FRAMES = 2
LAYOUT_HOLD_MS = 1500


def state_for(layout, nav_active=False):
    """Navigation-only HUD contract: non-nav always returns None."""
    if not nav_active:
        return None
    if layout == LAYOUT_FULL:
        return "S1"
    if layout == LAYOUT_SPLIT:
        return "S3"
    return None


def _color_dist_l1(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def find_vertical_seam(frame, ranges=SEAM_PCT_RANGES, dist_min=SEAM_DIST_MIN,
                       row_ratio=SEAM_ROW_RATIO, sample_dx=2, row_step=4):
    """Return (x, ratio) for the strongest vertical seam candidate else None."""
    w, h = frame.w, frame.h
    rows = list(range(0, h, max(1, row_step)))
    if not rows:
        return None
    best = None
    pct_lo = min(r[0] for r in ranges) / 100.0
    pct_hi = max(r[1] for r in ranges) / 100.0
    for pct_range in ranges:
        x0 = max(sample_dx, int(w * pct_range[0] / 100.0))
        x1 = min(w - sample_dx - 1, int(w * pct_range[1] / 100.0))
        if x1 < x0:
            continue
        for x in range(x0, x1 + 1):
            hit = 0
            for y in rows:
                left = frame.pixel(x - sample_dx, y)
                right = frame.pixel(x + sample_dx, y)
                if _color_dist_l1(left, right) >= dist_min:
                    hit += 1
            ratio = hit / len(rows)
            if ratio >= row_ratio and (best is None or ratio > best[1]):
                best = (x, ratio)
    return best


class LayoutDetector:
    """Two-frame confirmation for split; hold previous <=1500ms else unknown."""

    def __init__(self, ranges=SEAM_PCT_RANGES, hold_ms=LAYOUT_HOLD_MS):
        self.ranges = ranges
        self.hold_ms = hold_ms
        self.layout = LAYOUT_UNKNOWN
        self.last_decided_at = None
        self.pending_vote = None
        self.pending_count = 0
        self.last_seam = None
        self.last_config = {}

    def observe_vote(self, frame, now_ms):
        seam = find_vertical_seam(frame, self.ranges)
        self.last_seam = seam
        vote = LAYOUT_SPLIT if seam is not None else LAYOUT_FULL
        if vote == self.pending_vote:
            self.pending_count += 1
        else:
            self.pending_vote = vote
            self.pending_count = 1
        self.last_config = {"seam": seam}
        return vote

    def invalidate(self):
        """Screen gate rejected the frame: drop pending votes / seam / layout.

        Called instead of update() so a wrong screen never votes a seam and
        stale votes before/after it cannot combine into a confirmed layout.
        """
        self.layout = LAYOUT_UNKNOWN
        self.last_decided_at = None
        self.pending_vote = None
        self.pending_count = 0
        self.last_seam = None
        self.last_config = {}

    def update(self, frame, now_ms):
        vote = self.observe_vote(frame, now_ms)
        now_ms = int(now_ms)
        if self.pending_count >= SEAM_MIN_FRAMES:
            if self.layout != vote:
                self.layout = vote
            self.last_decided_at = now_ms
        elif self.layout != LAYOUT_UNKNOWN and self.last_decided_at is not None:
            if now_ms - self.last_decided_at > self.hold_ms:
                self.layout = LAYOUT_UNKNOWN
        return self.layout

    def state_confidence(self):
        """0.0 for unknown layout; otherwise weighted from the seam evidence."""
        if self.layout == LAYOUT_UNKNOWN:
            return 0.0
        if self.layout == LAYOUT_SPLIT:
            seam = self.last_seam
            if seam is not None:
                ratio = seam[1]
                return max(0.80, min(0.98, 0.70 + 0.35 * (ratio - SEAM_ROW_RATIO) / (1.0 - SEAM_ROW_RATIO)))
            return 0.85
        return 0.90

    def snapshot(self):
        return {
            "layout": self.layout,
            "stateConfidence": round(self.state_confidence(), 3),
            "seam": None if self.last_seam is None else {"x": self.last_seam[0], "ratio": round(self.last_seam[1], 3)},
        }
