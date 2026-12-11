"""Moments of the day (moments.py): the selection rules on fixture rows, privacy
exclusion, picking, the caption checker path, and the stored state across rebuilds."""

import json
from datetime import date, datetime, timedelta

import pytest

from pipestory import db, moments
from pipestory.config import Config, Paths
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 27)
T0 = datetime(2026, 11, 27, 0, 0)  # local == UTC in these tests (timezone +00:00, day 04:00 -> 04:00)


def at(hm: str, day: int = 0) -> datetime:
    h, m = map(int, hm.split(":"))
    return T0 + timedelta(days=day, hours=h, minutes=m)


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    yield c
    c.close()


@pytest.fixture
def fhome(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


CFG = Config(timezone="+00:00")
SEG = [0]


def seg(con, start, end, app, title="", state="active", device="win-1"):
    SEG[0] += 1
    con.execute("INSERT INTO silver_activity_timeline VALUES (?,?,?,?,?,?,?,?,?)",
                [SEG[0], D, device, start, end, app, title, state, int((end - start).total_seconds())])


def arc(con, aid, start, end, app="Code.exe", active=None):
    con.execute("INSERT INTO silver_focus_arcs VALUES (?,?,?,?,?,?,?,?,?)",
                [aid, D, "win-1", start, end, app, 3, active or int((end - start).total_seconds()), 4])


def signal(con, kind, hm, project="api"):
    con.execute("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [D, f"signal:{kind}{hm}", "signal", kind, project, None, 0, 1, hm, hm, None, "[]", json.dumps({"type": kind, "time": hm, "project": project})])


def note(con, nid, when, text, d=D):
    con.execute("INSERT INTO silver_voice_insights VALUES (?,?,?,?,?,?,?,?,?,?,?)", [nid, d, when, "voice", text, "id", "neutral", "[]", "[]", "rules", "fake"])


def beat(con, bid, btype, start, end, receipts):
    con.execute("INSERT INTO silver_story_beats VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [bid, D, btype, 1, start, end, int((end - start).total_seconds()), start.strftime("%H:%M"), end.strftime("%H:%M"), "[]", "[]",
                 json.dumps(receipts), "[]", "x", 50])


def cands(con, home, cfg=CFG, kind=None):
    out = moments.candidates(con, cfg, home, D)
    return [c for c in out if kind is None or c["kind"] == kind]


# ------------------------------------------------------------------ best --


def test_best_is_a_long_focus_arc_closed_by_a_push(con, fhome):
    arc(con, "a1", at("09:00"), at("10:30"))
    seg(con, at("09:00"), at("10:30"), "Code.exe", "fix.py - api - Visual Studio Code")
    signal(con, "push", "10:35")
    [c] = [c for c in cands(con, fhome, kind="best") if c["facts"]["pattern"] != "longest_focus"]
    assert c["facts"]["pattern"] == "focus_then_push" and c["facts"]["focus"] == "1h 30m" and c["facts"]["signal_time"] == "10:35"
    assert (c["start"], c["end"]) == ("10:05", "10:35") and "push" in c["signals"]  # the scene: the last half hour up to the push


def test_a_push_after_a_short_arc_is_no_best_moment(con, fhome):
    arc(con, "a1", at("09:00"), at("09:20"))
    signal(con, "push", "09:21")
    assert not cands(con, fhome, kind="best")


def test_a_new_file_breakthrough_is_a_best_candidate(con, fhome):
    beat(con, "b1", "breakthrough", at("11:00"), at("11:50"), {"new_file": "dedupe.sql", "app": "VS Code", "time_on_file": "50m", "time_on_file_min": 50})
    [c] = cands(con, fhome, kind="best")
    assert c["facts"]["pattern"] == "new_file" and c["beat_id"] == "b1"


# ----------------------------------------------------------------- funny --


def storm(con, start, n=22, apps=("Code.exe", "chrome.exe", "slack.exe")):
    t = start
    for i in range(n + 1):
        seg(con, t, t + timedelta(seconds=10), apps[i % len(apps)], "x")
        t += timedelta(seconds=11)


def test_twenty_switches_in_five_minutes_is_funny(con, fhome):
    storm(con, at("15:00"))
    [c] = cands(con, fhome, kind="funny")
    assert c["facts"]["pattern"] == "switch_storm" and c["facts"]["switches"] >= 20 and c["facts"]["minutes"] == 5


def test_nineteen_switches_are_not(con, fhome):
    storm(con, at("15:00"), n=19)
    assert not cands(con, fhome, kind="funny")


def test_youtube_nine_times_on_the_same_file(con, fhome):
    t = at("13:00")
    for _ in range(9):
        seg(con, t, t + timedelta(minutes=3), "Code.exe", "bug.py - api - Visual Studio Code")
        seg(con, t + timedelta(minutes=3), t + timedelta(minutes=5), "chrome.exe", "lofi beats - YouTube - Google Chrome")
        t += timedelta(minutes=5)
    [c] = cands(con, fhome, kind="funny")
    assert c["facts"] == {"pattern": "youtube_returns", "returns": 9, "file": "bug.py"}


def test_the_same_villain_for_the_fifth_time_this_week(con, fhome):
    for k in range(5):
        con.execute("INSERT INTO silver_cast_appearances VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [D - timedelta(days=k), "file:legacy.sql", "file", "legacy.sql", "legacy.sql", "villain", 1800, 0, 3, at("10:00"), at("11:00"), "r"])
    [c] = cands(con, fhome, kind="funny")
    assert c["facts"] == {"pattern": "villain_again", "villain": "legacy.sql", "days_this_week": 5}


def test_said_sleep_early_but_active_at_two(con, fhome):
    note(con, "n1", at("21:00"), "Oke gua tidur cepet malam ini.")
    seg(con, at("02:05", 1), at("02:20", 1), "Code.exe", "x.py - p - Visual Studio Code")
    [c] = cands(con, fhome, kind="funny")
    assert c["facts"]["pattern"] == "sleep_promise" and c["facts"]["said_at"] == "21:00" and c["facts"]["still_active_at"] == "02:20"


def test_laughter_in_a_voice_note(con, fhome):
    note(con, "n2", at("14:03"), "Anjir wkwk, bugnya ilang sendiri. Oke lanjut.")
    [c] = cands(con, fhome, kind="funny")
    assert c["facts"]["pattern"] == "laughed" and c["facts"]["said"].startswith("Anjir wkwk") and "own_words" in c["signals"]


# ------------------------------------------------- comeback / late / game --


def test_comeback_after_a_long_break(con, fhome):
    beat(con, "i1", "interlude", at("12:00"), at("13:10"), {"duration": "1h 10m"})
    arc(con, "a2", at("13:15"), at("14:15"))
    [c] = cands(con, fhome, kind="comeback")
    assert c["facts"]["away"] == "1h 10m" and c["facts"]["then_focus"] == "1h" and c["facts"]["back_at"] == "13:15"


def test_late_night_needs_twenty_minutes_after_23(con, fhome):
    beat(con, "p1", "post_credits", at("23:00"), at("00:40", 1), {"after_23_time": "1h 40m", "after_23_min": 100, "last_activity": "00:40"})
    [c] = cands(con, fhome, kind="late_night")
    assert c["facts"]["after_23"] == "1h 40m"


def test_gaming_from_known_games(con, fhome):
    seg(con, at("20:00"), at("21:10"), "VALORANT-Win64-Shipping.exe", "VALORANT")
    seg(con, at("21:30"), at("21:40"), "com.mobile.legends", "", device="android-1")
    [c] = cands(con, fhome, kind="gaming")
    assert c["facts"]["played"] == "1h 10m"


def test_learned_from_a_note(con, fhome):
    con.execute("INSERT INTO silver_learning_topics VALUES (?,?,?,?,?,?,?,?,?)", [D, "note:1", "QUALIFY filters window results", "note", "note", 0, 1, "18:20", "[]"])
    [c] = cands(con, fhome, kind="learned")
    assert c["facts"] == {"pattern": "said_learned", "topic": "QUALIFY filters window results"}


# --------------------------------------------------------------- privacy --


def test_funny_never_comes_from_a_private_chat_app(con, fhome):
    storm(con, at("15:00"), apps=("Code.exe", "WhatsApp.exe", "chrome.exe"))
    assert not cands(con, fhome, kind="funny")


def test_never_moments_setting_drops_an_app(con, fhome):
    seg(con, at("20:00"), at("21:10"), "steam.exe", "Steam")
    assert cands(con, fhome, kind="gaming")
    cfg = Config(timezone="+00:00", moments={"never_apps": ["steam.exe"]})
    assert not cands(con, fhome, cfg, kind="gaming")


def test_denylisted_and_sensitive_sites_drop_a_moment(con, fhome):
    con.execute("INSERT INTO silver_learning_topics VALUES (?,?,?,?,?,?,?,?,?)", [D, "web:1", "Mortgage rates", "web", "mybank.example", 900, 2, "10:00", "[]"])
    assert not cands(con, fhome, kind="learned")  # *bank* is sensitive by default
    con.execute("INSERT INTO silver_learning_topics VALUES (?,?,?,?,?,?,?,?,?)", [D, "web:2", "Window functions", "web", "docs.example.org", 900, 2, "11:00", "[]"])
    assert len(cands(con, fhome, kind="learned")) == 1
    cfg = Config(timezone="+00:00", denylist_domains=["docs.example.org"])
    assert not cands(con, fhome, cfg, kind="learned")


def test_sensitive_app_in_the_window_drops_a_best_moment(con, fhome):
    arc(con, "a1", at("09:00"), at("10:30"))
    seg(con, at("09:00"), at("10:00"), "Code.exe", "fix.py - api - Visual Studio Code")
    seg(con, at("10:00"), at("10:20"), "com.bca", "", device="android-1")  # 20 min of banking in it
    signal(con, "push", "10:35")
    assert [c["facts"]["pattern"] for c in cands(con, fhome, kind="best")] == ["longest_focus"]  # 09:00-09:30, before the banking


# ------------------------------------------------------------------ pick --


def c_(kind, score, h):
    return {"kind": kind, "score": score, "start_utc": at(h), "end_utc": at(h) + timedelta(minutes=30), "start": h, "end": h}


def test_pick_takes_two_or_three_of_different_kinds():
    got = moments.pick([c_("best", 90, "09:00"), c_("best", 88, "11:00"), c_("funny", 70, "14:00"), c_("learned", 45, "18:00"), c_("gaming", 39, "21:00")])
    assert [g["kind"] for g in got] == ["best", "funny", "learned"]  # time order; gaming below MIN_SCORE; one best only


def test_pick_skips_a_near_duplicate_time_range():
    got = moments.pick([c_("best", 90, "09:00"), c_("comeback", 80, "09:00"), c_("funny", 50, "15:00")])
    assert [g["kind"] for g in got] == ["best", "funny"]


# ------------------------------------------------------------ the words ---


def inp(lang="en"):
    m = {"moment_id": f"{D}-best-0900", "kind": "best", "start": "09:00", "end": "10:35",
         "facts": {"pattern": "focus_then_push", "signal": "git push", "signal_time": "10:35", "focus": "1h 30m", "app": "VS Code"}}
    return moments.words_input(CFG, D, [m], "roast", lang), m


def test_checker_accepts_template_words_in_both_languages():
    for lang in ("en", "id"):
        i, m = inp(lang)
        w = moments.template_words(m, lang)
        assert moments.check_words({"moments": [{"moment_id": m["moment_id"], **w}]}, i) == [], (lang, w)
        assert "1" in w["caption"] and "10:35" in w["caption"]


def test_checker_rejects_invented_numbers_harsh_words_and_missing_ids():
    i, m = inp()
    bad = {"moments": [{"moment_id": m["moment_id"], "title": "Pushed", "caption": "4h 12m of focus, then a push at 10:35."}]}
    assert any("4h 12m" in e for e in moments.check_words(bad, i))
    rude = {"moments": [{"moment_id": m["moment_id"], "title": "Goblok tapi jalan", "caption": "Push jam 10:35, akhirnya."}]}
    assert any("swearing" in e for e in moments.check_words(rude, i))
    assert moments.check_words({"moments": []}, i)


def test_words_fall_back_to_the_template_when_the_storyteller_invents(fhome):
    (fhome / "pipestory.toml").write_text('timezone = "+00:00"\n[llm]\nprovider = "fake"\nfake_mode = "invalid"\n', encoding="utf-8")
    cfg = Config.load(fhome)
    _, m = inp()
    words, meta = moments.write_words(fhome, cfg, D, [m], "roast", "en", log=lambda *a: None)
    assert meta["status"] == "template" and words[m["moment_id"]] == moments.template_words(m, "en")
    (fhome / "pipestory.toml").write_text('timezone = "+00:00"\n[llm]\nprovider = "fake"\nfake_mode = "invalid_once"\n', encoding="utf-8")
    words, meta = moments.write_words(fhome, Config.load(fhome), D, [m], "roast", "en", log=lambda *a: None)
    assert meta["status"] == "retried"
    logs = list((Paths(fhome).prompt_logs / D.isoformat()).glob("*-mode-moments-*.json"))
    assert logs  # every request is logged before anything is sent


# ------------------------------------------------- a whole day, end to end --


@pytest.fixture
def built(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    simulate(h, "shipping-day", D, 1)
    assert run(h, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), ep_opts={"toast": False}) == 0
    return h


def _ep(h):
    return json.loads((Paths(h).episodes / f"{D}.json").read_text(encoding="utf-8"))


def test_a_built_day_has_moments_in_its_file_and_episode(built):
    ms = moments.day(built, D)
    assert 2 <= len(ms) <= 3 and len({m["kind"] for m in ms}) == len(ms)
    for m in ms:
        assert m["title"] and m["caption"] and m["state"] == "auto" and m["moment_id"].startswith(str(D))
        assert all(x["type"] in ("photo", "voice", "song") for x in m["media"]) and len([x for x in m["media"] if x["type"] == "photo"]) <= 4
    assert _ep(built)["moments"] == ms
    assert moments.get(built, ms[0]["moment_id"]) == ms[0]
    assert [m["moment_id"] for m in moments.list_moments(built, D, D, kinds=[ms[0]["kind"]])] == [ms[0]["moment_id"]]


def test_star_and_discard_are_kept_logged_and_survive_a_rebuild(built):
    a, b = moments.day(built, D)[:2]
    assert moments.set_state(built, a["moment_id"], "starred")["ok"]
    r = moments.set_state(built, b["moment_id"], "discarded")
    assert b["moment_id"] not in [m["moment_id"] for m in r["moments"]]
    assert b["moment_id"] not in [m["moment_id"] for m in _ep(built)["moments"]]  # the phone's copy follows
    moments.build_day(built, D, log=lambda *x: None)
    st = {m["moment_id"]: m["state"] for m in moments.day(built, D, include_discarded=True)}
    assert st[a["moment_id"]] == "starred" and st[b["moment_id"]] == "discarded"
    rows = [json.loads(x) for x in (built / "moments" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["action"], r["moment_id"]) for r in rows] == [("starred", a["moment_id"]), ("discarded", b["moment_id"])]
    assert rows[0]["kind"] == a["kind"] and rows[0]["signals"]
    assert not moments.set_state(built, a["moment_id"], "loved")["ok"]


def test_starring_an_act_makes_it_a_moment(built, capsys):
    from pipestory.cli import main

    bid = _ep(built)["acts"][0]["beat_id"]
    assert main(["star", "--date", str(D), "--beat", bid]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    mine = [m for m in out["moments"] if m["kind"] == "starred"]
    assert mine and mine[0]["beat_id"] == bid and mine[0]["state"] == "starred" and mine[0]["title"] == _ep(built)["acts"][0]["heading"][:60]
    assert main(["star", "--date", str(D), "--beat", bid, "--off"]) == 0
    assert not [m for m in moments.day(built, D) if m["kind"] == "starred"]


def test_moments_can_be_turned_off(built):
    with open(built / "pipestory.toml", "a", encoding="utf-8") as f:
        f.write("\n[moments]\nenabled = false\n")
    assert moments.build_day(built, D, log=lambda *x: None)["moments"] == []


def test_a_long_rabbit_hole_is_funny_and_a_long_arc_is_a_fallback_best(con, fhome):
    beat(con, "s1", "spiral", at("14:00"), at("14:40"), {"pages": 31, "sites": 9, "duration": "40m"})
    arc(con, "a1", at("09:00"), at("10:10"))
    kinds = {c["facts"]["pattern"]: c for c in cands(con, fhome)}
    assert kinds["rabbit_hole"]["kind"] == "funny" and kinds["rabbit_hole"]["facts"]["pages"] == 31
    assert kinds["longest_focus"]["kind"] == "best" and kinds["longest_focus"]["score"] < 70  # a push would beat it


def test_a_short_scene_inside_a_long_one_is_kept():
    long_ = {"kind": "comeback", "score": 70, "start_utc": at("17:00"), "end_utc": at("02:00", 1), "start": "17:00", "end": "02:00"}
    late = {"kind": "late_night", "score": 60, "start_utc": at("23:30"), "end_utc": at("00:30", 1), "start": "23:30", "end": "00:30"}
    assert [g["kind"] for g in moments.pick([long_, late])] == ["comeback", "late_night"]


# ------------------------------------------- register, language, number words ---


def _w(m, title, caption):
    return {"moments": [{"moment_id": m["moment_id"], "title": title, "caption": caption}]}


def test_indonesian_words_use_the_episode_register():
    i, m = inp("id")
    i["register"] = "gue-lo"
    assert moments.check_words(_w(m, "Akhirnya push", "Jam 10:35 lo push, kelar."), i) == []
    errs = moments.check_words(_w(m, "Akhirnya push", "Jam 10:35 kamu push, kelar."), i)
    assert any("kamu" in e for e in errs)
    # the owner's own quoted words keep their pronouns
    assert moments.check_words(_w(m, "Janji", 'Jam 10:35 lo bilang "aku push dulu".'), i) == []
    i["register"] = "aku-kamu"
    assert any("mixes registers" in e for e in moments.check_words(_w(m, "Gue bangga", "Push jam 10:35."), i))


def test_the_template_follows_the_register_and_keeps_quotes():
    m = {"moment_id": f"{D}-funny-2110", "kind": "funny", "start": "21:10", "end": "02:41",
         "facts": {"pattern": "sleep_promise", "said": "aku mau tidur cepet", "said_at": "21:10", "still_active_at": "02:41"}}
    gl = moments.template_words(m, "id", "gue-lo")
    assert "lo bilang" in gl["caption"] and '"aku mau tidur cepet"' in gl["caption"] and "kamu" not in gl["caption"]
    ak = moments.template_words(m, "id", "aku-kamu")
    assert "kamu bilang" in ak["caption"]
    i = moments.words_input(CFG, D, [m], "roast", "id", "gue-lo")
    assert moments.check_words({"moments": [{"moment_id": m["moment_id"], **gl}]}, i) == []
    assert moments.fake(i)["moments"][0]["caption"] == gl["caption"]


@pytest.mark.parametrize("lang,ok,bad", [
    ("en", "An hour and a half of focus, push at 10:35.", "Two and a half hours of focus, push at 10:35."),
    ("en", "Two hours of focus, push at 10:35.", "Half an hour of focus, push at 10:35."),
    ("en", "A couple of hours in VS Code, push at 10:35.", "A quarter of an hour, then a push at 10:35."),
    ("id", "Sejam setengah fokus, push jam 10.35.", "Dua jam setengah fokus, push jam 10.35."),
    ("id", "Satu setengah jam fokus, push jam 10.35.", "Setengah jam fokus, push jam 10.35."),
    ("id", "Dua jam-an fokus, push jam 10.35.", "Seperempat jam fokus, push jam 10.35."),
    ("id", "Sembilan puluh menitan fokus, push jam 10.35.", "Empat puluh menitan fokus, push jam 10.35."),
])
def test_durations_in_words_are_checked_like_digits(lang, ok, bad):
    i, m = inp(lang)  # 1h 30m of focus
    assert moments.check_words(_w(m, "Push", ok), i) == [], ok
    assert any("duration" in e for e in moments.check_words(_w(m, "Push", bad), i)), bad


def test_a_built_day_follows_its_episode_language_and_register(built):
    toml = Paths(built).home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[narrator]\nid_register = "gue-lo"\n', encoding="utf-8")
    for p in Paths(built).episodes.glob(f"{D}*.json"):  # the episode was told in Indonesian
        doc = json.loads(p.read_text(encoding="utf-8"))
        p.write_text(json.dumps(doc | {"language": "id", "voice": "roast"}), encoding="utf-8")
    ms = moments.build_day(built, D, force=True, log=lambda *a: None)["moments"]
    assert ms and all(m["language"] == "id" and m["register"] == "gue-lo" for m in ms)
    from pipestory.narrator.facts import R_NOT_GUE_LO, R_QUOTED

    assert not [m for m in ms if R_NOT_GUE_LO.search(R_QUOTED.sub(" ", m["title"] + " " + m["caption"]))]


# --------------------------------------------------------- meme card (F1) --


def _meme_inp(lang="en"):
    i, m = inp(lang)
    m = m | {"story_date": str(D), "title": "Pushed at last", "caption": "Focus, then a push at 10:35."}
    return moments.meme_input(CFG, m, "roast", lang), m


def test_meme_template_words_pass_the_checker_in_both_languages():
    for lang in ("en", "id"):
        i, m = _meme_inp(lang)
        w = moments.template_meme(m, lang)
        assert moments.check_meme(w, i) == [], (lang, w)
        assert w["top"] and w["bottom"] and len(w["top"]) <= 48 and len(w["bottom"]) <= 48


def test_meme_checker_rejects_invented_numbers_harsh_words_secrets_and_the_wrong_register():
    i, _ = _meme_inp("id")
    assert any("swearing" in e for e in moments.check_meme({"top": "Dasar goblok", "bottom": "tapi jalan"}, i))
    assert moments.check_meme({"top": "Push jam 10:35", "bottom": "akhirnya"}, i) == []
    assert any("9h 59m" in e for e in moments.check_meme({"top": "9h 59m fokus", "bottom": "akhirnya"}, i))
    assert any("emails" in e for e in moments.check_meme({"top": "tulis ke a@b.co", "bottom": "akhirnya"}, i))
    assert any("emails" in e for e in moments.check_meme({"top": "ghp_" + "a" * 30, "bottom": "akhirnya"}, i))
    i["register"] = "gue-lo"
    assert any("mixes registers" in e for e in moments.check_meme({"top": "kamu buka tab", "bottom": "akhirnya"}, i))
    assert moments.check_meme({"top": "x", "bottom": "y" * 60}, i)


def test_meme_words_are_written_cached_and_logged(built):
    m = moments.day(built, D)[0]
    r = moments.meme(built, m["moment_id"])
    assert r["ok"] and r["top"] and r["bottom"] and r["source"] in ("narrator", "template")
    assert moments.meme(built, m["moment_id"])["top"] == r["top"]  # cached
    assert not moments.meme(built, "2026-01-01-best-0000")["ok"]
    assert list((Paths(built).prompt_logs / D.isoformat()).glob("*-mode-meme-*.json"))


def test_a_screenshot_with_private_text_is_not_safe_for_a_meme(built, monkeypatch):
    from pipestory import photos

    m = {"story_date": str(D), "media": [
        {"type": "photo", "photo": {"kind": "shot", "shot_id": "s-ok", "beat_id": "b"}},
        {"type": "photo", "photo": {"kind": "shot", "shot_id": "s-mail", "beat_id": "b"}},
        {"type": "photo", "photo": {"kind": "shot", "shot_id": "s-red", "beat_id": "b"}},
        {"type": "photo", "photo": {"kind": "shot", "shot_id": "s-gone", "beat_id": "b"}},
        {"type": "photo", "photo": {"kind": "mine", "photo_id": "p1", "beat_id": "b"}},
        {"type": "photo", "photo": {"kind": "file", "beat_id": "card1"}},
    ]}
    monkeypatch.setattr(photos, "scan", lambda home, d: [
        {"shot_id": "s-ok", "ocr_text": "def main(): pass", "ocr_redactions": 0},
        {"shot_id": "s-mail", "ocr_text": "mail me at someone@example.com", "ocr_redactions": 0},
        {"shot_id": "s-red", "ocr_text": "fine", "ocr_redactions": 2},
    ])
    safe = moments.photo_safety(built, Config.load(built), m)
    assert safe == {"s-ok": True, "s-mail": False, "s-red": False, "s-gone": False, "p1": True, "card1": True}


def test_save_meme_png_only_takes_a_png(tmp_path):
    import base64

    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    r = moments.save_meme_png(tmp_path, "2026-11-27-funny-0900", "data:image/png;base64," + png)
    assert r["ok"] and r["path"].endswith("exports/memes/meme-2026-11-27-funny-0900.png") or r["path"].endswith("meme-2026-11-27-funny-0900.png")
    assert not moments.save_meme_png(tmp_path, "x", base64.b64encode(b"nope").decode())["ok"]


def test_meme_lines_follow_the_days_language_for_both_lines():
    from pipestory import i18n

    for lang in ("en", "id"):
        i, m = _meme_inp(lang)
        for kind in moments.KINDS:
            w = moments.template_meme(m | {"kind": kind, "title": i18n.t(f"story.moments.kind.{kind}", lang)}, lang)
            assert w["bottom"] == i18n.t(f"story.moments.meme.{kind}", lang)
            assert w["top"] == i18n.t(f"story.moments.kind.{kind}", lang)
            assert moments.language_errors(w, lang) == [], (lang, kind, w)
    i, _ = _meme_inp("en")
    assert any("English" in e for e in moments.check_meme({"top": "Pushed at last", "bottom": "Ini baik-baik aja kok."}, i))
    i, _ = _meme_inp("id")
    assert any("Indonesian" in e for e in moments.check_meme({"top": "Pushed at last", "bottom": "This is just fine"}, i))
    assert not any("language" in e for e in moments.check_meme({"top": "Push jam 10:35", "bottom": "Akhirnya kelar, anjir"}, i))


def test_meme_template_words_are_cut_at_a_word_with_an_ellipsis():
    w = moments.template_meme({"kind": "funny", "title": "lo buka dua puluh tab buat nyari satu jawaban doang"}, "id")
    assert w["top"] == "lo buka dua puluh tab buat nyari satu jawaban…" and len(w["top"]) <= 48
    assert moments.clip("short", 48) == "short" and moments.clip("x" * 60, 48) == "x" * 47 + "…"
