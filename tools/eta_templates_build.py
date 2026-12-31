"""Build / check the bundled ETA OCR templates from the cluster font atlas.

Offline tool (Python 3 stdlib only): renders the 26 fixed characters
`0-9 . : <` + `分钟时小公里下午上到达剩余` from payload/cluster/font-meta.json
and font-atlas.bin.gz into 16x24 8-bit grayscale templates and stores them as
base64 inside payload/vision/eta_templates.json (version 1, hash pinned).

--check verifies the bundled file matches a fresh render (all 26 chars,
stable hash). Screenshots are never used as template sources.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FONT_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "cluster"
DEFAULT_OUT = ROOT / "packages" / "receiver-tool" / "payload" / "vision" / "eta_templates.json"

CHARS = "0123456789.:<" + "分钟时小公里下午上到达剩余"
WIDTH = 16
HEIGHT = 24
VERSION = 1
INK_THRESHOLD = 8


def load_font(font_dir):
    font_dir = Path(font_dir)
    meta = json.loads((font_dir / "font-meta.json").read_text(encoding="utf-8"))
    atlas = zlib.decompress((font_dir / "font-atlas.bin.gz").read_bytes())
    if not isinstance(meta, dict) or not isinstance(meta.get("glyphs"), dict):
        raise ValueError("invalid font-meta.json")
    if len(atlas) != int(meta.get("width", 0)) * int(meta.get("height", 0)):
        raise ValueError("font atlas size mismatch")
    return meta, atlas


def _ink_bbox(meta, atlas, glyph):
    gx, gy, gw, gh = glyph[0], glyph[1], glyph[2], glyph[3]
    aw = int(meta["width"])
    minx, maxx = gw, -1
    miny, maxy = gh, -1
    for y in range(gh):
        row = (gy + y) * aw + gx
        for x in range(gw):
            if atlas[row + x] > INK_THRESHOLD:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < minx or maxy < miny:
        return None
    return gx + minx, gy + miny, maxx - minx + 1, maxy - miny + 1


def _render_glyph(meta, atlas, ch, width=WIDTH, height=HEIGHT):
    code = str(ord(ch[0]))
    glyph = meta["glyphs"].get(code)
    if glyph is None:
        return None
    bbox = _ink_bbox(meta, atlas, glyph)
    if bbox is None:
        return None
    sx0, sy0, sw, sh = bbox
    aw = int(meta["width"])
    out = bytearray(width * height)
    # area-like sampling (3x3 subsamples per output pixel) -> 8-bit alpha
    for oy in range(height):
        for ox in range(width):
            acc = 0.0
            for j in (-0.33, 0.0, 0.33):
                sy = sy0 + (oy + 0.5 + j) * sh / height
                iy = max(sy0, min(sy0 + sh - 1, int(sy)))
                for i in (-0.33, 0.0, 0.33):
                    sx = sx0 + (ox + 0.5 + i) * sw / width
                    ix = max(sx0, min(sx0 + sw - 1, int(sx)))
                    acc += atlas[iy * aw + ix]
            out[oy * width + ox] = int(round(max(0.0, min(255.0, acc / 9.0))))
    return bytes(out)


def build_templates(font_dir=DEFAULT_FONT_DIR):
    meta, atlas = load_font(font_dir)
    templates = {}
    missing = []
    for ch in CHARS:
        data = _render_glyph(meta, atlas, ch)
        if data is None or max(data) == 0:
            missing.append(ch)
            continue
        templates[ch] = data
    if missing:
        raise ValueError("missing glyphs in font atlas: " + " ".join(missing))
    return templates


def hash_templates(templates, chars=CHARS, width=WIDTH, height=HEIGHT, version=VERSION):
    h = hashlib.sha256()
    h.update(("v%d|%dx%d|%s|" % (version, width, height, "".join(chars))).encode("utf-8"))
    for ch in chars:
        data = templates[ch]
        if len(data) != width * height:
            raise ValueError("bad template size for " + ch)
        h.update(data)
    return h.hexdigest()


def make_document(templates):
    return {
        "version": VERSION,
        "width": WIDTH,
        "height": HEIGHT,
        "chars": list(CHARS),
        "hash": hash_templates(templates),
        "templates": {ch: base64.b64encode(templates[ch]).decode("ascii") for ch in CHARS},
    }


def write_templates(out_path=DEFAULT_OUT, font_dir=DEFAULT_FONT_DIR):
    templates = build_templates(font_dir)
    doc = make_document(templates)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def check_templates(out_path=DEFAULT_OUT, font_dir=DEFAULT_FONT_DIR):
    """Returns (ok, messages)."""
    messages = []
    try:
        doc = json.loads(Path(out_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, ["cannot read templates: %s" % exc]
    if not isinstance(doc, dict):
        return False, ["templates file is not an object"]
    if doc.get("version") != VERSION:
        messages.append("version mismatch: %r" % doc.get("version"))
    if doc.get("width") != WIDTH or doc.get("height") != HEIGHT:
        messages.append("dimension mismatch")
    chars = doc.get("chars")
    if chars != list(CHARS):
        messages.append("chars list mismatch")
    stored = {}
    raw_templates = doc.get("templates")
    if not isinstance(raw_templates, dict):
        return False, messages + ["templates map missing"]
    for ch in CHARS:
        b64 = raw_templates.get(ch)
        if not isinstance(b64, str):
            messages.append("missing template: %s" % ch)
            continue
        try:
            data = base64.b64decode(b64, validate=True)
        except Exception as exc:
            messages.append("bad base64 for %s: %s" % (ch, exc))
            continue
        if len(data) != WIDTH * HEIGHT:
            messages.append("bad size for %s: %d" % (ch, len(data)))
            continue
        if max(data) == 0:
            messages.append("empty template: %s" % ch)
            continue
        stored[ch] = data
    extra = sorted(set(raw_templates) - set(CHARS))
    if extra:
        messages.append("unexpected extra templates: %s" % ",".join(extra))
    if messages:
        return False, messages
    fresh = build_templates(font_dir)
    mismatched = [ch for ch in CHARS if stored.get(ch) != fresh.get(ch)]
    if mismatched:
        messages.append("template content differs from atlas render: %s" % "".join(mismatched))
    computed = hash_templates(stored)
    if computed != doc.get("hash"):
        messages.append("hash mismatch: stored=%s computed=%s" % (doc.get("hash"), computed))
    if hash_templates(fresh) != hash_templates(fresh):
        messages.append("unstable hash")
    return (not messages), messages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-dir", default=str(DEFAULT_FONT_DIR))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        ok, messages = check_templates(args.out, args.font_dir)
        if ok:
            doc = json.loads(Path(args.out).read_text(encoding="utf-8"))
            print("ETA templates OK: %d chars %dx%d hash=%s" % (len(doc["chars"]), WIDTH, HEIGHT, doc["hash"]))
            return 0
        for m in messages:
            print("eta-templates-check: " + m, file=sys.stderr)
        return 1
    try:
        doc = write_templates(args.out, args.font_dir)
    except Exception as exc:
        print("eta-templates-build: " + str(exc), file=sys.stderr)
        return 1
    print("wrote %s: %d chars %dx%d hash=%s" % (args.out, len(doc["chars"]), WIDTH, HEIGHT, doc["hash"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
