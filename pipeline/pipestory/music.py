"""Music as the episode's soundtrack (0.15, PRD §5.6).

Sources (each writes the bronze event contract with its own `device_id`):

* PC: the collector reads Windows' "now playing" and writes one line per play to
  `spool/media/<story_date>.jsonl` (`source = "media"`; collector/src/media.rs).
* Phone (off by default): the companion reads Android's media sessions and the PC sync
  service writes `inbox/android/<device_id>/media-<UTC date>.jsonl`.

Steps:

* `ingest` -> `bronze_media_plays`: denylisted apps, titles and artists dropped; a
  source turned off in `[music]` is not read.
* `build_tracks` -> `silver_music_tracks`: titles tidied ("Artist - Song (Official
  Video)" -> Song by Artist), scrubbed, classified (music or not), repeats a few minutes
  apart merged (pauses, the same song on PC and phone), listens under 30 s dropped,
  each listen tied to the story beat it played in.
* `gold(...)` -> the `music` block of gold_daily_metrics: the day's soundtrack (what
  counts follows `[music] counts`), top tracks and artists.

`[music]` in pipestory.toml: `pc` (true), `phone` (false), `counts` ("music" = music
only, best guess | "everything"), `show` ("story" = soundtrack list + the storyteller
may mention songs | "list" | "off"), `always_channels`, `never_channels`."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import pause
from .config import Config
from .db import insert_rows
from .ingest import StepResult, id_base, now_utc
from .patterns import app_matches, title_matches
from .scrub import Scrubber
from .sources import android
from .timeutil import parse_utc

DEFAULTS = {"pc": True, "phone": False, "counts": "music", "show": "story", "always_channels": [], "never_channels": []}
COUNTS = ("music", "everything")
SHOWS = ("story", "list", "off")
MIN_LISTEN_SEC = 30
MERGE_GAP = timedelta(minutes=5)
MAX_PLAY = timedelta(hours=12)
MAX_TEXT = 120
MAX_TRACKS = 40  # in gold (the day's list)
PHONE_ID_OFFSET = 500_000


def settings(cfg: Config | None) -> dict:
    """`[music]` with defaults; unknown values fall back to the default."""
    m = dict(DEFAULTS) | {k: v for k, v in ((cfg.music if cfg else None) or {}).items() if k in DEFAULTS}
    m["pc"], m["phone"] = bool(m["pc"]), bool(m["phone"])
    m["counts"] = m["counts"] if m["counts"] in COUNTS else "music"
    m["show"] = m["show"] if m["show"] in SHOWS else "story"
    for k in ("always_channels", "never_channels"):
        v = m[k]
        m[k] = [str(x).strip() for x in ([v] if isinstance(v, str) else (v or [])) if str(x).strip()]
    return m


# ------------------------------------------------------------ classifier ---

# players that only play music (app name, app key or Android package, lower case)
MUSIC_APPS = {
    "spotify", "spotify.exe", "com.spotify.music",
    "youtube music", "youtube-music", "com.google.android.apps.youtube.music",
    "apple music", "applemusic.exe", "com.apple.android.music", "itunes", "itunes.exe",
    "soundcloud", "soundcloud.exe", "com.soundcloud.android",
    "deezer", "deezer.exe", "deezer.android.app",
    "tidal", "tidal.exe", "com.aspiro.tidal",
    "amazon music", "amazon music.exe", "com.amazon.mp3",
    "joox", "com.tencent.ibg.joox", "resso", "com.moonvideo.android.resso",
    "langit musik", "com.langitmusik.app",
    "media player", "microsoft.media.player.exe", "windows media player", "wmplayer.exe",
    "foobar2000", "foobar2000.exe", "musicbee", "musicbee.exe", "aimp", "aimp.exe", "winamp", "winamp.exe",
    "com.sec.android.app.music", "com.miui.player", "com.google.android.music", "com.oppo.music", "com.heytap.music",
}
# players of anything: music when the player says so or the file has an artist/album
MEDIA_PLAYERS = {"vlc", "vlc.exe", "org.videolan.vlc", "mpv", "mpv.exe", "potplayer", "potplayermini64.exe", "movies & tv", "video.ui.exe"}
# channels that post music (YouTube), lower case
MUSIC_CHANNELS = {
    "lofi girl", "chilledcow", "chillhop music", "nocopyrightsounds", "ncs", "proximity", "trap nation", "mrsuicidesheep",
    "majestic casual", "colors", "colorsxstudios", "npr music", "genius", "88rising", "the vibe guide", "cafe music bgm channel",
    "trinity optima production", "musica studio's", "musica studios", "nagaswara", "sony music indonesia", "universal music indonesia",
    "warner music indonesia", "aquarius musikindo", "hits records", "hybe labels", "smtown", "jyp entertainment", "1thek (원더케이)",
    "1thek", "stone music entertainment", "mnet k-pop", "studio ghibli", "a colors show", "tiny desk concerts",
}

R_OFFICIAL = re.compile(r"(?i)\bofficial\s+(music\s+video|video\s+musik|audio|video|mv|m/v|lyric\s+video|lyrics?\s+video|visuali[sz]er|live\s+video)\b")
R_LYRICS = re.compile(r"(?i)\b(lyrics?|lirik|lyric\s+video|letra|歌詞)\b")
R_LOFI = re.compile(r"(?i)\blo-?fi\b")
R_OST = re.compile(r"(?i)\b(o\.?s\.?t\.?|original\s+(motion\s+picture\s+)?soundtrack|soundtrack)\b")
R_MV = re.compile(r"(?i)(\bM/V\b|\[MV\]|\(MV\)|\bMV\b|\bmusic\s+video\b|\bvideo\s+klip\b|\bvideo\s+clip\b|\(audio\)|\[audio\])")
R_MUSICAL = re.compile(r"(?i)(\bfeat\.|\bft\.|\bremix\b|\bacoustic\b|\bcover\b|\bkaraoke\b|\binstrumental\b|\bunplugged\b|\blive\s+session\b)")
R_NOT_MUSIC = re.compile(
    r"(?i)(\bpodcast\b|\bepisode\b|\beps?\.?\s*\d|\bep\.\s*\d|#\d|\btutorial\b|\bhow\s+to\b|\breview\b|\bnews\b|\bberita\b|\btrailer\b|"
    r"\bgameplay\b|\bwalkthrough\b|\bvlog\b|\breaction\b|\binterview\b|\bwawancara\b|\bwebinar\b|\blecture\b|\bcourse\b|\bkuliah\b|"
    r"\bexplained\b|\bdocumentary\b|\bunboxing\b|\bstream\s+highlights\b|\bpart\s+\d|\bbagian\s+\d)"
)
R_TOPIC = re.compile(r"\s+-\s+Topic$", re.I)
R_NOISE = re.compile(
    r"(?i)\s*[\(\[\{【]\s*(official\s+[^\)\]\}】]*|lyrics?[^\)\]\}】]*|lirik[^\)\]\}】]*|audio|mv|m/v|hd|hq|4k|visuali[sz]er|music\s+video|video\s+clip|video\s+klip|explicit|clean)\s*[\)\]\}】]"
)
R_PIPE_TAIL = re.compile(r"\s+[|｜]\s+.*$")


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").casefold()).split())


def _split_artist_song(title: str) -> tuple[str, str] | None:
    """'Artist - Song' (also – and —): both sides short, the left side no sentence."""
    m = re.match(r"^\s*(.+?)\s+[-–—]\s+(.+?)\s*$", title)
    if not m:
        return None
    left, right = m.group(1).strip(), m.group(2).strip()
    if not left or not right or len(left.split()) > 5 or len(right.split()) > 9:
        return None
    if re.search(r"\d{3,}", left) or left.endswith(("?", "!", ":")):
        return None
    return left, right


def _override(lst: list[str], artist: str, app: str) -> bool:
    a = _norm(R_TOPIC.sub("", artist or ""))
    return any(_norm(x) and (_norm(x) == a or _norm(x) == _norm(app)) for x in lst)


def classify(title: str, artist: str = "", app: str = "", app_key: str = "", kind: str | None = None,
             always: list[str] | None = None, never: list[str] | None = None) -> tuple[bool, str]:
    """Music or not (best guess) -> (is_music, reason). Music apps always count; for
    YouTube and other browser media the title and channel decide; the owner's lists win."""
    title, artist, app = title or "", artist or "", app or ""
    if _override(never or [], artist, app):
        return False, "never"
    if _override(always or [], artist, app):
        return True, "always"
    keys = {app.casefold(), (app_key or "").casefold()}
    if keys & MUSIC_APPS:
        return True, "music_app"
    if keys & MEDIA_PLAYERS:
        if kind == "music" or (artist and kind != "video"):
            return True, "audio_file"
        return False, "video_file"
    if R_TOPIC.search(artist):
        return True, "topic"
    if "vevo" in artist.casefold():
        return True, "vevo"
    if R_TOPIC.sub("", artist).casefold().strip() in MUSIC_CHANNELS:
        return True, "channel"
    for rx, why in ((R_OFFICIAL, "official"), (R_MV, "music_video"), (R_LYRICS, "lyrics"), (R_LOFI, "lofi"), (R_OST, "ost")):
        if rx.search(title):
            return True, why
    if R_NOT_MUSIC.search(title):
        return False, "not_music"
    if kind == "music":
        return True, "player_says_music"
    if _split_artist_song(R_NOISE.sub("", title)):
        return True, "artist_song"
    if R_MUSICAL.search(title):
        return True, "musical_words"
    return False, "unknown"


