"""Story reel (PRD Pilar 1, M2): a 30-60 s video of the day, made from its moments.

The reel is a slideshow: a title card (episode title, poster genre), then each moment
(a picture or two with a slow Ken Burns move, the moment's kind, title and caption on
screen), a few more of the day's best screenshots / own photos, and an end card, with
crossfades between them and a quiet music bed under it. Two formats: 9:16 (1080x1920,
IG/WA story) and 16:9 (1920x1080). MP4, H.264 + AAC, ~1.7 Mbit/s (a 60 s reel ~13 MB).

Steps:
* `gather` reads what the day already has (moments file, episode document, screenshot
  records, own photos); nothing new is recorded and nothing goes to any model.
* `make_plan` (pure) turns that into a timeline per aspect; durations always add up
  to MIN_SEC..MAX_SEC.
* `render` draws every slide with Pillow (picture + text layers) and has ffmpeg move,
  crossfade and encode them, at low priority through the heavy-job runner (kind "reel").

Privacy: a screenshot is used only when it passes the meme card's check
(`moments.shot_safe`: OCR text the scrubber leaves alone, nothing redacted at capture,
OCR record present). Pictures of sensitive / denylisted / never-moment apps are
skipped. Discarded moments are left out.

The day's soundtrack: PipeStory records which songs played, not their audio, so the
reel shows the day's top song as text ("Soundtrack: ...") over a generated music bed.

ffmpeg: downloaded on first use (like whisper.cpp) into `<data>/ffmpeg/` from a pinned
BtbN LGPL build, checked against a pinned SHA-256; `PIPESTORY_FFMPEG` overrides, and
off Windows an ffmpeg on PATH is used first (CI, Linux dev). H.264 comes from
libopenh264 in the LGPL build (libx264 when the ffmpeg has it).

Files: `reels/<date>/reel.json` (hash of the inputs, files, duration) and
`reels/<date>/reel-<date>-<aspect>.mp4`. A reel is rebuilt only when its inputs change.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from datetime import date, datetime
from pathlib import Path

from . import heavy, i18n

RENDER_V = 1  # bump when the look changes: every cached reel is made again
FPS = 25
FADE = 0.5
MIN_SEC, MAX_SEC = 30.0, 60.0
TITLE_SEC = END_SEC = 3.5
MOMENT_SEC = 6.5  # a moment's first picture
MORE_SEC = 4.0  # its second picture
EXTRA_SEC = 4.0  # one of the day's other pictures
MAX_SLIDE_SEC = 12.0
MAX_EXTRAS = 3
PICS_PER_MOMENT = 2
ASPECTS = {"9x16": (1080, 1920), "16x9": (1920, 1080)}
VIDEO_KBPS = 1600
AUDIO_KBPS = 96
ZOOM = 1.2  # pictures are drawn this much bigger than the frame: room for the move

FFMPEG_BUILD = "autobuild-2026-11-30-12-45"  # BtbN/FFmpeg-Builds, FFmpeg 8.1.3, LGPL
_FF_BASE = f"https://github.com/BtbN/FFmpeg-Builds/releases/download/{FFMPEG_BUILD}"
FFMPEG = {
    "win32": {
        "url": f"{_FF_BASE}/ffmpeg-n8.1.3-1018-g945159fc5b-win64-lgpl-8.1.zip",
        "sha256": "a38f0e8a61686838186ac51e7b81afe3e23a5950b5e9346b38114689da8e02bc",
        "size": 171_076_505,
        "member": "ffmpeg-n8.1.3-1018-g945159fc5b-win64-lgpl-8.1/bin/ffmpeg.exe",
        "exe": "ffmpeg.exe",
    },
    "linux": {
        "url": f"{_FF_BASE}/ffmpeg-n8.1.3-1018-g945159fc5b-linux64-lgpl-8.1.tar.xz",
        "sha256": "254dbd9798cfd2248168239121a3385f06c6d41919051ebe11a5317c2ac2af5e",
        "size": 56_481_012,
        "member": "ffmpeg-n8.1.3-1018-g945159fc5b-linux64-lgpl-8.1/bin/ffmpeg",
        "exe": "ffmpeg",
    },
}

KIND_COLORS = {
    "best": (214, 160, 40), "funny": (226, 88, 140), "comeback": (52, 168, 110), "late_night": (92, 96, 214),
    "gaming": (150, 84, 214), "learned": (32, 150, 170), "starred": (230, 130, 40),
}
GENRE_COLORS = {
    "thriller": (120, 30, 40), "comedy": (210, 120, 30), "drama": (90, 40, 110), "action": (190, 60, 30),
    "mystery": (30, 60, 110), "horror": (60, 20, 20), "slice_of_life": (40, 120, 110), "documentary": (60, 70, 80),
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ReelError(Exception):
    """Worded for the owner."""


# ---------------------------------------------------------------- files ----


def folder(home: Path, d: date | str) -> Path:
    return Path(home) / "reels" / str(d)


def file_name(d: date | str, aspect: str) -> str:
    return f"reel-{d}-{aspect}.mp4"


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# --------------------------------------------------------------- gather ----


def _stat(p: Path) -> str:
    try:
        st = p.stat()
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return ""


def gather(home: Path, d: date) -> dict:
    """What the reel is made of, read from the day's files. Pictures are absolute paths of
    images that may be shown; a moment without one gets its card drawn instead."""
    from . import moments, myphotos, photos  # noqa: PLC0415
    from .config import Config  # noqa: PLC0415
    from .scrub import Scrubber  # noqa: PLC0415

    home = Path(home)
    cfg = Config.load(home)
    ms = moments.day(home, d) if moments.settings(cfg)["enabled"] else []
    docs = moments._docs(home, d)  # noqa: SLF001 - the same episode files the moments are made from
    doc = next((x for x in docs if (x.get("part") or 1) == 1), docs[0] if docs else {})
    lang = doc.get("language") or (ms[0].get("language") if ms else None) or "en"
    priv = moments.Privacy(cfg)
    shots = {s.get("shot_id"): s for s in photos.scan(home, d)}
    sc = Scrubber(cfg.internal_hostnames)
    mine_dir = myphotos.folder(home, d)

    def pic(p: dict) -> dict | None:
        """{src, key, caption} of a picture that may be shown, or None."""
        if p.get("app") and priv.app(p["app"]):
            return None
        k = p.get("kind")
        if k == "shot":
            s = shots.get(p.get("shot_id"))
            if not moments.shot_safe(s, sc) or (s.get("app_key") and priv.app(s["app_key"])):
                return None
            src = Path(s["path"])
        elif k == "mine" or p.get("photo_id"):
            name = str(p.get("image") or p.get("file") or "")
            if not name or "/" in name or "\\" in name:
                return None
            src = mine_dir / name
        else:
            return None
        if not src.is_file():
            return None
        return {"src": str(src), "key": p.get("shot_id") or p.get("photo_id") or "", "caption": (p.get("caption") or "")[:80], "stat": _stat(src)}

    def card(p: dict) -> dict | None:
        if p.get("source") != "card" or (p.get("app") and priv.app(p["app"])):
            return None
        return {"big": str(p.get("big") or "")[:24], "caption": str(p.get("caption") or "")[:80]}

    used: set[str] = set()
    out_ms = []
    for m in ms:
        pics, cards = [], []
        for x in m.get("media", []):
            if x.get("type") != "photo":
                continue
            ph = x["photo"]
            q = pic(ph)
            if q and q["key"] not in used and len(pics) < PICS_PER_MOMENT:
                pics.append(q)
                used.add(q["key"])
            elif not q:
                c = card(ph)
                if c:
                    cards.append(c)
        song = next((x for x in m.get("media", []) if x.get("type") == "song"), None)
        out_ms.append({"moment_id": m["moment_id"], "kind": m.get("kind", "best"), "title": m.get("title", ""), "caption": m.get("caption", ""),
                       "time": m.get("start", ""), "pics": pics, "card": cards[0] if cards and not pics else None,
                       "song": {"title": song.get("title"), "artist": song.get("artist")} if song else None})
    extras = []
    cands = [p for x in docs for p in x.get("photos", []) if p.get("kind") == "shot"]
    try:
        cands += [p | {"kind": "mine"} for p in myphotos.placed(home, cfg, d) if not p.get("animated")]
    except Exception:  # noqa: BLE001 - a broken manifest never blocks the reel
        pass
    for p in sorted(cands, key=lambda p: (p.get("time") or (p.get("taken_local") or "")[11:16] or "")):
        if len(extras) >= MAX_EXTRAS:
            break
        q = pic(p)
        if q and q["key"] not in used:
            used.add(q["key"])
            extras.append(q)
    st = doc.get("soundtrack") or {}
    tracks = [t for t in st.get("tracks", []) if t.get("kind", "music") == "music"]
    top = max(tracks, key=lambda t: t.get("minutes") or 0) if tracks else None
    poster = doc.get("poster") or {}
    return {
        "date": d.isoformat(), "lang": lang, "date_label": doc.get("date_label") or d.isoformat(),
        "title": doc.get("title") or "", "episode_no": doc.get("episode_no"),
        "genre": poster.get("genre"), "tagline": poster.get("tagline") or "",
        "song": {"title": top.get("title"), "artist": top.get("artist")} if top else None,
        "moments": out_ms, "extras": extras,
    }


# ----------------------------------------------------------------- plan ----


def fit(durs: list[float], fixed: set[int]) -> list[float]:
    """Stretch or shrink the free slides so the reel (with its crossfades) lasts MIN..MAX s."""
    n = len(durs)
    total = sum(durs) - FADE * max(0, n - 1)
    free = [i for i in range(n) if i not in fixed]
    if not free or MIN_SEC <= total <= MAX_SEC:
        return [round(x, 2) for x in durs]
    target = MIN_SEC if total < MIN_SEC else MAX_SEC
    have = sum(durs[i] for i in free)
    want = have + (target - total)
    out = list(durs)
    for i in free:
        out[i] = durs[i] * want / have
    if target == MIN_SEC:  # very short days: slides can get long, never longer than MAX_SLIDE_SEC ...
        out = [min(x, MAX_SLIDE_SEC) if i in free else x for i, x in enumerate(out)]
        short = MIN_SEC - (sum(out) - FADE * (n - 1))
        if short > 0:  # ... the title and end cards take the rest
            for i in fixed:
                out[i] += short / len(fixed)
    return [round(x, 2) for x in out]


def make_plan(inp: dict, aspect: str) -> dict | None:
    """The reel's timeline for one aspect, or None (no moments: no reel)."""
    if aspect not in ASPECTS:
        raise ValueError(f"aspect must be one of {', '.join(ASPECTS)}")
    if not inp.get("moments"):
        return None
    lang = inp.get("lang") or "en"
    slides: list[dict] = [{"type": "title", "dur": TITLE_SEC, "title": inp.get("title") or i18n.t("story.reel.untitled", lang),
                           "episode_no": inp.get("episode_no"), "genre": inp.get("genre"), "tagline": inp.get("tagline") or "",
                           "date_label": inp.get("date_label") or inp.get("date")}]
    seconds: list[dict] = []
    for m in inp["moments"]:
        base = {"type": "moment", "kind": m["kind"], "kind_label": i18n.t(f"story.moments.kind.{m['kind']}", lang), "time": m.get("time", ""),
                "title": m.get("title", ""), "caption": m.get("caption", ""), "moment_id": m["moment_id"]}
        if m.get("pics"):
            slides.append(base | {"dur": MOMENT_SEC, "src": m["pics"][0]["src"], "stat": m["pics"][0].get("stat", "")})
            for p in m["pics"][1:]:
                seconds.append({"after": m["moment_id"], "slide": base | {"dur": MORE_SEC, "src": p["src"], "stat": p.get("stat", ""), "caption": "", "second": True}})
        else:
            slides.append(base | {"dur": MOMENT_SEC, "src": None, "card": m.get("card")})
    extras = [{"type": "photo", "dur": EXTRA_SEC, "src": p["src"], "stat": p.get("stat", ""), "caption": p.get("caption", "")} for p in inp.get("extras", [])]

    def total(ss):
        return sum(s["dur"] for s in ss) + END_SEC - FADE * len(ss)

    # second pictures go right after their moment, then the extras, while there is time
    for sec in seconds:
        i = next(i for i, s in enumerate(slides) if s.get("moment_id") == sec["after"] and not s.get("second"))
        if total(slides + [sec["slide"]]) <= MAX_SEC:
            slides.insert(i + 1, sec["slide"])
    for x in extras:
        if total(slides + [x]) <= MAX_SEC:
            slides.append(x)
    song = inp.get("song") or next((m["song"] for m in inp["moments"] if m.get("song")), None)
    slides.append({"type": "end", "dur": END_SEC, "date_label": inp.get("date_label") or inp.get("date"), "song": song})
    durs = fit([s["dur"] for s in slides], {0, len(slides) - 1})
    for s, dur in zip(slides, durs, strict=True):
        s["dur"] = dur
    for i, s in enumerate(slides):  # Ken Burns: zoom in / out, alternating
        s["move"] = "in" if i % 2 == 0 else "out"
    w, h = ASPECTS[aspect]
    return {"v": RENDER_V, "date": inp["date"], "aspect": aspect, "width": w, "height": h, "fps": FPS, "fade": FADE, "lang": lang,
            "song": song, "slides": slides, "duration": round(sum(durs) - FADE * (len(durs) - 1), 2)}


