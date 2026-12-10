"""Settings > Storage: where the data folder is, how big each kind of data is, moving the
folder, and the retention sweep for screenshots.

The folder choice lives in `<default folder>/location.json` (config.read_location);
PIPESTORY_HOME still wins when it is set. The desktop app stops the collector and the
phone sync before `move` and starts them again after it (app/src-tauri/src/storage.rs)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Callable

from . import config, notes, photos
from .config import Config, ConfigError
from .i18n import t

MARGIN = 64 * 1024 * 1024  # free space kept beyond the copy itself


# written in the target before the copy starts; it stays if the move is cut short, and
# tells the next try that the folder only holds a half-copied move (safe to clear)
MARKER = ".pipestory-move-incomplete"


class MoveError(Exception):
    """Why the data folder cannot be moved, worded for the owner."""


# ------------------------------------------------------------------ sizes ---


def _tree(root: Path):
    """(path, size) of every file under root (symlinks are not followed)."""
    for dp, _dirs, files in os.walk(root, followlinks=False):
        for f in files:
            p = Path(dp) / f
            try:
                if not p.is_symlink():
                    yield p, p.stat().st_size
            except OSError:
                continue


def folder_size(root: Path) -> tuple[int, int]:
    """(bytes, files) of a folder."""
    n = b = 0
    for _p, sz in _tree(root):
        n += 1
        b += sz
    return b, n


def chosen_ids(home: Path, d: date | str) -> set[str]:
    """Screenshots that an episode of day `d` shows."""
    out: set[str] = set()
    for p in (home / "episodes").glob(f"{d}*.json"):
        if p.stem != str(d) and not p.stem.startswith(f"{d}-p"):
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for ph in doc.get("photos", []) if isinstance(doc, dict) else []:
            if isinstance(ph, dict) and ph.get("shot_id"):
                out.add(ph["shot_id"])
    return out


def usage(home: Path) -> dict:
    """Bytes used per category (the Storage page)."""
    raw = folder_size(home / "spool")[0]
    for p in (home / "pipestory.duckdb", home / "pipestory.duckdb.wal"):
        raw += p.stat().st_size if p.exists() else 0
    audio = chosen = unchosen = 0
    media = home / "media"
    for day in sorted(media.glob("*")) if media.exists() else []:
        if not day.is_dir():
            continue
        for p, sz in _tree(day):
            if p.suffix.lower() in notes.AUDIO_EXT and p.name.startswith("note-"):
                audio += sz
        shots = day / "shots"
        if shots.is_dir():
            keep = chosen_ids(home, day.name)
            ids = {s["stem"]: s["shot_id"] for s in photos.scan(home, day.name)}
            for p, sz in _tree(shots):
                if p.name == "removed.json":
                    continue
                if ids.get(p.name.split(".")[0]) in keep:
                    chosen += sz
                else:
                    unchosen += sz
    total = folder_size(home)[0]
    return {"raw": raw, "audio": audio, "shots_chosen": chosen, "shots_unchosen": unchosen, "total": total}


def retention_values(cfg: Config) -> dict:
    sh = photos.shot_cfg(cfg)
    return {
        "raw_days": int(cfg.retention_bronze_days),
        "audio_days": int(notes.voice_cfg(cfg).get("keep_audio_days") or 30),
        "unchosen_days": int(sh.get("keep_unchosen_days") or 0),  # 0 = deleted once the episode is built
        "chosen_days": int(sh.get("keep_chosen_days") or 0),  # 0 = kept forever
    }


def free_bytes(path: Path) -> int:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    return shutil.disk_usage(p).free


def info(home: Path) -> dict:
    loc = config.read_location()
    prev = loc.get("previous")
    try:
        cfg = Config.load(home)
    except ConfigError:
        cfg = Config()
    return {
        "home": str(home),
        "default_home": str(config.default_home()),
        "fixed_by_env": bool(os.environ.get("PIPESTORY_HOME")),
        "previous": prev if isinstance(prev, str) and prev and _safe_old(Path(prev), home) else "",
        "usage": usage(home),
        "free": free_bytes(home),
        "retention": retention_values(cfg),
    }


# ------------------------------------------------------------------- move ---


def _inside(child: Path, parent: Path) -> bool:
    c, p = child.resolve(), parent.resolve()
    return c == p or p in c.parents


def check_target(src: Path, dst: Path, need: int) -> None:
    """Raises MoveError (with the owner's words) when `dst` is not a good new home."""
    if os.environ.get("PIPESTORY_HOME"):
        raise MoveError(t("cli.storage.env"))
    if not dst.is_absolute():
        raise MoveError(t("cli.storage.absolute"))
    if dst.resolve() == src.resolve():
        raise MoveError(t("cli.storage.same"))
    if _inside(dst, src):
        raise MoveError(t("cli.storage.inside"))
    if _inside(src, dst):
        raise MoveError(t("cli.storage.contains"))
    if dst.exists():
        if not dst.is_dir():
            raise MoveError(t("cli.storage.not_folder"))
        # the default folder always holds location.json (the pointer, not data), and a folder
        # with the marker holds only a move that was cut short
        ignore = {"location.json"} if dst.resolve() == config.default_home().resolve() else set()
        if any(c.name not in ignore for c in dst.iterdir()) and not (dst / MARKER).exists():
            raise MoveError(t("cli.storage.not_empty"))
    probe_dir = dst if dst.exists() else next((p for p in dst.parents if p.exists()), None)
    try:
        if probe_dir is None:
            raise OSError("no parent")
        with tempfile.TemporaryFile(dir=probe_dir):
            pass
    except OSError:
        raise MoveError(t("cli.storage.not_writable")) from None
    free = free_bytes(dst)
    if free < need + MARGIN:
        raise MoveError(t("cli.storage.no_space", need=_mb(need + MARGIN), free=_mb(free)))


def _mb(n: int) -> str:
    return f"{n / 1048576:.0f} MB" if n < 1 << 30 else f"{n / (1 << 30):.1f} GB"


def move(src: Path, dst: Path, progress: Callable[[int, str], None] = lambda pct, step: None) -> dict:
    """Copy the data folder to `dst`, check every file, then point location.json at it.
    The old folder stays (location.json remembers it as `previous`) until delete_old()."""
    # location.json is the pointer, not data: it stays in the default folder
    files = [(p, sz) for p, sz in _tree(src) if not (p.name == "location.json" and p.parent == src)]
    total = sum(sz for _p, sz in files)
    check_target(src, dst, total)
    made = not dst.exists()
    dst.mkdir(parents=True, exist_ok=True)
    keep = ("location.json",) if dst.resolve() == config.default_home().resolve() else ()
    reused = (dst / MARKER).exists()
    if reused:  # an earlier move stopped half way: start that folder over
        _clear(dst, keep=keep)
    (dst / MARKER).write_text("PipeStory was copying the data folder here. Safe to delete.\n", encoding="utf-8")
    expect: dict[Path, int] = {}
    done = 0
    try:
        for p, sz in files:
            rel = p.relative_to(src)
            out = dst / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "rb") as fi, open(out, "wb") as fo:
                copied = 0
                while chunk := fi.read(4 << 20):
                    fo.write(chunk)
                    copied += len(chunk)
                    done += len(chunk)
                    progress(int(done * 95 / max(total, 1)), str(rel))
                fo.flush()
                os.fsync(fo.fileno())
            shutil.copystat(p, out, follow_symlinks=False)
            expect[rel] = copied  # a file that grows later (a log) is checked at the size copied
        progress(96, "verify")
        got = {q.relative_to(dst): sz for q, sz in _tree(dst) if q.parent != dst or q.name not in (MARKER, *keep)}
        if len(got) != len(expect):
            raise MoveError(t("cli.storage.verify_count", want=len(expect), got=len(got)))
        for rel, sz in expect.items():
            if got.get(rel) != sz:
                raise MoveError(t("cli.storage.verify_size", file=str(rel)))
    except BaseException:
        # a failed copy leaves the old folder as it was, and no half-copied new one
        if made:
            shutil.rmtree(dst, ignore_errors=True)
        else:
            _clear(dst, keep=keep)
        raise
    (dst / MARKER).unlink(missing_ok=True)
    set_location(dst, previous=src)
    progress(100, "done")
    return {"ok": True, "home": str(dst), "previous": str(src), "files": len(expect), "bytes": total, "reused_incomplete": reused}


