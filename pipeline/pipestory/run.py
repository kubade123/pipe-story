"""`pipestory run`: idempotent build of one story_date. Each step is recorded
in ops_pipeline_runs; a failing step is recorded and the run continues."""

from __future__ import annotations

import traceback
import uuid
from datetime import date, timedelta
from pathlib import Path

from . import db, ingest, model
from .config import Config, Paths, chrome_user_data_dir
from .ingest import StepResult, now_utc
from .scrub import Scrubber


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
    for t in ("bronze_window_segments", "bronze_chrome_visits"):
        n += con.execute(f"SELECT count(*) FROM {t} WHERE story_date < ?", [cutoff]).fetchone()[0]
        con.execute(f"DELETE FROM {t} WHERE story_date < ?", [cutoff])
    return StepResult(n, 0, f"bronze rows older than {cutoff} deleted")


def run(home: Path, d: date, force: bool = False, log=print, chrome_dir: Path | None = None) -> int:
    paths = Paths(home)
    cfg = Config.load(home)
    con = db.connect(paths.db)
    try:
        run_id = now_utc().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        rec = Recorder(con, run_id, d, log)
        if is_built(con, d) and not force:
            rec.step("run", lambda: StepResult(0, 0, f"{d} already built; use --force to rebuild", "skipped"))
            log(f"{d} is already built (use --force to rebuild)")
            return 0
        log(f"PipeStory run {run_id} for story_date {d} (day {cfg.day_start}->{cfg.day_start}, tz {cfg.clock.tz.label()})")
        dev = device_id(paths)
        scrubber = Scrubber(cfg.internal_hostnames)
        sources: dict = {}

        r = rec.step("ingest_spool", lambda: ingest.ingest_spool(con, cfg, paths.spool, d))
        sources["spool_segments"] = r.rows_out if r else 0
        r = rec.step("ingest_chrome", lambda: ingest.ingest_chrome(con, cfg, chrome_dir or chrome_user_data_dir(), dev, d))
        sources["chrome_visits"] = r.rows_out if r else 0
        sources["chrome_profiles"] = r.extra.get("profiles", 0) if r else 0
        rec.step("dims", lambda: model.build_dims(con, cfg, dev))
        r = rec.step("silver_activity_timeline", lambda: model.build_timeline(con, cfg, scrubber, d))
        overlaps = r.extra.get("overlaps_trimmed", 0) if r else 0
        rec.step("silver_tab_attribution", lambda: model.build_tab_attribution(con, cfg, scrubber, d))
        rec.step("silver_focus_arcs", lambda: model.build_focus_arcs(con, d))
        rec.step("silver_browse_chains", lambda: model.build_browse_chains(con, cfg, scrubber, d))
        rec.step("fct_app_usage_daily", lambda: model.build_app_usage(con, cfg, d))
        rec.step("fct_activity_hourly", lambda: model.build_hourly(con, cfg, d))
        rec.step("data_quality", lambda: model.data_quality(con, run_id, d, overlaps))
        rec.step("gold_daily_metrics", lambda: model.build_daily_metrics(con, cfg, scrubber, run_id, d, sources))
        rec.step("retention", lambda: retention(con, cfg, d))
        if rec.failed:
            log(f"done with failed steps: {', '.join(rec.failed)}")
            return 1
        log("done")
        return 0
    finally:
        con.close()
