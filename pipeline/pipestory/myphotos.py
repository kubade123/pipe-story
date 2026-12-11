"""The owner's own pictures in an episode (0.13, PRD §3.1 / §5.3).

The desktop app adds pictures and GIFs to a day: from a file picker, by drag and
drop, by pasting (Ctrl+V), or from the Xbox Game Bar captures folder (shown as
"Add to episode?" suggestions; nothing is added without a click). Each picture is
copied into `media/<date>/mine/`, downscaled, re-encoded without any metadata
(EXIF, GPS, XMP, comments are dropped; GIFs stay animated) and never uploaded.
At most `MAX_PER_EPISODE` per day; each has Remove.

Placement: by the time it was taken (EXIF DateTimeOriginal, else the file time),
next to the act whose beat covers that time (else the nearest one). The owner can
move a picture to another act; that choice is kept in `mine.json`.

Captions are the owner's own words. When the episode is (re)written, the scrubbed
caption text and the picture's time go to the storyteller (`beats[].owner_photos`)
so it can weave them into the story. Image bytes, file names and paths never do.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import secrets
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .config import Config, Paths
from .scrub import Scrubber

MAX_PER_EPISODE = 12
MAX_INPUT_BYTES = 40 * 1024 * 1024
MAX_EDGE = 2048  # stills: long edge in pixels
MAX_GIF_EDGE = 960  # animated GIFs: frames are resized only above this
MAX_PIXELS = 120_000_000  # decompression-bomb guard
MAX_CAPTION = 140
MAX_SUGGESTIONS = 24
PICTURE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
PHOTO_ID = re.compile(r"^mine-[0-9a-f]{12}$")
FILE_NAME = re.compile(r"^mine-[0-9a-f]{12}\.(jpg|png|gif)$")
# Windows known folder "Captures" (FOLDERID_VideosCaptures, where Xbox Game Bar saves)
CAPTURES_GUID = "{EDC0FE71-98D8-4F4A-B920-C8DC133CB165}"


class PhotoError(ValueError):
    """A picture that cannot be added; the message is an i18n key."""


def folder(home: Path, d: date | str) -> Path:
    return home / "media" / str(d) / "mine"


def _manifest_path(home: Path, d: date | str) -> Path:
    return folder(home, d) / "mine.json"


def load(home: Path, d: date | str) -> dict:
    try:
        m = json.loads(_manifest_path(home, d).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = {}
    if not isinstance(m, dict):
        m = {}
    photos = [p for p in m.get("photos", []) if isinstance(p, dict) and PHOTO_ID.match(str(p.get("photo_id", ""))) and FILE_NAME.match(str(p.get("file", "")))]
    return {"v": 1, "photos": photos, "dismissed": [str(x) for x in m.get("dismissed", []) if isinstance(x, str)]}


def save(home: Path, d: date | str, m: dict) -> None:
    f = _manifest_path(home, d)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


# ------------------------------------------------------------------ images --


def _exif_taken(img) -> datetime | None:
    """EXIF DateTimeOriginal (else DateTime): the camera's local wall time."""
    try:
        ex = img.getexif()
        raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        return datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S") if raw else None
    except Exception:  # noqa: BLE001 - broken EXIF is just no EXIF
        return None


def process(raw: bytes) -> dict:
    """Picture bytes -> {"data", "ext", "width", "height", "animated", "exif_taken"}.

    Re-encoded from pixels only, so every bit of metadata (EXIF incl. GPS, XMP,
    ICC comments, PNG text chunks) is gone. Stills: orientation applied, long edge
    at most MAX_EDGE; JPEG (or PNG when the picture has transparency or is a small
    PNG). Animated GIFs stay animated GIFs (frames resized above MAX_GIF_EDGE)."""
    from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError  # noqa: PLC0415

    if not raw:
        raise PhotoError("ui.photos.err_empty")
    if len(raw) > MAX_INPUT_BYTES:
        raise PhotoError("ui.photos.err_too_big")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as e:
        raise PhotoError("ui.photos.err_not_picture") from e
    fmt = (img.format or "").upper()
    if fmt not in {"JPEG", "PNG", "GIF", "WEBP", "BMP", "MPO"}:
        raise PhotoError("ui.photos.err_not_picture")
    taken = _exif_taken(img)
    out = io.BytesIO()
    if fmt == "GIF" and getattr(img, "n_frames", 1) > 1:
        frames, durations = [], []
        scale = min(1.0, MAX_GIF_EDGE / max(img.size))
        size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        for fr in ImageSequence.Iterator(img):
            durations.append(int(fr.info.get("duration", 100) or 100))
            f = fr.convert("RGBA")
            f = f.resize(size, Image.Resampling.LANCZOS) if scale < 1 else f
            f.info = {}  # no comments or extension data carried over
            frames.append(f)
        frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=durations, loop=int(img.info.get("loop", 0) or 0),
                       disposal=2, optimize=False)
        return {"data": out.getvalue(), "ext": "gif", "width": size[0], "height": size[1], "animated": True, "exif_taken": taken}
    img = ImageOps.exif_transpose(img)
    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    if alpha or (fmt in ("PNG", "GIF") and img.width * img.height <= 1600 * 1000):
        img = img.convert("RGBA" if alpha else "RGB")
        img.save(out, format="PNG", optimize=True)
        ext = "png"
    else:
        img.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
        ext = "jpg"
    return {"data": out.getvalue(), "ext": ext, "width": img.width, "height": img.height, "animated": False, "exif_taken": taken}


