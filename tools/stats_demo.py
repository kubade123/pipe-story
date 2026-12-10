#!/usr/bin/env python3
"""Demo answers of `pipestory stats` for the browser preview and the web UI e2e
(app/public/demo/stats/), made from SIMULATED days only (pipestory simulate + extra
simulated phone sessions); never from a real data folder.

The demo week of the app is 2026-11-23..29 with "today" = 2026-11-29: the days before are
built like a morning run, today is left unbuilt (the Stats page builds it live), and the
demo episodes (app/public/demo/<date>.json) are copied in so a day links to its episode.

    cd pipeline && python ../tools/stats_demo.py            # rewrite app/public/demo/stats
"""

from __future__ import annotations

import json
import os
import random
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

from pipestory import stats  # noqa: E402
from pipestory.config import Paths  # noqa: E402
from pipestory.run import run  # noqa: E402
from pipestory.simulate import PHONE_DEVICE, chrome_dir, simulate  # noqa: E402
from pipestory.sources.android import write_events  # noqa: E402

TODAY = date(2026, 11, 29)
FIRST = date(2026, 11, 2)
OUT = ROOT / "app" / "public" / "demo" / "stats"
SCENARIOS = ["normal-workday", "normal-workday", "meeting-heavy", "rabbit-hole-morning", "normal-workday", "quiet-day", "fragmented",
             "shipping-day", "normal-workday", "late-night", "phone-evening-scroll"]
PHONE_APPS = [("com.whatsapp", "WhatsApp"), ("com.instagram.android", "Instagram"), ("com.google.android.youtube", "YouTube"),
              ("com.zhiliaoapp.musically", "TikTok"), ("com.spotify.music", "Spotify"), ("com.google.android.gm", "Gmail")]
OFFSET = timedelta(hours=7)  # the simulated zone is +07:00


def phone_day(home: Path, d: date, rng: random.Random, heavy: bool) -> None:
    """A few simulated phone sessions around the PC day (morning, lunch, evening)."""
    out = []
    for hm, n in (("07:10", 2), ("12:15", 3), ("19:30", 6 if heavy else 3), ("22:40", 3 if heavy else 1)):
        t = datetime.combine(d, datetime.strptime(hm, "%H:%M").time()) + timedelta(minutes=rng.randint(0, 25))
        for _ in range(n):
            pkg, label = rng.choice(PHONE_APPS[:4] if hm >= "19" else PHONE_APPS)
            e = t + timedelta(minutes=rng.randint(3, 22 if heavy else 12))
            out.append((t - OFFSET, e - OFFSET, pkg, label))
            t = e + timedelta(minutes=rng.randint(1, 9))
    write_events(home, PHONE_DEVICE, out, batch_id=f"demo-{d.isoformat()}")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="stats-demo-"))
    home = tmp / "PipeStory"
    os.environ["PIPESTORY_HOME"] = str(home)
    os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(home))
    rng = random.Random(48)
    d = FIRST
    i = 0
    while d <= TODAY:
        sc = "phone-evening-scroll" if d == TODAY else SCENARIOS[i % len(SCENARIOS)]
        simulate(home, sc, d, seed=i + 1)
        if sc != "phone-evening-scroll":
            phone_day(home, d, rng, heavy=d.weekday() >= 5)
        if d < TODAY:
            run(home, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}, episode=False)
        d += timedelta(days=1)
        i += 1
    eps = Paths(home).episodes
    eps.mkdir(parents=True, exist_ok=True)
    for p in (ROOT / "app" / "public" / "demo").glob("2026-11-*.json"):
        shutil.copy(p, eps / p.name)
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    wanted = [("day", TODAY), ("day", date(2026, 11, 28)), ("day", date(2026, 11, 27)), ("week", TODAY), ("month", TODAY),
              ("day", date(2026, 10, 1)), ("week", date(2026, 10, 1)), ("month", date(2026, 10, 1))]
    apps: set[str] = set()
    for lang in ("en", "id"):
        (home / "pipestory.toml").write_text((home / "pipestory.toml").read_text(encoding="utf-8").split("\n[language]")[0]
                                             + f'\n[language]\napp = "{lang}"\n', encoding="utf-8")
        for kind, dd in wanted:
            doc = stats.show(home, kind, dd, today=TODAY, lang=lang)
            name = f"{kind}.{dd.isoformat()}.{lang}.json" if dd.month == 11 else f"empty.{kind}.{lang}.json"
            (OUT / name).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
            if dd.month == 11:
                apps |= {a["name"] for a in doc["summary"]["apps"][:8]}
        for a in sorted(apps):
            doc = stats.app_history(home, a, TODAY, today=TODAY)
            slug = "".join(c if c.isalnum() else "-" for c in a.lower())
            (OUT / f"app.{slug}.{lang}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"wrote {len(list(OUT.glob('*.json')))} files to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
