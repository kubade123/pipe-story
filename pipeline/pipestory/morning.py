"""`pipestory morning`: the morning trigger's decision (M3, PRD §2/§6, FR-11).

The app calls this at logon, at the time named in the last answer, after a wake
and when the backup task fires. Day D-1 (the story day before today, under the
04:00 day start) is built once its morning time has passed:

    not_setup  no pipestory.toml yet (the first-run wizard decides first)
    not_due    before [app] morning_time (default 08:30) on the day after D-1
    exists     D-1 already has its episode(s) (idempotent per story_date; with on-demand
               episodes from "Build new episode" the rest of the day is still built once)
    no_data    nothing was recorded on D-1 (PC off all day): no empty episode
    built      D-1 built now (pipeline + episode + toast)
    failed     the build failed after a few automatic tries (30 s, 2 min, 5 min): a toast says
               so, last_build_failure.json says why (Health, Home: "Try again"); checked again in 3 h
    built      ... also when the storyteller stayed down: then the template episode stands,
               labelled, and the failure file says so (`degraded`)

The answer carries `next_check_sec`, so the app needs no time zone logic."""

from __future__ import annotations

import json
from time import sleep as _sleep
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from . import buildfail
from .config import Config, Paths
from .timeutil import parse_day_start

RETRY_SEC = 3 * 3600  # after the automatic tries are used up; the "Try again" button does not wait


def morning_time(cfg: Config) -> time:
    try:
        return parse_day_start(str((cfg.app or {}).get("morning_time") or "08:30"))
    except ValueError:
        return time(8, 30)


def due_at(cfg: Config, target: date) -> datetime:
    """Local time from which D = target may be built: its morning time on the
    next calendar day, never before the day has ended."""
    nxt = target + timedelta(days=1)
    return max(datetime.combine(nxt, morning_time(cfg)), datetime.combine(nxt, cfg.clock.day_start))


def has_episode(paths: Paths, d: date) -> bool:
    if (paths.episodes / f"{d.isoformat()}.json").exists():
        return True
    if not paths.db.exists():
        return False
    from . import db  # noqa: PLC0415

    con = db.connect(paths.db, read_only=True)
    try:
        return con.execute("SELECT count(*) FROM gold_episodes WHERE story_date = ? AND mode = 'story'", [d]).fetchone()[0] > 0
    except Exception:  # noqa: BLE001 - no table yet
        return False
    finally:
        con.close()


def day_open(paths: Paths, cfg: Config, d: date) -> bool:
    """0.17: D has on-demand episodes that stop before the day's end, so its data was
    last built mid-day and the rest of the day is still untold. The morning build
    refreshes D and tells that rest as the next part (or closes the day when there is
    too little to tell)."""
    if not paths.db.exists():
        return False
    from . import db, parts  # noqa: PLC0415

    con = db.connect(paths.db, read_only=True)
    try:
        prev = parts.last_end(con, cfg, d)
        return prev is not None and prev < cfg.clock.bounds(d)[1]
    except Exception:  # noqa: BLE001 - no table yet
        return False
    finally:
        con.close()


def has_data(paths: Paths, d: date) -> bool:
    """Something to tell: collector segments, or (M4) a note for the day."""
    spool = paths.spool / f"{d.isoformat()}.jsonl"
    try:
        if spool.exists() and any(line.strip() for line in spool.open(encoding="utf-8", errors="replace")):
            return True
    except OSError:
        pass
    notes = paths.home / "media" / d.isoformat()
    return notes.exists() and any(notes.glob("note-*"))


