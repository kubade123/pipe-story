"""Provider selection, cloud refusal and approval, and each provider's wire
format. No test touches the network: urlopen and the anthropic SDK are faked."""

import io
import json
import sys
import types
import urllib.error
from datetime import date
from pathlib import Path

import duckdb
import pytest

from pipestory.narrator import notify, providers
from pipestory.narrator.providers import LLMSettings, ProviderError, parse_json_text
from pipestory.run import run

D = date(2026, 11, 27)
FIX = Path(__file__).parent / "fixtures"
quiet = {"log": lambda *_: None}
RECORDED = (FIX / "llm" / "2026-11-27.roast.json").read_text()


def set_llm(home, **kv):
    p = home / "pipestory.toml"
    text = p.read_text().split("[llm]")[0]
    lines = "\n".join(f"{k} = {json.dumps(v)}" for k, v in kv.items())
    p.write_text(text + "[llm]\n" + lines + "\n\n[notify]\ntoast = false\n")


def doc(home):
    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    try:
        return json.loads(con.execute("SELECT episode_json FROM gold_episodes WHERE story_date = ?", [D]).fetchone()[0])
    finally:
        con.close()


class FakeHTTP:
    """Stands in for urllib.request.urlopen; records every request."""

    def __init__(self, routes):
        self.routes = routes  # list of (url_substring, callable(req) -> dict | Exception)
        self.requests = []

    def __call__(self, req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        body = json.loads(req.data.decode()) if getattr(req, "data", None) else None
        self.requests.append({"url": url, "body": body, "headers": dict(req.headers) if hasattr(req, "headers") else {}})
        for frag, fn in self.routes:
            if frag in url:
                r = fn(body)
                if isinstance(r, Exception):
                    raise r
                return io.BytesIO(json.dumps(r).encode())
        raise urllib.error.URLError("no route")


@pytest.fixture
def http(monkeypatch):
    def install(routes):
        f = FakeHTTP(routes)
        monkeypatch.setattr(providers.urllib.request, "urlopen", f)
        return f

    return install


# ------------------------------------------------------------ settings -----


def test_defaults_and_cloud_classification():
    s = LLMSettings.from_config({})
    assert (s.provider, s.model, s.base_url, s.allow_cloud, s.is_cloud) == ("ollama", "llama3.1:8b", "http://localhost:11434", False, False)
    assert LLMSettings.from_config({"provider": "ollama", "base_url": "http://gpu-box.lan:11434"}).is_cloud  # not this PC
    a = LLMSettings.from_config({"provider": "anthropic"})
    assert (a.model, a.api_key_env, a.is_cloud) == ("claude-sonnet-5-5", "ANTHROPIC_API_KEY", True)
    assert LLMSettings.from_config({"provider": "fake"}).is_cloud is False
    with pytest.raises(ProviderError):
        LLMSettings.from_config({"provider": "gpt-in-a-box"})


def test_localhost_openai_compatible_router_is_still_cloud():
    """9router on localhost forwards to a cloud model: it must need allow_cloud."""
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": "http://localhost:20128/v1", "model": "cc/claude-sonnet"})
    assert s.is_cloud is True
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": "http://127.0.0.1:1234/v1"})
    assert s.is_cloud is True


def test_parse_json_text():
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text('Here you go:\n{"a": {"b": 2}}\nEnjoy!') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        parse_json_text("no json here")


# ---------------------------------------------------- cloud refusal/approval


def test_cloud_refused_without_allow_cloud(home, http):
    set_llm(home, provider="openai_compatible", base_url="http://localhost:20128/v1", model="cc/claude-sonnet-5-5")
    net = http([])
    assert run(home, D, **quiet) == 0
    d = doc(home)
    assert d["validation_status"] == "template" and "allow_cloud = true" in d["fallback_reason"]
    assert net.requests == []  # nothing left the machine
    payload = next(p for p in (home / "logs" / "prompts" / "2026-11-27").glob("*-payload.json") if "-mode-" not in p.name)
    assert json.loads(payload.read_text())["leaves_this_pc"] is True


def test_anthropic_refused_without_allow_cloud(home, monkeypatch):
    set_llm(home, provider="anthropic")
    monkeypatch.setitem(sys.modules, "anthropic", None)  # would ImportError if touched
    run(home, D, **quiet)
    assert "allow_cloud" in doc(home)["fallback_reason"]


def test_first_cloud_run_needs_approval_then_remembers(home, http, monkeypatch):
    set_llm(home, provider="openai_compatible", base_url="http://localhost:20128/v1", model="cc/claude-sonnet-5-5", allow_cloud=True)
    net = http([("/chat/completions", lambda body: {"choices": [{"message": {"content": RECORDED}}]})])
    run(home, D, **quiet)
    d = doc(home)
    assert d["validation_status"] == "template" and "--approve-cloud" in d["fallback_reason"]
    assert net.requests == [] and not (home / "cloud_approval.json").exists()

    from pipestory.narrator.engine import build_episode

    r = build_episode(home, D, force=True, approve_cloud=True, log=lambda *_: None)
    assert r.doc["validation_status"] == "passed" and r.doc["title"] == "The Byzantine Morning"
    assert r.doc["provider"] == "openai_compatible" and r.doc["model"] == "cc/claude-sonnet-5-5"
    approval = json.loads((home / "cloud_approval.json").read_text())["approved"][0]
    assert approval["provider"] == "openai_compatible" and approval["base_url"] == "http://localhost:20128/v1"
    req = net.requests[-1]
    assert req["url"] == "http://localhost:20128/v1/chat/completions"
    assert req["body"]["response_format"] == {"type": "json_object"} and req["body"]["model"] == "cc/claude-sonnet-5-5"
    assert "Authorization" not in req["headers"]  # api_key_env is optional (9router)

    r = build_episode(home, D, voice="noir", log=lambda *_: None)  # approved once: no flag needed
    assert r.doc["provider"] == "openai_compatible" and "--approve-cloud" not in (r.doc["fallback_reason"] or "")


def test_openai_compatible_retries_without_response_format(home, http, monkeypatch):
    calls = []

    def route(body):
        calls.append(body)
        if "response_format" in body:
            return urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b'{"error": "response_format json_object is not supported"}'))
        return {"choices": [{"message": {"content": "Here is the episode:\n" + RECORDED}}]}

    http([("/chat/completions", route)])
    monkeypatch.setenv("ROUTER_KEY", "sk-test-not-real")
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": "http://x/v1", "model": "m", "api_key_env": "ROUTER_KEY"})
    text = providers.make_provider(s).complete([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], {})
    assert parse_json_text(text)["title"] == "The Byzantine Morning"
    assert "response_format" in calls[0] and "response_format" not in calls[1]


