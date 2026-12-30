"""Build the compact R8 glyph atlas used by the cluster media card.

The atlas is generated from an open-source Noto Sans CJK TrueType font
(SIL Open Font License 1.1) and contains ASCII, punctuation/symbols and all
GBK characters (simplified, traditional, Cantonese and common rare Han
characters) so Chinese song titles and lyrics do not fall back to '?'.
The generated files are committed in payload/cluster/.
"""

import argparse
import json
from pathlib import Path
import zlib

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "cluster"

EXTRA_CODEPOINTS = (
    0x266A, 0x266B, 0x2665, 0x2661, 0x2605, 0x2606, 0x25B6, 0x25A0,
    0x2022, 0x2026, 0x2014, 0x2013, 0x2018, 0x2019, 0x201C, 0x201D,
    0x2600, 0x2601, 0x2602, 0x2603, 0x260E, 0x2660, 0x2663, 0x2666,
    0x2668, 0x267B, 0x26A0, 0x27A1, 0x2B05, 0x2B06, 0x2B07,
    0x3000, 0x3001, 0x3002, 0x300A, 0x300B,
    0x300C, 0x300D, 0x300E, 0x300F, 0x3010, 0x3011, 0x3014, 0x3015,
    0x00B7, 0x00B0,
) + tuple(range(0xFF01, 0xFF5F))

# Characters outside GBK that are common in Cantonese lyrics or song titles.
EXTRA_CHARS = "㗎㖭㖞㖊㗳㘭㑇"


def charset():
    chars = set(chr(code) for code in range(32, 127))
    chars.update(chr(code) for code in EXTRA_CODEPOINTS)
    chars.update(EXTRA_CHARS)
    # GBK is a superset of GB2312 and also covers traditional Han, Cantonese
    # characters and common rare characters used in names/song metadata.
    for high in range(0x81, 0xFF):
        for low in range(0x40, 0xFF):
            if low == 0x7F:
                continue
            try:
                value = bytes((high, low)).decode("gbk")
            except UnicodeDecodeError:
                continue
            if len(value) == 1:
                chars.add(value)
    return sorted(chars)


def apply_weight(font, weight):
    """Select a variable-font weight; leave static fonts untouched.

    Noto Sans SC Variable defaults to Thin (100), which renders the small
    cluster text too faint on the real head unit.  We bake a Medium (500)
    instance into the atlas instead of relying on synthetic bold only.
    """
    if weight is None:
        return
    try:
        axes = font.get_variation_axes()
    except (AttributeError, OSError):
        return
    if not axes:
        return
    values = []
    for axis in axes:
        low = axis.get("minimum")
        high = axis.get("maximum")
        if low is not None and high is not None:
            values.append(max(low, min(high, int(weight))))
        else:
            values.append(axis.get("default", int(weight)))
    if values:
        font.set_variation_by_axes(values)


def build(ttf_path, size=22, atlas_width=4096, atlas_height=8192, weight=500):
    font = ImageFont.truetype(str(ttf_path), size)
    apply_weight(font, weight)
    ascent, descent = font.getmetrics()
    chars = charset()
    atlas = bytearray(atlas_width * atlas_height)
    glyphs = {}
    x = 1
    y = 1
    row_height = 0
    for ch in chars:
        code = ord(ch)
        bbox = font.getbbox(ch)
        advance = font.getlength(ch)
        mask = font.getmask(ch, mode="L")
        width, height = mask.size
        if width == 0 or height == 0:
            glyphs[str(code)] = [0, 0, 0, 0, 0, 0, round(advance, 2)]
            continue
        if x + width + 1 > atlas_width:
            x = 1
            y += row_height + 1
            row_height = 0
        if y + height + 1 > atlas_height:
            raise SystemExit("font atlas overflow at glyph %d" % len(glyphs))
        raw = bytes(mask)
        if len(raw) != width * height:
            raise SystemExit("unexpected glyph mask size for U+%04X" % code)
        for row in range(height):
            start = (y + row) * atlas_width + x
            atlas[start:start + width] = raw[row * width:(row + 1) * width]
        glyphs[str(code)] = [x, y, width, height, bbox[0], bbox[1], round(advance, 2)]
        x += width + 1
        if height > row_height:
            row_height = height
    atlas_height = y + row_height + 1
    return {
        "version": 1,
        "source": "Noto Sans SC / Noto Sans CJK (SIL OFL 1.1)",
        "size": size,
        "weight": int(weight) if weight is not None else None,
        "ascent": ascent,
        "descent": descent,
        "lineHeight": ascent + descent,
        "width": atlas_width,
        "height": atlas_height,
        "glyphs": glyphs,
    }, bytes(atlas[:atlas_width * atlas_height])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ttf", type=Path)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--size", type=int, default=36)
    parser.add_argument("--weight", type=int, default=500,
                        help="variable-font weight (default 500 Medium; 0 keeps font default)")
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    weight = args.weight if args.weight and args.weight > 0 else None
    meta, atlas = build(args.ttf, size=args.size, weight=weight)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "font-meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    (args.out / "font-atlas.bin.gz").write_bytes(zlib.compress(atlas, 9))
    if args.preview:
        image = Image.new("L", (1024, 180), 0)
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(args.ttf), args.size)
        apply_weight(font, weight)
        draw.text((12, 12), "CarWith Cluster  \u6674\u5929 - \u5468\u6770\u4f26", font=font, fill=255)
        draw.text((12, 54), "\u7b2c\u4e00\u884c\u6b4c\u8bcd\uff1a\u4e58\u7740\u98ce\u4e00\u76f4\u5f80\u524d", font=font, fill=255)
        draw.text((12, 96), "\u7b2c\u4e8c\u884c\u6b4c\u8bcd\uff1a\u770b\u5230\u4e86\u592a\u9633\u7684\u65b9\u5411", font=font, fill=255)
        image.save(str(args.preview))
    print(json.dumps({
        "glyphs": len(meta["glyphs"]),
        "atlas": [meta["width"], meta["height"]],
        "metaBytes": (args.out / "font-meta.json").stat().st_size,
        "atlasGzBytes": (args.out / "font-atlas.bin.gz").stat().st_size,
    }))


if __name__ == "__main__":
    main()
