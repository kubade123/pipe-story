"""Write like me (docs/I18N.md): the owner's own way of talking, local only. Uses a short
fictional sample (tests/fixtures/style/fictional-id.txt), never a real one."""

import json
from datetime import date
from pathlib import Path

from pipestory import style
from pipestory.config import Config
from pipestory.narrator import facts
from pipestory.narrator.engine import build_episode, owner_style, register, system_prompt
from pipestory.run import run
from pipestory.scrub import Scrubber

SAMPLE = (Path(__file__).parent / "fixtures" / "style" / "fictional-id.txt").read_text(encoding="utf-8")
D = date(2026, 11, 27)


def _lang_id(home):
    p = home / "pipestory.toml"
    p.write_text(p.read_text(encoding="utf-8") + '\n[language]\napp = "en"\nstories = "id"\n', encoding="utf-8")


def test_card_and_excerpts_are_scrubbed_and_masked(home):
    style.save(home, "id", SAMPLE)
    st = style.for_prompt(home, "id", Scrubber([]), ["test"])
    c = st["card"]
    assert c["self"] == "gue" and c["address"] == "lo" and c["code_switching"] in ("light", "heavy")
    assert {"sih", "lah", "nih"} <= set(c["fillers"]) and any("honest" in p or "kind of" in p for p in c["english_phrases"])
    assert len(st["excerpts"]) <= 3 and all(len(e.split()) <= 25 for e in st["excerpts"])
    blob = json.dumps(st, ensure_ascii=False)
    assert "fiksi.contoh@example.com" not in blob and "@contoh_fiksi" not in blob
    assert (home / "style" / "id.card.json").exists()  # computed once per text
    assert style.clean("Kemarin gue ketemu Budi di kantor", Scrubber([])) == "Kemarin gue ketemu [nama] di kantor"


def test_prompt_block_is_style_only_and_delimited(home):
    style.save(home, "id", SAMPLE)
    st = style.for_prompt(home, "id", Scrubber([]))
    text, ver = system_prompt("roast", "id", reg="gue-lo", style=st)
    assert ver.endswith("+gue-lo+style") and text.count("<<<STYLE") == 1 and text.count("STYLE>>>") == 1
    assert "NOT facts" in text and "code-switching" in text
    coach = system_prompt("coach", "id", style=st)[0]
    assert "Keep your own character" in coach and '"gue"/"lo"' in coach
    # copying the owner's words into the episode is rejected like copying the instructions
    ep = {"hook": st["excerpts"][0], "acts": []}
    assert facts.echo_errors(ep, text)


def test_register_auto_and_toggle(home):
    cfg = Config.load(home)
    assert register(cfg, home) == "aku-kamu"
    style.save(home, "id", SAMPLE)
    assert register(cfg, home) == "gue-lo"  # the sample says "gue"
    cfg.narrator = {"id_register": "aku-kamu"}
    assert register(cfg, home) == "aku-kamu"  # an explicit choice wins
    style.set_for(home, "noir", False)
    assert owner_style(home, cfg, "roast", "id") and owner_style(home, cfg, "noir", "id") is None


def test_episode_uses_the_style_but_never_stores_it(home):
    _lang_id(home)
    style.save(home, "id", SAMPLE)
    assert run(home, D, log=lambda *a: None) == 0
    doc = json.loads((home / "episodes" / f"{D}.json").read_text(encoding="utf-8"))
    assert doc["prompt_version"].endswith("+gue-lo+style")
    payload = next(p for p in (home / "logs" / "prompts" / str(D)).glob("*-payload.json") if "-mode-" not in p.name).read_text(encoding="utf-8")
    assert "<<<STYLE" in payload  # what a cloud storyteller would receive is in the approved payload
    for f in [*(home / "episodes").rglob("*.json"), *(home / "stories").rglob("*.md")]:
        t = f.read_text(encoding="utf-8")
        assert "kewalahan" not in t and "STYLE" not in t, f
    # a new sample makes a new episode (input hash)
    style.save(home, "id", SAMPLE.replace("kewalahan", "capek"))
    assert build_episode(home, D, toast=False, log=lambda *a: None).action == "generated"


def test_cli(home, monkeypatch, capsys):
    import io
    import sys

    from pipestory import cli

    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(SAMPLE.encode()), encoding="utf-8"))
    assert cli.main(["style", "save", "--lang", "id"]) == 0
    capsys.readouterr()
    assert cli.main(["style", "show", "--lang", "id"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["card"]["self"] == "gue" and out["path"].endswith("id.md")
    assert cli.main(["style", "delete", "--lang", "id"]) == 0
    assert not (home / "style" / "id.md").exists()
