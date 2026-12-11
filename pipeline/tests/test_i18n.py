"""Languages (docs/I18N.md): the translation files, formats, the Indonesian fact
checker, Indonesian template episodes, settings and CLI messages."""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

from pipestory import i18n
from pipestory.narrator import facts, render
from pipestory.narrator.engine import build_episode
from pipestory.narrator.template import template_episode
from pipestory.run import run

ROOT = Path(__file__).resolve().parents[2]
D = date(2026, 11, 27)


def test_translation_files_are_complete_and_consistent():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import i18n_check  # noqa: PLC0415
    finally:
        sys.path.pop(0)
    cats = i18n_check.load()
    assert {"en", "id"} <= set(cats)
    assert i18n_check.check_catalogs(cats) == []
    assert i18n_check.check_code(cats["en"]) == []
    assert i18n_check.check_svelte() == []
    assert i18n_check.check_script_text() == []


def test_checker_catches_text_set_from_script(tmp_path, monkeypatch):
    """0.9 owner's report: "Saved." stayed English in the Indonesian app. The checker must
    reject English typed into a status/toast variable and a translated string stored in
    state (frozen in the language of that moment), and accept msg()/tm() and $derived."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import i18n_check  # noqa: PLC0415
    finally:
        sys.path.pop(0)
    lib = tmp_path / "app" / "src" / "lib"
    lib.mkdir(parents=True)
    (lib / "Bad.svelte").write_text(
        "<script>\n"
        '  let status = $state("");\n'
        '  function a() { status = "Saved."; }\n'
        '  function b() { status = t("ui.settings.saved"); }\n'
        '  function c(ok) { if (ok) note = t("ui.reach.repaired"); }\n'
        '  function d() { toast("Copied to the clipboard"); }\n'
        '  function e(k) { errors[k] = t("ui.settings.saved"); }\n'
        "</script>\n<p>{status}</p>\n",
        encoding="utf-8",
    )
    (lib / "Good.svelte").write_text(
        "<script>\n"
        '  let status = $state("");\n'
        '  function a() { status = msg("ui.settings.saved"); }\n'
        '  const label = $derived(t("ui.settings.saved"));\n'
        "  let mode = $state(\"pending\");\n"
        '  function b() { mode = "pending"; }\n'
        "</script>\n<p>{tm(status)}</p>\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(i18n_check, "ROOT", tmp_path)
    errs = i18n_check.check_script_text()
    assert all("Bad.svelte" in e for e in errs), errs
    assert any("status = 'Saved.'" in e for e in errs), errs
    assert sum("keeps the language" in e for e in errs) == 3, errs
    assert any("toast(" in e for e in errs), errs


def test_messages_plurals_and_fallback(monkeypatch):
    monkeypatch.setenv("PIPESTORY_LANG", "id")
    assert i18n.ui_lang() == "id"
    assert i18n.t("cli.health.today_segments", count=1) == "1 segmen tercatat hari ini"
    assert i18n.t("cli.health.today_segments", "en", count=1) == "1 segment recorded today"
    assert i18n.t("cli.health.today_segments", "en", count=3) == "3 segments recorded today"
    assert i18n.t("no.such.key") == "no.such.key"
    assert i18n.normalize("id-ID") == "id" and i18n.normalize("in") == "id" and i18n.normalize("Indonesian_Indonesia.1252") == "id"
    assert i18n.normalize("fr") is None
    assert [x["code"] for x in i18n.languages()][:2] == ["en", "id"]


def test_durations_dates_numbers():
    assert i18n.fmt_dur(129 * 60, "en") == "2h 9m"
    assert i18n.fmt_dur(129 * 60, "id") == "2 j 9 m"
    assert i18n.fmt_dur(129 * 60, "id", "long") == "2 jam 9 menit"
    assert i18n.fmt_dur(45 * 60, "id", "long") == "45 menit" and i18n.fmt_dur(120 * 60, "id") == "2 j"
    assert i18n.localize_duration("4h 40m", "id") == "4 jam 40 menit"
    assert i18n.localize_duration("VS Code", "id") == "VS Code"
    for s in ("4h 40m", "4 j 40 m", "4 jam 40 menit"):
        assert i18n.parse_minutes(s) == 280, s
    assert i18n.date_label(D, "id") == ("Jumat", "27 November")
    assert i18n.date_label(date(2026, 8, 17), "id") == ("Senin", "17 Agustus")
    assert i18n.fmt_int(1400, "id") == "1.400" and i18n.fmt_int(1400, "en") == "1,400"


def test_language_settings(home, monkeypatch):
    from pipestory import settings

    cfg_lang = {"language": {"app": "auto", "stories": "same"}}
    monkeypatch.setattr(i18n, "system_language", lambda: "id")  # Windows: GetUserDefaultLocaleName
    assert i18n.app_language(cfg_lang) == "id" and i18n.story_language(cfg_lang) == "id"
    assert i18n.story_language({"language": {"app": "id", "stories": "en"}}) == "en"
    assert i18n.story_language({"language": {"app": "en"}}) == "en"
    vals = settings.show(home)["values"]
    assert vals["language"] == {"app": "auto", "stories": "same"}
    vals["language"] = {"app": "xx", "stories": "id"}
    res = settings.save(home, vals)
    assert not res["ok"] and "language.app" in res["errors"]
    vals["language"] = {"app": "id", "stories": "same"}
    assert settings.save(home, vals)["ok"]
    assert '[language]\napp = "id"\nstories = "same"' in (home / "pipestory.toml").read_text(encoding="utf-8")


def test_settings_errors_and_health_follow_the_app_language(home, monkeypatch):
    from pipestory import settings

    monkeypatch.setenv("PIPESTORY_LANG", "id")
    _, err = settings.validate({"timezone": "Mars/Base", "day_start": "25:99"})
    assert err["timezone"].startswith("Isi ") and "format 24 jam" in err["day_start"]
    h = settings.health(home)
    labels = {c["id"]: c["label"] for c in h["checks"]}
    assert labels["settings"] == "File pengaturan" and labels["last_run"] == "Episode terakhir dibuat"
    monkeypatch.setenv("PIPESTORY_LANG", "en")
    assert {c["id"]: c["label"] for c in settings.health(home)["checks"]}["settings"] == "Settings file"


@pytest.mark.parametrize(
    "text,ok",
    [
        ("Pukul 10:31 kamu membuka 7 tab.", True),
        ("Pukul 10.31 kamu membuka 7 tab.", True),
        ("4 jam 40 menit fokus, atau 280 menit, atau 4 j 40 m.", True),
        ("hampir 5 jam di depan layar", True),
        ("tujuh halaman dan empat puluh delapan kali pindah aplikasi", True),
        ("1.400 halaman", True),
        ("setengah jam, sejam, satu setengah jam", True),
        ("Pukul 03:33 kamu begadang", False),
        ("delapan kali", False),
        ("dua puluh satu tab", False),
        ("2,5 jam", False),
        ("12 jam fokus", False),
        ("96 persen", False),
    ],
)
def test_indonesian_fact_checker(text, ok):
    a = facts.Allowed(times={"10:31"}, minutes={280.0, 45.0, 90.0, 30.0}, counts={48, 7, 1400, 0, 1}, lang="id")
    assert (facts.check_text("t", text, a) == []) is ok, facts.check_text("t", text, a)


def test_english_checker_unchanged_by_indonesian_rules():
    a = facts.Allowed(times={"10:31"}, minutes={280.0}, counts={1400, 7}, lang="en")
    assert facts.check_text("t", "At 10:31, 1,400 pages and 4h 40m (280 minutes); seven tabs.", a) == []
    assert facts.check_text("t", "10.31 is a decimal here", a) != []  # 10.31 is not a time in English


def test_no_raw_urls_in_an_episode():
    ep = {"hook": "Read https://intranet.example/x?token=abc at 10:31.", "dek": "see www.example.com", "acts": []}
    errs = facts.privacy_errors(ep)
    assert len(errs) == 2 and all("web address" in e for e in errs)
    assert facts.privacy_errors({"hook": "github.com and stackoverflow.com"}) == []


def _set_lang(home, stories="id", app="en"):
    import re  # noqa: PLC0415

    p = home / "pipestory.toml"
    text = re.sub(r"\n\[language\]\napp = \"\w+\"\nstories = \"\w+\"\n", "\n", p.read_text(encoding="utf-8"))
    p.write_text(text + f'\n[language]\napp = "{app}"\nstories = "{stories}"\n', encoding="utf-8")


@pytest.mark.parametrize("voice", ["roast", "coach", "noir"])
def test_indonesian_template_episode_passes_the_checker(home, voice):
    from pipestory import db
    from pipestory.config import Config, Paths
    from pipestory.narrator.engine import build_input

    _set_lang(home)
    assert run(home, D, episode=False, log=lambda *a: None) == 0
    con = db.connect(Paths(home).db)
    try:
        inp = build_input(con, Config.load(home), D, voice, 1, home, "id")
    finally:
        con.close()
    assert inp["language"] == "id" and inp["day"]["weekday"] == "Jumat"
    assert "jam" in inp["day"]["screen_time"] or "menit" in inp["day"]["screen_time"]
    ep = template_episode(inp)
    assert facts.check_episode(ep, inp) == [], facts.check_episode(ep, inp)
    blob = json.dumps(ep, ensure_ascii=False)
    assert "Pukul" in blob and "kamu" in blob.lower()
    story = json.dumps([ep["hook"], ep["acts"], ep["dek"], ep["title"]], ensure_ascii=False)  # the profile goal is the owner's own words
    assert " the " not in story and "At " not in ep["hook"]


def test_indonesian_episode_end_to_end(home, monkeypatch):
    _set_lang(home)
    assert run(home, D, log=lambda *a: None) == 0
    doc = json.loads((home / "episodes" / f"{D}.json").read_text(encoding="utf-8"))
    assert doc["language"] == "id" and doc["validation_status"] == "passed"
    assert doc["date_label"] == "Jumat, 27 November"
    assert doc["prompt_version"].endswith("+id-4")
    screen = next(s for s in doc["stats"] if s["id"] == "screen")
    assert screen["label"] == "di layar" and " j " in screen["value"] + " " and screen["min"] > 0
    md = Path(doc["markdown_path"]).read_text(encoding="utf-8")
    assert "language: id" in md and "## Dibintangi" in md and "## Di episode berikutnya" in md
    assert all(p["caption"] for p in doc["photos"]) and any(" di " in p["caption"] or "halaman" in p["caption"] for p in doc["photos"])
    # the payload asked for Indonesian
    payload = next(p for p in (home / "logs" / "prompts" / str(D)).glob("*-payload.json") if "-mode-" not in p.name)
    body = payload.read_text(encoding="utf-8")
    assert "LANGUAGE: write every text field" in body and "Bahasa Indonesia" in body
    # switching the story language back writes an English episode (new input hash)
    _set_lang(home, stories="en")
    res = build_episode(home, D, toast=False, log=lambda *a: None)
    assert res.action == "generated" and res.doc["language"] == "en" and res.doc["date_label"] == "Friday, 27 November"


def test_markdown_and_toast_follow_the_language(monkeypatch):
    from pipestory.narrator import notify

    doc = {
        "story_date": "2026-11-27", "episode_no": 3, "title": "Tab yang Menelan Pagi", "dek": "d", "hook": "h", "previously_on": "p",
        "voice": "roast", "language": "id", "validation_status": "passed", "model": "m", "cast": [], "acts": [], "stats": [],
        "next_time": {"heading": "x", "body": "y", "prediction": "z"}, "learned": [], "markdown_path": "C:/x.md",
    }
    md = render.markdown(doc)
    assert "*Episode 3 · 2026-11-27*" in md and "Sebelumnya di PipeStory." in md and "Disusun dari gold_daily_metrics" in md
    monkeypatch.setenv("PIPESTORY_LANG", "id")
    xml = notify.failure_xml("2026-11-27", "pipestory://health")
    assert "gagal dibuat" in xml and "30 menit" in xml
    assert "Episode 3: Tab yang Menelan Pagi" in notify.toast_xml(doc, "pipestory://episode/2026-11-27")


def test_recap_template_in_indonesian(home):
    from pipestory import lookback

    _set_lang(home)
    assert run(home, D, log=lambda *a: None) == 0
    s = lookback.summary(home, "week", "2026-W48", force=True, log=lambda *a: None)
    assert s["language"] == "id" and s["label"].startswith("Minggu ") and "November" in s["label"]
    assert s["writer"] == "template" and "episode dan" in s["arc"] and "di depan layar" in s["arc"]
    assert "jam" in s["screen_time"] or "menit" in s["screen_time"]


@pytest.mark.parametrize(
    "text,ok",
    [
        ("Jam 3 sore kamu baru buka report.sql.", True),  # 14:50 within 30 min
        ("pukul sembilan pagi", True),  # 09:12
        ("setengah 3 sore", True),  # 14:30 ~ 14:50
        ("jam 12 malam", True),  # 00:00 ~ 23:40
        ("lebih dari 2 jam, sekitar dua jam", True),  # 129 min
        ("hampir 2 jam", False),  # 129 min is over 2 hours, not almost
        ("jam 11 malam", False),  # 23:00 is 40 min from 23:40
        ("jam 7 pagi", False),
        ("jam 10 lewat 15 malam", False),
    ],
)
def test_natural_clock_phrases(text, ok):
    a = facts.Allowed(times={"14:50", "09:12", "23:40"}, minutes={129.0}, counts={0, 1}, lang="id")
    assert (facts.check_text("t", text, a) == []) is ok, facts.check_text("t", text, a)


def test_never_quote_an_episode_in_another_language():
    inp = {"language": "id", "beats": [], "cast": [], "previous_episodes": [
        {"episode_no": 2, "language": "en", "title": "Something New on Screen", "dek": "4h 48m on screen, and a story hiding in it."}]}
    ep = {"previously_on": "Sebelumnya, di \"Something New on Screen\": ceritanya berlanjut.", "acts": [], "cast": []}
    assert any("another language" in e for e in facts.check_episode(ep, inp))
    ep["previously_on"] = "Episode kemarin berakhir dengan file baru di layar."
    assert not any("another language" in e for e in facts.check_episode(ep, inp))
    tpl = template_episode({"language": "id", "voice": "roast", "episode_no": 3, "beats": [], "day": {}, "cast": [], "quiet_day": True,
                            "previous_episodes": inp["previous_episodes"]})
    assert "Something New" not in tpl["previously_on"] and "Episode 2" in tpl["previously_on"]


def test_indonesian_voice_guidance_and_register():
    from pipestory.narrator.engine import system_prompt

    for v in ("roast", "coach", "noir"):
        text, ver = system_prompt(v, "id")
        assert f"{v.upper()} in Indonesian" in text and ver.endswith("+id-4") and "Style samples" in text
    text, ver = system_prompt("roast", "id", reg="gue-lo")
    assert "REGISTER" in text and ver.endswith("+gue-lo")
    assert "gue/lo" in system_prompt("coach", "id", reg="gue-lo")[0]  # one register for every storyteller
    assert "aku/kamu" in system_prompt("noir", "id", reg="aku-kamu")[0]
    assert "REGISTER" not in system_prompt("roast", "en")[0]
    assert "in Indonesian" not in system_prompt("roast", "en")[0]


def test_gue_lo_never_tells_the_persons_actions_as_the_narrators():
    """Owner's sample (2026-11-28): 'gue masih mantengin partition.py ... gue duduk di situ'."""
    inp = {"language": "id", "register": "gue-lo", "beats": [], "cast": []}
    bad = {"hook": "Jam 11.12 gue masih mantengin partition.py, dan gue duduk di situ sampai siang.", "acts": [], "cast": []}
    errs = facts.register_errors(bad, inp)
    assert len(errs) == 2 and "'gue masih mantengin'" in errs[0] and "'gue duduk'" in errs[1]
    assert any("narrator's" in e for e in facts.check_episode(bad, inp))
    good = {"hook": "Jam 11.12 lo masih mantengin partition.py. Gue liat lo duduk di situ, dan gue nggak tahu kenapa.", "acts": [], "cast": []}
    assert facts.register_errors(good, inp) == []
    assert facts.register_errors(bad, inp | {"register": None}) == []  # aku/kamu: not this rule


