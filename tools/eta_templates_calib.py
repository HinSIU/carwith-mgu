"""Generate a local ETA template override (/var/opt/carwith/eta-templates.json).

Use this on a real head unit after exporting/obtaining a font atlas that
matches the vehicle's cluster font (same font-meta.json + font-atlas.bin.gz
format as payload/cluster). carwith-vision prefers the override file when it
exists and validates it the same way as the bundled templates.

No screenshots are used to extract glyphs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import eta_templates_build as builder  # noqa: E402

DEFAULT_OUT = "/var/opt/carwith/eta-templates.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-dir", required=True,
                        help="directory with font-meta.json and font-atlas.bin.gz")
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    out = Path(args.out)
    try:
        templates = builder.build_templates(args.font_dir)
    except Exception as exc:
        print("eta-templates-calib: " + str(exc), file=sys.stderr)
        return 1
    doc = builder.make_document(templates)
    if args.check:
        if not out.is_file():
            print("eta-templates-calib: missing " + str(out), file=sys.stderr)
            return 1
        ok, messages = builder.check_templates(out, args.font_dir)
        if ok:
            print("override OK: %s hash=%s" % (out, doc["hash"]))
            return 0
        for m in messages:
            print("eta-templates-calib: " + m, file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote %s: %d chars 16x24 hash=%s" % (out, len(doc["chars"]), doc["hash"]))
    print("restart carwith-vision to load the override (or it picks it up on next start)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
