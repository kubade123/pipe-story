#!/usr/bin/env python3
"""How long one Stats answer takes when the app spawns the pipeline (Windows CI).

Times `<exe> stats show ...` as fresh processes, like Tauri's cli() does, for one or
more builds of pipestory (e.g. PyInstaller --onefile vs --onedir), on the simulated
journal written by `tools/stats_bench.py build DIR`.

    python tools/ci/spawn_bench.py DIR onefile=dist\\pipestory.exe onedir=dist\\pipestory\\pipestory.exe [--runs 7]

first: the very first spawn of that exe (nothing in the OS file cache, Defender scans it).
cold:  today's Stats cache cleared before each spawn (the first answer of a visit).
warm:  today already cached by an earlier answer (Week / Month / an app after Today).
"""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

TODAY = "2026-11-29"
ASKS = [("version", ["--version"]),
        ("today", ["stats", "show", "--period", "day", "--date", "today", "--today", TODAY]),
        ("week", ["stats", "show", "--period", "week", "--date", "today", "--today", TODAY]),
        ("month", ["stats", "show", "--period", "month", "--date", "today", "--today", TODAY]),
        ("app", ["stats", "app", "--name", "VS Code", "--date", "today", "--today", TODAY])]


def spawn(exe: str, args: list[str], env: dict) -> float:
    t = time.perf_counter()
    r = subprocess.run([exe, *args], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    dt = time.perf_counter() - t
    if r.returncode != 0 or (args[0] != "--version" and not r.stdout.strip().splitlines()[-1].startswith("{")):
        raise SystemExit(f"{exe} {' '.join(args)} failed ({r.returncode}): {r.stderr[-1500:]}")
    return dt


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("dir", type=Path)
    p.add_argument("exes", nargs="+", help="label=path")
    p.add_argument("--runs", type=int, default=7)
    a = p.parse_args()
    home = a.dir / "PipeStory"
    env = os.environ | {"PIPESTORY_HOME": str(home), "PIPESTORY_CHROME_USER_DATA": str(home / "sim-chrome" / "User Data")}
    cache = home / "cache" / "stats-live"
    exes = [x.split("=", 1) for x in a.exes]
    ms = lambda xs: f"{1000 * statistics.median(xs):6.0f} ms (min {1000 * min(xs):.0f})"  # noqa: E731
    rows: dict[str, dict[str, str]] = {}
    for label, exe in exes:
        r = rows[label] = {}
        shutil.rmtree(cache, ignore_errors=True)
        r["first spawn (today, cold)"] = f"{1000 * spawn(exe, ASKS[1][1], env):6.0f} ms"
        r["--version"] = ms([spawn(exe, ["--version"], env) for _ in range(a.runs)])
        xs = []
        for _ in range(a.runs):
            shutil.rmtree(cache, ignore_errors=True)
            xs.append(spawn(exe, ASKS[1][1], env))
        r["today (cold)"] = ms(xs)
        for name, args in ASKS[1:]:
            spawn(exe, ASKS[1][1], env)
            r[f"{name} (warm)"] = ms([spawn(exe, args, env) for _ in range(a.runs)])
    keys = list(next(iter(rows.values())))
    print(f"| median of {a.runs} spawns | " + " | ".join(lb for lb, _ in exes) + " |")
    print("|---|" + "---|" * len(exes))
    for k in keys:
        print(f"| {k} | " + " | ".join(rows[lb][k] for lb, _ in exes) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