def decide(home: Path, now_utc: datetime | None = None) -> dict:
    """Everything except the build: what to do now and when to ask again."""
    paths = Paths(home)
    if not (home / "pipestory.toml").exists():
        return {"action": "not_setup", "next_check_sec": 600}
    cfg = Config.load(home)
    now = now_utc or datetime.now(timezone.utc).replace(tzinfo=None)
    local = cfg.clock.tz.to_local(now)
    target = cfg.clock.today(now) - timedelta(days=1)
    due = due_at(cfg, target)
    base = {"date": target.isoformat(), "morning_time": morning_time(cfg).strftime("%H:%M"), "due_local": due.strftime("%Y-%m-%d %H:%M")}
    if local < due:
        return base | {"action": "not_due", "next_check_sec": max(60, int((due - local).total_seconds()) + 5)}
    next_day = int((due_at(cfg, target + timedelta(days=1)) - local).total_seconds()) + 5
    if has_episode(paths, target) and not day_open(paths, cfg, target):
        return base | {"action": "exists", "next_check_sec": max(60, next_day)}
    if not has_data(paths, target):
        return base | {"action": "no_data", "next_check_sec": max(60, next_day)}
    return base | {"action": "build", "next_check_sec": max(60, next_day)}


def _newest_doc(paths: Paths, d: date) -> dict:
    """The day's newest episode (the rest of the day when it had on-demand ones)."""
    try:
        idx = json.loads((paths.episodes / "index.json").read_text(encoding="utf-8"))["episodes"]
        newest = next(e for e in idx if e["story_date"] == d.isoformat())
        return json.loads((paths.episodes / newest["file"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, StopIteration):
        return {}


def transient_template(doc: dict) -> str:
    """The reason when the episode is only the template because the storyteller could not
    be reached or failed (worth another try); "" for a normal episode or a template that
    retrying cannot fix (no activity, cloud not allowed or approved)."""
    if doc.get("validation_status") != "template":
        return ""
    why = str(doc.get("fallback_reason") or "")
    if not why or "allow_cloud" in why or "approval" in why or "no screen activity" in why:
        return ""
    return why if buildfail.kind_of(why) in ("network", "llm") else ""


def _failure_reason(lines: list[str], code: int) -> str:
    for ln in lines:
        if " failed " in ln:
            return ln.strip()[:500]
    return f"the build stopped with code {code}"


def morning(home: Path, now_utc: datetime | None = None, log=print, toast: bool = True, delays=buildfail.RETRY_DELAYS, sleep=_sleep) -> dict:
    ans = decide(home, now_utc)
    if ans["action"] != "build":
        return ans
    from .run import run  # noqa: PLC0415

    d = date.fromisoformat(ans["date"])
    log(f"morning: building {d}")
    paths = Paths(home)
    if day_open(paths, Config.load(home), d):
        run(home, d, force=True, log=log, episode=False)  # the evening is not in the mid-day build
    lines: list[str] = []

    def keep(msg) -> None:
        lines.append(str(msg))
        log(msg)

    def attempt(n: int) -> tuple[bool, str]:
        lines.clear()
        # the toast is shown once, below, when the tries are over
        code = run(home, d, force=n > 0, log=keep, ep_opts={"toast": False})
        if not has_episode(Paths(home), d):
            return False, _failure_reason(lines, code)
        why = transient_template(_newest_doc(Paths(home), d))
        return (False, why) if why else (True, "")

    ok, tries, reason = buildfail.with_retries(attempt, delays, sleep, log)
    paths = Paths(home)
    cfg = Config.load(home)
    if has_episode(paths, d):
        doc = _newest_doc(paths, d)
        if toast and doc:
            from .narrator import notify  # noqa: PLC0415

            notify.episode_toast(cfg, doc, log)
        out = ans | {"action": "built", "code": 0, "episode_no": doc.get("episode_no"), "title": doc.get("title")}
        if ok:
            buildfail.clear(home)
        else:  # the template stands, labelled as such
            buildfail.record(home, d, tries, reason, template=True)
            out |= {"degraded": True, "message": buildfail.plain(reason, template=True)}
        return out
    prev = buildfail.read(home)
    first_time = not (prev and prev.get("date") == d.isoformat() and not prev.get("template"))
    buildfail.record(home, d, tries, reason)
    if toast and first_time:  # one notification per day, not one per retry round
        from .narrator import notify  # noqa: PLC0415

        notify.failure_toast(cfg, d, log)
    return ans | {"action": "failed", "code": 1, "tries": tries, "message": buildfail.plain(reason), "next_check_sec": RETRY_SEC}