def plan_hash(inp: dict) -> str:
    return hashlib.sha256(json.dumps({"v": RENDER_V, "inp": inp}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# --------------------------------------------------------------- ffmpeg ----


def _plat() -> str:
    return "win32" if sys.platform == "win32" else "linux"


def ffmpeg_dir(home: Path) -> Path:
    return Path(home) / "ffmpeg"


def find_ffmpeg(home: Path) -> str | None:
    """The ffmpeg to use: PIPESTORY_FFMPEG, else the pinned download, else (not Windows) PATH."""
    env = os.environ.get("PIPESTORY_FFMPEG")
    if env and Path(env).is_file():
        return env
    exe = ffmpeg_dir(home) / FFMPEG[_plat()]["exe"]
    ok = _read(ffmpeg_dir(home) / "ffmpeg.json", {})
    if exe.is_file() and ok.get("build") == FFMPEG_BUILD:
        return str(exe)
    if _plat() != "win32":
        return shutil.which("ffmpeg")
    return None


def setup_ffmpeg(home: Path, progress=lambda e: None) -> str:
    """Download the pinned LGPL ffmpeg build, check its SHA-256, keep only ffmpeg(.exe)."""
    from .whisper import WhisperError, download  # noqa: PLC0415 - the same checked download

    b = FFMPEG[_plat()]
    dest = ffmpeg_dir(home)
    dest.mkdir(parents=True, exist_ok=True)
    arc = dest / Path(b["url"]).name
    try:
        download(b["url"], arc, b["sha256"], b["size"], f"video tool (ffmpeg 8.1 LGPL, {round(b['size'] / 1e6)} MB)", progress)
    except WhisperError as e:
        raise ReelError(str(e)) from e
    exe = dest / b["exe"]
    try:
        if arc.suffix == ".zip":
            with zipfile.ZipFile(arc) as z, z.open(b["member"]) as src, open(exe, "wb") as out:
                shutil.copyfileobj(src, out)
        else:
            with tarfile.open(arc) as t:
                src = t.extractfile(b["member"])
                if src is None:
                    raise ReelError("ffmpeg is missing from the download")
                with open(exe, "wb") as out:
                    shutil.copyfileobj(src, out)
            exe.chmod(0o755)
    except (KeyError, OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        exe.unlink(missing_ok=True)
        raise ReelError(f"Could not unpack ffmpeg: {e}") from e
    finally:
        arc.unlink(missing_ok=True)
    (dest / "ffmpeg.json").write_text(json.dumps({"build": FFMPEG_BUILD, "sha256": b["sha256"], "license": "LGPL-2.1-or-later"}), encoding="utf-8")
    return str(exe)


def pick_encoder(ffmpeg: str) -> str:
    out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=60,
                         creationflags=heavy.low_priority_flags()).stdout
    for e in ("libx264", "libopenh264", "h264_mf"):
        if re.search(rf"\s{e}\s", out):
            return e
    raise ReelError("this ffmpeg has no H.264 encoder")


def _venc(encoder: str) -> list[str]:
    rate = ["-b:v", f"{VIDEO_KBPS}k", "-maxrate", f"{VIDEO_KBPS * 5 // 4}k", "-bufsize", f"{VIDEO_KBPS * 2}k"]
    if encoder == "libx264":
        return ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", *rate]
    if encoder == "libopenh264":
        return ["-c:v", "libopenh264", "-rc_mode", "bitrate", *rate]
    return ["-c:v", encoder, *rate]


# Two soft chords that take turns every 4 s, with a slow swell: a quiet bed, not a song.
MUSIC_BED = ("0.045*(sin(2*PI*130.81*t)+sin(2*PI*196.00*t)+if(lt(mod(t,8),4),sin(2*PI*329.63*t)+sin(2*PI*246.94*t),"
             "sin(2*PI*293.66*t)+sin(2*PI*220.00*t)))*(0.75+0.25*sin(2*PI*t/8))")


def ffmpeg_cmd(ffmpeg: str, plan: dict, layers: list[tuple[str, str]], out: str, encoder: str) -> list[str]:
    """ffmpeg arguments: per slide a picture (moved) under a text layer, crossfades, the music bed, H.264 + AAC."""
    w, h, fps = plan["width"], plan["height"], plan["fps"]
    args = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    for bg, fg in layers:
        args += ["-i", bg, "-i", fg]
    total = plan["duration"]
    args += ["-f", "lavfi", "-i", f"aevalsrc='{MUSIC_BED}':s=44100:d={total + 1:.2f}"]
    parts = []
    for i, s in enumerate(plan["slides"]):
        n = max(1, round(s["dur"] * fps))
        z = f"1+{ZOOM - 1:.3f}*on/{n}" if s["move"] == "in" else f"{ZOOM}-{ZOOM - 1:.3f}*on/{n}"
        parts.append(f"[{2 * i}:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={w}x{h}:fps={fps}[b{i}];"
                     f"[b{i}][{2 * i + 1}:v]overlay=format=auto,format=yuv420p,setsar=1,settb=AVTB,trim=duration={s['dur']}[v{i}]")
    last = "v0"
    t = 0.0
    for i in range(1, len(plan["slides"])):
        t += plan["slides"][i - 1]["dur"] - plan["fade"]
        parts.append(f"[{last}][v{i}]xfade=transition=fade:duration={plan['fade']}:offset={t:.3f}[x{i}]")
        last = f"x{i}"
    a = 2 * len(layers)
    parts.append(f"[{a}:a]lowpass=f=1600,afade=t=in:d=1.5,afade=t=out:st={max(0.0, total - 2.5):.2f}:d=2.5,atrim=duration={total:.2f}[aout]")
    args += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", "[aout]", "-r", str(fps), "-pix_fmt", "yuv420p",
             *_venc(encoder), "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-t", f"{total:.2f}", "-movflags", "+faststart", out]
    return args


# --------------------------------------------------------------- drawing ----

FONTS = {
    True: ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    False: ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
}


def _font(size: int, bold: bool = True):
    from PIL import ImageFont  # noqa: PLC0415

    for p in FONTS[bold]:
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def wrap_text(text: str, font, width: int, max_lines: int) -> list[str]:
    """Lines that fit `width`; past `max_lines` the last line ends at a word with '…'."""
    words = " ".join((text or "").split()).split(" ")
    lines: list[str] = []
    cur = ""
    for w in [w for w in words if w]:
        while font.getlength(w) > width and len(w) > 1:  # one word longer than a line: break it
            k = len(w)
            while k > 1 and font.getlength(w[:k]) > width:
                k -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(w[:k])
            w = w[k:]
        test = f"{cur} {w}".strip()
        if font.getlength(test) <= width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.getlength(last + "…") > width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last.rstrip(" .,;:!?-") + "…"
    return lines


def _cover(src: str, w: int, h: int):
    """The picture filling w x h. When its shape is far from the frame's (a wide screenshot in a
    9:16 story), it is shown whole, in the upper part, on a blurred, darker copy of itself."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps  # noqa: PLC0415

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        ratio = (im.width / im.height) / (w / h)
        if 0.7 <= ratio <= 1.4:
            return ImageOps.fit(im, (w, h), Image.Resampling.LANCZOS)
        back = ImageOps.fit(im, (w // 8, h // 8), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(6)).resize((w, h), Image.Resampling.BILINEAR)
        back = ImageEnhance.Brightness(back).enhance(0.55)
        front = ImageOps.contain(im, (int(w * 0.9), int(h * 0.62)), Image.Resampling.LANCZOS)
        back.paste(front, ((w - front.width) // 2, int(h * 0.3) - front.height // 2 if h > w else (h - front.height) // 2 - int(h * 0.08)))
        return back


def _gradient(w: int, h: int, top: tuple, bottom: tuple):
    from PIL import Image  # noqa: PLC0415

    col = Image.new("RGB", (1, 256))
    for y in range(256):
        col.putpixel((0, y), tuple(int(top[k] + (bottom[k] - top[k]) * y / 255) for k in range(3)))
    return col.resize((w, h), Image.Resampling.BILINEAR)


def _dark(c: tuple, f: float = 0.35) -> tuple:
    return tuple(int(x * f) for x in c)


def draw_background(s: dict, w: int, h: int, path: Path) -> None:
    from PIL import Image, ImageFilter  # noqa: PLC0415

    bw, bh = round(w * ZOOM), round(h * ZOOM)
    if s.get("src"):
        try:
            img = _cover(s["src"], bw, bh)
        except (OSError, ValueError, Image.DecompressionBombError):
            img = None
        if img is not None:
            img.save(path, "JPEG", quality=90)
            return
    if s["type"] == "title":
        c = GENRE_COLORS.get(s.get("genre") or "", (40, 50, 80))
        img = _gradient(bw, bh, c, _dark(c, 0.15))
    elif s["type"] == "end":
        img = _gradient(bw, bh, (24, 26, 34), (8, 8, 12))
    else:
        c = KIND_COLORS.get(s.get("kind") or "", (60, 70, 100))
        img = _gradient(bw, bh, c, _dark(c))
    img = img.filter(ImageFilter.GaussianBlur(2))
    img.save(path, "JPEG", quality=90)


def _scrim(img, y0: int, strength: int = 200) -> None:
    from PIL import Image  # noqa: PLC0415

    w, h = img.size
    mask = Image.new("L", (1, max(1, h - y0)))
    n = mask.height
    for y in range(n):
        mask.putpixel((0, y), int(strength * min(1.0, (y / n) * 1.6)))
    black = Image.new("RGBA", (w, n), (0, 0, 0, 255))
    black.putalpha(mask.resize((w, n)))
    img.alpha_composite(black, (0, y0))


def _lines(draw, lines: list[str], font, x: int, y: int, fill, gap: float = 1.18, center_w: int | None = None, shadow: bool = True) -> int:
    size = font.size if hasattr(font, "size") else 20
    for ln in lines:
        lx = x + (center_w - font.getlength(ln)) / 2 if center_w else x
        if shadow:
            draw.text((lx + 2, y + 3), ln, font=font, fill=(0, 0, 0, 160))
        draw.text((lx, y), ln, font=font, fill=fill)
        y += int(size * gap)
    return y


def draw_text_layer(s: dict, w: int, h: int, lang: str, path: Path) -> None:
    """The slide's words on a transparent layer (kept still while the picture moves)."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tall = h > w
    u = (w if tall else h) / 1080  # one unit: 1 px of a 1080-wide story frame
    pad = int(72 * u)
    tw = w - 2 * pad if tall else int(w * 0.62)
    white, soft = (255, 255, 255, 255), (235, 235, 240, 235)
    if s["type"] == "title":
        f_small, f_title, f_tag = _font(int(40 * u)), _font(int(104 * u)), _font(int(46 * u), bold=False)
        lines = wrap_text(s.get("title") or "", f_title, w - 2 * pad, 4)
        head = []
        if s.get("episode_no"):
            head.append(i18n.t("story.reel.episode", lang, n=s["episode_no"]))
        if s.get("genre"):
            head.append(i18n.t(f"ui.poster.genre.{s['genre']}", lang))
        block = int(len(lines) * 104 * u * 1.12)
        y = (h - block) // 2 - int(60 * u)
        _lines(d, [" · ".join(head).upper()], f_small, pad, y - int(80 * u), soft, center_w=w - 2 * pad)
        y = _lines(d, lines, f_title, pad, y, white, gap=1.12, center_w=w - 2 * pad)
        tag = wrap_text(s.get("tagline") or "", f_tag, w - 2 * pad, 3)
        y = _lines(d, tag, f_tag, pad, y + int(30 * u), soft, center_w=w - 2 * pad)
        _lines(d, [s.get("date_label") or ""], f_small, pad, h - pad - int(60 * u), soft, center_w=w - 2 * pad)
    elif s["type"] == "end":
        f_big, f_small = _font(int(110 * u)), _font(int(40 * u), bold=False)
        y = h // 2 - int(110 * u)
        y = _lines(d, [i18n.t("story.reel.the_end", lang)], f_big, pad, y, white, center_w=w - 2 * pad)
        y = _lines(d, [s.get("date_label") or ""], f_small, pad, y + int(10 * u), soft, center_w=w - 2 * pad)
        song = s.get("song")
        if song and song.get("title"):
            line = i18n.t("story.reel.soundtrack", lang, song=" - ".join(x for x in (song.get("title"), song.get("artist")) if x))
            _lines(d, wrap_text(line, f_small, w - 2 * pad, 2), f_small, pad, h - pad - int(110 * u), soft, center_w=w - 2 * pad)
    else:
        card = s.get("card") if not s.get("src") else None
        if card and card.get("big"):
            f_card = _font(int(150 * u))
            big = wrap_text(card["big"], f_card, w - 2 * pad, 2)
            _lines(d, big, f_card, pad, int(h * (0.24 if tall else 0.16)), white, center_w=w - 2 * pad)
        f_chip, f_title, f_cap = _font(int(36 * u)), _font(int(74 * u)), _font(int(46 * u), bold=False)
        title = wrap_text(s.get("title") or "", f_title, tw, 2)
        cap = wrap_text(s.get("caption") or "", f_cap, tw, 4 if tall else 3)
        lh_t, lh_c = int(74 * u * 1.15), int(46 * u * 1.25)
        block = int(70 * u) + len(title) * lh_t + (int(18 * u) + len(cap) * lh_c if cap else 0)
        y = h - pad - block - (int(140 * u) if tall else 0)  # stories: stay above the reply bar
        if s.get("src"):
            _scrim(img, max(0, y - int(260 * u)))
        chip = " · ".join(x for x in (s.get("kind_label") if s["type"] == "moment" else "", s.get("time")) if x).upper()
        if chip:
            c = KIND_COLORS.get(s.get("kind") or "", (90, 90, 110))
            cw = int(f_chip.getlength(chip)) + int(40 * u)
            d.rounded_rectangle((pad, y, pad + cw, y + int(56 * u)), radius=int(28 * u), fill=c + (235,))
            d.text((pad + int(20 * u), y + int(8 * u)), chip, font=f_chip, fill=white)
        y += int(70 * u)
        y = _lines(d, title, f_title, pad, y, white, gap=1.15)
        if cap:
            _lines(d, cap, f_cap, pad, y + int(18 * u), soft, gap=1.25)
    img.save(path, "PNG")


# --------------------------------------------------------------- render ----


def render(plan: dict, out: Path, ffmpeg: str, work: Path, run=None, encoder: str | None = None) -> dict:
    """Draw the slides and encode one reel. `run(cmd)` runs ffmpeg (the heavy job passes
    its low-priority, stoppable runner); -> {"file", "bytes", "duration"}."""
    work.mkdir(parents=True, exist_ok=True)
    layers = []
    w, h = plan["width"], plan["height"]
    for i, s in enumerate(plan["slides"]):
        bg, fg = work / f"bg{i:02d}.jpg", work / f"fg{i:02d}.png"
        draw_background(s, w, h, bg)
        draw_text_layer(s, w, h, plan["lang"], fg)
        layers.append((str(bg), str(fg)))
    tmp = out.with_name(out.stem + ".part.mp4")
    cmd = ffmpeg_cmd(ffmpeg, plan, layers, str(tmp), encoder or pick_encoder(ffmpeg))
    cmd[-1:-1] = ["-progress", str(work / "progress.txt")]  # out_time_us=... lines, read by `done_share`
    if run:
        code = run(cmd)
    else:
        code = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=heavy.low_priority_flags()).returncode
    if code != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise ReelError(f"ffmpeg stopped with code {code}")
    os.replace(tmp, out)
    shutil.rmtree(work, ignore_errors=True)
    return {"file": out.name, "bytes": out.stat().st_size, "duration": plan["duration"]}


