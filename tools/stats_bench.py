#!/usr/bin/env python3
"""Stats page timings on a simulated journal (never a real data folder).

`build DIR` writes ~90 simulated days (desktop spool + Chrome history + phone sessions)
into DIR/PipeStory and builds every day but the last one like a morning run; the last
day stays unbuilt (today: the Stats page builds it live in memory), as in the app.

`time DIR` times what the app does when the Stats page opens, end to end
(`pipestory stats show|app` as a fresh process, like Tauri's cli() spawn) and step by
step inside one process (imports, config, the live day, the journal queries, the rest).

    cd pipeline && python ../tools/stats_bench.py build /tmp/bench
    cd pipeline && python ../tools/stats_bench.py time /tmp/bench [--runs 5]
    STATS_BENCH_PIPELINE=/tmp/old/pipeline python tools/stats_bench.py time /tmp/bench   # an older version
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = Path(os.environ.get("STATS_BENCH_PIPELINE") or ROOT / "pipeline")  # another checkout's pipeline/ (before vs after)
sys.path.insert(0, str(PIPELINE))

DAYS = 90
TODAY = date(2026, 11, 29)
PHONE_APPS = [("com.whatsapp", "WhatsApp"), ("com.instagram.android", "Instagram"), ("com.google.android.youtube", "YouTube"),
              ("com.zhiliaoapp.musically", "TikTok"), ("com.spotify.music", "Spotify"), ("com.google.android.gm", "Gmail"),
              ("com.android.chrome", "Chrome"), ("com.google.android.apps.maps", "Maps")]
OFFSET = timedelta(hours=7)  # the simulated zone is +07:00


def _env(home: Path) -> None:
    from pipestory.simulate import chrome_dir  # noqa: PLC0415

    os.environ["PIPESTORY_HOME"] = str(home)
    os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(home))


def phone_day(home: Path, d: date, rng: random.Random) -> None:
    """A phone day: many short pickups from morning to late night (~3 h, ~80 sessions)."""
    from pipestory.simulate import PHONE_DEVICE  # noqa: PLC0415
    from pipestory.sources.android import write_events  # noqa: PLC0415

    out = []
    t = datetime.combine(d, datetime.strptime("06:40", "%H:%M").time())
    end = datetime.combine(d, datetime.strptime("23:50", "%H:%M").time())
    while t < end:
        pkg, label = rng.choice(PHONE_APPS)
        e = t + timedelta(seconds=rng.choice((15, 30, 60, 120, 240, 480, 900)))
        out.append((t - OFFSET, e - OFFSET, pkg, label))
        t = e + timedelta(minutes=rng.choice((1, 3, 6, 10, 20, 35)))
    write_events(home, PHONE_DEVICE, out, batch_id=f"bench-{d.isoformat()}")


DESK = [("Code.exe", "{f} - {p} - Visual Studio Code", 30), ("chrome.exe", None, 22), ("slack.exe", "general - Acme - Slack", 9),
        ("WindowsTerminal.exe", "pwsh", 8), ("OUTLOOK.EXE", "Inbox - Outlook", 6), ("ms-teams.exe", "Standup - Microsoft Teams", 4),
        ("explorer.exe", "Downloads", 3), ("WINWORD.EXE", "Design notes.docx - Word", 3), ("EXCEL.EXE", "costs.xlsx - Excel", 3),
        ("Spotify.exe", "Spotify Premium", 2), ("dbeaver.exe", "DBeaver 24", 4), ("Notion.exe", "Roadmap - Notion", 2),
        ("Discord.exe", "#general - Discord", 2), ("Postman.exe", "Postman", 2)]


def bench_day(day) -> dict:
    """A dense desktop day like a real collector writes it: a window switch every 20 s to
    6 min across ~14 apps from about 08:30 to 18:30 plus an evening, Chrome on many sites."""
    from pipestory import simulate as sim  # noqa: PLC0415

    r = day.rng
    weights = [w for _, _, w in DESK]
    sites = sim.WORK_SITES + sim.FUN_SITES
    for start, end in (("08:20", "12:05"), ("13:00", "18:30"), ("20:30", "22:45") if r.random() < 0.6 else ("21:00", "21:30")):
        day.at(start)
        stop = day.t.replace(hour=int(end[:2]), minute=int(end[3:]))
        while day.t < stop:
            app, title, _ = r.choices(DESK, weights)[0]
            mins = r.choice((0.25, 0.4, 0.7, 1, 1.5, 2, 3, 5, 8))
            if app == "chrome.exe":
                day.browse(r.sample(sites, 4), mins, every=max(0.2, mins / 4))
            else:
                day.seg(app, (title or "").format(f=r.choice(sim.FILES), p=r.choice(sim.PROJECTS)), mins)
            if r.random() < 0.04:
                day.away(r.choice((3, 8, 15)), "locked" if r.random() < 0.7 else "idle")
    return {}


def build(base: Path) -> None:
    from pipestory import simulate as sim  # noqa: PLC0415
    from pipestory.run import run  # noqa: PLC0415
    from pipestory.simulate import chrome_dir, simulate  # noqa: PLC0415

    sim.SCENARIOS["bench-day"] = bench_day
    history: list = []

    home = base / "PipeStory"
    _env(home)
    rng = random.Random(90)
    first = TODAY - timedelta(days=DAYS - 1)
    t0 = time.perf_counter()
    for i in range(DAYS):
        d = first + timedelta(days=i)
        rec: list = []
        orig = sim.write_history
        sim.write_history = lambda path, visits, rec=rec: rec.append(path) or history.extend(visits) or orig(path, history)
        try:
            simulate(home, "bench-day", d, seed=i + 1, phone=False)
        finally:
            sim.write_history = orig
        phone_day(home, d, rng)
        if d < TODAY:
            run(home, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}, episode=False)
        print(f"\r{d} ({time.perf_counter() - t0:.0f} s)", end="", flush=True)
    print()
    import duckdb  # noqa: PLC0415

    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    for tbl in ("silver_activity_timeline", "silver_tab_attribution", "bronze_chrome_visits", "fct_app_usage_daily", "gold_daily_metrics"):
        print(tbl, con.execute(f"SELECT count(*) FROM {tbl}").fetchone()[0])
    print(con.execute("SELECT device_id LIKE 'android-%' AS phone, count(*) / count(DISTINCT story_date) AS rows_per_day, "
                      "round(sum(duration_sec) FILTER (WHERE state IN ('active', 'passive')) / count(DISTINCT story_date) / 3600, 1) "
                      "AS hours_per_day FROM silver_activity_timeline GROUP BY 1").fetchall())
    con.close()


CASES = [("today", ["stats", "show", "--period", "day", "--date", "today"]),
         ("week", ["stats", "show", "--period", "week", "--date", "today"]),
         ("month", ["stats", "show", "--period", "month", "--date", "today"]),
         ("yesterday", ["stats", "show", "--period", "day", "--date", "yesterday"]),
         ("app drill-down", ["stats", "app", "--name", "VS Code", "--date", "today"])]


def _ms(xs: list[float]) -> str:
    return f"{1000 * statistics.median(xs):7.0f} ms  (min {1000 * min(xs):.0f})"


def timings(base: Path, runs: int) -> None:
    home = base / "PipeStory"
    _env(home)
    today = ["--today", TODAY.isoformat()]
    env = os.environ | {"PYTHONPATH": str(PIPELINE)}
    print(f"pipeline: {PIPELINE}")
    print(f"median of {runs} runs, simulated {DAYS} days, today = {TODAY} (unbuilt, built live)\n")
    print("end to end: a fresh `python -m pipestory ...` process, as the app spawns it")
    py = [sys.executable, "-m", "pipestory"]
    xs = []
    for _ in range(runs):
        t = time.perf_counter()
        subprocess.run([*py, "--version"], env=env, capture_output=True, check=False)
        xs.append(time.perf_counter() - t)
    print(f"  {'process start (--version)':<28}{_ms(xs)}")
    cache = home / "cache" / "stats-live"
    for name, args in CASES:
        for label, cold in (("cold", True), ("warm", False)):
            xs = []
            subprocess.run([*py, *args, *today], env=env, capture_output=True, check=False)
            for _ in range(runs):
                if cold:
                    shutil.rmtree(cache, ignore_errors=True)
                t = time.perf_counter()
                r = subprocess.run([*py, *args, *today], env=env, capture_output=True, text=True, check=False)
                xs.append(time.perf_counter() - t)
                assert r.returncode == 0 and r.stdout.strip().startswith("{"), r.stderr[-2000:]
            print(f"  {name + ' (' + label + ')':<28}{_ms(xs)}")
    print("  (cold: no cached build of today; warm: today built by an earlier answer, inputs unchanged)")
    print("\nin one process, step by step")
    xs = []
    for _ in range(runs):
        r = subprocess.run([sys.executable, "-X", "importtime", "-c", "import pipestory.cli, pipestory.stats, duckdb"], env=env,
                           capture_output=True, text=True, check=False)
        tot = [ln for ln in r.stderr.splitlines() if ln.rstrip().endswith("| pipestory.cli") or ln.rstrip().endswith("| duckdb")
               or ln.rstrip().endswith("| pipestory.stats")]
        xs.append(sum(int(ln.split("|")[1]) for ln in tot) / 1e6)
    print(f"  {'imports (cli, stats, duckdb)':<28}{_ms(xs)}")
    from pipestory import stats  # noqa: PLC0415
    from pipestory.config import Config  # noqa: PLC0415

    def step(label, fn, before=None):
        ys = []
        for _ in range(runs):
            if before:
                before()
            t = time.perf_counter()
            fn()
            ys.append(time.perf_counter() - t)
        print(f"  {label:<28}{_ms(ys)}")

    step("Config.load", lambda: Config.load(home))
    cfg = Config.load(home)
    step("open the journal", lambda: stats._open(home)[0].close())  # noqa: SLF001
    step("build today in memory", lambda: stats.live_con(home, cfg, [TODAY]).close())
    if hasattr(stats, "live_rows"):
        stats.live_rows(home, cfg, [TODAY])
        step("today from the cache", lambda: stats.live_rows(home, cfg, [TODAY]))
    for name, args in CASES:
        if args[1] == "app":
            fn = lambda: stats.app_history(home, "VS Code", TODAY, today=TODAY)  # noqa: E731
        else:
            kind = args[3]
            dd = TODAY - timedelta(days=1) if name == "yesterday" else TODAY
            fn = lambda kind=kind, dd=dd: stats.show(home, kind, dd, today=TODAY)  # noqa: E731
        fn()
        step(f"{name} (warm)", fn)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["build", "time", "dump"])
    p.add_argument("dir", type=Path)
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--out", type=Path, help="dump: write every answer as JSON here")
    a = p.parse_args()
    if a.action == "build":
        build(a.dir)
    elif a.action == "time":
        timings(a.dir, a.runs)
    else:
        from pipestory import stats  # noqa: PLC0415

        home = a.dir / "PipeStory"
        _env(home)
        out = {}
        for kind in ("day", "week", "month"):
            for dd in (TODAY, TODAY - timedelta(days=1), TODAY - timedelta(days=9), TODAY - timedelta(days=40)):
                out[f"{kind}.{dd}"] = stats.show(home, kind, dd, today=TODAY)
        for nm in ("VS Code", "Chrome", "WhatsApp", "Slack", "Instagram"):
            out[f"app.{nm}"] = stats.app_history(home, nm, TODAY, today=TODAY)
        a.out.write_text(json.dumps(out, indent=1, sort_keys=True, default=str), encoding="utf-8")
        print(f"wrote {len(out)} answers to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
