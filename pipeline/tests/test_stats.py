"""0.11 Stats page: the queries (totals, sessions, hours, chapters, apps, sites, baseline,
live days, privacy) and the narrative templates (EN, ID aku/kamu and gue/lo, voices).
Simulated days only; no LLM."""

import io
import json
import os
import shutil
from contextlib import redirect_stdout
from datetime import date, timedelta

import pytest

from pipestory import stats
from pipestory.cli import main
from pipestory.config import Paths
from pipestory.narrator.facts import register_errors
from pipestory.run import run
from pipestory.simulate import PRIVACY_SECRETS, chrome_dir, find_secrets, simulate

D0 = date(2026, 11, 20)
PLAN = [(D0 + timedelta(days=i), "normal-workday") for i in range(4)] + [
    (date(2026, 11, 24), "privacy-trap"),
    (date(2026, 11, 25), "phone-evening-scroll"),
]
BUILT_LAST = date(2026, 11, 25)
LIVE = date(2026, 11, 26)  # simulated, not built: today


def _env(h):
    os.environ["PIPESTORY_HOME"] = str(h)
    os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(h))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    old = {k: os.environ.get(k) for k in ("PIPESTORY_HOME", "PIPESTORY_CHROME_USER_DATA")}
    h = tmp_path_factory.mktemp("stats") / "PipeStory"
    for i, (d, sc) in enumerate(PLAN):
        simulate(h, sc, d, seed=i + 1)
        _env(h)
        assert run(h, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), episode=False) == 0
    simulate(h, "phone-evening-scroll", LIVE, seed=9)
    yield h
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture
def home(built, tmp_path):
    h = tmp_path / "PipeStory"
    shutil.copytree(built, h)
    _env(h)
    return h


# ------------------------------------------------------------------ periods --


def test_periods_and_shift():
    d = date(2026, 11, 26)  # a Thursday
    assert stats.period_bounds("day", d) == (d, d)
    assert stats.period_bounds("week", d) == (date(2026, 11, 23), date(2026, 11, 29))
    assert stats.period_bounds("month", d) == (date(2026, 11, 1), date(2026, 11, 30))
    assert stats.period_bounds("month", date(2026, 12, 5))[1] == date(2026, 12, 31)
    assert stats.shift("week", d, -1) == date(2026, 11, 16)
    assert stats.shift("month", date(2026, 1, 15), -1) == date(2025, 12, 1)
    assert stats.shift("month", date(2026, 12, 15), 1) == date(2027, 1, 1)
    with pytest.raises(ValueError):
        stats.period_bounds("year", d)


def test_sessions_and_focus_rules():
    from datetime import datetime

    t0 = datetime(2026, 11, 26, 2, 0)
    m = lambda a, b: (t0 + timedelta(minutes=a), t0 + timedelta(minutes=b))  # noqa: E731
    seg = lambda app, a, b, dev="win-x": stats.Seg(LIVE, dev, app, "active", *m(a, b), (b - a) * 60, None)  # noqa: E731
    segs = [seg("Code.exe", 0, 20), seg("Code.exe", 20.5, 30), seg("chrome.exe", 30, 32), seg("Code.exe", 32, 40), seg("Code.exe", 45, 50)]
    assert stats.sessions(segs) == {"Code.exe": 3, "chrome.exe": 1}  # back within a minute = same session; after 5 min = new
    assert stats.focus_blocks(segs) == [int(44.5 * 60)]  # one run with gaps < 10 min, >= 25 min
    assert stats.focus_blocks([seg("Code.exe", 0, 20)]) == []


# ------------------------------------------------------------------- queries --


def test_day_numbers_add_up(home):
    f = stats.show(home, "day", BUILT_LAST, today=LIVE, lang="en")
    h, s = f["headline"], f["summary"]
    assert h["screen_sec"] == h["pc_sec"] + h["phone_sec"] and h["phone_sec"] > 3600 and h["pc_sec"] > 3600
    assert h["devices"] == {"pc": 1, "phone": 1}
    assert len(f["bars"]) == 24 and f["bars"][0]["hour"] == 4  # from the day start
    assert sum(b["pc_sec"] + b["phone_sec"] for b in f["bars"]) == h["screen_sec"]
    assert sum(c["sec"] for c in f["chapters"]) == h["screen_sec"]
    assert [c["key"] for c in f["chapters"]] == ["morning", "afternoon", "night"]
    assert f["chapters"][2]["phone_sec"] > f["chapters"][2]["pc_sec"]  # the phone takes the evening
    apps = s["apps"]
    assert apps == sorted(apps, key=lambda a: -a["sec"]) and all(a["sessions"] >= 1 for a in apps)
    assert {a["device"] for a in apps} >= {"pc", "phone"}
    assert sum(c["sec"] for c in s["categories"]) == h["screen_sec"]
    assert s["focus_pct"] + s["scroll_pct"] <= 100
    assert f["peak"]["sec"] == max(b["pc_sec"] + b["phone_sec"] for b in f["bars"])
    assert f["live_days"] == [] and h["first_local"] and h["last_local"]