def _clear(folder: Path, keep: tuple[str, ...] = ()) -> None:
    for child in folder.iterdir():
        if child.name in keep:
            continue
        shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)


def set_location(home: Path, previous: Path | None) -> None:
    f = config.location_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    doc = {"home": str(home)}
    if previous is not None:
        doc["previous"] = str(previous)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _safe_old(old: Path, current: Path) -> bool:
    """Only a folder that looks like a PipeStory data folder, and is not the current one."""
    try:
        if not old.is_dir() or _inside(current, old) or _inside(old, current):
            return False
    except OSError:
        return False
    return any((old / n).exists() for n in ("pipestory.toml", "pipestory.duckdb", "spool", "device_id"))


def delete_old(home: Path) -> dict:
    """Delete the folder recorded in location.json as `previous` (after a move)."""
    loc = config.read_location()
    prev = loc.get("previous")
    if not isinstance(prev, str) or not prev or not _safe_old(Path(prev), home):
        raise MoveError(t("cli.storage.no_old"))
    set_location(home, previous=None)  # first: the pointer must survive when the old folder is the default one
    if Path(prev).resolve() == config.default_home().resolve():
        for child in Path(prev).iterdir():  # the default folder keeps location.json
            if child.name != "location.json":
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
    else:
        shutil.rmtree(prev)
    return {"ok": True, "deleted": prev}


# -------------------------------------------------------------- retention ---


def sweep_screenshots(home: Path, cfg: Config, today: date) -> tuple[int, int]:
    """-> (unchosen deleted, chosen deleted). Unchosen candidates go `keep_unchosen_days`
    after their day (0: right after the episode is built, photos.prune_unchosen);
    chosen ones `keep_chosen_days` after their day (0: never)."""
    r = retention_values(cfg)
    un_days, ch_days = r["unchosen_days"], r["chosen_days"]
    if not un_days and not ch_days:
        return 0, 0
    media = home / "media"
    nu = nc = 0
    for day in sorted(media.glob("*")) if media.exists() else []:
        try:
            d = date.fromisoformat(day.name)
        except ValueError:
            continue
        if not (day / "shots").is_dir():
            continue
        age = (today - d).days
        # candidates of a day without an episode are not "unchosen" yet: the day may still be built
        drop_un = bool(un_days) and age >= un_days and (home / "episodes" / f"{d}.json").exists()
        drop_ch = bool(ch_days) and age >= ch_days
        if not (drop_un or drop_ch):
            continue
        keep = chosen_ids(home, d)
        for s in photos.scan(home, d):
            is_chosen = s["shot_id"] in keep
            if (is_chosen and drop_ch) or (not is_chosen and drop_un):
                folder = photos.shots_dir(home, d)
                (folder / s["image"]).unlink(missing_ok=True)
                (folder / f"{s['stem']}.json").unlink(missing_ok=True)
                if is_chosen:
                    nc += 1
                else:
                    nu += 1
    return nu, nc
