#!/usr/bin/env python3
"""Fetch a small current-weather snapshot for the CarWith cluster top card.

Reads optional /var/opt/carwith/weather.json:
  {"enabled": true, "latitude": 31.2304, "longitude": 121.4737, "location": "上海"}
Uses Open-Meteo (no API key) and writes /run/carwith/weather.json atomically.
Python 3 standard library only.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import urllib.parse
import urllib.request

DEFAULT_CONFIG = "/var/opt/carwith/weather.json"
DEFAULT_OUT = "/run/carwith/weather.json"
DEFAULT_LAT = 31.2304
DEFAULT_LON = 121.4737

WEATHER = {
    0: ("晴", "sunny"),
    1: ("晴间多云", "partly"),
    2: ("多云", "partly"),
    3: ("阴", "cloudy"),
    45: ("雾", "fog"),
    48: ("雾凇", "fog"),
    51: ("小毛毛雨", "rain"),
    53: ("毛毛雨", "rain"),
    55: ("大毛毛雨", "rain"),
    56: ("冻毛毛雨", "rain"),
    57: ("强冻毛毛雨", "rain"),
    61: ("小雨", "rain"),
    63: ("中雨", "rain"),
    65: ("大雨", "rain"),
    66: ("冻雨", "rain"),
    67: ("强冻雨", "rain"),
    71: ("小雪", "snow"),
    73: ("中雪", "snow"),
    75: ("大雪", "snow"),
    77: ("米雪", "snow"),
    80: ("阵雨", "rain"),
    81: ("强阵雨", "rain"),
    82: ("暴雨", "rain"),
    85: ("阵雪", "snow"),
    86: ("强阵雪", "snow"),
    95: ("雷阵雨", "thunder"),
    96: ("雷阵雨伴冰雹", "thunder"),
    99: ("强雷暴伴冰雹", "thunder"),
}


def read_config(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    enabled = data.get("enabled", True) is not False
    try:
        lat = float(data.get("latitude", DEFAULT_LAT))
        lon = float(data.get("longitude", DEFAULT_LON))
    except (TypeError, ValueError):
        lat, lon = DEFAULT_LAT, DEFAULT_LON
    location = str(data.get("location", "") or "")[:40]
    return {"enabled": enabled, "latitude": lat, "longitude": lon, "location": location}


def fetch(lat, lon, timeout=10):
    query = urllib.parse.urlencode({
        "latitude": "%.4f" % lat,
        "longitude": "%.4f" % lon,
        "current": "weather_code",
        "timezone": "auto",
    })
    url = "https://api.open-meteo.com/v1/forecast?" + query
    request = urllib.request.Request(url, headers={"User-Agent": "carwith-mgu-weather/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    current = data.get("current") if isinstance(data, dict) else None
    code = current.get("weather_code") if isinstance(current, dict) else None
    if not isinstance(code, int):
        raise ValueError("weather_code missing")
    text, icon = WEATHER.get(code, ("多云", "partly"))
    return {"code": code, "text": text, "icon": icon}


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd, temporary = tempfile.mkstemp(prefix=".weather-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--stdout", action="store_true",
                        help="print the full snapshot JSON to stdout instead of writing --out "
                             "(used by carwith-cluster while fetching under the uplink-allowed UID)")
    args = parser.parse_args(argv)
    cfg = read_config(args.config)

    def emit(snapshot, summary=None):
        if args.stdout:
            print(json.dumps(snapshot, ensure_ascii=False))
        else:
            write_json_atomic(args.out, snapshot)
            if summary is not None:
                print(json.dumps(summary, ensure_ascii=False))

    if not cfg["enabled"]:
        emit({
            "version": 1,
            "enabled": False,
            "updatedAt": int(time.time() * 1000),
            "text": "--",
            "icon": "partly",
        })
        print("weather disabled", file=sys.stderr)
        return 0
    try:
        info = fetch(cfg["latitude"], cfg["longitude"], timeout=args.timeout)
    except Exception as exc:  # network / DNS / TLS / bad response
        print("weather fetch failed: " + str(exc), file=sys.stderr)
        return 1
    emit({
        "version": 1,
        "enabled": True,
        "updatedAt": int(time.time() * 1000),
        "latitude": cfg["latitude"],
        "longitude": cfg["longitude"],
        "location": cfg["location"],
        "code": info["code"],
        "text": info["text"],
        "icon": info["icon"],
    }, {"text": info["text"], "icon": info["icon"], "code": info["code"]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
