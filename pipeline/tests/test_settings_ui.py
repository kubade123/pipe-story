"""Settings must never say "fix the fields marked in red" without a visible red field
(owner's bug, 0.6). For realistic settings files (a fresh install, after the wizard,
files written by 0.2.3 to 0.6, stale values from earlier choices), saving what the app
loaded either works or every error names a field the app shows for those values
(app/src/lib/settings/fields.json, the same map the UI uses for its summary)."""

import json
import tomllib
from pathlib import Path

import pytest

from pipestory import settings

FIELDS = json.loads((Path(__file__).resolve().parents[2] / "app" / "src" / "lib" / "settings" / "fields.json").read_text(encoding="utf-8"))["fields"]


def shown(field: str, values: dict) -> bool:
    f = FIELDS.get(field)
    if not f:
        return False

    def get(path):
        v = values
        for k in path.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        return v

    return all(str(get(k) or "") in allowed for k, allowed in (f.get("when") or {}).items())


def ui_load(home) -> dict:
    """What Settings.svelte sends back after loading (its defaults for missing sections)."""
    v = settings.show(home)["values"]
    v.setdefault("app", {"autostart": True, "morning_time": "08:30"})
    v.setdefault("language", {"app": "auto", "stories": "same"})
    return v


V023 = '[profile]\nname = "Budi"\nrole = "data engineer"\n\n[llm]\nprovider = "ollama"\nmodel = "llama3.1:8b"\nbase_url = "http://localhost:11434"\nallow_cloud = false\n\n[narrator]\ndefault_voice = "roast"\n'
V03 = V023 + '\n[app]\nautostart = true\nmorning_time = "08:30"\n'
V04 = V03 + '\n[voice]\nenabled = true\nmax_minutes = 10\nwhisper_model = "small"\nkeep_audio_days = 30\n'
V05 = V04 + '\n[screenshots]\nenabled = false\nmax_per_day = 200\npolaroid_filter = true\nexclude_apps = []\nexclude_title_patterns = []\nocr_to_storyteller = "local_only"\n'
V06 = 'timezone = "system"\nday_start = "04:00"\nwork_allowlist_domains = ["github.com"]\n\n' + V05 + '\n[notify]\ntoast = true\n'
CASES = {
    "fresh install": None,
    "0.2.3": V023,
    "0.3": V03,
    "0.4": V04,
    "0.5": V05,
    "0.6": V06,
    "wizard, no LLM": V06.replace('provider = "ollama"', 'provider = "none"'),
    "BOM and CRLF from Notepad": "﻿" + V06.replace("\n", "\r\n"),
    # stale values of a provider that is no longer chosen: not shown, so never blocking
    "ollama with a stale effort and key variable": V06.replace('allow_cloud = false', 'allow_cloud = false\neffort = "turbo"\napi_key_env = "my key"'),
    "anthropic with the old Ollama address": V06.replace('provider = "ollama"', 'provider = "anthropic"').replace('model = "llama3.1:8b"', 'model = "claude-haiku-5-5"'),
    "9router without a model": V06.replace('provider = "ollama"', 'provider = "openai_compatible"').replace('model = "llama3.1:8b"', 'model = ""').replace("http://localhost:11434", "http://localhost:20128/v1"),
    "a broken time zone and morning time": V06.replace('timezone = "system"', 'timezone = "Mars/Base"').replace('morning_time = "08:30"', 'morning_time = "25:99"'),
    "a toml-only value of the wrong kind": V06 + "\nretention_bronze_days = \"30\"\n",
}


@pytest.mark.parametrize("name", list(CASES))
def test_every_error_is_visible(home, name):
    toml = home / "pipestory.toml"
    if CASES[name] is None:
        toml.unlink()
    else:
        toml.write_text(CASES[name], encoding="utf-8")
    values = ui_load(home)
    res = settings.save(home, values)
    if res["ok"]:
        return
    hidden = [f for f in res["errors"] if f != "_file" and not shown(f, values)]
    assert hidden == [], f"{name}: errors for fields the app does not show: {hidden} ({res['errors']})"
    assert all(f in FIELDS for f in res["errors"]), res["errors"]


def test_expected_outcomes(home):
    toml = home / "pipestory.toml"

    def save(text):
        toml.write_text(text, encoding="utf-8")
        return settings.save(home, ui_load(home))

    for ok_case in ("0.2.3", "0.3", "0.4", "0.5", "0.6", "wizard, no LLM", "BOM and CRLF from Notepad", "ollama with a stale effort and key variable"):
        assert save(CASES[ok_case])["ok"], ok_case
    # owner's bug (0.10.1): the Ollama address left from before choosing Claude neither
    # blocks saving nor stays in the file; Ollama keeps its own address in its table
    assert save(CASES["anthropic with the old Ollama address"])["ok"]
    llm = tomllib.loads(toml.read_text(encoding="utf-8"))["llm"]
    assert llm["provider"] == "anthropic" and "base_url" not in llm and "base_url" not in llm.get("anthropic", {})
    assert set(save(CASES["9router without a model"])["errors"]) == {"llm.model"}
    # a file the pipeline cannot read: the app shows "cannot be read" with Reset, and loads defaults
    toml.write_text(CASES["a broken time zone and morning time"], encoding="utf-8")
    assert settings.show(home)["ok"] is False
    # the same mistakes typed into the form are named
    v = ui_load(home)
    v["timezone"], v["app"]["morning_time"] = "Mars/Base", "25:99"
    assert set(settings.save(home, v)["errors"]) == {"timezone", "app.morning_time"}
    assert save(CASES["a toml-only value of the wrong kind"])["ok"]  # the app loads the defaults for it and saves a good file


def test_every_possible_error_has_a_field():
    bad = {
        "timezone": "Mars", "day_start": "99", "stories_dir": "rel", "denylist_domains": ["no way!"], "work_allowlist_domains": ["bad dom!"],
        "internal_hostnames": ["x y"], "profile": {"name": "x" * 300, "role": "x" * 300, "city": "x" * 300, "weekly_goal": "x" * 300},
        "narrator": {"default_voice": "nobody"}, "app": {"morning_time": "x"}, "voice": {"whisper_model": "huge", "keep_audio_days": 0},
        "screenshots": {"max_per_day": 0, "ocr_to_storyteller": "x"}, "language": {"app": "xx", "stories": "yy"},
        "llm": {"provider": "anthropic", "base_url": "http://x", "api_key_env": "a b", "effort": "turbo"},
    }
    _, errs = settings.validate(bad)
    missing = sorted(set(errs) - set(FIELDS))
    assert missing == [], f"errors without a place in the app: {missing}"
    _, errs = settings.validate({"llm": {"provider": "openai_compatible", "base_url": "nope", "model": ""}})
    assert {"llm.base_url", "llm.model"} <= set(errs)
