"""`pipestory new-episode`: the Home button "Build new episode" (0.17).

Builds an episode of today that covers what happened since the last episode of the
day (or since the day start). Today's data is refreshed first. With less than
`parts.MIN_NEW_SEC` of new activity no episode is made: the answer says so
(`action: "too_little"`) instead of a filler episode.

Answer (one JSON line): {ok, action: built | too_little | no_data | failed, ...}."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from . import db, parts
from .config import Config, Paths


def _progress(cb, stage: str, **kw) -> None:
    if cb:
        cb({"stage": stage, **kw})


def build_new(home: Path, now_utc: datetime | None = None, voice: str | None = None, log=print, toast: bool = False,
              approve_cloud: bool = False, progress=None, refresh: bool = True) -> dict:
    from .morning import has_data  # noqa: PLC0415
    from .narrator.engine import EpisodeError, build_episode  # noqa: PLC0415

    paths = Paths(home)
    cfg = Config.load(home)
    now = now_utc or datetime.now(timezone.utc).replace(tzinfo=None)
    d: date = cfg.clock.today(now)
    base = {"ok": True, "date": d.isoformat()}
    if not has_data(paths, d):
        return base | {"action": "no_data"}
    if refresh:
        _progress(progress, "data")
        from .run import run  # noqa: PLC0415

        run(home, d, force=True, log=log, episode=False)
    con = db.connect(paths.db)
    try:
        if not con.execute("SELECT 1 FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone():
            return base | {"ok": False, "action": "failed", "message": "today could not be built"}
        w = parts.next_window(con, cfg, d, now)
        enough, sec = parts.has_new_activity(con, cfg, d, w)
        info = {"since": w.label(cfg).split("-")[0], "minutes": sec // 60, "needed_minutes": parts.MIN_NEW_SEC // 60}
        if not enough:
            return base | {"action": "too_little"} | info
        part = parts.next_part(con, d)
        if part > parts.MAX_PARTS:
            return base | {"ok": False, "action": "failed", "message": f"at most {parts.MAX_PARTS} episodes a day"}
        _progress(progress, "writing", part=part, window=w.label(cfg))
        try:
            res = build_episode(home, d, voice=voice, approve_cloud=approve_cloud, log=log, toast=toast, con=con, part=part, window=w)
        except EpisodeError as e:
            return base | {"ok": False, "action": "failed", "message": str(e)}
        doc = res.doc
        try:  # today's moments so far (words only when they changed)
            from .moments import build_day  # noqa: PLC0415

            build_day(home, d, con=con, log=log)
        except Exception as e:  # noqa: BLE001 - the episode is built either way
            log(f"moments skipped: {type(e).__name__}: {e}")
        return base | {"action": "built", "id": doc["episode_id"], "part": part, "episode_no": doc["episode_no"], "title": doc["title"],
                       "window": w.label(cfg), "validation_status": doc["validation_status"]} | info
    finally:
        con.close()
