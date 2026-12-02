"""M5: screenshot candidates -> best moment per beat, narrator captions from
scrubbed OCR (local storyteller only by default), pruning, Remove photo."""

import json
from datetime import date

import pytest

from pipestory import db, photos, settings
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.narrator import facts
from pipestory.narrator.engine import build_input, schema_errors
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 27)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def build(home, scenario="screenshot-day", d=D):
    simulate(home, scenario, d, 1)
    assert run(home, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    return json.loads((Paths(home).episodes / f"{d}.json").read_text(encoding="utf-8"))


def set_llm(home, text):
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('provider = "fake"\nfake_mode = "echo"', text), encoding="utf-8")


def test_best_moment_per_beat_dedupes_and_prunes(sim_home):
    ep = build(sim_home)
    shots = [p for p in ep["photos"] if p["kind"] == "shot"]
    assert len(shots) == 2, ep["photos"]
    assert {p["beat_id"][11:] for p in shots} == {"setup", "breakthrough"}
    cards = [p for p in ep["photos"] if p["kind"] != "shot"]
    assert cards and all(p["source"] == "card" for p in cards)  # beats without a shot keep their card
    for p in shots:
        assert p["image"].startswith("shots/shot-") and p["caption"] and p["shot_id"]
    # the duplicate and the shot outside every beat were deleted after the (finished) day was built
    left = sorted(x.name for x in photos.shots_dir(sim_home, D).glob("shot-*"))
    assert len(left) == 4 and {s["shot_id"] for s in photos.scan(sim_home, D)} == {p["shot_id"] for p in shots}


def test_todays_candidates_are_kept(sim_home):
    """Run episode now during the day must not delete the day's other candidates."""
    from types import SimpleNamespace

    simulate(sim_home, "screenshot-day", D, 1)
    before = len(photos.scan(sim_home, D))
    today_is_d = SimpleNamespace(clock=SimpleNamespace(today=lambda: D))
    assert photos.prune_unchosen(sim_home, today_is_d, D, set()) == 0
    assert len(photos.scan(sim_home, D)) == before


def test_ocr_goes_to_a_local_storyteller_scrubbed_never_to_cloud_by_default(sim_home):
    simulate(sim_home, "screenshot-day", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), episode=False)
    con = db.connect(Paths(sim_home).db)
    try:
        inp = build_input(con, Config.load(sim_home), D, "roast", 1, sim_home)  # fake provider = local
        hints = [b["photo"]["ocr"] for b in inp["beats"] if "photo" in b]
        assert len(hints) == 2 and any("transform.sql" in h for h in hints)
        assert not any("budi@example.com" in h for h in hints) and any("[email]" in h for h in hints)
        set_llm(sim_home, 'provider = "anthropic"\nallow_cloud = true')
        assert not any("photo" in b for b in build_input(con, Config.load(sim_home), D, "roast", 1, sim_home)["beats"])
        toml = sim_home / "pipestory.toml"
        toml.write_text(toml.read_text(encoding="utf-8") + '\n[screenshots]\nocr_to_storyteller = "allowed"\n', encoding="utf-8")
        assert any("photo" in b for b in build_input(con, Config.load(sim_home), D, "roast", 1, sim_home)["beats"])
        toml.write_text(toml.read_text(encoding="utf-8").replace('"allowed"', '"never"').replace('provider = "anthropic"', 'provider = "ollama"'), encoding="utf-8")
        assert not any("photo" in b for b in build_input(con, Config.load(sim_home), D, "roast", 1, sim_home)["beats"])
    finally:
        con.close()


def test_photo_caption_is_in_the_schema_and_fact_checked(sim_home):
    simulate(sim_home, "screenshot-day", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), episode=False)
    con = db.connect(Paths(sim_home).db)
    try:
        inp = build_input(con, Config.load(sim_home), D, "roast", 1, sim_home)
    finally:
        con.close()
    from pipestory.narrator.template import template_episode

    ep = template_episode(inp)
    ep["acts"][0]["photo_caption"] = "the query that started it"
    assert schema_errors(ep) == [] and facts.check_episode(ep, inp) == []
    ep["acts"][0]["photo_caption"] = "4711 tabs of regret"
    assert any("photo_caption" in e for e in facts.check_episode(ep, inp))


def test_remove_photo_puts_the_card_back_and_it_never_returns(sim_home, capsys):
    ep = build(sim_home)
    shot = next(p for p in ep["photos"] if p["kind"] == "shot")
    assert main(["photos", "remove", "--date", D.isoformat(), "--shot", shot["shot_id"]]) == 0
    res = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert res["removed"] and res["episodes_updated"] >= 1
    ep2 = json.loads((Paths(sim_home).episodes / f"{D}.json").read_text(encoding="utf-8"))
    beat = [p for p in ep2["photos"] if p["beat_id"] == shot["beat_id"]]
    assert beat and beat[0]["source"] == "card"
    assert shot["shot_id"] not in json.dumps(ep2)
    # a rebuild does not pick it again (the file is gone and it is on the removed list)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    ep3 = json.loads((Paths(sim_home).episodes / f"{D}.json").read_text(encoding="utf-8"))
    assert shot["shot_id"] not in json.dumps(ep3)
    assert main(["photos", "list", "--date", D.isoformat()]) == 0


def test_screenshots_on_off_keeps_the_other_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    assert settings.save(tmp_path, settings.defaults() | {"profile": {"name": "Budi"}})["ok"]
    assert main(["screenshots", "on"]) == 0
    capsys.readouterr()
    c = Config.load(tmp_path)
    assert c.screenshots["enabled"] is True and c.profile["name"] == "Budi"
    assert main(["screenshots", "status"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["enabled"] is True
    assert main(["screenshots", "off"]) == 0
    assert Config.load(tmp_path).screenshots["enabled"] is False
    _, err = settings.validate({"screenshots": {"max_per_day": 0, "ocr_to_storyteller": "cloud"}})
    assert set(err) == {"screenshots.max_per_day", "screenshots.ocr_to_storyteller"}