def test_openai_compatible_missing_named_key(monkeypatch):
    monkeypatch.delenv("NOPE_KEY", raising=False)
    s = LLMSettings.from_config({"provider": "openai_compatible", "api_key_env": "NOPE_KEY"})
    # a named but unset variable is not an error for openai_compatible (key optional) ...
    assert providers._api_key(s, required=False) is None
    # ... but anthropic needs it
    with pytest.raises(ProviderError, match="NOPE_KEY"):
        providers._api_key(LLMSettings.from_config({"provider": "anthropic", "api_key_env": "NOPE_KEY"}), required=True)


# --------------------------------------------------------------- ollama ----


def test_ollama_not_running(home, http):
    set_llm(home, provider="ollama")
    http([("/api/tags", lambda _: urllib.error.URLError("connection refused"))])
    run(home, D, **quiet)
    d = doc(home)
    assert d["validation_status"] == "template"
    assert "Ollama is not reachable at http://localhost:11434" in d["fallback_reason"] and "ollama.com" in d["fallback_reason"]


def test_ollama_model_not_pulled(home, http):
    set_llm(home, provider="ollama")
    http([("/api/tags", lambda _: {"models": [{"name": "mistral:latest"}]})])
    run(home, D, **quiet)
    assert "Run: ollama pull llama3.1:8b" in doc(home)["fallback_reason"]


def test_ollama_happy_path(home, http):
    set_llm(home, provider="ollama", model="llama3.1:8b")
    net = http(
        [
            ("/api/tags", lambda _: {"models": [{"name": "llama3.1:8b"}]}),
            ("/api/chat", lambda body: {"message": {"role": "assistant", "content": RECORDED}}),
        ]
    )
    run(home, D, **quiet)
    d = doc(home)
    assert d["validation_status"] == "passed" and d["model"] == "llama3.1:8b"
    chat = next(r["body"] for r in net.requests if r["body"] and "title" in (r["body"].get("format") or {}).get("required", []))  # the episode's request
    assert chat["stream"] is False and chat["format"]["required"][-1] == "title"  # JSON schema mode
    assert chat["messages"][0]["role"] == "system" and "NEVER invent facts" in chat["messages"][0]["content"]


# ------------------------------------------------------------ anthropic ----


