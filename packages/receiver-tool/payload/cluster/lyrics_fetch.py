"""Fetch a full timestamped lyric (LRC) for the currently playing track.

CarLife pushes only the lyric line that just started, so the next line is not
in the CarWith protocol.  This helper looks the track up in NetEase Cloud
Music (public JSON endpoints, no account) and prints an LRC snapshot on stdout
so the root carwith-cluster service can write it for the renderer.  It runs
as UID 61010 (the receiver's mgu-uplink allowed UID), like weather_fetch.py.

usage: lyrics_fetch.py --title TITLE --artist ARTIST [--duration-ms N] --stdout
"""

import argparse
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

SEARCH_URL = "https://music.163.com/api/search/get?"
LYRIC_URL = "https://music.163.com/api/song/lyric?"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36",
    "Referer": "https://music.163.com/",
    "Accept": "application/json, text/plain, */*",
}
MAX_LINES = 400
MAX_TEXT = 120
TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
META_RE = re.compile(r"^\[[a-zA-Z]+:.*\]$")


def normalize(value):
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[\(（\[【].*?[\)）\]】]", "", text)
    return text.strip()


def _duration_ms(song):
    value = song.get("duration") if isinstance(song, dict) else None
    if isinstance(value, (int, float)) and value > 0:
        return int(value if value > 10000 else value * 1000)
    dt = song.get("dt") if isinstance(song, dict) else None
    if isinstance(dt, (int, float)) and dt > 0:
        return int(dt)
    return 0


def _artists(song):
    out = []
    for item in (song.get("artists") or song.get("ar") or []):
        if isinstance(item, dict) and item.get("name"):
            out.append(str(item["name"]))
    return out


def score_song(song, title, artist, duration_ms=0):
    if not isinstance(song, dict):
        return -1
    want_title = normalize(title)
    want_artist = normalize(artist)
    got_title = normalize(song.get("name"))
    got_artists = [normalize(a) for a in _artists(song)]
    if not want_title or not got_title:
        return -1
    score = 0
    if got_title == want_title:
        score += 100
    elif got_title.startswith(want_title) or want_title.startswith(got_title):
        score += 70
    elif want_title in got_title or got_title in want_title:
        score += 45
    else:
        return -1
    if want_artist:
        if any(a == want_artist for a in got_artists):
            score += 70
        elif any(want_artist in a or a in want_artist for a in got_artists if a):
            score += 35
        elif any(a and a in got_title for a in got_artists):
            score += 10
        else:
            score -= 35
    if "/" in str(song.get("name") or "") or "live" in str(song.get("name") or "").lower():
        # Prefer the studio version over live/medley variants unless it matched exactly.
        if got_title != want_title:
            score -= 10
    got_ms = _duration_ms(song)
    if duration_ms and got_ms:
        diff = abs(got_ms - duration_ms) / 1000.0
        if diff <= 6:
            score += 25
        elif diff <= 15:
            score += 10
        elif diff > 45:
            score -= 15
    return score


def choose_song(songs, title, artist, duration_ms=0):
    ranked = []
    for index, song in enumerate(songs or []):
        score = score_song(song, title, artist, duration_ms)
        if score > 0:
            ranked.append((score, index, song))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in ranked]


def parse_lrc(text):
    """Parse LRC text into [{t: milliseconds, text: line}], sorted by time."""
    lines = []
    seen = set()
    for raw in str(text or "").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or META_RE.match(line):
            continue
        tags = list(TIMESTAMP_RE.finditer(line))
        if not tags:
            continue
        lyric = line[tags[-1].end():].strip()
        if not lyric:
            continue
        lyric = lyric[:MAX_TEXT]
        for tag in tags:
            minutes = int(tag.group(1))
            seconds = int(tag.group(2))
            frac = tag.group(3) or ""
            if len(frac) == 0:
                ms = 0
            elif len(frac) == 1:
                ms = int(frac) * 100
            elif len(frac) == 2:
                ms = int(frac) * 10
            else:
                ms = int(frac[:3])
            t = minutes * 60000 + seconds * 1000 + ms
            key = (t, lyric)
            if key in seen:
                continue
            seen.add(key)
            lines.append({"t": t, "text": lyric})
    lines.sort(key=lambda item: (item["t"], item["text"]))
    return lines[:MAX_LINES]


def fetch_json(url, timeout=8.0):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2 * 1024 * 1024)
    return json.loads(raw.decode("utf-8", "replace"))


def fetch_lyrics(title, artist, duration_ms=0):
    query = ("%s %s" % (title or "", artist or "")).strip()
    snapshot = {"title": title or "", "artist": artist or "", "source": "", "id": None, "lines": [], "error": ""}
    if not query:
        snapshot["error"] = "empty track"
        return snapshot
    try:
        search = fetch_json(SEARCH_URL + urllib.parse.urlencode({"s": query, "type": 1, "limit": 10}))
        songs = ((search.get("result") or {}).get("songs") or []) if isinstance(search, dict) else []
        candidates = choose_song(songs, title, artist, duration_ms)[:3]
        if not candidates:
            snapshot["error"] = "no match"
            return snapshot
        for song in candidates:
            song_id = song.get("id")
            if not song_id:
                continue
            payload = fetch_json(LYRIC_URL + urllib.parse.urlencode({"id": song_id, "lv": 1, "kv": 1, "tv": -1}))
            lrc = ((payload.get("lrc") or {}).get("lyric") or "") if isinstance(payload, dict) else ""
            lines = parse_lrc(lrc)
            if lines:
                snapshot.update({"source": "netease", "id": song_id, "lines": lines,
                                 "name": str(song.get("name") or "")})
                return snapshot
        snapshot["error"] = "no timestamped lyric"
        return snapshot
    except Exception as exc:  # network / DNS / malformed reply
        snapshot["error"] = str(exc)[:160]
        return snapshot


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--title", default="")
    parser.add_argument("--artist", default="")
    parser.add_argument("--duration-ms", type=int, default=0)
    parser.add_argument("--stdout", action="store_true")
    args = parser.parse_args(argv)
    snapshot = fetch_lyrics(args.title, args.artist, args.duration_ms)
    output = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    if args.stdout:
        sys.stdout.write(output + "\n")
    else:
        sys.stdout.write(json.dumps({k: snapshot[k] for k in ("title", "artist", "source", "id", "error")},
                                    ensure_ascii=False) + "\n")
        sys.stdout.write("lines: %d\n" % len(snapshot["lines"]))
    if snapshot.get("error"):
        sys.stderr.write("lyrics_fetch: %s\n" % snapshot["error"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
