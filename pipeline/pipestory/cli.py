"""Command line: `pipestory run|episode|episodes|report|ops --date YYYY-MM-DD|today|yesterday`."""

from __future__ import annotations

import argparse
import json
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


def _episode_args(sp, with_force=True):
    sp.add_argument("--voice", choices=["roast", "coach", "noir"], help="narrator voice (default: [narrator] default_voice, else roast)")
    sp.add_argument("--no-toast", action="store_true", help="do not show the Windows toast")
    sp.add_argument("--approve-cloud", action="store_true", help="approve sending the logged payload to the configured cloud LLM (asked once)")


def cmd_episode(home, d: date, a) -> int:
    from .narrator.engine import EpisodeError, build_episode

    log = (lambda *x: print(*x, file=sys.stderr)) if a.json else print
    try:
        res = build_episode(home, d, voice=a.voice, force=a.force, approve_cloud=a.approve_cloud, log=log, toast=not a.no_toast)
    except EpisodeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        sys.stdout.write(json.dumps(res.doc, ensure_ascii=False) + "\n")
    return 0


def cmd_episodes(home, as_json: bool) -> int:
    from .narrator.engine import write_index

    con = db.connect(Paths(home).db)
    try:
        p = write_index(con, Paths(home))
    finally:
        con.close()
    data = json.loads(p.read_text(encoding="utf-8"))
    if as_json:
        sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")
    else:
        for e in data["episodes"]:
            print(f"  ep{e['episode_no']:<4} {e['story_date']}  {e['voice']:<6} {e['validation_status']:<9} {e['title']}")
        if not data["episodes"]:
            print("no episodes yet")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pipestory", description="PipeStory pipeline (M2)")
    p.add_argument("--version", action="version", version=f"pipestory {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="build bronze -> silver -> gold for one story day")
    r.add_argument("--date", required=True, help="YYYY-MM-DD, today or yesterday")
    r.add_argument("--force", action="store_true", help="rebuild even if the day is already built")
    r.add_argument("--no-episode", action="store_true", help="build the data only, no episode")
    _episode_args(r)
    e = sub.add_parser("episode", help="(re)generate only the episode for one story day")
    e.add_argument("--date", required=True)
    e.add_argument("--force", action="store_true", help="regenerate even if an episode for this voice is up to date")
    e.add_argument("--json", action="store_true", help="print the episode JSON to stdout (logs go to stderr)")
    _episode_args(e)
    sub.add_parser("llm-check", help="check that the configured LLM is reachable (sends no episode data)")
    ls = sub.add_parser("episodes", help="list episodes (and refresh episodes/index.json)")
    ls.add_argument("--json", action="store_true")
    rp = sub.add_parser("report", help="write (and open) the HTML report for one story day")
    rp.add_argument("--date", required=True)
    rp.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    o = sub.add_parser("ops", help="print pipeline steps, data-quality checks and row counts for one day")
    o.add_argument("--date", required=True)
    a = p.parse_args(argv)
    home = data_home()
    if a.cmd == "episodes":
        return cmd_episodes(home, a.json)
    if a.cmd == "llm-check":
        from .narrator.providers import LLMSettings, ProviderError, check

        try:
            s = LLMSettings.from_config(Config.load(home).llm)
        except ProviderError as e:
            print(f"llm: {e}")
            return 1
        code, msg = check(s)
        where = "leaves this PC" if s.is_cloud else "local"
        print(f"llm: provider={s.provider} model={s.model} base_url={s.base_url or '-'} ({where}, allow_cloud={str(s.allow_cloud).lower()})")
        print(("ok: " if code == 0 else "problem: ") + msg)
        return code
    d = resolve_date(a.date, home)
    if a.cmd == "run":
        from .run import run

        opts = {"voice": a.voice, "toast": not a.no_toast, "approve_cloud": a.approve_cloud}
        return run(home, d, force=a.force, episode=not a.no_episode, ep_opts=opts)
    if a.cmd == "episode":
        return cmd_episode(home, d, a)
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