def thumb_uri(path: Path, edge: int = 320) -> str | None:
    """A small JPEG data URI for a suggestion (the webview never reads files itself)."""
    from PIL import Image, ImageOps  # noqa: PLC0415

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(path) as img:
            img.seek(0)
            img = ImageOps.exif_transpose(img.convert("RGB"))
            img.thumbnail((edge, edge))
            b = io.BytesIO()
            img.save(b, format="JPEG", quality=72)
    except Exception:  # noqa: BLE001 - no thumbnail is fine
        return None
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode("ascii")


# --------------------------------------------------------------- placement --


def _hm(s: str) -> int:
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def day_minute(hm: str, day_start: str = "04:00") -> int:
    """Minutes after the day start (04:00 -> 0, 03:59 -> 1439)."""
    return (_hm(hm) - _hm(day_start)) % 1440


def place(taken_hm: str | None, beats: list[dict], day_start: str = "04:00") -> str | None:
    """The beat_id whose [start, end] holds the time; else the nearest beat (the
    earlier one on a tie). Beats without a time are skipped. None without beats."""
    timed = [b for b in beats if b.get("start") and b.get("end")]
    if not timed:
        return beats[0]["beat_id"] if beats else None
    if not taken_hm:
        return timed[0]["beat_id"]
    t = day_minute(taken_hm, day_start)
    best, best_d = None, None
    for b in sorted(timed, key=lambda b: day_minute(b["start"], day_start)):
        s, e = day_minute(b["start"], day_start), day_minute(b["end"], day_start)
        if e < s:
            e = s
        dist = 0 if s <= t <= e else min(abs(t - s), abs(t - e))
        if best_d is None or dist < best_d or (dist == 0 and best_d == 0):
            best, best_d = b["beat_id"], dist
    return best


