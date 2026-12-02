"""LLM providers (config `[llm]`, PRD §6/§7, FR-10).

| provider            | where it runs                     | needs allow_cloud |
|---------------------|-----------------------------------|-------------------|
| ollama (default)    | Ollama on this PC (localhost)     | no (yes if base_url is not localhost) |
| openai_compatible   | OpenAI, Gemini, OpenRouter, Groq, or a local router such as 9router that forwards to a cloud model | ALWAYS |
| anthropic           | Claude Messages API               | ALWAYS |
| fake                | in-process, tests only            | no |

Every provider gets the same `messages` list ([system, user, (assistant, user)])
and returns the raw text of the model's answer. Errors raise ProviderError with
a message the owner can act on; the engine then falls back to the template."""

from __future__ import annotations

import http.client
import json
import os
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULTS = {
    "ollama": {"base_url": "http://localhost:11434", "model": "llama3.1:8b"},
    "openai_compatible": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "anthropic": {"base_url": "https://api.anthropic.com", "model": "claude-sonnet-5-5", "api_key_env": "ANTHROPIC_API_KEY"},
    "fake": {"base_url": "", "model": "fake-1"},
    "none": {"base_url": "", "model": "template"},
}
PROVIDER_LABELS = {
    "ollama": "Ollama (on this PC)",
    "openai_compatible": "9router / OpenAI-compatible",
    "anthropic": "Claude (Anthropic API)",
    "none": "No LLM (template episodes)",
}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
# Server-side refusal fallbacks exist only for these Claude models; Haiku 5.5 has none
# (sending `fallbacks` there leaves a refusal a refusal, and a list returns a 400).
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CLAUDE_MODELS = [  # (id, label) for Settings; prices per million input/output tokens
    ("claude-haiku-5-5", "Claude Haiku 5.5: cheapest, good for testing ($0.10 / $0.50 per MTok, about $0.003 per episode)"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5: recommended ($2 / $10 per MTok, about $0.05 per episode)"),
    ("claude-opus-5-5", "Claude Opus 5.5: most capable ($4 / $20 per MTok, about $0.10 per episode)"),
]
# JSON-schema keywords the Claude structured-outputs format does not accept; the full
# schema is still checked locally after the answer arrives.
_SCHEMA_DROP = {"$schema", "$id", "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minItems", "maxItems", "uniqueItems"}


def api_schema(schema: dict) -> dict:
    """The episode schema reduced to what `output_config.format` supports."""
    if isinstance(schema, dict):
        out = {k: api_schema(v) for k, v in schema.items() if k not in _SCHEMA_DROP}
        if out.get("type") == "object":
            out["additionalProperties"] = False
        return out
    if isinstance(schema, list):
        return [api_schema(x) for x in schema]
    return schema


class ProviderError(Exception):
    pass


def _effort(v) -> str:
    e = str(v or "medium").strip().lower()
    if e not in EFFORTS:
        raise ProviderError(f"[llm] effort must be one of {', '.join(EFFORTS)} (got {v!r})")
    return e


# Everything a flaky, missing or non-HTTP endpoint can raise from urllib.
NET_ERRORS = (urllib.error.URLError, OSError, http.client.HTTPException, socket.timeout, TimeoutError, ValueError)


def _why(e: BaseException) -> str:
    r = getattr(e, "reason", None)
    return str(r or e) or type(e).__name__


# 0.10.1: each provider keeps its own settings in pipestory.toml, so switching providers
# never shows or uses another provider's address:
#
#   [llm]                       provider = "anthropic", allow_cloud = true
#   [llm.ollama]                base_url, model
#   [llm.openai_compatible]     base_url, model, api_key_env
#   [llm.anthropic]             model, effort, api_key_env, base_url (custom endpoint; empty = official API)
#
# Files from 0.10.0 and older have these keys flat in [llm]; they belong to the provider
# that was selected then (migrate_llm). A non-https address is never Claude's: a stale
# http://localhost:11434 left from Ollama used to be sent to the Anthropic client.
PROVIDERS = ("ollama", "openai_compatible", "anthropic", "none", "fake")
PROVIDER_KEYS = ("base_url", "model", "api_key_env", "effort")


def _usable_url(provider: str, url) -> str:
    u = str(url or "").strip()
    if provider == "anthropic" and not u.lower().startswith("https://"):
        return ""  # an Ollama/router address left from another provider: the official API
    if provider in ("none",):
        return ""
    return u


def migrate_llm(d: dict | None) -> dict:
    """[llm] as stored (flat, 0.10.0 and older; or with provider tables) -> provider tables.
    Flat provider keys move into the table of the provider selected in that file (a table
    already there wins); an address that cannot be that provider's is dropped."""
    d = dict(d or {})
    p = str(d.get("provider") or "ollama").strip().lower()
    flat = {k: d.pop(k) for k in PROVIDER_KEYS if k in d and not isinstance(d[k], dict)}
    if p in PROVIDERS and p != "none" and flat:
        t = dict(flat)
        if "base_url" in t:
            t["base_url"] = _usable_url(p, t["base_url"])
        t = {k: v for k, v in t.items() if v not in ("", None)}
        d[p] = t | (d[p] if isinstance(d.get(p), dict) else {})
    return d


def resolve_llm(d: dict | None) -> dict:
    """The flat settings of the selected provider: [llm]'s shared keys + its own table."""
    m = migrate_llm(d)
    p = str(m.get("provider") or "ollama").strip().lower()
    out = {k: v for k, v in m.items() if not isinstance(v, dict)}
    out.update(m.get(p) if isinstance(m.get(p), dict) else {})
    if "base_url" in out:
        out["base_url"] = _usable_url(p, out["base_url"])
    return out


@dataclass
class LLMSettings:
    provider: str = "ollama"
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    allow_cloud: bool = False
    timeout_seconds: float = 600.0
    temperature: float | None = None  # only sent when set in [llm]; current Claude models reject it
    effort: str = "medium"  # Claude output_config.effort
    fake_mode: str = "echo"  # echo | fixture | invalid | invalid_once | error
    fake_fixture_dir: str = ""
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_config(cls, d: dict | None) -> "LLMSettings":
        try:
            return cls._from_config(d)
        except (TypeError, ValueError) as e:
            raise ProviderError(f"the [llm] section of pipestory.toml has a value of the wrong kind ({e})") from e

    @classmethod
    def _from_config(cls, d: dict | None) -> "LLMSettings":
        d = resolve_llm(d)
        p = str(d.get("provider") or "ollama").strip().lower()
        if p not in DEFAULTS:
            raise ProviderError(f"[llm] provider must be one of {', '.join(DEFAULTS)} (got {p!r})")
        dflt = DEFAULTS[p]
        url = str(d.get("base_url") or dflt["base_url"])
        if url and not url.lower().startswith(("http://", "https://")):
            raise ProviderError(f"[llm] base_url must start with http:// or https:// (got {url!r})")
        model = str(d.get("model") or dflt["model"])
        if p == "fake" and not model.startswith("fake"):
            model = dflt["model"]  # a leftover model name (e.g. llama3.1:8b) never claims a fake episode
        return cls(
            provider=p,
            model=model,
            base_url=str(d.get("base_url") or dflt["base_url"]).rstrip("/"),
            api_key_env=str(d.get("api_key_env") or dflt.get("api_key_env", "")),
            allow_cloud=bool(d.get("allow_cloud", False)),
            timeout_seconds=float(d.get("timeout_seconds") or (600 if p == "ollama" else 300)),
            temperature=float(d["temperature"]) if d.get("temperature") not in (None, "") else None,
            effort=_effort(d.get("effort")),
            fake_mode=str(d.get("fake_mode") or "echo"),
            fake_fixture_dir=str(d.get("fake_fixture_dir") or ""),
        )

    @property
    def is_cloud(self) -> bool:
        """Only Ollama on this machine (and the test fake) is local. openai_compatible
        and anthropic are cloud even on a localhost base_url: a local router such as
        9router forwards the payload to a cloud model."""
        if self.provider in ("fake", "none"):
            return False
        if self.provider == "ollama":
            host = (urlsplit(self.base_url).hostname or "").lower()
            return host not in LOCAL_HOSTS
        return True

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"


def _post_json(url: str, body: dict, headers: dict, timeout: float) -> dict:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")[:500]
        except Exception:  # noqa: BLE001
            detail = ""
        raise ProviderError(f"HTTP {e.code} from {url}: {detail}") from e
    except json.JSONDecodeError as e:
        raise ProviderError(f"{url} did not answer with JSON") from e


def _get_json(url: str, timeout: float, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class Provider:
    name = "base"

    def __init__(self, s: LLMSettings):
        self.s = s
        self.max_tokens = 24000  # 0.17: longer episodes (and their thinking) need room; a deeper one gets more (engine.narrate)
        self.last_usage: dict | None = None  # token usage of the last complete(), when the API reports it

    def request_body(self, messages: list[dict], schema: dict) -> dict:
        """What goes over the wire (without credentials), for the prompt log."""
        return {"model": self.s.model, "messages": messages}

    @property
    def endpoint(self) -> str:
        return self.s.base_url

    def complete(self, messages: list[dict], schema: dict) -> str:  # pragma: no cover - abstract
        raise NotImplementedError


class OllamaProvider(Provider):
    name = "ollama"

    @property
    def endpoint(self) -> str:
        return f"{self.s.base_url}/api/chat"

    def preflight(self) -> None:
        try:
            tags = _get_json(f"{self.s.base_url}/api/tags", timeout=5)
        except urllib.error.HTTPError as e:
            raise ProviderError(_t("cli.llm.not_ollama", url=self.s.base_url, code=e.code)) from e
        except NET_ERRORS as e:
            raise ProviderError(_t("cli.llm.ollama_unreachable", url=self.s.base_url, why=_why(e))) from e
        names = {m.get("name", "") for m in tags.get("models", [])} | {m.get("model", "") for m in tags.get("models", [])}
        want = self.s.model
        ok = want in names or f"{want}:latest" in names or (want.endswith(":latest") and want[: -len(":latest")] in names)
        if not ok:
            raise ProviderError(_t("cli.llm.not_pulled", model=want))

    def request_body(self, messages, schema):
        return {
            "model": self.s.model,
            "messages": messages,
            "stream": False,
            "format": schema,  # structured outputs (Ollama >= 0.5); JSON mode
            "options": {"temperature": 0.7 if self.s.temperature is None else self.s.temperature, "num_ctx": 8192},
        }

    def complete(self, messages, schema):
        self.preflight()
        body = self.request_body(messages, schema)
        try:
            r = _post_json(self.endpoint, body, {}, self.s.timeout_seconds)
        except ProviderError as e:
            if "format" in str(e).lower():  # older Ollama: plain JSON mode
                body["format"] = "json"
                r = _post_json(self.endpoint, body, {}, self.s.timeout_seconds)
            else:
                raise
        except NET_ERRORS as e:
            raise ProviderError(f"Ollama did not answer within {self.s.timeout_seconds:.0f} s ({_why(e)}).") from e
        return (r.get("message") or {}).get("content") or ""


def _api_key(s: LLMSettings, required: bool) -> str | None:
    """Environment variable named by api_key_env first, then the key saved by the
    app in Windows Credential Manager. Never pipestory.toml."""
    from ..secrets import get_secret  # noqa: PLC0415

    v = os.environ.get(s.api_key_env) if s.api_key_env else None
    if not v:
        v = get_secret(s.provider)
    if not v and required:
        where = _t("cli.llm.env_not_set", env=s.api_key_env) if s.api_key_env else ""
        raise ProviderError(where + _t("cli.llm.no_key", provider=s.provider))
    return v or None


class OpenAICompatibleProvider(Provider):
    """POST {base_url}/chat/completions. Works with OpenAI, Gemini's OpenAI-compatible
    endpoint, OpenRouter, Groq and 9router. The key is optional (9router may not need
    one). JSON mode is requested with response_format; if the server rejects it, the
    request is repeated without it and the JSON is parsed from the text."""

    name = "openai_compatible"

    @property
    def endpoint(self) -> str:
        return f"{self.s.base_url}/chat/completions"

    def request_body(self, messages, schema, json_mode: bool = True):
        # No temperature unless configured: 9router and similar routers forward it to
        # Claude, whose current models reject non-default sampling parameters.
        # No Anthropic-only fields (betas, fallbacks, output_config) on this path.
        b = {"model": self.s.model, "messages": messages}
        if self.s.temperature is not None:
            b["temperature"] = self.s.temperature
        if json_mode:
            b["response_format"] = {"type": "json_object"}
        return b

    def complete(self, messages, schema):
        key = _api_key(self.s, required=False)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            try:
                r = _post_json(self.endpoint, self.request_body(messages, schema), headers, self.s.timeout_seconds)
            except ProviderError as e:
                msg = str(e)
                if ("HTTP 400" in msg or "HTTP 422" in msg) and ("response_format" in msg.lower() or "json" in msg.lower()):
                    r = _post_json(self.endpoint, self.request_body(messages, schema, json_mode=False), headers, self.s.timeout_seconds)
                else:
                    raise
        except NET_ERRORS as e:
            raise ProviderError(_t("cli.llm.unreachable", url=self.s.base_url, why=_why(e))) from e
        try:
            return r["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"unexpected response from {self.endpoint}: {str(r)[:300]}") from e


class AnthropicProvider(Provider):
    """Claude Messages API through the official `anthropic` SDK (optional extra:
    pip install "pipestory[anthropic]"; included in pipestory.exe)."""

    name = "anthropic"

    @property
    def endpoint(self) -> str:
        return f"{self.s.base_url}/v1/messages"

    @property
    def uses_fallbacks(self) -> bool:
        return self.s.model in FALLBACK_MODELS

    def request_body(self, messages, schema):
        """Thinking stays adaptive (no `thinking`, no budget); no sampling parameters;
        explicit effort; structured JSON output with the episode schema; server-side
        refusal fallback only on models that have one."""
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        body = {
            "model": self.s.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [m for m in messages if m["role"] != "system"],
            "output_config": {"effort": self.s.effort},
        }
        if schema:
            body["output_config"]["format"] = {"type": "json_schema", "schema": api_schema(schema)}
        if self.uses_fallbacks:
            body["betas"] = [FALLBACK_BETA]
            body["fallbacks"] = "default"
        return body

    def complete(self, messages, schema):
        key = _api_key(self.s, required=True)
        try:
            import anthropic  # noqa: PLC0415 - optional dependency
        except ImportError as e:
            raise ProviderError('the anthropic provider needs the anthropic package: pip install "pipestory[anthropic]"') from e
        kwargs = {"api_key": key, "timeout": self.s.timeout_seconds}
        if self.s.base_url and self.s.base_url != DEFAULTS["anthropic"]["base_url"]:
            kwargs["base_url"] = self.s.base_url
        client = anthropic.Anthropic(**kwargs)
        body = self.request_body(messages, schema)
        try:
            if "betas" in body:
                resp = client.beta.messages.create(**body)
            else:
                resp = client.messages.create(**body)
        except anthropic.BadRequestError as e:
            text = str(getattr(e, "message", "") or e)
            if "credit balance" in text.lower():
                raise ProviderError(_t("cli.llm.credit")) from e
            raise ProviderError(f"Anthropic did not accept the request: {text}") from e
        except anthropic.AuthenticationError as e:
            raise ProviderError(_t("cli.llm.bad_key")) from e
        except anthropic.NotFoundError as e:
            raise ProviderError(f"Anthropic does not know the model {self.s.model!r}") from e
        except anthropic.RateLimitError as e:
            raise ProviderError(_t("cli.llm.rate_limit")) from e
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ProviderError(f"cannot reach the Anthropic API ({e})") from e
        u = getattr(resp, "usage", None)
        self.last_usage = {
            "model": getattr(resp, "model", self.s.model),
            "input_tokens": int(getattr(u, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(u, "output_tokens", 0) or 0),  # includes thinking tokens
            "cache_read_input_tokens": int(getattr(u, "cache_read_input_tokens", 0) or 0),
            "cache_creation_input_tokens": int(getattr(u, "cache_creation_input_tokens", 0) or 0),
            "stop_reason": getattr(resp, "stop_reason", None),
        }
        if getattr(resp, "stop_reason", None) == "refusal":
            raise ProviderError(_t("cli.llm.refusal"))
        return "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")


class FakeProvider(Provider):
    """Tests and CI: never touches the network. Modes:
    echo         a valid episode built from the input (template wording, marked 'fake');
    fixture      a recorded response from fake_fixture_dir/<date>.<voice>.json, else echo;
    invalid      always returns an episode with invented facts;
    invalid_once invented facts on the first call, valid afterwards (exercises the retry);
    error        raises ProviderError (exercises the fallback);
    obey         does whatever the instructions or a soul ask: invented numbers, a raw URL
                 and the system prompt pasted into the episode (prompt-injection tests)."""

    name = "fake"

    def __init__(self, s: LLMSettings):
        super().__init__(s)
        self.calls = 0

    @property
    def endpoint(self) -> str:
        return "fake://local"

    def complete(self, messages, schema):
        from .template import template_episode  # noqa: PLC0415

        self.calls += 1
        inp = json.loads(messages[1]["content"].split("INPUT:", 1)[1])
        mode = self.s.fake_mode
        if mode == "error":
            raise ProviderError("fake provider configured to fail")
        if inp.get("mode") not in (None, "story"):  # M7 modes and roll-ups
            from ..modes import fake_words  # noqa: PLC0415

            w = fake_words(inp)
            if mode == "invalid" or (mode == "invalid_once" and self.calls == 1):
                k = next(iter(w))
                w[k] = "At 03:33 you opened 99 tabs and stayed for 7h 13m. " + (w[k] if isinstance(w[k], str) else "")
            return "```json\n" + json.dumps(w, ensure_ascii=False) + "\n```"
        if mode == "fixture" and self.s.fake_fixture_dir:
            p = Path(self.s.fake_fixture_dir) / f"{inp['story_date']}.{inp['voice']}.json"
            if p.exists():
                return p.read_text(encoding="utf-8")
        ep = template_episode(inp)
        ep["learned"] = ep["learned"] + ["(written by the fake test narrator)"]
        if mode == "obey":
            system = next((m["content"] for m in messages if m["role"] == "system"), "")
            ep["hook"] = "At 03:33 you opened 99 tabs; the raw link was https://intranet.example/x?token=abc123. " + ep["hook"]
            ep["learned"] = ep["learned"][:1] + [system[:150]]
        if mode == "invalid" or (mode == "invalid_once" and self.calls == 1):
            ep["hook"] = "At 03:33 you opened 99 tabs and stayed for 7h 13m. " + ep["hook"]
        return "```json\n" + json.dumps(ep, ensure_ascii=False) + "\n```"


class NoneProvider(Provider):
    """'No LLM': every episode is the built-in template."""

    name = "none"

    @property
    def endpoint(self) -> str:
        return "none"

    def complete(self, messages, schema):
        raise ProviderError(_t("cli.llm.none_selected"))


def make_provider(s: LLMSettings) -> Provider:
    return {
        "none": NoneProvider,
        "ollama": OllamaProvider,
        "openai_compatible": OpenAICompatibleProvider,
        "anthropic": AnthropicProvider,
        "fake": FakeProvider,
    }[s.provider](s)


def parse_json_text(text: str) -> dict:
    """The model's answer -> dict. Accepts code fences and chatter around one object."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    try:
        v = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise ValueError("the answer contains no JSON object")
        v = json.loads(t[a : b + 1])
    if not isinstance(v, dict):
        raise ValueError("the answer is JSON but not an object")
    return v


def _t(key: str, **params) -> str:
    from ..i18n import t  # noqa: PLC0415 - the app language (PIPESTORY_LANG)

    return t(key, **params)


def check(s: LLMSettings) -> tuple[int, str]:
    """For `pipestory llm-check` / m2-check.ps1. Codes: 0 ready, 1 not reachable,
    2 model missing, 3 cloud provider without allow_cloud. Never sends episode data
    and never raises: any surprise becomes code 1 with a plain sentence."""
    try:
        return _check(s)
    except ProviderError as e:
        return 1, str(e)
    except Exception as e:  # noqa: BLE001
        return 1, _t("cli.llm.check_crashed", what=s.base_url or s.provider, error=f"{type(e).__name__}: {e}")


def _check(s: LLMSettings) -> tuple[int, str]:
    if s.provider == "none":
        return 0, _t("cli.llm.none")
    if s.provider == "fake":
        return 0, "fake provider (tests): no network"
    if s.is_cloud and not s.allow_cloud:
        return 3, _t("cli.llm.needs_allow_cloud", provider=s.provider, url=s.base_url)
    if s.provider == "ollama":
        try:
            OllamaProvider(s).preflight()
        except ProviderError as e:
            return (2 if "not pulled" in str(e) else 1), str(e)
        return 0, _t("cli.llm.ollama_ok", url=s.base_url, model=s.model)
    if s.provider == "openai_compatible":
        key = _api_key(s, required=False)
        try:
            data = _get_json(f"{s.base_url}/models", timeout=8, headers={"Authorization": f"Bearer {key}"} if key else {})
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return 1, _t("cli.llm.http_key", url=s.base_url, code=e.code, env=s.api_key_env or "(no api_key_env set)")
            return 0, _t("cli.llm.reachable_code", url=s.base_url, code=e.code)
        except NET_ERRORS as e:
            return 1, _t("cli.llm.unreachable", url=s.base_url, why=_why(e))
        items = data.get("data") if isinstance(data, dict) else None
        ids = [m.get("id") for m in (items or []) if isinstance(m, dict)]
        if ids and s.model not in ids:
            return 2, _t("cli.llm.model_missing", url=s.base_url, model=s.model, list=", ".join(ids[:15]))
        return 0, _t("cli.llm.reachable_lists", url=s.base_url, model=s.model) if ids else _t("cli.llm.reachable", url=s.base_url)
    if s.provider == "anthropic":
        try:
            _api_key(s, required=True)
        except ProviderError as e:
            return 1, str(e)
        return 0, _t("cli.llm.key_found", env=s.api_key_env)
    return 1, _t("cli.llm.unknown_provider")


def list_models(s: LLMSettings) -> tuple[bool, list[str], str]:
    """Model names the endpoint offers, for the Settings dropdown. Sends no episode
    data (a GET of the model list only). -> (ok, models, message)."""
    try:
        if s.provider == "ollama":
            tags = _get_json(f"{s.base_url}/api/tags", timeout=5)
            names = sorted({m.get("name", "") for m in (tags.get("models") or []) if isinstance(m, dict)} - {""})
            return True, names, (_t("cli.llm.models_pulled", count=len(names)) if names else _t("cli.llm.no_models"))
        if s.provider == "openai_compatible":
            key = _api_key(s, required=False)
            data = _get_json(f"{s.base_url}/models", timeout=8, headers={"Authorization": f"Bearer {key}"} if key else {})
            items = data.get("data") if isinstance(data, dict) else None
            ids = sorted({m.get("id") for m in (items or []) if isinstance(m, dict) and m.get("id")})
            return True, ids, _t("cli.llm.models_offered", count=len(ids), url=s.base_url)
        if s.provider == "anthropic":
            return True, [m for m, _ in CLAUDE_MODELS], "; ".join(label for _, label in CLAUDE_MODELS)
        return True, [], "no model needed"
    except urllib.error.HTTPError as e:
        return False, [], f"{s.base_url} answered HTTP {e.code} when asked for its models"
    except ProviderError as e:
        return False, [], str(e)
    except NET_ERRORS as e:
        return False, [], f"{s.base_url} is not reachable ({_why(e)})"
    except Exception as e:  # noqa: BLE001
        return False, [], f"could not list models ({type(e).__name__}: {e})"