def test_baseline_needs_three_days_and_compares(home):
    early = stats.show(home, "day", D0 + timedelta(days=1), today=LIVE, lang="en")
    assert early["baseline"]["screen_sec"] is None and early["headline"]["screen_delta_pct"] is None
    late = stats.show(home, "day", BUILT_LAST, today=LIVE, lang="en")
    b = late["baseline"]
    assert b["days"] == 5 and b["screen_sec"] > 0
    assert late["headline"]["screen_delta_pct"] == stats.delta_pct(late["headline"]["screen_sec"], b["screen_sec"])


def test_live_day_is_built_in_memory_only(home):
    db = Paths(home).db
    before = (db.stat().st_size, db.stat().st_mtime_ns)
    f = stats.show(home, "day", LIVE, today=LIVE, lang="en")
    assert f["live_days"] == [LIVE.isoformat()] and f["headline"]["screen_sec"] > 0 and f["headline"]["phone_sec"] > 0
    assert (db.stat().st_size, db.stat().st_mtime_ns) == before  # nothing written to the journal
    w = stats.show(home, "week", LIVE, today=LIVE, lang="en")
    assert w["period"]["from"] == "2026-11-23" and w["period"]["next"] is None
    assert len(w["bars"]) == 7 and w["period"]["days_with_data"] == 4  # Mon..Wed built + today live
    assert sum(x["pc_sec"] + x["phone_sec"] for x in w["bars"]) == w["headline"]["screen_sec"]


def test_privacy_denylists_and_scrubbing(home):
    f = stats.show(home, "day", date(2026, 11, 24), today=LIVE, lang="en")
    text = json.dumps(f)
    assert "keepass" not in text.lower()  # denylisted app and package
    assert not find_secrets({"stats": text}, PRIVACY_SECRETS)
    # an app ignored after the day was built disappears too
    cfg = home / "pipestory.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('denylist_apps = ["KeePass*.exe"', 'denylist_apps = ["slack.exe", "KeePass*.exe"'), encoding="utf-8")
    g = stats.show(home, "day", date(2026, 11, 24), today=LIVE, lang="en")
    assert "Slack" in [a["name"] for a in f["summary"]["apps"]] and "Slack" not in [a["name"] for a in g["summary"]["apps"]]


def test_empty_day_and_month(home):
    f = stats.show(home, "day", date(2026, 10, 3), today=LIVE, lang="en")
    assert f["headline"]["screen_sec"] == 0 and f["summary"]["apps"] == []
    assert f["story"]["paragraph"] == [stats.T("empty.day", "en")]
    m = stats.show(home, "month", date(2026, 10, 3), today=LIVE, lang="id")
    assert m["story"]["paragraph"] == [stats.T("empty.month", "id")] and len(m["bars"]) == 31


def test_app_history(home):
    a = stats.app_history(home, "VS Code", LIVE, today=LIVE)
    assert a["name"] == "VS Code" and len(a["weeks"]) == 8 and a["total_sec"] == sum(w["sec"] for w in a["weeks"])
    assert a["device"] == "pc" and 4 <= a["usual_hour"] <= 18 and a["line"] and "VS Code" in a["line"]
    assert stats.app_history(home, "Nope", LIVE, today=LIVE)["total_sec"] == 0


def test_cli(home):
    out = io.StringIO()
    with redirect_stdout(out):
        assert main(["stats", "show", "--period", "week", "--date", "2026-11-24", "--today", LIVE.isoformat()]) == 0
    doc = json.loads(out.getvalue().strip().splitlines()[-1])
    assert doc["period"]["kind"] == "week" and doc["story"]["paragraph"]


# ---------------------------------------------------------------- narrative --


def _facts(kind="day", **kw):
    base = {
        "period": {"kind": kind, "days_with_data": 1 if kind == "day" else 5},
        "headline": {"screen_delta_pct": 40, "avg_day_sec": 6 * 3600, "first_local": "08:10", "last_local": "23:40"},
        "baseline": {"screen_sec": 5 * 3600, "needs": 3},
        "summary": {"screen_sec": 7 * 3600, "pc_sec": 4 * 3600, "phone_sec": 3 * 3600, "focus_sec": 2 * 3600, "scroll_sec": 3 * 3600,
                    "focus_pct": 29, "scroll_pct": 43,
                    "apps": [{"name": "Instagram", "sec": 2 * 3600, "pct": 29}, {"name": "VS Code", "sec": 5400, "pct": 21}]},
        "peak": {"index": 15, "hour": 19, "top_app": "Instagram"},
        "bars": [{"date": f"2026-11-2{i}", "pc_sec": 3600 * i, "phone_sec": 600, "top_app": "VS Code"} for i in range(3, 8)],
        "chapters": [{"key": "night", "sec": 4 * 3600, "phone_sec": 3 * 3600, "top_apps": ["Instagram"]},
                     {"key": "morning", "sec": 0, "phone_sec": 0, "top_apps": []}],
        "unusual": {"name": "Instagram", "sec": 2 * 3600, "usual_sec": 1800},
        "streak": 4,
    }
    base.update(kw)
    return base