def done_share(work: Path, plan: dict) -> float:
    """0..1: how much of the reel ffmpeg has written (from its -progress file)."""
    try:
        txt = (work / "progress.txt").read_text(encoding="utf-8", errors="replace")[-2000:]
    except OSError:
        return 0.0
    us = re.findall(r"out_time_us=(\d+)", txt)
    return min(1.0, int(us[-1]) / 1e6 / max(plan["duration"], 0.1)) if us else 0.0


def build(home: Path, d: date, ffmpeg: str | None = None, aspects: list[str] | None = None, force: bool = False, ctl=None) -> dict:
    """Make the day's reels (both aspects) unless they are up to date. -> status."""
    home = Path(home)
    inp = gather(home, d)
    h = plan_hash(inp)
    dirp = folder(home, d)
    meta_p = dirp / "reel.json"
    meta = _read(meta_p, {})
    aspects = aspects or list(ASPECTS)
    if not inp["moments"]:
        return status(home, d) | {"built": False}
    if not force and meta.get("hash") == h and all((dirp / file_name(d, a)).is_file() for a in aspects):
        return status(home, d) | {"built": False}
    ffmpeg = ffmpeg or find_ffmpeg(home)
    if not ffmpeg:
        raise ReelError("ffmpeg is not set up yet")
    enc = pick_encoder(ffmpeg)
    files: dict[str, dict] = {}
    for k, a in enumerate(aspects):
        if ctl:
            ctl.check()
            ctl.progress(20 + 80 * k / len(aspects), a)
        plan = make_plan(inp, a)
        work = dirp / f".work-{a}"
        run = None
        if ctl:
            def run(cmd, k=k, plan=plan, work=work):
                lo, span = 20 + 80 * k / len(aspects), 80 / len(aspects)
                return ctl.run_low(cmd, poll=1.0, on_poll=lambda: ctl.progress(lo + span * done_share(work, plan), a))
        files[a] = render(plan, dirp / file_name(d, a), ffmpeg, work, run=run, encoder=enc)
    for old in dirp.glob("reel-*.mp4"):  # files of aspects not made this time are out of date
        if old.name not in {f["file"] for f in files.values()}:
            old.unlink(missing_ok=True)
    meta = {"v": RENDER_V, "date": d.isoformat(), "hash": h, "built_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "encoder": enc, "files": files}
    dirp.mkdir(parents=True, exist_ok=True)
    meta_p.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return status(home, d) | {"built": True}


def status(home: Path, d: date) -> dict:
    """What the app shows: is there a reel, is it up to date, is one being made."""
    home = Path(home)
    meta = _read(folder(home, d) / "reel.json", {})
    files = {a: f for a, f in (meta.get("files") or {}).items() if (folder(home, d) / f.get("file", "")).is_file()}
    try:
        inp = gather(home, d)
        has, cur = bool(inp["moments"]), plan_hash(inp)
    except Exception:  # noqa: BLE001 - a status answer never fails
        has, cur = bool(files), meta.get("hash")
    job = next((j for j in reversed(heavy.load(home)["jobs"]) if j.get("kind") == "reel" and (j.get("params") or {}).get("date") == d.isoformat()), None)
    return {"ok": True, "date": d.isoformat(), "has_moments": has, "ready": bool(files), "stale": bool(files) and meta.get("hash") != cur,
            "files": files, "built_at": meta.get("built_at"),
            "job": {k: job.get(k) for k in ("id", "state", "pct", "step", "error")} if job else None}


def queue(home: Path, d: date, why: str = "auto") -> dict:
    """Put the day's reel in the heavy-job list, unless it is up to date or already waiting."""
    st = status(home, d)
    if not st["has_moments"]:
        return st | {"queued": False}
    if st["ready"] and not st["stale"]:
        return st | {"queued": False}
    if st["job"] and st["job"]["state"] in ("queued", "running", "paused"):
        return st | {"queued": False}
    heavy.enqueue(home, "reel", {"date": d.isoformat(), "why": why}, label=i18n.t("cli.reel.job", date=d.isoformat()))
    return status(home, d) | {"queued": True}


def save(home: Path, d: date, aspect: str) -> dict:
    """"Save": a copy in <data folder>/exports/reels/ (like posters and memes)."""
    src = folder(home, d) / file_name(d, aspect)
    if aspect not in ASPECTS or not src.is_file():
        return {"ok": False, "message": "no reel to save"}
    out = Path(home) / "exports" / "reels" / src.name
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out)
    return {"ok": True, "path": str(out), "folder": str(out.parent)}


@heavy.register("reel")
def job(j: dict, ctl) -> None:
    d = date.fromisoformat((j.get("params") or {})["date"])
    ctl.progress(1, "ffmpeg")
    ff = find_ffmpeg(ctl.home)
    if not ff:
        def prog(e):
            ctl.progress(1 + 0.18 * float(e.get("pct") or 0), "ffmpeg")
            ctl.check()  # paused or the PC got busy: stop the download, start over later
        ff = setup_ffmpeg(ctl.home, prog)
    ctl.check()
    build(ctl.home, d, ff, ctl=ctl)
