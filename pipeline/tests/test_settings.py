"""Settings and health API used by the app (JSON over the CLI)."""

import io
import json
import sys
import tomllib

import pytest

from pipestory import cli, settings
from pipestory.config import Config


def call(capsys, monkeypatch, argv, stdin=None):
    if stdin is not None:
        data = json.dumps(stdin).encode() if not isinstance(stdin, (bytes, str)) else (stdin.encode() if isinstance(stdin, str) else stdin)
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))
    code = cli.main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out.strip().splitlines()[-1])


def test_show_defaults_without_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    code, d = call(capsys, monkeypatch, ["config", "show"])
    assert code == 0 and d["exists"] is False and d["ok"] is True
    assert d["values"]["llm"]["provider"] == "ollama" and d["values"]["narrator"]["default_voice"] == "roast"
    assert d["data_home"] == str(tmp_path)


def test_show_broken_file_reports_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    (tmp_path / "pipestory.toml").write_text("[llm]\nprovider = ollama\n")
    code, d = call(capsys, monkeypatch, ["config", "show"])
    assert code == 0 and d["ok"] is False and "line 2" in d["error"]
    code, r = call(capsys, monkeypatch, ["config", "reset"])
    assert r["ok"] and r["backup"] and "provider = ollama" in open(r["backup"]).read()
    code, d = call(capsys, monkeypatch, ["config", "show"])
    assert d["ok"] is True


