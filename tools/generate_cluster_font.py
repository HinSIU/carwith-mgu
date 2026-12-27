"""Build the compact R8 glyph atlas used by the cluster media card.

The atlas is generated from an open-source Noto Sans CJK TrueType font
(SIL Open Font License 1.1) and contains ASCII, common punctuation and all
GB2312 level-1/2 Han characters so arbitrary Chinese lyrics can be drawn.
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
    0x266A, 0x266B, 0x25B6, 0x25A0, 0x2022, 0x2026, 0x2014, 0x2013,
    0x2018, 0x2019, 0x201C, 0x201D, 0x3000, 0x3001, 0x3002, 0x300A, 0x300B,
    0x300C, 0x300D, 0x300E, 0x300F, 0x3010, 0x3011, 0x3014, 0x3015,
    0xFF01, 0xFF08, 0xFF09, 0xFF0C, 0xFF0E, 0xFF1A, 0xFF1B, 0xFF1F,
    0xFF5E, 0xFFE5, 0x00B7, 0x00B0,
)


def charset():
    chars = set(chr(code) for code in range(32, 127))
    chars.update(chr(code) for code in EXTRA_CODEPOINTS)
    for high in range(0xB0, 0xF8):
        for low in range(0xA1, 0xFF):
            try:
                value = bytes((high, low)).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(value) == 1:
                chars.add(value)
    return sorted(chars)


def build(ttf_path, size=22, atlas_width=4096, atlas_height=4096):
    font = ImageFont.truetype(str(ttf_path), size)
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
        "source": "Noto Sans CJK / Source Han Sans (SIL OFL 1.1)",
        "size": size,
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
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    meta, atlas = build(args.ttf, size=args.size)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "font-meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    (args.out / "font-atlas.bin.gz").write_bytes(zlib.compress(atlas, 9))
    if args.preview:
        image = Image.new("L", (1024, 180), 0)
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(args.ttf), args.size)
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
