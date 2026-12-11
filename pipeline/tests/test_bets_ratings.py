"""Predictions as bets (checked from data, never guessed) and the story rating with its narrator hint."""

import json
from datetime import date

import pytest

from pipestory import bets, ratings
from pipestory.config import Paths


def m(screen_min=300, first="09:00", apps=None):
    return {"totals": {"screen_sec": screen_min * 60}, "first_activity_local": first,
            "top_apps": [{"app_key": k, "display_name": k, "active_sec": s * 60, "passive_sec": 0} for k, s in (apps or {}).items()]}


# ------------------------------------------------------------ checking --


@pytest.mark.parametrize("kind,before,after,want", [
    ("screen_less", m(300), m(240), "hit"),
    ("screen_less", m(300), m(290), "miss"),      # under the 10% / 5 min noise floor
    ("screen_less", m(300), m(330), "miss"),
    ("screen_more", m(300), m(360), "hit"),
    ("start_earlier", m(first="09:30"), m(first="08:45"), "hit"),
    ("start_earlier", m(first="09:30"), m(first="09:25"), "miss"),
    ("start_later", m(first="09:00"), m(first="10:15"), "hit"),
    ("start_earlier", m(first=None), m(first="08:00"), "unknown"),
])
def test_check_verdicts(kind, before, after, want):
    assert bets.check({"kind": kind}, before, after) == want


def test_check_app_bets():
    before, after = m(apps={"YouTube": 60}), m(apps={"YouTube": 20})
    assert bets.check({"kind": "app_less", "app": "YouTube"}, before, after) == "hit"
    assert bets.check({"kind": "app_more", "app": "YouTube"}, before, after) == "miss"
    # gone from the next day's top apps = (almost) none
    assert bets.check({"kind": "app_less", "app": "YouTube"}, before, m(apps={"Code": 200})) == "hit"
    # an app that was not on the episode day cannot be compared, and a made-up one is not a bet
    assert bets.check({"kind": "app_less", "app": "YouTube"}, m(apps={"Code": 200}), after) == "unknown"
    assert bets.check({"kind": "app_less", "app": "Nope"}, before, after) == "unknown"


def test_unknown_when_nothing_to_settle():
    assert bets.check(None, m(), m()) == "unknown"                      # a vibe, not a claim
    assert bets.check({"kind": "teleport"}, m(), m()) == "unknown"
    assert bets.check({"kind": "screen_less"}, m(), None) == "unknown"
    assert bets.check({"kind": "screen_less"}, m(), m(screen_min=3)) == "unknown"   # a day with no data is not a win


def test_valid_bet_guards_the_models_claim():
    day = {"first_activity": "09:00", "top_apps": [{"name": "YouTube"}]}
    assert bets.valid_bet({"kind": "screen_more", "app": "x"}, day) == {"kind": "screen_more"}
    assert bets.valid_bet({"kind": "app_less", "app": "youtube"}, day) == {"kind": "app_less", "app": "YouTube"}
    assert bets.valid_bet({"kind": "app_less", "app": "Slack"}, day) is None
    assert bets.valid_bet({"kind": "start_later"}, {}) is None
    assert bets.valid_bet("screen_less", day) is None


@pytest.mark.parametrize("side,verdict,want", [
    ("agree", "hit", True), ("disagree", "miss", True), ("agree", "miss", False), ("disagree", "hit", False),
    ("agree", "unknown", None), (None, "hit", None),
])
def test_you_right(side, verdict, want):
    assert bets.you_right(side, verdict) is want


# ------------------------------------------------- yesterday and score --


def _episode(home, day, bet, prediction="p"):
    p = Paths(home).episodes
    p.mkdir(parents=True, exist_ok=True)
    nt = {"heading": "h", "body": "b", "prediction": prediction} | ({"bet": bet} if bet else {})
    (p / f"{day}.json").write_text(json.dumps({"next_time": nt, "language": "id"}), encoding="utf-8")