def test_empty_photo_caption_is_no_caption():
    from pipestory.narrator.engine import evaluate

    inp = {"episode_no": 1, "language": "en", "beats": [], "cast": [], "day": {}}
    ep = {"episode_no": 1, "dek": "d", "hook": "h", "previously_on": "p", "cast": [], "title": "A Quiet One",
          "acts": [{"beat_id": "b", "kicker": "k", "heading": "h", "paragraphs": ["x"], "highlights": [], "receipts": [], "photo_caption": "  "}],
          "next_time": {"heading": "a", "body": "b", "prediction": "c"}, "learned": []}
    out, errs = evaluate(json.dumps(ep), inp)
    assert "photo_caption" not in out["acts"][0] and not any("photo_caption" in e for e in errs)


def test_one_register_per_episode():
    """Owner's Mbak Senja sample: 'kamu' in one paragraph, 'lo' in the next."""
    mixed = {"hook": "Jam 14.50 kamu buka report.sql.", "acts": [{"beat_id": "b", "paragraphs": ["Terus lo balik lagi ke transform.sql."]}],
             "previously_on": "", "cast": []}
    for reg, flagged in (("aku-kamu", "'lo'"), ("gue-lo", "'kamu'")):
        errs = facts.register_errors(mixed, {"register": reg})
        assert len(errs) == 1 and flagged in errs[0] and "mixes registers" in errs[0], errs
    assert facts.register_errors({"hook": "Gue liat lo buka report.sql, lo santai banget. Gue cuma nonton.", "acts": []}, {"register": "gue-lo"}) == []
    assert facts.register_errors({"hook": "Aku lihat kamu buka report.sql.", "acts": []}, {"register": "aku-kamu"}) == []
    # a note quoted word for word keeps its own pronouns
    assert facts.register_errors({"hook": 'Kamu bilang: "gue capek banget".', "acts": []}, {"register": "aku-kamu"}) == []
    assert facts.register_errors(mixed, {"register": None}) == [] and facts.register_errors(mixed, {}) == []