def episode_beats(home: Path, d: date | str) -> list[dict]:
    """The beats that have an act in the stored episode (where a picture can sit)."""
    try:
        doc = json.loads((Paths(home).episodes / f"{d}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    acts = {a.get("beat_id") for a in doc.get("acts") or []}
    return [b for b in doc.get("beats") or [] if b.get("beat_id") in acts]


def _taken_on(taken_local: str | None, d: date | str, day_start: str) -> bool:
    """True when the picture's local time falls on story day `d` (the day starts at `day_start`)."""
    try:
        t = datetime.strptime((taken_local or "")[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return True  # no usable time: keep the old behaviour (first act)
    return (t - timedelta(minutes=_hm(day_start))).date().isoformat() == str(d)


def placed(home: Path, cfg: Config, d: date | str, beats: list[dict] | None = None) -> list[dict]:
    """Every picture of the day with its act (`beat_id`): the owner's choice when that
    act still exists, else by time. Ordered by act time, then taken time."""
    beats = episode_beats(home, d) if beats is None else beats
    ids = {b["beat_id"] for b in beats}
    out = []
    for p in load(home, d)["photos"]:
        q = dict(p)
        hm = (p.get("taken_local") or "")[11:16] or None
        own = p.get("beat_id") if p.get("beat_id") in ids else None
        # a clock time means something only on the story day the picture was taken
        if own or _taken_on(p.get("taken_local"), d, cfg.day_start):
            q["beat_id"] = own or place(hm, beats, cfg.day_start)
            q["placed_by"] = "owner" if own else "time"
        else:
            q["beat_id"], q["placed_by"] = None, None
        out.append(q)
    out.sort(key=lambda p: (p.get("taken_local") or "", p["photo_id"]))
    return out


# ----------------------------------------------------------------- changes --


def _local_from_epoch(cfg: Config, ts: float) -> datetime:
    return cfg.clock.tz.to_local(datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None))


def add(home: Path, cfg: Config, d: date, raw: bytes, source: str, file_time: float | None = None, beat_id: str | None = None,
        gamebar_name: str | None = None) -> dict:
    m = load(home, d)
    if len(m["photos"]) >= MAX_PER_EPISODE:
        raise PhotoError("ui.photos.err_full")
    pic = process(raw)
    taken, how = pic["exif_taken"], "exif"
    if taken is None:
        taken = _local_from_epoch(cfg, file_time) if file_time else _local_from_epoch(cfg, datetime.now(timezone.utc).timestamp())
        how = "file"
    pid = "mine-" + secrets.token_hex(6)
    name = f"{pid}.{pic['ext']}"
    dirp = folder(home, d)
    dirp.mkdir(parents=True, exist_ok=True)
    tmp = dirp / f"{name}.tmp"
    tmp.write_bytes(pic["data"])
    os.replace(tmp, dirp / name)
    entry = {
        "photo_id": pid, "file": name, "source": source if source in ("file", "paste", "drop", "gamebar") else "file",
        "taken_local": taken.strftime("%Y-%m-%dT%H:%M"), "taken_from": how, "beat_id": beat_id or None, "caption": "",
        "width": pic["width"], "height": pic["height"], "animated": pic["animated"], "bytes": len(pic["data"]),
        "added_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if gamebar_name:
        entry["gamebar_name"] = gamebar_name
    m["photos"].append(entry)
    save(home, d, m)
    return entry


def _edit(home: Path, d: date, photo_id: str, fn) -> dict | None:
    m = load(home, d)
    hit = next((p for p in m["photos"] if p["photo_id"] == photo_id), None)
    if hit is None:
        return None
    fn(m, hit)
    save(home, d, m)
    return hit


def set_caption(home: Path, d: date, photo_id: str, text: str) -> dict | None:
    text = " ".join((text or "").split())[:MAX_CAPTION]
    return _edit(home, d, photo_id, lambda m, p: p.__setitem__("caption", text))


def move(home: Path, d: date, photo_id: str, beat_id: str | None) -> dict | None:
    """The owner puts a picture next to another act (None: back to "by time")."""
    return _edit(home, d, photo_id, lambda m, p: p.__setitem__("beat_id", beat_id or None))


def remove(home: Path, d: date, photo_id: str) -> bool:
    def drop(m, p):
        m["photos"].remove(p)
        (folder(home, d) / p["file"]).unlink(missing_ok=True)
        if p.get("gamebar_name"):  # removed from the episode: not suggested again either
            m["dismissed"] = sorted(set(m["dismissed"]) | {p["gamebar_name"]})

    return _edit(home, d, photo_id, drop) is not None


def dismiss(home: Path, d: date, name: str) -> None:
    m = load(home, d)
    m["dismissed"] = sorted(set(m["dismissed"]) | {name})
    save(home, d, m)


# ------------------------------------------------- pictures shared from the phone --


def ingest_phone(home: Path, cfg: Config, d: date | None = None) -> dict:
    """Share into PipeStory: the PC's sync service drops each shared picture as
    `media/<day>/phone-photos/<stem>.<ext>` + `<stem>.json` (JSON last). Each one is added to
    that day's own pictures (placed by the time the phone saved it) and then removed from the
    drop folder; the JSON is renamed `<stem>.done` so a repeated delivery is ignored. A picture
    that cannot be used (a full day, not a picture) is dropped too: the phone never retries it."""
    res = {"added": 0, "dropped": 0}
    root = home / "media"
    days = [root / str(d)] if d else sorted(p for p in root.glob("*") if p.is_dir()) if root.exists() else []
    for day in days:
        for meta in sorted((day / "phone-photos").glob("phone-*.json")):
            try:
                n = json.loads(meta.read_text(encoding="utf-8"))
                img = meta.parent / str(n["image"])
                if img.parent != meta.parent or not img.is_file():
                    raise ValueError("no picture")
                when = datetime.strptime(str(n.get("recorded_utc")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                p = add(home, cfg, date.fromisoformat(day.name), img.read_bytes(), "file", when.timestamp())
                if n.get("caption"):
                    set_caption(home, date.fromisoformat(day.name), p["photo_id"], str(n["caption"]))
                res["added"] += 1
            except (OSError, ValueError, KeyError, PhotoError):
                res["dropped"] += 1
            for f in meta.parent.glob(meta.stem + ".*"):
                if f != meta:
                    f.unlink(missing_ok=True)
            os.replace(meta, meta.with_suffix(".done"))
    return res


# ------------------------------------------------------- Xbox Game Bar --


def _known_folder_captures() -> Path | None:  # pragma: no cover - Windows only
    import ctypes  # noqa: PLC0415
    import uuid  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    u = uuid.UUID(CAPTURES_GUID)
    g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_wchar_p()
    shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
    if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
        return None
    try:
        return Path(out.value) if out.value else None
    finally:
        ole32.CoTaskMemFree(out)


def _registry_captures() -> Path | None:  # pragma: no cover - Windows only
    import winreg  # noqa: PLC0415

    for key, expand in ((r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", True),
                        (r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders", False)):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                v, _ = winreg.QueryValueEx(k, CAPTURES_GUID)
            return Path(os.path.expandvars(v) if expand else v)
        except OSError:
            continue
    return None


def gamebar_dir() -> Path | None:
    """Where Xbox Game Bar saves captures: the Windows "Captures" known folder (it
    follows the owner when they moved it), else the registry, else Videos\\Captures.
    PIPESTORY_GAMEBAR_DIR overrides (tests, simulations). None when there is none."""
    env = os.environ.get("PIPESTORY_GAMEBAR_DIR")
    if env:
        return Path(env)
    if sys.platform != "win32":
        return None
    for find in (_known_folder_captures, _registry_captures):
        try:
            p = find()
        except Exception:  # noqa: BLE001
            p = None
        if p and p.is_dir():
            return p
    p = Path.home() / "Videos" / "Captures"
    return p if p.is_dir() else None


def scan_gamebar(dirp: Path | None, cfg: Config, d: date, taken: set[str] = frozenset(), dismissed: set[str] = frozenset()) -> list[dict]:
    """The day's screenshots in the captures folder (pictures only: videos are
    ignored), by file time inside the story day, oldest first."""
    if not dirp or not dirp.is_dir():
        return []
    lo = datetime.combine(d, cfg.clock.day_start)
    hi = lo + timedelta(days=1)
    out = []
    try:
        entries = list(os.scandir(dirp))
    except OSError:
        return []
    for e in entries:
        try:
            if not e.is_file() or Path(e.name).suffix.lower() not in PICTURE_EXT or e.name in taken or e.name in dismissed:
                continue
            st = e.stat()
        except OSError:
            continue
        t = _local_from_epoch(cfg, st.st_mtime)
        if lo <= t < hi:
            out.append({"name": e.name, "taken_local": t.strftime("%Y-%m-%dT%H:%M"), "bytes": st.st_size})
    out.sort(key=lambda s: (s["taken_local"], s["name"]))
    return out[:MAX_SUGGESTIONS]


def suggestions(home: Path, cfg: Config, d: date, thumbs: bool = True) -> list[dict]:
    m = load(home, d)
    taken = {p.get("gamebar_name") for p in m["photos"] if p.get("gamebar_name")}
    dirp = gamebar_dir()
    out = scan_gamebar(dirp, cfg, d, taken, set(m["dismissed"]))
    if thumbs and dirp:
        for s in out:
            s["thumb"] = thumb_uri(dirp / s["name"])
    return out


def add_gamebar(home: Path, cfg: Config, d: date, name: str, beat_id: str | None = None) -> dict:
    """Add one suggested capture (only a name the scan offered: no paths)."""
    dirp = gamebar_dir()
    m = load(home, d)
    offered = {s["name"] for s in scan_gamebar(dirp, cfg, d, set(), set())}
    if not dirp or name not in offered or any(p.get("gamebar_name") == name for p in m["photos"]):
        raise PhotoError("ui.photos.err_gone")
    p = dirp / name
    return add(home, cfg, d, p.read_bytes(), "gamebar", p.stat().st_mtime, beat_id, gamebar_name=name)


# ---------------------------------------------------------- storyteller --


def for_input(home: Path, cfg: Config, d: date, beats: list[dict]) -> dict[str, list[dict]]:
    """beat_id -> [{"time": "HH:MM", "caption": scrubbed}] for pictures with a
    caption. Only the owner's caption text and the time: never image data, file
    names or paths."""
    scrub = Scrubber(cfg.internal_hostnames)
    out: dict[str, list[dict]] = {}
    for p in placed(home, cfg, d, beats):
        cap = scrub.scrub_text(" ".join((p.get("caption") or "").split())[:MAX_CAPTION]) or ""
        if not cap.strip() or not p.get("beat_id"):
            continue
        out.setdefault(p["beat_id"], []).append({"time": (p.get("taken_local") or "")[11:16], "caption": cap})
    return out


def listing(home: Path, cfg: Config, d: date, with_suggestions: bool = True) -> dict:
    photos = placed(home, cfg, d)
    keys = ("photo_id", "file", "source", "taken_local", "taken_from", "beat_id", "placed_by", "caption", "width", "height", "animated")
    return {
        "date": d.isoformat(),
        "max": MAX_PER_EPISODE,
        "photos": [{k: p.get(k) for k in keys} for p in photos],
        "suggestions": suggestions(home, cfg, d) if with_suggestions and len(photos) < MAX_PER_EPISODE else [],
        "gamebar": with_suggestions and gamebar_dir() is not None,
    }