def test_yesterday_and_score(tmp_path, monkeypatch):
    data = {"2026-11-26": m(300), "2026-11-27": m(200), "2026-11-28": m(400), "2026-11-29": m(500)}
    monkeypatch.setattr(bets, "_metrics", lambda home, days, con=None: {k: v for k, v in data.items() if k in days})
    _episode(tmp_path, "2026-11-26", {"kind": "screen_less"})   # 300 -> 200: hit
    _episode(tmp_path, "2026-11-27", {"kind": "screen_less"})   # 200 -> 400: miss
    _episode(tmp_path, "2026-11-28", None, "just a vibe")       # no bet: unknown
    bets.set_side(tmp_path, "2026-11-26", "agree")
    bets.set_side(tmp_path, "2026-11-27", "agree")

    y = bets.yesterday(tmp_path, date(2026, 11, 27))
    assert (y["verdict"], y["side"], y["you_right"]) == ("hit", "agree", True)
    assert bets.yesterday(tmp_path, date(2026, 11, 28))["verdict"] == "miss"
    assert bets.yesterday(tmp_path, date(2026, 11, 29))["verdict"] == "unknown"
    assert bets.yesterday(tmp_path, date(2026, 11, 26)) is None   # no episode the day before

    s = bets.score(tmp_path, date(2026, 11, 30), days=10)
    assert s["narrator"] == {"hit": 1, "of": 2}
    assert s["you"] == {"right": 1, "of": 2}
    assert s["unknown"] == 1


def test_a_day_not_built_yet_is_pending_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(bets, "_metrics", lambda home, days, con=None: {"2026-11-26": m(300)})
    _episode(tmp_path, "2026-11-26", {"kind": "screen_less"})
    assert bets.yesterday(tmp_path, date(2026, 11, 27)) is None
    assert bets.score(tmp_path, date(2026, 11, 27), days=5)["narrator"] == {"hit": 0, "of": 0}


def test_side_can_be_taken_back_and_rejects_junk(tmp_path):
    assert bets.set_side(tmp_path, "2026-11-26", "disagree")["side"] == "disagree"
    assert bets.set_side(tmp_path, "2026-11-26", "none")["side"] is None
    assert bets._sides(tmp_path) == {}
    with pytest.raises(ValueError):
        bets.set_side(tmp_path, "yesterday", "agree")
    with pytest.raises(ValueError):
        bets.set_side(tmp_path, "2026-11-26", "maybe")


# ------------------------------------------------------------- ratings --


def test_rating_storage_roundtrip(tmp_path):
    r = ratings.set_rating(tmp_path, "2026-11-26", "no", ["too_long", "bogus", "too_long", "wrong_fact"])
    assert r["rating"] == "no" and r["reasons"] == ["too_long", "wrong_fact"]
    assert ratings.set_rating(tmp_path, "2026-11-27", "yes", ["too_long"])["reasons"] == []   # reasons are for so-so / no
    assert set(ratings.load(tmp_path)) == {"2026-11-26", "2026-11-27"}
    ratings.set_rating(tmp_path, "2026-11-26", "none")
    assert set(ratings.load(tmp_path)) == {"2026-11-27"}
    with pytest.raises(ValueError):
        ratings.set_rating(tmp_path, "2026-11-26", "great")


def test_rating_survives_a_broken_file(tmp_path):
    ratings.path(tmp_path).write_text("{nope", encoding="utf-8")
    assert ratings.load(tmp_path) == {}


def test_summary(tmp_path):
    ratings.set_rating(tmp_path, "2026-11-25", "yes")
    ratings.set_rating(tmp_path, "2026-11-26", "so", ["too_long"])
    ratings.set_rating(tmp_path, "2026-11-27", "no", ["too_long", "not_funny"])
    ratings.set_rating(tmp_path, "2026-09-01", "no", ["other"])   # outside the window
    s = ratings.summary(tmp_path, date(2026, 11, 28))
    assert (s["total"], s["yes"], s["so"], s["no"]) == (3, 1, 1, 1)
    assert s["reasons"][0] == {"reason": "too_long", "n": 2}


