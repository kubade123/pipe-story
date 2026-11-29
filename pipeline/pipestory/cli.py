"""Command line: `pipestory run|report|ops --date YYYY-MM-DD|today|yesterday`."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from . import __version__, db
from .config import Config, Paths, data_home


def resolve_date(s: str, home) -> date:
    cfg = Config.load(home)
    today = cfg.clock.today()
    v = s.strip().lower()
    if v == "today":
        return today
    if v == "yesterday":
        return today - timedelta(days=1)
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise SystemExit(f"--date must be YYYY-MM-DD, today or yesterday (got {s!r})")


def cmd_ops(home, d: date) -> int:
    con = db.connect(Paths(home).db)
    try:
        runs = con.execute(
            "SELECT run_id, step, status, rows_in, rows_out, message FROM ops_pipeline_runs WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_pipeline_runs WHERE story_date = ? ORDER BY started_at DESC LIMIT 1) ORDER BY started_at",
            [d, d],
        ).fetchall()
        if not runs:
            print(f"no pipeline runs recorded for {d}")
            return 1
        print(f"ops_pipeline_runs for {d} (run {runs[0][0]}):")
        for _, step, st, ri, ro, msg in runs:
            print(f"  {step:<24} {st:<7} in={ri:<6} out={ro:<6} {msg or ''}")
        dq = con.execute(
            "SELECT check_name, status, value, threshold, detail FROM ops_data_quality WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_data_quality WHERE story_date = ? ORDER BY checked_at DESC LIMIT 1) ORDER BY check_name",
            [d, d],
        ).fetchall()
        print("data quality:")
        for c, st, v, th, det in dq:
            print(f"  {c:<28} {st:<5} value={v} threshold={th} {det}")
        counts = {
            t: con.execute(f"SELECT count(*) FROM {t} WHERE story_date = ?", [d]).fetchone()[0]
            for t in db.PARTITIONED
        }
        print("rows for this day:")
        for t, n in counts.items():
            print(f"  {t:<26} {n}")
        return 0
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pipestory", description="PipeStory pipeline (M1)")
    p.add_argument("--version", action="version", version=f"pipestory {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="build bronze -> silver -> gold for one story day")
    r.add_argument("--date", required=True, help="YYYY-MM-DD, today or yesterday")
    r.add_argument("--force", action="store_true", help="rebuild even if the day is already built")
    rp = sub.add_parser("report", help="write (and open) the HTML report for one story day")
    rp.add_argument("--date", required=True)
    rp.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    o = sub.add_parser("ops", help="print pipeline steps, data-quality checks and row counts for one day")
    o.add_argument("--date", required=True)
    a = p.parse_args(argv)
    home = data_home()
    d = resolve_date(a.date, home)
    if a.cmd == "run":
        from .run import run

        return run(home, d, force=a.force)
    if a.cmd == "report":
        from .report import write_report

        out = write_report(home, d, open_it=not a.no_open)
        print(f"report written: {out}")
        return 0
    if a.cmd == "ops":
        return cmd_ops(home, d)
    return 2


if __name__ == "__main__":
    sys.exit(main())
