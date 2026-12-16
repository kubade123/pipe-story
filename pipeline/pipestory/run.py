"""`pipestory run`: idempotent build of one story_date. Each step is recorded
in ops_pipeline_runs; a failing step is recorded and the run continues."""

from __future__ import annotations

import re
import traceback
import uuid
from datetime import date, timedelta
from pathlib import Path

from . import calendar, db, health, ingest, logs, model, music, notes, photos, story, todos
from .config import Config, Paths, chrome_user_data_dir
from .ingest import StepResult, now_utc
from .scrub import Scrubber
from .sources import android


def device_id(paths: Paths) -> str:
    """Same id file the collector writes; created if the pipeline runs first."""
    try:
        s = paths.device_id_file.read_text(encoding="utf-8").strip()
        if s:
            return s
    except OSError:
        pass
    did = "win-" + uuid.uuid4().hex[:16]
    paths.home.mkdir(parents=True, exist_ok=True)
    paths.device_id_file.write_text(did, encoding="utf-8")
    return did


def is_built(con, d: date) -> bool:
    return con.execute("SELECT count(*) FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()[0] > 0


class Recorder:
    def __init__(self, con, run_id: str, d: date, log):
        self.con, self.run_id, self.d, self.log = con, run_id, d, log
        self.failed: list[str] = []

    def step(self, name: str, fn) -> StepResult | None:
        started = now_utc()
        try:
            r = fn()
        except Exception as e:  # recorded, run continues
            try:
                self.con.execute("ROLLBACK")
            except Exception:
                pass
            tb = traceback.format_exc(limit=3).strip().splitlines()[-1]
            r = StepResult(0, 0, f"{type(e).__name__}: {e} [{tb}]"[:500], "failed")
            self.failed.append(name)
        self.con.execute(
            "INSERT INTO ops_pipeline_runs VALUES (?,?,?,?,?,?,?,?,?)",
            [self.run_id, name, self.d, r.status, r.rows_in, r.rows_out, started, now_utc(), r.message],
        )
        self.log(f"  {name:<24} {r.status:<7} in={r.rows_in:<6} out={r.rows_out:<6} {r.message}")
        return r if r.status != "failed" else None


def retention(con, cfg: Config, d: date) -> StepResult:
    cutoff = d - timedelta(days=int(cfg.retention_bronze_days))
    n = 0
    for t in ("bronze_window_segments", "bronze_chrome_visits", "bronze_media_plays", "bronze_health", "bronze_calendar_events"):
        n += con.execute(f"SELECT count(*) FROM {t} WHERE story_date < ?", [cutoff]).fetchone()[0]
        con.execute(f"DELETE FROM {t} WHERE story_date < ?", [cutoff])
    return StepResult(n, 0, f"bronze rows older than {cutoff} deleted")


_DAY_FILE = re.compile(r"(\d{4}-\d{2}-\d{2})\.jsonl$")


def retention_files(con, cfg: Config, home: Path, d: date) -> StepResult:
    """Raw retention also covers the files the database rows came from: the collector's
    `spool/<date>.jsonl` and the phone's `inbox/android/<device>/*-<date>.jsonl`, for days
    that are older than the cutoff and already built (so already read into bronze)."""
    cutoff = d - timedelta(days=int(cfg.retention_bronze_days))
    n = 0
    for root in (home / "spool", home / "inbox" / "android"):
        for p in root.rglob("*.jsonl") if root.is_dir() else []:
            m = _DAY_FILE.search(p.name)
            if not m:
                continue
            try:
                day = date.fromisoformat(m.group(1))
            except ValueError:
                continue
            if day < cutoff and is_built(con, day):
                try:
                    p.unlink()
                    n += 1
                except OSError:
                    pass
    return StepResult(n, 0, f"raw files older than {cutoff} deleted: {n}")


def retention_logs(home: Path, d: date) -> StepResult:
    n = logs.prune_prompt_logs(Paths(home).prompt_logs, d)
    return StepResult(n, 0, f"prompt logs older than {logs.PROMPT_DAYS} days deleted: {n}")


def retention_shots(cfg: Config, home: Path, d: date) -> StepResult:
    from . import storage  # noqa: PLC0415

    nu, nc = storage.sweep_screenshots(home, cfg, d)
    return StepResult(nu + nc, 0, f"screenshots deleted: {nu} unchosen, {nc} chosen")


def modes_silver(con, cfg, home, d) -> StepResult:
    """M7: work items and learning topics of D; cached mode pages of D are marked stale."""
    from .modes import extract, mark_stale, mode_settings

    w = extract.build_work_items(con, cfg, d)
    t = extract.build_learning_topics(con, cfg, d, mode_settings(cfg)["learning_domains"])
    n = mark_stale(home, d)
    return StepResult(0, w + t, f"work_items={w} learning_topics={t} stale_pages={n}")


def notes_step(con, cfg: Config, home: Path, log) -> StepResult:
    """Transcribe pending notes (if the speech model is installed), write their
    insights, then rebuild the note tables from media/."""
    p = notes.process(home, cfg, log=log)
    r = notes.ingest(con, cfg, home)
    extra = f"; {p['transcribed']} transcribed" if p["transcribed"] else ""
    if p["needs_model"]:
        extra += "; speech model not installed"
    return StepResult(r.rows_in, r.rows_out, r.message + extra, r.status)


def episode_step(con, home: Path, d: date, force: bool, ep_opts: dict, log) -> StepResult:
    from .narrator.engine import build_episode  # noqa: PLC0415

    res = build_episode(home, d, force=force, log=log, con=con, **ep_opts)
    doc = res.doc
    status = "ok" if doc["validation_status"] in ("passed", "retried") else "warn"
    msg = f"{res.action} ep{doc['episode_no']} [{doc['validation_status']}] {doc['voice']}"
    if doc.get("fallback_reason"):
        msg += f": {doc['fallback_reason']}"
    _settle_failure_note(home, d, doc)
    return StepResult(1, 1, msg[:480], status)


def _settle_failure_note(home: Path, d: date, doc: dict) -> None:
    """I2: a build that works (also by hand, "Try again") ends the day's failure note; a
    template written because the storyteller was down keeps it, labelled as such."""
    from . import buildfail, morning  # noqa: PLC0415

    f = buildfail.read(home)
    if not f or f["date"] != d.isoformat():
        return
    why = morning.transient_template(doc)
    if why:
        buildfail.record(home, d, f.get("tries", 1), why, template=True)
    else:
        buildfail.clear(home)


def moments_step(con, home: Path, d: date, log) -> StepResult:
    """The day's moments (moments.py): picked by rules, words by the storyteller only when the facts changed."""
    from . import moments  # noqa: PLC0415

    r = moments.build_day(home, d, con=con, log=log)
    ms = r.get("moments", [])
    note = ""
    try:  # the story reel (reel.py): queued as a heavy job when the moments are new or changed
        from . import reel  # noqa: PLC0415

        if reel.queue(home, d).get("queued"):
            note = "; reel queued"
    except Exception as e:  # noqa: BLE001 - the moments are built either way
        log(f"reel not queued: {type(e).__name__}: {e}")
    return StepResult(0, len(ms), ("disabled" if r.get("disabled") else ", ".join(m["kind"] for m in ms) or "none")
                      + f" [{(r.get('words_meta') or {}).get('status', '-')}]" + note)


def run(
    home: Path,
    d: date,
    force: bool = False,
    log=print,
    chrome_dir: Path | None = None,
    episode: bool = True,
    ep_opts: dict | None = None,
) -> int:
    """Build day d. With `episode` (default) the narrator writes the episode at the
    end; an already built day still gets its episode if it has none yet."""
    ep_opts = {"toast": True, **(ep_opts or {})}
    if chrome_dir is not None:
        ep_opts.setdefault("chrome_dir", chrome_dir)
    paths = Paths(home)
    cfg = Config.load(home)
    con = db.connect(paths.db)
    try:
        run_id = now_utc().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        rec = Recorder(con, run_id, d, log)
        if is_built(con, d) and not force:
            rec.step("run", lambda: StepResult(0, 0, f"{d} already built; use --force to rebuild", "skipped"))
            log(f"{d} is already built (use --force to rebuild)")
            rec.step("notes", lambda: notes_step(con, cfg, home, log))
            rec.step("todos", lambda: todos.build(con, cfg, home, d, log))
            if episode:
                rec.step("episode", lambda: episode_step(con, home, d, False, ep_opts, log))
                rec.step("moments", lambda: moments_step(con, home, d, log))
            return 1 if rec.failed else 0
        log(f"PipeStory run {run_id} for story_date {d} (day {cfg.day_start}->{cfg.day_start}, tz {cfg.clock.tz.label()})")
        dev = device_id(paths)
        scrubber = Scrubber(cfg.internal_hostnames)
        sources: dict = {}

        r = rec.step("ingest_spool", lambda: ingest.ingest_spool(con, cfg, paths.spool, d))
        sources["spool_segments"] = r.rows_out if r else 0
        r = rec.step("ingest_chrome", lambda: ingest.ingest_chrome(con, cfg, chrome_dir or chrome_user_data_dir(), dev, d, home))
        sources["chrome_visits"] = r.rows_out if r else 0
        sources["chrome_profiles"] = r.extra.get("profiles", 0) if r else 0
        r = rec.step("ingest_android", lambda: android.ingest_android(con, cfg, home, scrubber, d))
        sources["android_sessions"] = r.rows_out if r else 0
        rec.step("dims", lambda: model.build_dims(con, cfg, dev))
        r = rec.step("silver_activity_timeline", lambda: model.build_timeline(con, cfg, scrubber, d))
        overlaps = r.extra.get("overlaps_trimmed", 0) if r else 0
        rec.step("silver_tab_attribution", lambda: model.build_tab_attribution(con, cfg, scrubber, d))
        rec.step("silver_focus_arcs", lambda: model.build_focus_arcs(con, d))
        rec.step("silver_browse_chains", lambda: model.build_browse_chains(con, cfg, scrubber, d))
        rec.step("fct_app_usage_daily", lambda: model.build_app_usage(con, cfg, d))
        rec.step("fct_activity_hourly", lambda: model.build_hourly(con, cfg, d))
        rec.step("silver_cast_appearances", lambda: story.build_cast_day(con, cfg, scrubber, d))
        rec.step("silver_story_beats", lambda: story.build_story_beats(con, cfg, d))
        r = rec.step("ingest_media", lambda: music.ingest(con, cfg, home, d))
        sources["media_plays"] = r.rows_out if r else 0
        rec.step("silver_music_tracks", lambda: music.build_tracks(con, cfg, scrubber, d))
        r = rec.step("ingest_health", lambda: health.ingest(con, cfg, home, d))
        sources["health_rows"] = r.rows_out if r else 0
        rec.step("silver_health", lambda: health.build(con, d))
        r = rec.step("ingest_calendar", lambda: calendar.ingest(con, cfg, home, d))
        sources["calendar_events"] = r.rows_out if r else 0
        rec.step("silver_calendar", lambda: calendar.build(con, cfg, scrubber, d))
        rec.step("notes", lambda: notes_step(con, cfg, home, log))
        rec.step("bronze_screenshots", lambda: photos.ingest(con, cfg, home, d))
        rec.step("silver_mode_items", lambda: modes_silver(con, cfg, home, d))
        rec.step("data_quality", lambda: model.data_quality(con, run_id, d, overlaps))
        rec.step("gold_daily_metrics", lambda: model.build_daily_metrics(con, cfg, scrubber, run_id, d, sources))
        rec.step("retention", lambda: retention(con, cfg, d))
        rec.step("retention_files", lambda: retention_files(con, cfg, home, d))
        rec.step("retention_logs", lambda: retention_logs(home, d))
        rec.step("retention_audio", lambda: notes.retention(cfg, home, d))
        rec.step("retention_shots", lambda: retention_shots(cfg, home, d))
        rec.step("todos", lambda: todos.build(con, cfg, home, d, log))
        if episode:
            rec.step("episode", lambda: episode_step(con, home, d, force, ep_opts, log))
            rec.step("moments", lambda: moments_step(con, home, d, log))
        if rec.failed:
            log(f"done with failed steps: {', '.join(rec.failed)}")
            return 1
        log("done")
        return 0
    finally:
        con.close()
