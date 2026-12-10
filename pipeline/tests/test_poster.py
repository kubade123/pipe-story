"""Poster episode (0.25): the genre rules, taglines, older episodes, the pipeline output."""

import base64
import json
from datetime import date

import pytest

from pipestory import poster
from pipestory.narrator import facts

from test_narrator import D, quiet, run


def day(**kw):
    base = {"screen_min": 400, "phone_min": 0, "late_min": 0, "switches": 50, "rabbit_holes": 0, "learning_min": 10, "learning_pct": 5, "longest_focus_min": 30, "beats": ["setup", "interlude"]}
    return base | kw


@pytest.mark.parametrize(
    "facts_,genre,rule",
    [
        (day(screen_min=20), "slice_of_life", "quiet_day"),
        (day(screen_min=20, late_min=90), "slice_of_life", "quiet_day"),  # quiet beats late
        (day(late_min=75), "horror", "late_night"),
        (day(late_min=75, beats=["spiral", "breakthrough"]), "horror", "late_night"),  # late night beats action
        (day(beats=["setup", "spiral", "breakthrough"]), "action", "breakthrough_after_struggle"),
        (day(beats=["setup", "turn", "breakthrough"]), "action", "breakthrough_after_struggle"),
        (day(beats=["breakthrough", "interlude"], screen_min=150), "slice_of_life", "ordinary_day"),  # no struggle before it: not action
        (day(learning_pct=50), "documentary", "lots_of_learning"),
        (day(learning_min=120, learning_pct=10), "documentary", "lots_of_learning"),
        (day(switches=260), "comedy", "spirals_and_switching"),
        (day(beats=["spiral", "interlude", "spiral"]), "comedy", "spirals_and_switching"),
        (day(rabbit_holes=3), "mystery", "rabbit_holes"),
        (day(beats=["setup", "spiral"]), "thriller", "struggle_unresolved"),
        (day(beats=["turn"]), "thriller", "struggle_unresolved"),
        (day(longest_focus_min=120, screen_min=300), "drama", "long_focus"),
        (day(screen_min=300), "drama", "long_focus"),
        (day(screen_min=150, beats=["setup"]), "slice_of_life", "ordinary_day"),
        ({}, "slice_of_life", "quiet_day"),
    ],
)
def test_genre_rules(facts_, genre, rule):
    assert poster.pick_genre(facts_) == (genre, rule)


def test_every_genre_has_taglines_in_both_languages_without_numbers():
    assert set(poster.GENRES) == {"thriller", "comedy", "drama", "action", "mystery", "horror", "slice_of_life", "documentary"}
    for lang in ("en", "id"):
        for g in poster.GENRES:
            lines = poster.TAGLINES[lang][g]
            assert len(lines) >= 3
            for ln in lines:
                assert 8 <= len(ln) <= 90 and not any(c.isdigit() for c in ln), ln


def test_template_tagline_is_stable_and_varies_by_day():
    a = poster.template_tagline("comedy", "en", "2026-11-27")
    assert a == poster.template_tagline("comedy", "en", date(2026, 11, 27))
    assert len({poster.template_tagline("comedy", "en", f"2026-11-{n:02d}") for n in range(1, 29)}) > 1
    assert poster.template_tagline("comedy", "xx", "2026-11-27") in poster.TAGLINES["en"]["comedy"]


def test_make_uses_narrator_tagline_else_template():
    p = poster.make(day(late_min=90), "en", "2026-11-27", "  Dark screens, brighter ideas  ")
    assert p == {"genre": "horror", "rule": "late_night", "tagline": "Dark screens, brighter ideas", "tagline_source": "narrator"}
    assert poster.make(day(late_min=90), "id", "2026-11-27")["tagline_source"] == "template"


def test_tagline_is_fact_checked_like_the_rest(home): 
    run(home, D, **quiet)
    ep = json.loads((home / "episodes" / "2026-11-27.json").read_text(encoding="utf-8"))
    assert ep["poster"]["genre"] in poster.GENRES and ep["poster"]["tagline"]
    # a number nobody gave the narrator is rejected in the tagline, like anywhere else
    bad = {k: v for k, v in ep.items() if k in ("dek", "hook", "title")} | {"tagline": "Forty-two tabs and 17 hours of regret"}
    assert any("tagline" in e for e in facts.check_text("tagline", bad["tagline"], facts.allowed_facts({"day": {}})))


def test_pipeline_stores_genre_in_json_gold_and_index(home): 
    import duckdb

    run(home, D, **quiet)
    ep = json.loads((home / "episodes" / "2026-11-27.json").read_text(encoding="utf-8"))
    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    try:
        assert con.execute("SELECT genre FROM gold_episodes").fetchone()[0] == ep["poster"]["genre"]
    finally:
        con.close()
    idx = json.loads((home / "episodes" / "index.json").read_text(encoding="utf-8"))
    assert idx["episodes"][0]["poster"]["genre"] == ep["poster"]["genre"]


def test_older_episode_gets_a_genre_on_open(home): 
    run(home, D, **quiet)
    f = home / "episodes" / "2026-11-27.json"
    ep = json.loads(f.read_text(encoding="utf-8"))
    want = ep.pop("poster")
    f.write_text(json.dumps(ep), encoding="utf-8")
    import duckdb

    con = duckdb.connect(str(home / "pipestory.duckdb"))
    con.execute("UPDATE gold_episodes SET genre = NULL, episode_json = ?", [json.dumps(ep)])
    con.close()
    r = poster.ensure(home, "2026-11-27")
    assert r["ok"] and r["created"] and r["poster"]["genre"] == want["genre"] and r["poster"]["tagline_source"] == "template"
    assert json.loads(f.read_text(encoding="utf-8"))["poster"]["genre"] == want["genre"]
    assert poster.ensure(home, "2026-11-27")["created"] is False
    assert poster.ensure(home, "2020-01-01")["ok"] is False


def test_save_png_goes_to_exports_and_refuses_other_bytes(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    r = poster.save_png(tmp_path, "2026-11-27", "data:image/png;base64," + base64.b64encode(png).decode())
    assert r["ok"] and (tmp_path / "exports" / "posters" / "poster-2026-11-27.png").read_bytes() == png
    assert poster.save_png(tmp_path, "2026-11-27", base64.b64encode(b"<html>").decode())["ok"] is False
    assert poster.save_png(tmp_path, "../../x", base64.b64encode(png).decode())["path"].startswith(str(tmp_path / "exports" / "posters"))