def test_template_follows_the_register():
    inp = {"language": "id", "voice": "coach", "episode_no": 1, "beats": [], "day": {}, "cast": [], "quiet_day": True,
           "register": "gue-lo", "profile": {}}
    ep = template_episode(inp)
    assert facts.register_errors(ep, inp) == [], facts.register_errors(ep, inp)
    assert "lo" in json.dumps(ep, ensure_ascii=False)
    plain = template_episode(inp | {"register": "aku-kamu"})
    assert facts.register_errors(plain, inp | {"register": "aku-kamu"}) == []


def test_register_is_picked_once(home):
    from pipestory import style
    from pipestory.config import Config
    from pipestory.narrator.engine import episode_register, owner_style

    cfg = Config.load(home)
    assert episode_register(cfg, home, "coach", "en", None) is None
    assert episode_register(cfg, home, "coach", "id", None) == "aku-kamu"
    sample = (Path(__file__).parent / "fixtures" / "style" / "fictional-id.txt").read_text(encoding="utf-8")
    style.save(home, "id", sample)
    st = owner_style(home, cfg, "coach", "id")
    for v in ("roast", "coach", "noir", "mbak-senja"):
        assert episode_register(cfg, home, v, "id", st) == "gue-lo", v  # the owner's style decides for everyone
    cfg.narrator = {"id_register": "aku-kamu"}
    assert episode_register(cfg, home, "roast", "id", st) == "aku-kamu"  # an explicit Roast setting wins
    assert "at least one short English word" in __import__("pipestory.style", fromlist=["x"]).prompt_section(st, "coach")


def test_cast_name_follows_the_register():
    from pipestory.narrator.engine import tidy

    ep = {"cast": [{"cast_id": "you", "name": "Kamu", "role": "hero", "line": "x"}], "acts": []}
    assert tidy(ep, {"cast": [], "beats": [], "language": "id", "register": "gue-lo"})["cast"][0]["name"] == "Lo"
    assert tidy(ep, {"cast": [], "beats": [], "language": "id", "register": "aku-kamu"})["cast"][0]["name"] == "Kamu"