def test_narrative_english_facts():
    out = stats.narrative(_facts(), "en", "coach", None, None)
    text = " ".join(out["paragraph"])
    for want in ("7h on screens", "4h on the PC", "3h on the phone", "40% more", "Instagram took the most time", "7 PM, mostly Instagram",
                 "Instagram stood out", "4 days in a row", "08:10", "23:40"):
        assert want in text, (want, text)
    assert out["paragraph"][0] == stats.T("voice.coach.open_day", "en") and out["paragraph"][-1] == stats.T("voice.coach.close", "en")
    assert out["callouts"] == [{"at": 15, "text": "Peak at 7 PM, mostly Instagram"}]
    assert "Most of it on the phone" in out["chapters"]["night"] and out["chapters"]["morning"] == stats.T("chapter.empty", "en")
    # scrolling outweighs focus here: the sentence says so
    assert "Scrolling (3h, 43%) outweighed focused work" in text


def test_narrative_voices_episode_opening_and_week():
    a = stats.narrative(_facts(), "en", "roast", None, None)["paragraph"]
    b = stats.narrative(_facts(), "en", "noir", None, None)["paragraph"]
    c = stats.narrative(_facts(), "en", "my-own-soul", None, None)["paragraph"]
    assert a[0] != b[0] and c[0] == stats.T("voice.coach.open_day", "en")
    assert stats.narrative(_facts(), "en", "roast", None, "At 10:31 the tab won.")["paragraph"][0] == "At 10:31 the tab won."
    w = stats.narrative(_facts("week", peak=None, chapters=[]), "en", "coach", None, None)
    text = " ".join(w["paragraph"])
    assert "over 5 days with data, 6h a day" in text and "Friday was the heaviest day" in text and "Monday the lightest" in text
    assert w["callouts"] == [{"at": 4, "text": "Busiest: Friday, mostly VS Code"}]
    none = stats.narrative(_facts(baseline={"screen_sec": None, "needs": 3}), "en", "coach", None, None)
    assert stats.T("usual.none", "en", n=3) in none["paragraph"]


@pytest.mark.parametrize("register", ["aku-kamu", "gue-lo"])
@pytest.mark.parametrize("voice", ["roast", "coach", "noir"])
def test_narrative_indonesian_register(register, voice):
    out = stats.narrative(_facts(), "id", voice, register, None)
    text = " ".join(out["paragraph"])
    assert "7 jam di depan layar" in text and "pukul 19.00" in text
    doc = {"paragraph": out["paragraph"], "chapters": out["chapters"], "callouts": [c["text"] for c in out["callouts"]]}
    assert register_errors(doc, {"register": register}) == []
    if register == "gue-lo":
        assert "kamu" not in text.lower() and "aku" not in text.lower()


def test_narrative_empty():
    out = stats.narrative(_facts(summary={**_facts()["summary"], "screen_sec": 0}), "id", "roast", "gue-lo", None)
    assert out == {"paragraph": [stats.T("empty.day", "id")], "callouts": [], "chapters": {}}


# ------------------------------------------------------------- speed (0.11.1) --


def _both(home, fn):
    """The frozen 0.11.0 answer and today's, each from a clean phone-label state."""
    import stats_v0110

    from pipestory.sources import android

    android._labels.clear()
    old = fn(stats_v0110)
    android._labels.clear()
    new = fn(stats)
    return json.loads(json.dumps(old, default=str)), json.loads(json.dumps(new, default=str))


ASKS = [("day", LIVE), ("day", BUILT_LAST), ("day", date(2026, 11, 24)), ("day", D0), ("week", LIVE), ("week", D0),
        ("month", LIVE), ("month", date(2026, 10, 3)), ("week", date(2026, 11, 30))]