def test_save_validates_fields(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    bad = {
        "timezone": "Asia/Jakarta",
        "day_start": "4am",
        "work_allowlist_domains": ["https://my product.com"],
        "llm": {"provider": "openai_compatible", "base_url": "localhost:20128", "model": "", "api_key_env": "MY KEY"},
        "narrator": {"default_voice": "pirate"},
    }
    code, r = call(capsys, monkeypatch, ["config", "save"], bad)
    assert code == 2 and not r["ok"]
    assert set(r["errors"]) == {"timezone", "day_start", "work_allowlist_domains", "llm.base_url", "llm.model", "llm.api_key_env", "narrator.default_voice"}
    assert not (tmp_path / "pipestory.toml").exists()


def test_save_writes_utf8_without_bom_and_keeps_unknown_keys(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    (tmp_path / "pipestory.toml").write_bytes(
        b'\xef\xbb\xbfpoll_seconds = 5\n[llm]\nprovider = "ollama"\napi_key_env = "OLD"\nnum_ctx = 4096\n[screenshots]\nenabled = false\n'
    )
    vals = {
        "timezone": "+07:00",
        "denylist_domains": "mybank.co.id\nhttps://Bank.example.com/login",
        "stories_dir": r"C:\Users\Budi\Obsidian\PipeStory",
        "profile": {"name": "Budi \u201cB\u201d", "inside_jokes": ["nothing named FINAL is ever final"], "avoid_topics": "salary, my manager"},
        "llm": {"provider": "openai_compatible", "base_url": "http://localhost:20128/v1/", "model": "cc/claude-sonnet-5-5", "allow_cloud": True},
        "narrator": {"default_voice": "noir"},
    }
    code, r = call(capsys, monkeypatch, ["config", "save"], vals)
    assert code == 0 and r["ok"], r
    raw = (tmp_path / "pipestory.toml").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw
    t = tomllib.loads(raw.decode())
    assert t["poll_seconds"] == 5 and t["screenshots"]["enabled"] is False  # unknown keys kept, screenshots stay off (M5: a known section)
    # 0.10.1: each provider's settings in its own table; the flat keys are gone
    assert t["llm"]["num_ctx"] == 4096 and t["llm"]["provider"] == "openai_compatible" and t["llm"]["allow_cloud"] is True
    assert t["llm"]["openai_compatible"] == {"base_url": "http://localhost:20128/v1", "model": "cc/claude-sonnet-5-5"}
    assert not {"base_url", "model", "api_key_env"} & set(t["llm"])  # cleared field does not come back
    assert t["denylist_domains"] == ["mybank.co.id", "bank.example.com"]
    assert t["stories_dir"] == r"C:\Users\Budi\Obsidian\PipeStory"
    assert t["profile"]["avoid_topics"] == ["salary", "my manager"]
    assert (tmp_path / "pipestory.toml.bak").exists()
    assert Config.load(tmp_path).narrator == {"default_voice": "noir", "id_register": "auto"}


def test_round_trip_every_default():
    text = settings.to_toml(settings.defaults())
    assert Config.from_dict(tomllib.loads(text)).day_start == "04:00"


def test_llm_check_on_unsaved_values(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    code, r = call(capsys, monkeypatch, ["llm-check", "--json", "--stdin"], {"llm": {"provider": "none"}})
    assert code == 0 and r["ok"] and "template" in r["message"]
    code, r = call(capsys, monkeypatch, ["llm-check", "--json", "--stdin"], {"provider": "openai_compatible", "base_url": "http://localhost:20128/v1", "model": "x"})
    assert code == 3 and r["is_cloud"] is True  # localhost router still needs allow_cloud


def test_llm_models_from_mock_server(tmp_path, monkeypatch, capsys):
    from mock_openai_server import serve

    srv, port = serve()
    try:
        monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
        code, r = call(capsys, monkeypatch, ["llm-models", "--stdin"], {"provider": "openai_compatible", "base_url": f"http://127.0.0.1:{port}/v1", "model": "m"})
        assert code == 0 and r["models"] == ["mock-model"]
    finally:
        srv.shutdown()
    code, r = call(capsys, monkeypatch, ["llm-models", "--stdin"], {"provider": "ollama", "base_url": f"http://127.0.0.1:{port}"})
    assert code == 1 and "not reachable" in r["message"]


def test_secret_store_round_trip(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    monkeypatch.setenv("PIPESTORY_SECRET_FILE", str(tmp_path / "secrets.json"))
    code, r = call(capsys, monkeypatch, ["secret", "set", "--provider", "anthropic"], "sk-ant-not-real\n")
    assert code == 0 and r["stored"]
    from pipestory.narrator.providers import LLMSettings, _api_key

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert _api_key(LLMSettings.from_config({"provider": "anthropic"}), required=True) == "sk-ant-not-real"
    code, r = call(capsys, monkeypatch, ["config", "show"])
    assert r["api_key_stored"]["anthropic"] is True
    assert "sk-ant" not in (tmp_path / "pipestory.toml").read_text() if (tmp_path / "pipestory.toml").exists() else True
    code, r = call(capsys, monkeypatch, ["secret", "delete", "--provider", "anthropic"])
    assert r["deleted"] is True


def test_none_provider_gives_template_episode(home):
    from datetime import date

    from pipestory.narrator.engine import build_episode
    from pipestory.run import run

    p = home / "pipestory.toml"
    p.write_text(p.read_text().split("[llm]")[0] + '[llm]\nprovider = "none"\n\n[notify]\ntoast = false\n')
    run(home, date(2026, 11, 27), episode=False, log=lambda *_: None)
    doc = build_episode(home, date(2026, 11, 27), log=lambda *_: None).doc
    assert doc["validation_status"] == "template" and "no storyteller is selected" in doc["fallback_reason"]


def test_health(home, monkeypatch, capsys):
    from pipestory.run import run
    from datetime import date

    run(home, date(2026, 11, 27), log=lambda *_: None)
    code, h = call(capsys, monkeypatch, ["health", "--json"])
    ids = {c["id"]: c for c in h["checks"]}
    assert set(ids) == {"settings", "today_data", "chrome", "llm", "screenshots", "last_run"}
    assert ids["settings"]["status"] == "ok" and ids["llm"]["status"] == "ok"
    assert ids["chrome"]["status"] == "ok" and "2 Chrome profile" in ids["chrome"]["detail"]
    assert ids["last_run"]["status"] == "ok" and "day 2026-11-27" in ids["last_run"]["detail"]
    assert ids["today_data"]["status"] == "fail" and ids["today_data"]["fix"]


def test_cloud_preview_and_approve(home, monkeypatch, capsys):
    from datetime import date

    from pipestory.run import run

    p = home / "pipestory.toml"
    p.write_text(p.read_text().split("[llm]")[0] + '[llm]\nprovider = "openai_compatible"\nbase_url = "http://localhost:20128/v1"\nmodel = "m"\nallow_cloud = true\n\n[notify]\ntoast = false\n')
    code, r = call(capsys, monkeypatch, ["cloud-preview", "--json"])
    assert r["payload"] is None and "Build a day first" in r["message"]
    run(home, date(2026, 11, 27), episode=False, log=lambda *_: None)
    code, r = call(capsys, monkeypatch, ["cloud-preview", "--json"])
    assert r["date"] == "2026-11-27" and r["approved"] is False and r["payload"]["leaves_this_pc"] is True
    assert "hunter2" not in json.dumps(r)
    code, r = call(capsys, monkeypatch, ["cloud-approve"])
    assert r["approved"]
    code, r = call(capsys, monkeypatch, ["config", "show"])
    assert r["cloud"] == {"is_cloud": True, "approved": True}
