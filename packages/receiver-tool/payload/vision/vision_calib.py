"""Local vision calibration dump (Python 3.12 stdlib only).

Runs locally on the head unit (never uploads, never touches the debug bundle):
reads a raw center-display frame (file with --frame or live capture with
--grab), crops every lane candidate ROI and the ETA ROIs to PNG, runs the
lane analyzer + ETA OCR diagnostics on that frame and writes calib.json next
to the images.

CLI:
  python vision_calib.py --frame /run/carwith/vision/center.rgb --out /var/opt/carwith/calib
  python vision_calib.py --grab --out /var/opt/carwith/calib [--no-full]
  python vision_calib.py --frame f.raw --out DIR --config /var/opt/carwith/vision-config.json

Function API:
  dump_calibration(frame, out_dir, opts) -> calib document (also written as calib.json)
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import time
import zlib

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import frame_source  # noqa: E402
import vision_rois  # noqa: E402
import vision_lanes  # noqa: E402

try:
    import eta_ocr  # noqa: E402
except Exception:  # pragma: no cover - optional
    eta_ocr = None

DEFAULT_OUT = "/var/opt/carwith/calib"


# ---------- PNG encoding (pure stdlib) ----------

def png_encode_rgb(w, h, rgb_bytes):
    """Encode row-major RGB bytes as an 8-bit truecolour PNG."""
    stride = w * 3
    raw = bytearray()
    for y in range(h):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgb_bytes[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))

    ihdr = struct.pack(">IIBBBBB", int(w), int(h), 8, 2, 0, 0, 0)
    # zlib level 1: much faster encoding for local-only calibration crops; the
    # size increase is acceptable for manual / rare diagnostic dumps.
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 1)) + chunk(b"IEND", b""))


def crop_rgb(frame, x, y, w, h):
    """Return (w, h, rgb bytes) for the requested rectangle clipped to frame."""
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(frame.w, x0 + int(w))
    y1 = min(frame.h, y0 + int(h))
    if x1 <= x0 or y1 <= y0:
        return 0, 0, b""
    cw, ch = x1 - x0, y1 - y0
    data = frame.data
    chn = frame.channels
    fw = frame.w
    out = bytearray()
    if frame.bgra:
        for yy in range(y0, y1):
            base = (yy * fw + x0) * chn
            for _ in range(cw):
                out.append(data[base + 2])
                out.append(data[base + 1])
                out.append(data[base])
                base += chn
    else:
        for yy in range(y0, y1):
            base = (yy * fw + x0) * chn
            out.extend(data[base:base + cw * chn])
    return cw, ch, bytes(out)


def thumbnail_rgb(frame, max_width=960, max_height=540):
    """Nearest-neighbour downscale; identity when the frame is already small."""
    factor = 1
    while frame.w // factor > max_width or frame.h // factor > max_height:
        factor += 1
    if factor <= 1:
        return frame.w, frame.h, crop_rgb(frame, 0, 0, frame.w, frame.h)[2]
    tw = max(1, frame.w // factor)
    th = max(1, frame.h // factor)
    out = bytearray()
    for ty in range(th):
        yy = min(frame.h - 1, ty * factor)
        for tx in range(tw):
            xx = min(frame.w - 1, tx * factor)
            r, g, b = frame.pixel(xx, yy)
            out.append(r)
            out.append(g)
            out.append(b)
    return tw, th, bytes(out)


# ---------- calibration analysis ----------

def _gen_ms(opts):
    v = (opts or {}).get("generated_at_ms")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return int(v)
    return int(time.time() * 1000)


def _iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000.0))


def _default_paths(opts):
    o = opts or {}
    lane_rois_path = o.get("lane_rois_path") or str(_HERE / "lane_rois.json")
    eta_rois_path = o.get("eta_rois_path") or str(_HERE / "eta_rois.json")
    templates_path = o.get("templates_path") or str(_HERE / "eta_templates.json")
    config_path = o.get("config_path")
    if config_path is None and Path(vision_rois.DEFAULT_VISION_CONFIG).is_file():
        config_path = vision_rois.DEFAULT_VISION_CONFIG
    return lane_rois_path, eta_rois_path, templates_path, config_path


def _lane_entry(roi, px_roi, cand):
    sub = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
    ok = bool(cand.get("ok"))
    return {
        "roiName": roi["name"],
        "roiPx": {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]},
        "pct": dict(px_roi["pct"]),
        "ok": ok,
        "reject": "" if ok else (cand.get("reject") or "geometry_reject"),
        "stage": cand.get("stage", ""),
        "bgClass": cand.get("bgClass", ""),
        "bgLuma": cand.get("bgLuma"),
        "borderTop1": cand.get("borderTop1", sub.get("perimeterMatch")),
        "borderTop2": cand.get("borderTop2", sub.get("borderTop2Coverage", sub.get("borderTop2"))),
        "borderUniformity": cand.get("borderUniformity", sub.get("borderUniformity")),
        "perimeterMatch": cand.get("perimeterMatch", sub.get("perimeterMatch")),
        "perimeterPass": bool(cand.get("perimeterPass", ok)),
        "fgRatio": cand.get("fgRatio", sub.get("fgRatio")),
        "detail": cand.get("detail", ""),
    }


def _eta_summary(proc, frame, roi, px_roi, now_ms, layout=None):
    if layout not in ("full", "split"):
        layout = "split" if "split" in str(roi["name"]).lower() else "full"
    try:
        doc = proc.process(frame, now_ms, True, layout, 0.9, {}, None)
    except Exception as exc:  # never fail the calibration dump
        return {
            "layout": layout,
            "roiPx": {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]},
            "pct": dict(px_roi["pct"]),
            "error": str(exc),
        }
    diag = doc.get("diagnostics") if isinstance(doc.get("diagnostics"), dict) else {}
    return {
        "layout": layout,
        "roiPx": diag.get("roiPx") or {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]},
        "pct": dict(px_roi["pct"]),
        "rejectReason": doc.get("rejectReason", ""),
        "detail": doc.get("detail", ""),
        "stage": diag.get("stage", ""),
        "lineCount": diag.get("lineCount", 0),
        "lines": diag.get("lines", []),
        "glyphMatches": diag.get("glyphMatches", []),
        "componentsKept": diag.get("componentsKept", 0),
        "maskPixels": diag.get("maskPixels", 0),
        "droppedComponents": diag.get("droppedComponents", 0),
        "droppedBands": diag.get("droppedBands", 0),
        "excludedPx": diag.get("excludedPx", 0),
        "bg": diag.get("bg"),
        "thr": diag.get("thr"),
        "bright": diag.get("bright"),
        "keptComponents": diag.get("keptComponents", []),
        "groups": diag.get("groups", []),
        "gaps": diag.get("gaps", []),
        "segmentMode": diag.get("segmentMode"),
        "charGapMergePx": diag.get("charGapMergePx"),
        "valleyRatio": diag.get("valleyRatio"),
        "multiThreshold": diag.get("multiThreshold"),
        "altThreshold": diag.get("altThreshold"),
        "procMs": diag.get("procMs"),
        "templatesLoaded": diag.get("templatesLoaded", proc.templates is not None),
        "templatesSource": diag.get("templatesSource", proc.templates_source),
    }


def dump_calibration(frame, out_dir, opts=None):
    """Write crop PNGs + calib.json for one frame into out_dir (local only)."""
    opts = opts if isinstance(opts, dict) else {}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lane_rois_path, eta_rois_path, templates_path, config_path = _default_paths(opts)
    now_ms = _gen_ms(opts)
    processed_at_ms = opts.get("processed_at_ms")
    if isinstance(processed_at_ms, bool) or not isinstance(processed_at_ms, (int, float)):
        processed_at_ms = now_ms
    proc_ms = opts.get("proc_ms")
    if isinstance(proc_ms, bool) or not isinstance(proc_ms, (int, float)):
        proc_ms = 0.0
    seam_x = None
    if isinstance(opts.get("seam"), dict) and isinstance(opts["seam"].get("x"), (int, float)):
        seam_x = int(opts["seam"]["x"])
    include_masks = opts.get("include_masks") is not False
    include_full_thumb = opts.get("include_full_thumb")
    if include_full_thumb is None:
        include_full_thumb = not opts.get("no_full")
    include_full_hd = bool(opts.get("include_full_hd"))
    files = {}

    def write_png(name, rgb, w, h):
        data = png_encode_rgb(w, h, rgb)
        (out_dir / name).write_bytes(data)
        files[name] = {"w": int(w), "h": int(h), "bytes": len(data)}

    config_errors = []
    lane = {"attempts": [], "processResult": None}
    eta = {}
    rec = None
    try:
        rec = vision_lanes.LaneRecognizer(lane_rois_path, config_path)
        config_errors = list(getattr(rec, "config_errors", []) or [])
        for roi in rec.rois:
            px_roi = vision_rois.pct_rect_to_px(roi, frame.w, frame.h)
            cand = vision_lanes.analyze_roi(frame, px_roi, rec.analyze_opts)
            lane["attempts"].append(_lane_entry(roi, px_roi, cand))
            cw, ch, rgb = crop_rgb(frame, px_roi["x"], px_roi["y"], px_roi["w"], px_roi["h"])
            if cw and ch:
                write_png("lane-%s.png" % roi["name"], rgb, cw, ch)
        # processResult summary (two-frame confirm path, full layout)
        try:
            proc = vision_lanes.LaneRecognizer(lane_rois_path, config_path)
            proc.process(frame, now_ms - 2000, True, "full", 0.9)
            doc = proc.process(frame, now_ms, True, "full", 0.9)
            lane["processResult"] = {
                "layout": "full",
                "displayable": bool(doc.get("displayable")),
                "rejectReason": doc.get("rejectReason", ""),
                "rejectStage": doc.get("rejectStage", ""),
                "detail": doc.get("detail", ""),
                "roi": doc.get("roi"),
                "confidence": doc.get("confidence"),
                "qualities": doc.get("quality"),
            }
        except Exception as exc:
            lane["processResult"] = {"error": str(exc)}
    except Exception as exc:
        lane["error"] = str(exc)

    eta_proc = None
    if eta_ocr is not None:
        try:
            eta_proc = eta_ocr.EtaProcessor(eta_rois_path, templates_path,
                                            templates_override=opts.get("templates_override"),
                                            config_path=config_path)
            if seam_x is not None:
                eta_proc._seam_x = seam_x
            for item in getattr(eta_proc, "config_errors", []) or []:
                if item not in config_errors:
                    config_errors.append(item)
            for roi in eta_proc.rois:
                name = roi["name"]
                px_roi = vision_rois.pct_rect_to_px(roi, frame.w, frame.h, seam_x=seam_x)
                cw, ch, rgb = crop_rgb(frame, px_roi["x"], px_roi["y"], px_roi["w"], px_roi["h"])
                if cw and ch:
                    write_png("eta-%s.png" % name, rgb, cw, ch)
                if include_masks:
                    try:
                        exclude_px = eta_proc._exclude_boxes(frame, px_roi)
                        _a, mask, mw, mh, _bg, _thr = eta_proc._read_alpha(frame, px_roi, exclude_px=exclude_px)
                        if mw and mh:
                            mask_rgb = bytearray(mw * mh * 3)
                            for idx, val in enumerate(mask):
                                if val:
                                    o = idx * 3
                                    mask_rgb[o] = mask_rgb[o + 1] = mask_rgb[o + 2] = 255
                            write_png("eta-mask-%s.png" % name, bytes(mask_rgb), mw, mh)
                    except Exception:
                        pass
                eta[name] = _eta_summary(eta_proc, frame, roi, px_roi, now_ms)
        except Exception as exc:
            eta["error"] = str(exc)

    full_name = ""
    if include_full_thumb:
        ts = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now_ms / 1000.0))
        full_name = "full-%s.png" % ts
        tw, th, rgb = thumbnail_rgb(frame)
        if tw and th:
            write_png(full_name, rgb, tw, th)
    if include_full_hd:
        fw, fh, frgb = crop_rgb(frame, 0, 0, frame.w, frame.h)
        if fw and fh:
            write_png("full-hd-%s.png" % time.strftime("%Y%m%d-%H%M%S", time.gmtime(now_ms / 1000.0)), frgb, fw, fh)

    doc = {
        "version": 2,
        "trigger": str(opts.get("trigger") or "manual"),
        "layout": str(opts.get("layout") or ""),
        "seam": opts.get("seam"),
        "generatedAt": _iso(now_ms),
        "generatedAtMs": int(now_ms),
        "processedAt": _iso(int(processed_at_ms)),
        "processedAtMs": int(processed_at_ms),
        "procMs": round(float(proc_ms), 2),
        "nav": opts.get("nav") if isinstance(opts.get("nav"), dict) else None,
        "frame": {
            "w": int(frame.w),
            "h": int(frame.h),
            "format": str(frame.fmt),
            "bytes": len(frame.data),
            "seq": int(getattr(frame, "seq", 0) or 0),
        },
        "configErrors": config_errors,
        "effective": {
            "lane": dict(getattr(rec, "analyze_opts", {}) or {}),
            "eta": {
                "filterNoise": bool(getattr(eta_proc, "filter_noise", True)),
                "nccMin": getattr(eta_proc, "ncc_min", eta_ocr.NCC_MIN if eta_ocr else None),
                "exclude": list(getattr(eta_proc, "exclude_pct", []) or []),
                "textAreas": list(getattr(eta_proc, "text_area_pct", []) or []),
            },
        },
        "lane": lane,
        "eta": eta,
        "files": files,
    }
    # add calib.json size to files, then write final JSON
    probe = json.dumps(doc, ensure_ascii=False, indent=2)
    doc["files"]["calib.json"] = {"bytes": len(probe.encode("utf-8"))}
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    (out_dir / "calib.json").write_text(text + "\n", encoding="utf-8")
    return doc


# ---------- retention (local rotation) ----------

def dir_size_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(str(path)):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def rotate_calib_dirs(out_dir, max_entries=6, max_total_bytes=12582912):
    """Keep the newest max_entries dump directories within max_total_bytes.

    Deletes older `<ts>-<layout>-<reason>` subdirectories under out_dir and
    returns the list of kept directory names.
    """
    out_dir = Path(out_dir)
    try:
        max_entries = max(1, int(max_entries))
    except (TypeError, ValueError):
        max_entries = 6
    try:
        max_total_bytes = max(1, int(max_total_bytes))
    except (TypeError, ValueError):
        max_total_bytes = 12582912
    try:
        entries = [p for p in out_dir.iterdir() if p.is_dir() and not p.is_symlink()]
    except OSError:
        return []
    def mtime_of(p):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0
    entries.sort(key=lambda p: (mtime_of(p), p.name), reverse=True)
    kept = []
    total = 0
    for idx, entry in enumerate(entries):
        size = dir_size_bytes(entry)
        if idx < max_entries and total + size <= max_total_bytes:
            kept.append(entry.name)
            total += size
            continue
        try:
            shutil.rmtree(str(entry), ignore_errors=True)
        except OSError:
            pass
    return kept


# ---------- CLI ----------

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--frame", help="raw frame file (byte size selects w/h/format)")
    src.add_argument("--grab", action="store_true", help="capture one frame via frame_source")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--no-full", action="store_true", help="skip the whole-frame thumbnail")
    parser.add_argument("--config", default=None, help="vision-config.json path")
    parser.add_argument("--lane-rois", default=None)
    parser.add_argument("--eta-rois", default=None)
    parser.add_argument("--templates", default=None)
    parser.add_argument("--grabber", default=os.environ.get("CARWITH_GRABBER", frame_source.DEFAULT_GRABBER))
    parser.add_argument("--shm-dir", default=frame_source.DEFAULT_SHM_DIR)
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        if args.frame:
            data = Path(args.frame).read_bytes()
            frame = frame_source.parse_capture_bytes(data)
        else:
            frame = frame_source.FrameSource(grabber=args.grabber, shm_dir=args.shm_dir).capture()
    except (OSError, frame_source.CaptureError) as exc:
        print("carwith-vision-calib: " + str(exc), file=sys.stderr)
        return 1
    opts = {
        "config_path": args.config,
        "lane_rois_path": args.lane_rois,
        "eta_rois_path": args.eta_rois,
        "templates_path": args.templates,
        "no_full": bool(args.no_full),
        "include_full_thumb": not bool(args.no_full),
        "include_masks": True,
        "trigger": "manual",
    }
    try:
        doc = dump_calibration(frame, args.out, opts)
    except Exception as exc:
        print("carwith-vision-calib: " + str(exc), file=sys.stderr)
        return 1
    if not args.quiet:
        print(json.dumps({
            "out": str(args.out),
            "frame": doc["frame"],
            "files": sorted(doc["files"].keys()),
            "configErrors": doc["configErrors"],
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