# guesses made from a video's title: there "Artist - Song" names the artist
SPLIT_REASONS = {"topic", "vevo", "channel", "official", "music_video", "lyrics", "ost", "artist_song", "musical_words", "always"}


def tidy(title: str, artist: str, reason: str) -> tuple[str, str]:
    """Display form: 'Tulus - Hati-Hati di Jalan (Official Music Video)' by a label's
    channel -> ('Hati-Hati di Jalan', 'Tulus'); 'Band - Topic' -> 'Band'."""
    t = R_NOISE.sub("", title or "").strip()
    t = R_PIPE_TAIL.sub("", t).strip() or (title or "").strip()
    a = R_TOPIC.sub("", artist or "").strip()
    a = re.sub(r"(?i)vevo$", "", a).strip() if a.lower().endswith("vevo") and len(a) > 4 else a
    if (reason in SPLIT_REASONS or (not a and reason not in ("lofi", "not_music", "unknown", "never"))) and not R_LOFI.search(t):
        sp = _split_artist_song(t)
        if sp:
            left, right = sp
            a, t = left, R_NOISE.sub("", right).strip() or right
    return t[:MAX_TEXT], a[:MAX_TEXT]


def track_key(title: str, artist: str) -> str:
    return hashlib.sha1(f"{_norm(artist)}|{_norm(title)}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------- bronze ---


def media_dir(home: Path) -> Path:
    return home / "spool" / "media"


def _text(v, n: int = MAX_TEXT * 2) -> str:
    return " ".join(str(v or "").split())[:n] if isinstance(v, (str, int, float)) else ""


def read_pc(home: Path, d: date) -> tuple[list[dict], int, list[str]]:
    rows, bad, files = [], 0, []
    p = media_dir(home) / f"{d.isoformat()}.jsonl"
    if not p.exists():
        return rows, bad, files
    files.append(f"media/{p.name}")
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            if r.get("story_date") != d.isoformat():
                continue
            s, e = parse_utc(r["start_utc"]), parse_utc(r["end_utc"])
            if e <= s or e - s > MAX_PLAY or not _text(r.get("title")):
                bad += 1
                continue
            rows.append({
                "device_id": str(r.get("device_id") or "unknown"), "source": "media", "app_key": _text(r.get("app_key"), 120),
                "app": _text(r.get("app"), 60) or "Media", "app_id": _text(r.get("app_id"), 200), "title": _text(r.get("title")),
                "artist": _text(r.get("artist")), "album": _text(r.get("album")), "kind": r.get("kind") if r.get("kind") in ("music", "video") else None,
                "start": s, "end": e, "end_reason": _text(r.get("end_reason"), 30), "file": p.name,
            })
        except (ValueError, KeyError, TypeError):
            bad += 1
    return rows, bad, files


def read_phone(home: Path, cfg: Config, d: date) -> tuple[list[dict], int, list[str]]:
    start, end = cfg.clock.bounds(d)
    root = android.inbox(home)
    if not root.is_dir():
        return [], 0, []
    days = {(start - timedelta(days=1)).date(), start.date(), end.date()}
    by_id: dict[str, dict] = {}
    bad, files = 0, []
    for dev_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for day in sorted(days):
            p = dev_dir / f"media-{day.isoformat()}.jsonl"
            if not p.exists():
                continue
            files.append(f"{dev_dir.name}/{p.name}")
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                    dev, pkg = str(r["device_id"]), str(r["package"])
                    s = datetime.fromtimestamp(int(r["start_ms"]) / 1000, tz=timezone.utc).replace(tzinfo=None)
                    e = datetime.fromtimestamp(int(r["end_ms"]) / 1000, tz=timezone.utc).replace(tzinfo=None)
                    if dev != dev_dir.name or not android.R_DEVICE.match(dev) or not android.is_package(pkg) or e <= s or e - s > MAX_PLAY or not _text(r.get("title")):
                        bad += 1
                        continue
                except (ValueError, KeyError, TypeError, OSError, OverflowError):
                    bad += 1
                    continue
                if not (start <= s < end):
                    continue
                eid = str(r.get("id") or f"{dev}|{pkg}|{r['start_ms']}")
                label = _text(r.get("label"), 60)
                by_id[eid] = {
                    "device_id": dev, "source": "android_media", "app_key": pkg, "app": android.KNOWN_PACKAGES.get(pkg.lower()) or label or android.display_name(pkg),
                    "app_id": pkg, "title": _text(r.get("title")), "artist": _text(r.get("artist")), "album": _text(r.get("album")),
                    "kind": None, "start": s, "end": e, "end_reason": _text(r.get("end_reason"), 30), "file": p.name,
                }
    return list(by_id.values()), bad, files


def ingest(con, cfg: Config, home: Path, d: date) -> StepResult:
    ms = settings(cfg)
    rows, bad, files = read_pc(home, d) if ms["pc"] else ([], 0, [])
    if ms["phone"]:
        pr, pb, pf = read_phone(home, cfg, d)
        # 0.16: songs that played while the phone was paused are dropped (an older phone sends them)
        wins = pause.windows(home, "phone")
        pr = [r for r in pr if pause.clip(r["start"], r["end"], wins) == [(r["start"], r["end"])]]
        rows, bad, files = rows + pr, bad + pb, files + pf
    out, dropped = [], 0
    ts = now_utc()
    rows.sort(key=lambda r: (r["start"], r["device_id"], r["app_key"]))
    for r in rows:
        if app_matches(cfg.denylist_apps, r["app_key"]) or app_matches(cfg.denylist_apps, r["app_id"]) or any(
            r[k] and title_matches(cfg.denylist_title_patterns, r[k]) for k in ("title", "artist", "album")
        ):
            dropped += 1
            continue
        off = PHONE_ID_OFFSET if r["source"] == "android_media" else 0
        out.append((
            id_base(d) + off + len(out) + 1, r["device_id"], r["source"], r["app_key"], r["app"], r["app_id"], r["title"],
            r["artist"] or None, r["album"] or None, r["kind"], r["start"], r["end"], d, r["end_reason"] or None, r["file"], ts,
        ))
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_media_plays WHERE story_date = ?", [d])
    if out:
        insert_rows(con, "bronze_media_plays", out)
    con.execute("COMMIT")
    srcs = [k for k in ("pc", "phone") if ms[k]]
    msg = f"sources={','.join(srcs) or 'none'} files={len(files)} malformed={bad} denylisted={dropped}"
    return StepResult(len(rows) + bad, len(out), msg)


# ---------------------------------------------------------------- silver ---


def _beats(con, d: date) -> list[tuple[str, datetime, datetime]]:
    try:
        return con.execute("SELECT beat_id, start_utc, end_utc FROM silver_story_beats WHERE story_date = ? ORDER BY seq", [d]).fetchall()
    except Exception:  # noqa: BLE001
        return []


def _beat_for(beats, s: datetime, e: datetime) -> str | None:
    best, bo = None, 0.0
    for bid, bs, be in beats:
        o = (min(e, be) - max(s, bs)).total_seconds()
        if o > bo:
            best, bo = bid, o
    return best


def merge(plays: list[dict]) -> list[dict]:
    """Plays of the same track a few minutes apart (a pause, a skip back, the same song
    on PC and phone) are one listen; `listened_sec` counts overlapping time once."""
    out: list[dict] = []
    open_by_key: dict[str, dict] = {}
    for p in sorted(plays, key=lambda x: (x["start"], x["end"])):
        cur = open_by_key.get(p["key"])
        if cur and p["start"] - cur["end"] <= MERGE_GAP:
            # time not already counted
            add = (p["end"] - max(p["start"], cur["end"])).total_seconds()
            cur["listened_sec"] += max(0, int(add))
            cur["end"] = max(cur["end"], p["end"])
            cur["segments"] += 1
            cur["devices"].add(p["device_id"])
            continue
        cur = p | {"listened_sec": int((p["end"] - p["start"]).total_seconds()), "segments": 1, "devices": {p["device_id"]}}
        open_by_key[p["key"]] = cur
        out.append(cur)
    return out


def build_tracks(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    ms = settings(cfg)
    rows = con.execute(
        "SELECT device_id, source, app_key, app_name, title, artist, album, kind, start_utc, end_utc FROM bronze_media_plays "
        "WHERE story_date = ? ORDER BY start_utc", [d]
    ).fetchall()
    plays = []
    for dev, src, key, app, title, artist, album, kind, s, e in rows:
        is_music, why = classify(title, artist or "", app or "", key or "", kind, ms["always_channels"], ms["never_channels"])
        t, a = tidy(title, artist or "", why)
        t = scrubber.scrub_text(t) or ""
        a = scrubber.scrub_text(a) or ""
        if not t:
            continue
        plays.append({
            "device_id": dev, "phone": src == "android_media", "app_key": key, "app": app, "title": t, "artist": a,
            "album": scrubber.scrub_text((album or "")[:MAX_TEXT]) or "", "start": s, "end": e,
            "is_music": is_music, "reason": why, "key": track_key(t, a),
        })
    listens = [x for x in merge(plays) if x["listened_sec"] >= MIN_LISTEN_SEC]
    beats = _beats(con, d)
    out = []
    for i, x in enumerate(listens):
        out.append((
            d, f"{d.isoformat()}-m{i + 1:03d}", x["key"], ",".join(sorted(x["devices"])), "phone" if x["phone"] else "pc", x["app_key"], x["app"],
            x["title"], x["artist"] or None, x["album"] or None, x["start"], x["end"], int(x["listened_sec"]), int(x["segments"]),
            bool(x["is_music"]), x["reason"], _beat_for(beats, x["start"], x["end"]),
        ))
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_music_tracks WHERE story_date = ?", [d])
    if out:
        insert_rows(con, "silver_music_tracks", out)
    con.execute("COMMIT")
    music = sum(1 for r in out if r[14])
    return StepResult(len(rows), len(out), f"plays={len(rows)} listens={len(out)} music={music} other={len(out) - music} under_{MIN_LISTEN_SEC}s_dropped={len(merge(plays)) - len(listens)}")


# ------------------------------------------------------------------ gold ---


def gold(con, cfg: Config, d: date) -> dict | None:
    """The `music` block of gold_daily_metrics (None: nothing that counts played)."""
    ms = settings(cfg)
    rows = con.execute(
        "SELECT track_key, device, app_key, app_name, title, artist, album, start_utc, end_utc, listened_sec, segments, is_music, reason, beat_id "
        "FROM silver_music_tracks WHERE story_date = ? ORDER BY start_utc", [d]
    ).fetchall()
    if ms["counts"] == "music":
        rows = [r for r in rows if r[11]]
    if not rows:
        return None
    tz = cfg.clock.tz
    tracks = [
        {"track_key": k, "device": dev, "app_key": ak, "app": an, "title": t, "artist": a, "album": al,
         "start_local": tz.to_local(s).strftime("%H:%M"), "end_local": tz.to_local(e).strftime("%H:%M"),
         "listened_sec": int(sec), "segments": int(seg), "kind": "music" if im else "other", "reason": why, "beat_id": b}
        for k, dev, ak, an, t, a, al, s, e, sec, seg, im, why, b in rows
    ]
    by_track: dict[str, dict] = {}
    by_artist: dict[str, dict] = {}
    for x in tracks:
        bt = by_track.setdefault(x["track_key"], {"title": x["title"], "artist": x["artist"], "plays": 0, "listened_sec": 0})
        bt["plays"] += 1
        bt["listened_sec"] += x["listened_sec"]
        if x["artist"] and x["kind"] == "music":
            ba = by_artist.setdefault(x["artist"].casefold(), {"artist": x["artist"], "tracks": set(), "listened_sec": 0})
            ba["tracks"].add(x["track_key"])
            ba["listened_sec"] += x["listened_sec"]
    top_tracks = sorted(by_track.values(), key=lambda v: (-v["plays"], -v["listened_sec"], v["title"]))[:5]
    top_artists = [
        {"artist": v["artist"], "tracks": len(v["tracks"]), "listened_sec": v["listened_sec"]}
        for v in sorted(by_artist.values(), key=lambda v: (-v["listened_sec"], v["artist"]))[:5]
    ]
    if len(tracks) > MAX_TRACKS:  # keep the longest listens, in time order
        keep = {id(x) for x in sorted(tracks, key=lambda x: -x["listened_sec"])[:MAX_TRACKS]}
        tracks = [x for x in tracks if id(x) in keep]
    return {
        "counts": ms["counts"],
        "listened_sec": int(sum(r[9] for r in rows)),
        "track_count": len(by_track),
        "listens": len(rows),
        "tracks": tracks,
        "top_tracks": top_tracks,
        "top_artists": top_artists,
    }


# ------------------------------------------------------------ narrator ----

MAX_PROMPT_TRACKS = 12


def for_input(metrics: dict, cfg: Config) -> dict | None:
    """The `soundtrack` part of the narrator input, only with `[music] show = "story"`:
    the songs (title, artist, app, time, beat) the storyteller may weave into the acts.
    With "list" or "off" the storyteller hears nothing about music."""
    from .story import fmt_dur  # noqa: PLC0415

    mu = metrics.get("music") or {}
    if settings(cfg)["show"] != "story" or not mu.get("tracks"):
        return None
    tracks = sorted(mu["tracks"], key=lambda x: -x["listened_sec"])[:MAX_PROMPT_TRACKS]
    tracks.sort(key=lambda x: x["start_local"])
    out = {
        "listened": fmt_dur(mu.get("listened_sec", 0)),
        "tracks": [
            {k: v for k, v in {"title": x["title"], "artist": x["artist"] or None, "app": x["app"] + (" (phone)" if x["device"] == "phone" else ""),
                               "start": x["start_local"], "end": x["end_local"], "beat_id": x["beat_id"]}.items() if v}
            for x in tracks
        ],
    }
    if mu.get("top_artists"):
        out["top_artist"] = mu["top_artists"][0]["artist"]
    return out


def for_document(metrics: dict, cfg: Config, lang: str = "en") -> dict | None:
    """The "Today's soundtrack" block of the episode (None with `show = "off"`)."""
    from . import i18n  # noqa: PLC0415
    from .story import fmt_dur  # noqa: PLC0415

    mu = metrics.get("music") or {}
    show = settings(cfg)["show"]
    if show == "off" or not mu.get("tracks"):
        return None
    return {
        "show": show,
        "listened": i18n.short_duration(fmt_dur(mu.get("listened_sec", 0)), lang),
        "tracks": [
            {"title": x["title"], "artist": x["artist"], "app": x["app"], "app_key": x["app_key"], "device": x["device"],
             "start": x["start_local"], "end": x["end_local"], "minutes": max(1, round(x["listened_sec"] / 60)), "beat_id": x["beat_id"], "kind": x["kind"]}
            for x in mu["tracks"]
        ],
        "top_artists": [a["artist"] for a in mu.get("top_artists", [])[:3]],
    }


# --------------------------------------------------------------- simulate --


def write_pc_plays(home: Path, device_id: str, story_date: str, plays: list[tuple]) -> Path:
    """Simulated PC plays exactly as the collector writes them. `plays`: (start UTC naive,
    end UTC naive, app_id, app, app_key, title, artist, album, kind)."""
    p = media_dir(home) / f"{story_date}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        for s, e, app_id, app, key, title, artist, album, kind in plays:
            f.write(json.dumps({
                "v": 1, "device_id": device_id, "source": "media", "start_utc": s.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_utc": e.strftime("%Y-%m-%dT%H:%M:%SZ"), "app_key": key, "app": app, "app_id": app_id, "title": title,
                "artist": artist, "album": album, "kind": kind, "story_date": story_date, "end_reason": "changed",
            }, ensure_ascii=False) + "\n")
    return p


def write_phone_plays(home: Path, device_id: str, plays: list[tuple], batch_id: str = "sim") -> list[Path]:
    """Simulated phone plays exactly as the PC sync service writes them. `plays`: (start,
    end, package, label, title, artist, album)."""
    root = android.inbox(home) / device_id
    root.mkdir(parents=True, exist_ok=True)
    written: dict[Path, list[str]] = {}
    for s, e, pkg, label, title, artist, album in plays:
        sm = int(s.replace(tzinfo=timezone.utc).timestamp() * 1000)
        em = int(e.replace(tzinfo=timezone.utc).timestamp() * 1000)
        rec = {"v": 1, "id": hashlib.sha1(f"{device_id}|{pkg}|{sm}|{title}".encode()).hexdigest(), "device_id": device_id, "package": pkg,
               "label": label, "title": title, "artist": artist, "album": album, "start_ms": sm, "end_ms": em, "batch_id": batch_id, "received_ms": em}
        written.setdefault(root / f"media-{s.date().isoformat()}.jsonl", []).append(json.dumps(rec, ensure_ascii=False))
    for p, lines in written.items():
        with p.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
    return sorted(written)