def fake_anthropic(monkeypatch, stop_reason="end_turn", text=RECORDED, raise_on_create=None):
    """Stands in for the `anthropic` SDK: records which create was called and with what."""
    sent = {}

    class Err(Exception):
        def __init__(self, message="x"):
            super().__init__(message)
            self.message = message

    class APIStatusError(Err):
        status_code = 500

    class BadRequestError(APIStatusError):
        status_code = 400

    def make_create(kind):
        def create(**body):
            sent["kind"], sent["body"] = kind, body
            if raise_on_create:
                raise raise_on_create(mod)
            block = types.SimpleNamespace(type="text", text=text)
            return types.SimpleNamespace(stop_reason=stop_reason, content=[block])

        return create

    class Client:
        def __init__(self, **kw):
            sent["client"] = kw
            self.messages = types.SimpleNamespace(create=make_create("messages"))
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=make_create("beta")))

    mod = types.SimpleNamespace(
        Anthropic=Client,
        BadRequestError=BadRequestError,
        AuthenticationError=type("AuthenticationError", (APIStatusError,), {"status_code": 401}),
        NotFoundError=type("NotFoundError", (APIStatusError,), {"status_code": 404}),
        RateLimitError=type("RateLimitError", (APIStatusError,), {"status_code": 429}),
        APIStatusError=APIStatusError,
        APIConnectionError=type("APIConnectionError", (Err,), {}),
    )
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    return sent


MSGS = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "U"}]


def episode_schema():
    from pipestory.narrator.engine import load_schema

    return load_schema()


def test_anthropic_sonnet_request_uses_fallbacks(monkeypatch):
    sent = fake_anthropic(monkeypatch)
    s = LLMSettings.from_config({"provider": "anthropic"})
    out = providers.make_provider(s).complete(MSGS, episode_schema())
    assert parse_json_text(out)["title"] == "The Byzantine Morning"
    b = sent["body"]
    assert sent["kind"] == "beta"
    assert b["model"] == "claude-sonnet-5-5" and b["system"] == "SYS" and b["messages"] == [{"role": "user", "content": "U"}]
    assert b["betas"] == ["server-side-fallback-2026-07-01"] and b["fallbacks"] == "default"
    assert sent["client"]["api_key"] == "sk-ant-test-not-real"


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-haiku-4-5", "claude-sonnet-5"])
def test_anthropic_models_without_fallback(monkeypatch, model):
    """Haiku 5.5 has no server-side fallback: plain messages.create, no betas, no fallbacks."""
    sent = fake_anthropic(monkeypatch)
    s = LLMSettings.from_config({"provider": "anthropic", "model": model})
    providers.make_provider(s).complete(MSGS, episode_schema())
    b = sent["body"]
    assert sent["kind"] == "messages" and "betas" not in b and "fallbacks" not in b and b["model"] == model


@pytest.mark.parametrize("model", sorted(providers.FALLBACK_MODELS))
def test_fallback_models(monkeypatch, model):
    sent = fake_anthropic(monkeypatch)
    providers.make_provider(LLMSettings.from_config({"provider": "anthropic", "model": model})).complete(MSGS, episode_schema())
    assert sent["kind"] == "beta" and sent["body"]["fallbacks"] == "default"


