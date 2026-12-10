"""0.10.1, owner's bug: "the address http://localhost:11434 always comes back after I chose
Claude". Each provider keeps its own settings ([llm.ollama], [llm.openai_compatible],
[llm.anthropic]); files with the old flat [llm] keys are migrated; the Anthropic client
never gets another provider's address."""

import tomllib

from pipestory import settings
from pipestory.config import Config
from pipestory.narrator.providers import LLMSettings, migrate_llm, resolve_llm

# a real pipestory.toml written by 0.10.0 after choosing Claude in a setup that started on Ollama
OLD = """timezone = "system"
day_start = "04:00"
work_allowlist_domains = ["github.com"]

[profile]
name = "Budi"

[llm]
provider = "anthropic"
model = "claude-haiku-5-5"
base_url = "http://localhost:11434"
api_key_env = "ANTHROPIC_API_KEY"
allow_cloud = true
effort = "medium"
timeout_seconds = 120

[narrator]
default_voice = "roast"
"""


def toml(home):
    return tomllib.loads((home / "pipestory.toml").read_text(encoding="utf-8"))


def test_anthropic_client_never_uses_the_old_ollama_address(tmp_path):
    (tmp_path / "pipestory.toml").write_text(OLD, encoding="utf-8")
    s = LLMSettings.from_config(Config.load(tmp_path).llm)
    assert s.provider == "anthropic" and s.base_url == "https://api.anthropic.com"
    assert s.model == "claude-haiku-5-5" and s.api_key_env == "ANTHROPIC_API_KEY" and s.timeout_seconds == 120
    # a real custom endpoint (https) is still used
    s = LLMSettings.from_config({"provider": "anthropic", "anthropic": {"base_url": "https://proxy.example/v1"}})
    assert s.base_url == "https://proxy.example/v1"


def test_migration_of_the_old_flat_file(tmp_path):
    (tmp_path / "pipestory.toml").write_text(OLD, encoding="utf-8")
    shown = settings.show(tmp_path)["values"]["llm"]
    assert shown["provider"] == "anthropic" and "base_url" not in shown
    assert shown["anthropic"] == {"model": "claude-haiku-5-5", "effort": "medium", "api_key_env": "ANTHROPIC_API_KEY", "base_url": ""}
    assert shown["ollama"]["base_url"] == "http://localhost:11434"  # Ollama's own, only on Ollama's page
    r = settings.save(tmp_path, settings.show(tmp_path)["values"])
    assert r["ok"], r
    llm = toml(tmp_path)["llm"]
    assert not {"base_url", "model", "api_key_env", "effort"} & set(llm), llm
    assert llm["anthropic"] == {"model": "claude-haiku-5-5", "effort": "medium", "api_key_env": "ANTHROPIC_API_KEY"}
    assert llm["timeout_seconds"] == 120 and llm["allow_cloud"] is True


def test_round_trip_and_switching_keeps_each_providers_values(tmp_path):
    v = settings.show(tmp_path)["values"]
    v["llm"]["ollama"] = {"base_url": "http://192.168.1.5:11434", "model": "qwen2.5:7b"}
    assert settings.save(tmp_path, v)["ok"]
    v = settings.show(tmp_path)["values"]
    v["llm"]["provider"], v["llm"]["allow_cloud"] = "anthropic", True
    v["llm"]["anthropic"]["model"] = "claude-sonnet-5-5"
    assert settings.save(tmp_path, v)["ok"]
    # after a restart: Claude has no address, Ollama still has its own
    v = settings.show(tmp_path)["values"]
    assert v["llm"]["provider"] == "anthropic" and v["llm"]["anthropic"]["base_url"] == ""
    assert v["llm"]["anthropic"]["model"] == "claude-sonnet-5-5"
    assert "localhost:11434" not in str(toml(tmp_path)["llm"]["anthropic"])
    # saving again (autosave of another field) works and changes nothing in [llm]
    before = toml(tmp_path)["llm"]
    v["profile"]["name"] = "Budi"
    assert settings.save(tmp_path, v)["ok"] and toml(tmp_path)["llm"] == before
    # back to Ollama: its address and model are still there
    v = settings.show(tmp_path)["values"]
    v["llm"]["provider"] = "ollama"
    assert settings.save(tmp_path, v)["ok"]
    s = LLMSettings.from_config(Config.load(tmp_path).llm)
    assert (s.base_url, s.model) == ("http://192.168.1.5:11434", "qwen2.5:7b")


def test_validation_asks_only_for_the_selected_provider():
    v = settings.defaults()
    v["llm"] = {"provider": "anthropic", "ollama": {"base_url": "", "model": ""}, "openai_compatible": {"base_url": "nope"}, "anthropic": {"model": "claude-haiku-5-5"}}
    _, errs = settings.validate(v)
    assert not [k for k in errs if k.startswith("llm.")], errs
    v["llm"]["provider"] = "ollama"
    _, errs = settings.validate(v)
    assert {"llm.base_url", "llm.model"} <= set(errs)
    v["llm"] = {"provider": "anthropic", "anthropic": {"base_url": "http://localhost:11434"}}  # typed in the custom endpoint
    _, errs = settings.validate(v)
    assert "llm.base_url" in errs


def test_resolve_and_migrate_helpers():
    assert migrate_llm({"provider": "ollama", "base_url": "http://h:1", "model": "m"}) == {"provider": "ollama", "ollama": {"base_url": "http://h:1", "model": "m"}}
    # a table already there wins over leftover flat keys
    assert migrate_llm({"provider": "ollama", "model": "old", "ollama": {"model": "new"}})["ollama"] == {"model": "new"}
    assert resolve_llm({"provider": "anthropic", "base_url": "http://localhost:11434"}) == {"provider": "anthropic"}
    assert resolve_llm({"provider": "none", "base_url": "http://x"}) == {"provider": "none"}
    assert resolve_llm({"provider": "fake", "fake_mode": "echo"}) == {"provider": "fake", "fake_mode": "echo"}


def test_tray_screenshot_toggle_works_for_claude_users(tmp_path):
    # before 0.10.1, show() filled in Ollama's address for Claude and the save behind the
    # tray's Screenshots on/off was refused ("Leave empty for the official Claude API")
    v = settings.show(tmp_path)["values"]
    v["llm"]["provider"], v["llm"]["allow_cloud"] = "anthropic", True
    assert settings.save(tmp_path, v)["ok"]
    assert settings.set_screenshots(tmp_path, True)["ok"]
    assert toml(tmp_path)["screenshots"]["enabled"] is True and toml(tmp_path)["llm"]["provider"] == "anthropic"