def test_same_answers_as_0110(home):
    """Set-based queries, one connection, the cached live day: the JSON is unchanged."""
    for kind, d in ASKS:
        for lang in ("en", "id"):
            old, new = _both(home, lambda m, kind=kind, d=d, lang=lang: m.show(home, kind, d, today=LIVE, lang=lang))
            assert new == old, (kind, d, lang)
    for name in ("VS Code", "Chrome", "Instagram", "YouTube", "Slack", "Nope"):
        for d in (LIVE, BUILT_LAST):
            old, new = _both(home, lambda m, name=name, d=d: m.app_history(home, name, d, today=LIVE))
            assert new == old, (name, d)
    # again with the live day from the cache, and after an app is ignored
    old, new = _both(home, lambda m: m.show(home, "week", LIVE, today=LIVE, lang="en"))
    assert new == old
    cfg = home / "pipestory.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('denylist_apps = ["KeePass*.exe"', 'denylist_apps = ["Code.exe", "KeePass*.exe"'), encoding="utf-8")
    for kind in ("day", "week"):
        old, new = _both(home, lambda m, kind=kind: m.show(home, kind, LIVE, today=LIVE, lang="en"))
        assert new == old and "VS Code" not in [a["name"] for a in new["summary"]["apps"]]


def test_one_live_build_and_one_connection_per_open(home, monkeypatch):
    builds, opens = [], []
    real_live, real_open = stats.live_con, stats._open
    monkeypatch.setattr(stats, "live_con", lambda h, c, days: builds.append(list(days)) or real_live(h, c, days))
    monkeypatch.setattr(stats, "_open", lambda h: opens.append(1) or real_open(h))
    first = stats.show(home, "day", LIVE, today=LIVE, lang="en")
    assert builds == [[LIVE]] and len(opens) == 1  # the journal is opened once per answer, not per query
    stats.show(home, "week", LIVE, today=LIVE, lang="en")
    stats.show(home, "month", LIVE, today=LIVE, lang="en")
    stats.app_history(home, "VS Code", LIVE, today=LIVE)
    assert builds == [[LIVE]] and len(opens) == 4  # today was built once for the whole visit
    assert stats.show(home, "day", LIVE, today=LIVE, lang="en") == first
    # new activity in the spool: rebuilt once, and the new minutes count
    spool = Paths(home).spool / f"{LIVE.isoformat()}.jsonl"
    last = json.loads(spool.read_text(encoding="utf-8").splitlines()[-1])
    from datetime import datetime

    end = datetime.fromisoformat(last["end_utc"].replace("Z", ""))
    extra = last | {"app_key": "Code.exe", "window_title": "x.py - Visual Studio Code", "state": "active",
                    "start_utc": (end + timedelta(minutes=1)).isoformat() + "Z", "end_utc": (end + timedelta(minutes=31)).isoformat() + "Z"}
    with spool.open("a", encoding="utf-8") as f:
        f.write(json.dumps(extra) + "\n")
    more = stats.show(home, "day", LIVE, today=LIVE, lang="en")
    assert builds == [[LIVE], [LIVE]] and more["headline"]["pc_sec"] == first["headline"]["pc_sec"] + 30 * 60
    stats.show(home, "week", LIVE, today=LIVE, lang="en")
    assert len(builds) == 2
    # a setting changed (an ignored app): rebuilt with it
    cfg = home / "pipestory.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('denylist_apps = ["KeePass*.exe"', 'denylist_apps = ["Code.exe", "KeePass*.exe"'), encoding="utf-8")
    g = stats.show(home, "day", LIVE, today=LIVE, lang="en")
    assert len(builds) == 3 and "VS Code" not in [a["name"] for a in g["summary"]["apps"]]
    # a broken cache file is rebuilt, never trusted
    for f in (home / "cache" / "stats-live").glob("*.json"):
        f.write_text("{not json", encoding="utf-8")
    assert stats.show(home, "day", LIVE, today=LIVE, lang="en") == g and len(builds) == 4


def test_insert_rows_matches_executemany():
    import duckdb

    from pipestory import db

    con = duckdb.connect(":memory:")
    for s in db.SCHEMA:
        con.execute(s)
    from datetime import datetime

    rows = [("c1", date(2026, 11, 26), datetime(2026, 11, 26, 3, 4, 5, 123456), datetime(2026, 11, 26, 4), 3, 2, 0.5, True, None, '["a.com"]'),
            ("c2", date(2026, 11, 27), None, None, 1, 1, 1, False, datetime(2026, 11, 27, 1), "kopi ☕ 'quoted'"),
            (None, None, None, None, None, None, None, None, None, None)]
    db.insert_rows(con, "silver_browse_chains", rows)
    a = con.execute("SELECT * FROM silver_browse_chains ORDER BY chain_id NULLS LAST").fetchall()
    con.execute("DELETE FROM silver_browse_chains")
    con.executemany("INSERT INTO silver_browse_chains VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    assert con.execute("SELECT * FROM silver_browse_chains ORDER BY chain_id NULLS LAST").fetchall() == a and len(a) == 3
    db.insert_rows(con, "dim_app", [])  # nothing to insert is fine
    with pytest.raises(ValueError):
        db.insert_rows(con, "dim_app", [(1, 2)])