def test_anthropic_effort_structured_output_no_sampling(monkeypatch):
    sent = fake_anthropic(monkeypatch)
    s = LLMSettings.from_config({"provider": "anthropic", "model": "claude-haiku-5-5", "effort": "low"})
    providers.make_provider(s).complete(MSGS, episode_schema())
    b = sent["body"]
    for banned in ("temperature", "top_p", "top_k", "thinking"):
        assert banned not in b
    assert b["output_config"]["effort"] == "low"
    fmt = b["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["required"][-1] == "title"
    text = json.dumps(fmt["schema"])
    for unsupported in ("minLength", "maxLength", "minimum", "maxItems", "minItems", "$schema"):
        assert unsupported not in text
    def objects(x):
        if isinstance(x, dict):
            if x.get("type") == "object":
                yield x
            for v in x.values():
                yield from objects(v)
        elif isinstance(x, list):
            for v in x:
                yield from objects(v)
    assert all(o.get("additionalProperties") is False for o in objects(fmt["schema"]))
    # default effort is medium, set explicitly
    providers.make_provider(LLMSettings.from_config({"provider": "anthropic"})).complete(MSGS, episode_schema())
    assert sent["body"]["output_config"]["effort"] == "medium"
    with pytest.raises(ProviderError, match="effort"):
        LLMSettings.from_config({"provider": "anthropic", "effort": "turbo"})


def test_anthropic_credit_balance(monkeypatch):
    fake_anthropic(
        monkeypatch,
        raise_on_create=lambda mod: mod.BadRequestError("Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."),
    )
    with pytest.raises(ProviderError) as e:
        providers.make_provider(LLMSettings.from_config({"provider": "anthropic", "model": "claude-haiku-5-5"})).complete(MSGS, {})
    assert str(e.value) == "Anthropic says the account's credit balance is too low (Plans & Billing in the Anthropic Console)"


def test_anthropic_credit_balance_in_episode_is_the_fallback_reason(home, monkeypatch):
    fake_anthropic(monkeypatch, raise_on_create=lambda mod: mod.BadRequestError("Your credit balance is too low to access the Anthropic API."))
    set_llm(home, provider="anthropic", model="claude-haiku-5-5", allow_cloud=True)
    (home / "cloud_approval.json").write_text(json.dumps({"approved": [{"provider": "anthropic", "base_url": "https://api.anthropic.com"}]}))
    run(home, D, **quiet)
    d = doc(home)
    assert d["validation_status"] == "template"
    assert d["fallback_reason"] == "anthropic: Anthropic says the account's credit balance is too low (Plans & Billing in the Anthropic Console)"


def test_anthropic_refusal(monkeypatch):
    fake_anthropic(monkeypatch, stop_reason="refusal", text="")
    for model in ("claude-sonnet-5-5", "claude-haiku-5-5"):
        s = LLMSettings.from_config({"provider": "anthropic", "model": model})
        with pytest.raises(ProviderError, match="refusal"):
            providers.make_provider(s).complete(MSGS, {})


def test_openai_compatible_9router_body_has_no_anthropic_or_sampling_fields():
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": "http://localhost:20128/v1", "model": "cc/claude-haiku-5-5"})
    b = providers.make_provider(s).request_body(MSGS, episode_schema())
    assert set(b) == {"model", "messages", "response_format"}
    s = LLMSettings.from_config({"provider": "openai_compatible", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "temperature": 0.5})
    assert providers.make_provider(s).request_body(MSGS, {})["temperature"] == 0.5


def test_claude_model_list_has_haiku_first():
    ok, models, msg = providers.list_models(LLMSettings.from_config({"provider": "anthropic"}))
    assert models[0] == "claude-haiku-5-5" and "claude-sonnet-5-5" in models and "$0.10" in msg


# ---------------------------------------------------------------- toast ----


def test_toast_payload(tmp_path):
    d = {"story_date": "2026-11-27", "episode_no": 3, "title": "Tom & Jerry's <Day>", "dek": "a dek", "markdown_path": str(tmp_path / "x.md")}
    assert notify.click_target(d, True) == "pipestory://episode/2026-11-27"
    assert notify.click_target(d, False).startswith("file:")
    xml = notify.toast_xml(d, "pipestory://episode/2026-11-27")
    assert 'activationType="protocol"' in xml and "Episode 3: Tom &amp; Jerry's &lt;Day&gt;" in xml
    assert "''" in notify.powershell_script(xml)  # single quotes escaped for PowerShell


def test_toast_disabled_off_windows(monkeypatch):
    from pipestory.config import Config

    monkeypatch.setattr(notify.sys, "platform", "linux")
    assert notify.enabled(Config()) is False
    monkeypatch.setattr(notify.sys, "platform", "win32")
    assert notify.enabled(Config.from_dict({"notify": {"toast": False}})) is False
    monkeypatch.setenv("PIPESTORY_NO_TOAST", "1")
    assert notify.enabled(Config()) is False


def test_llm_check(home, http, capsys):
    from pipestory.cli import main

    set_llm(home, provider="ollama")
    http([("/api/tags", lambda _: {"models": [{"name": "mistral:latest"}]})])
    assert main(["llm-check"]) == 2
    assert "ollama pull llama3.1:8b" in capsys.readouterr().out
    set_llm(home, provider="openai_compatible", base_url="http://localhost:20128/v1", model="cc/claude")
    assert main(["llm-check"]) == 3  # localhost router still needs allow_cloud
    set_llm(home, provider="openai_compatible", base_url="http://localhost:20128/v1", model="cc/claude", allow_cloud=True)
    http([("/models", lambda _: {"data": [{"id": "cc/claude"}, {"id": "gh/gpt"}]})])
    assert main(["llm-check"]) == 0
    http([("/models", lambda _: urllib.error.URLError("refused"))])
    assert main(["llm-check"]) == 1 and "9router" in capsys.readouterr().out


def test_fake_provider_never_claims_a_configured_model():
    """Review of M4 screenshots: an episode written by the fake provider showed the
    configured 'llama3.1:8b' in its byline."""
    from pipestory.narrator.providers import LLMSettings

    assert LLMSettings.from_config({"provider": "fake", "model": "llama3.1:8b"}).model == "fake-1"
    assert LLMSettings.from_config({"provider": "fake", "model": "fake-2"}).model == "fake-2"
    assert LLMSettings.from_config({"provider": "ollama", "model": "llama3.1:8b"}).model == "llama3.1:8b"
