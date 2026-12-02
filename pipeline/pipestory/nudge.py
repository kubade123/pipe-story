"""`pipestory nudge`: the daily "Your story for today is ready" notification (0.17).

The app asks this once a minute-ish (like `morning`). Once the owner's time has
passed on the current story day (`[app] nudge_time`, default 21:00; `nudge = false`
turns it off) and the day has something to tell, the episode is built if it is not
there yet and one notification is shown; a tap opens that day's episode. Once per
story day (`nudge.json`).

The episode built at 21:00 stops at 21:00, so the day stays marked `partial`:
the morning build then redoes it with the whole day (morning.py)."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from .config import Config, Paths
from .timeutil import parse_day_start

DEFAULT_TIME = "21:00"


def settings(cfg: Config) -> tuple[bool, time]:
    app = cfg.app or {}
    try:
        at = parse_day_start(str(app.get("nudge_time") or DEFAULT_TIME))
    except ValueError:
        at = time(21, 0)
    return app.get("nudge", True) is not False, at


def _state_path(home: Path) -> Path:
    return home / "nudge.json"


def load_state(home: Path) -> dict:
    try:
        s = json.loads(_state_path(home).read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(home: Path, s: dict) -> None:
    p = _state_path(home)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(s), encoding="utf-8")
    os.replace(tmp, p)


def is_partial(home: Path, d: date) -> bool:
    """The episode of d was built by the nudge, before the day ended."""
    return load_state(home).get("partial") == d.isoformat()


def clear_partial(home: Path, d: date) -> None:
    s = load_state(home)
    if s.get("partial") == d.isoformat():
        s.pop("partial")
        save_state(home, s)


def due_at(cfg: Config, d: date) -> datetime:
    """Local time from which story day d gets its nudge (a time before the day
    start, like 02:00, belongs to the night after d)."""
    _, at = settings(cfg)
    day = datetime.combine(d, at)
    return day + timedelta(days=1) if at < cfg.clock.day_start else day


def decide(home: Path, now_utc: datetime | None = None) -> dict:
    from .morning import has_data  # noqa: PLC0415

    if not (home / "pipestory.toml").exists():
        return {"action": "not_setup", "next_check_sec": 600}
    cfg = Config.load(home)
    on, _ = settings(cfg)
    if not on:
        return {"action": "off", "next_check_sec": 3600}
    now = now_utc or datetime.now(timezone.utc).replace(tzinfo=None)
    local = cfg.clock.tz.to_local(now)
    d = cfg.clock.today(now)
    due = due_at(cfg, d)
    base = {"date": d.isoformat(), "nudge_time": due.strftime("%H:%M")}
    if local < due:
        return base | {"action": "not_due", "next_check_sec": max(60, int((due - local).total_seconds()) + 5)}
    tomorrow = int((due_at(cfg, d + timedelta(days=1)) - local).total_seconds()) + 5
    if load_state(home).get("last") == d.isoformat():
        return base | {"action": "sent", "next_check_sec": max(60, min(tomorrow, 3600))}
    if not has_data(Paths(home), d):
        return base | {"action": "no_data", "next_check_sec": 1800}
    return base | {"action": "send", "next_check_sec": max(60, min(tomorrow, 3600))}


def nudge(home: Path, now_utc: datetime | None = None, log=print, toast: bool = True) -> dict:
    ans = decide(home, now_utc)
    if ans["action"] != "send":
        return ans
    from .morning import has_episode  # noqa: PLC0415
    from .run import run  # noqa: PLC0415

    d = date.fromisoformat(ans["date"])
    paths = Paths(home)
    built = False
    if not has_episode(paths, d):
        log(f"nudge: building {d} so far")
        run(home, d, log=log, ep_opts={"toast": False})
        built = has_episode(paths, d)
        if not built:
            return ans | {"action": "failed", "next_check_sec": 1800}
    s = load_state(home)
    s["last"] = d.isoformat()
    if built:
        s["partial"] = d.isoformat()
    save_state(home, s)
    shown = False
    if toast:
        from .narrator import notify  # noqa: PLC0415

        shown = notify.nudge_toast(Config.load(home), d, log, home)
    return ans | {"action": "sent_now", "built": built, "shown": shown}