def test_narrator_hint_is_small_and_needs_a_repeat(tmp_path):
    ratings.set_rating(tmp_path, "2026-11-25", "so", ["too_long", "other"])
    assert ratings.hint(tmp_path, date(2026, 11, 28)) is None                     # once is not a pattern
    ratings.set_rating(tmp_path, "2026-11-26", "no", ["too_long", "wrong_fact"])
    h = ratings.hint(tmp_path, date(2026, 11, 28))
    assert h == {"days": 7, "rated": 2, "yes": 0, "so": 1, "no": 1, "repeated": {"too_long": 2}}
    # the hint never carries free text, only codes and counts
    assert set(json.dumps(h)) <= set('{}[]":, _0123456789abcdefghijklmnopqrstuvwxyz')
    assert ratings.hint(tmp_path, date(2026, 11, 26)) is None                     # only days before the episode's own
    assert ratings.hint(tmp_path, date(2026, 12, 20)) is None                     # older than a week


def test_tidy_keeps_only_settleable_bets(tmp_path):
    from pipestory.narrator import engine

    out = engine.tidy({"cast": [], "acts": [], "next_time": {"heading": "h", "body": "b", "prediction": "p", "bet": {"kind": "app_less", "app": "Nope"}}},
                        {"cast": [], "beats": [], "day": {"top_apps": []}})
    assert "bet" not in out["next_time"]   # a claim the checker cannot settle is dropped, the prediction stays
    ok = engine.tidy({"cast": [], "acts": [], "next_time": {"heading": "h", "body": "b", "prediction": "p", "bet": {"kind": "screen_less"}}},
                     {"cast": [], "beats": [], "day": {}})
    assert ok["next_time"]["bet"] == {"kind": "screen_less"}


# --------------------------------------------------- the phone's taps --


def test_phone_events_latest_wins_and_junk_is_dropped(tmp_path):
    from pipestory import feedback

    box = feedback.inbox(tmp_path)
    box.mkdir()

    def put(name, ev):
        (box / f"{name}.json").write_text(json.dumps(ev) if not isinstance(ev, str) else ev, encoding="utf-8")

    put("a", {"kind": "rating", "date": "2026-11-26", "rating": "no", "reasons": ["too_long", "x"], "updated_ms": 100})
    put("b", {"kind": "side", "date": "2026-11-26", "side": "agree", "updated_ms": 100})
    put("c", {"kind": "rating", "date": "2026-11-26", "rating": "yes", "updated_ms": 50})     # older than the stored one
    put("d", "{not json")
    put("e", {"kind": "side", "date": "nope", "side": "agree", "updated_ms": 1})
    put("f", {"kind": "boom", "date": "2026-11-26", "updated_ms": 1})
    assert feedback.apply_inbox(tmp_path) == 3
    assert list(box.glob("*.json")) == []                       # everything is consumed, valid or not
    assert ratings.load(tmp_path)["2026-11-26"]["rating"] == "no"
    assert ratings.load(tmp_path)["2026-11-26"]["reasons"] == ["too_long"]
    assert bets._sides(tmp_path) == {"2026-11-26": "agree"}
    # the owner changes it on the PC later: an old phone tap, applied late, does not undo it
    bets.set_side(tmp_path, "2026-11-26", "disagree")
    bets.set_side(tmp_path, "2026-11-26", "agree", ms=100)
    assert bets._sides(tmp_path) == {"2026-11-26": "disagree"}
    # the same event twice changes nothing more (idempotent)
    put("g", {"kind": "side", "date": "2026-11-27", "side": "agree", "updated_ms": 2**40})
    feedback.apply_inbox(tmp_path)
    put("g", {"kind": "side", "date": "2026-11-27", "side": "agree", "updated_ms": 2**40})
    feedback.apply_inbox(tmp_path)
    assert bets._sides(tmp_path)["2026-11-27"] == "agree"


def test_export_view_for_the_phone(tmp_path, monkeypatch):
    data = {"2026-11-26": m(300), "2026-11-27": m(200)}
    monkeypatch.setattr(bets, "_metrics", lambda home, days, con=None: {k: v for k, v in data.items() if k in days})
    _episode(tmp_path, "2026-11-26", {"kind": "screen_less"})
    _episode(tmp_path, "2026-11-27", None)
    bets.export_view(tmp_path)
    v = json.loads((tmp_path / "bets_view.json").read_text(encoding="utf-8"))
    assert v["days"]["2026-11-26"] == {"yesterday": None, "checkable": True}
    assert v["days"]["2026-11-27"]["yesterday"]["verdict"] == "hit"
    assert v["days"]["2026-11-27"]["checkable"] is False
    assert "sides" not in json.dumps(v)                          # sides and ratings travel separately
