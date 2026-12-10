"""Scrubber (PRD §7, FR-05). Applied in silver, before anything reaches gold,
the report, or (from M2) an LLM.

* URLs: query strings and fragments dropped, ID-like path segments masked,
  internal hosts and IP hosts replaced.
* Text: JWTs, bearer tokens, AWS keys and AWS_* values, bare vendor tokens (GitHub, OpenAI,
  Anthropic, Slack, Stripe, Google, GitLab), PEM private keys, card numbers (Luhn), 16-digit
  NIK, "PIN 1234", KEY=value secrets,
  emails, phone numbers, IP addresses and configured internal hostnames.

Every replacement is counted per rule so the report can show how much was
redacted without ever showing what."""

from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

from .patterns import glob

R_URL = re.compile(r"\b(?:https?|wss?|ftp)://[^\s<>\"'`]+", re.I)
R_URI_CREDS = re.compile(r"\b([a-z][a-z0-9+.-]{1,20})://[^\s/:@]+:[^\s@/]+@", re.I)
R_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")
R_BEARER = re.compile(r"\b(bearer|token|basic)\s+[A-Za-z0-9._~+/=-]{12,}", re.I)
R_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}\b")
R_AWS_VAR = re.compile(r"\b(AWS_[A-Z0-9_]+)\s*[=:]\s*(\"[^\"]*\"|'[^']*'|\S+)")
# KEY=value: env-style UPPER_CASE assignments, and secret-ish keys with = or :
R_ENV = re.compile(r"\b([A-Z][A-Z0-9_]{2,})=(\"[^\"]*\"|'[^']*'|[^\s&;,]+)")
_KEYWORDS = (
    r"pass(?:word|wd)?|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|client[_-]?secret|"
    r"auth|credential|session[_-]?id|sig(?:nature)?"
)
_STRONG = r"pass(?:word|wd)?|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|client[_-]?secret"
R_SECRET_KV = re.compile(
    rf"\b([A-Za-z0-9_.-]*(?:{_KEYWORDS})[A-Za-z0-9_.-]*)\s*(=)\s*(\"[^\"]*\"|'[^']*'|[^\s&;,]+)", re.I
)
R_SECRET_COLON = re.compile(
    rf"\b([A-Za-z0-9_.-]*(?:{_STRONG})[A-Za-z0-9_.-]*)\s*(:)\s*(\"[^\"]*\"|'[^']*'|[^\s&;,]+)", re.I
)
# Prose (notes, M4): "password Hunter2!", "the PIN is 4821", "kata sandinya itu Rahasia99"
R_SPOKEN_SECRET = re.compile(
    r"\b(pass(?:word|wd|code)?|pwd|pin|otp|secret|token|api key|kata ?sandi(?:nya)?|sandi(?:nya)?|kode otp)"
    r"((?:\s+(?:is|was|=|:|itu|adalah|nya))*\s*[:=]?\s+)([^\s]+)",
    re.I,
)
# Bare vendor tokens (no "token:" or KEY= in front): (rule, placeholder, pattern). Add a row
# and a case in tests/test_scrub.py::VENDOR for each new kind.
VENDOR_TOKENS = [
    ("github_token", "[github-token]", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("github_token", "[github-token]", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("openai_key", "[api-key]", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}")),
    ("anthropic_key", "[api-key]", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("slack_token", "[slack-token]", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("stripe_key", "[api-key]", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}")),
    ("google_key", "[api-key]", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("gitlab_token", "[gitlab-token]", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    # a PEM header, with its body up to the END line (or the end of the text) when there is one
    (
        "pem_key",
        "[private-key]",
        re.compile(r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE KEY|KEY BLOCK)-----(?:.*?-----END [A-Z0-9 ]*-----|.*)?", re.S),
    ),
]
# "PIN 482193", "PIN saya 482193", "my PIN is: 4821"
R_PIN = re.compile(
    r"\b(pin)((?:\s+(?:is|was|adalah|itu|saya|aku|gue|gw|ku|nya|baru|my|new|code|kode|atm))*\s*[:=]?\s+)\d{4,8}\b", re.I
)
R_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
R_NIK = re.compile(r"(?<!\d)[1-9]\d{15}(?!\d)")  # Indonesian NIK: 16 digits
R_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Not part of a longer dotted number (1.2.3.4.5), but a trailing ".md" or a sentence's
# full stop still ends an address: "notes-10.20.30.40.md" must be scrubbed too.
R_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)(?!\.\d)")
R_IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Fa-f:])")
R_PHONE = re.compile(r"(?<![\w])(\+?\(?\d[\d().\s-]{7,}\d)(?![\w])")
R_HOSTLIKE = re.compile(r"\b[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+\b")
R_DATE = re.compile(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}")

R_UUID = re.compile(r"^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$", re.I)
R_HEX = re.compile(r"^[0-9a-f]{12,}$", re.I)


def _valid_ipv4(s: str) -> bool:
    parts = s.split(".")
    return len(parts) == 4 and all(p.isdigit() and int(p) <= 255 for p in parts)


def _luhn(s: str) -> bool:
    d = [int(c) for c in s if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _is_ipv6(s: str) -> bool:
    groups = s.split(":")
    if "::" not in s and len(groups) < 6:
        return False  # avoid times like 10:30:00
    if "::" in s and len([g for g in groups if g]) < 2:
        return False
    return any(c.isalpha() for c in s) or len(groups) >= 6


def is_id_like(seg: str) -> bool:
    """A URL path segment that looks like an identifier rather than a word."""
    s = seg.strip()
    if not s:
        return False
    if s.isdigit():
        return len(s) >= 5
    if R_UUID.match(s):
        return True
    if R_HEX.match(s) and any(c.isdigit() for c in s):
        return True
    digits = sum(c.isdigit() for c in s)
    letters = sum(c.isalpha() for c in s)
    if len(s) >= 16 and digits >= 2 and letters >= 2 and "-" not in s.strip("-"):
        return True  # base64-ish tokens, not slug-words-like-this
    if len(s) >= 24 and digits >= 3:
        return True
    if len(s) >= 8 and digits / len(s) >= 0.5:
        return True
    return False


class Scrubber:
    def __init__(self, internal_hostnames: list[str] | None = None):
        self.internal = [h.strip().lower() for h in (internal_hostnames or []) if h.strip()]
        self.counts: Counter[str] = Counter()

    # -- hosts -------------------------------------------------------------
    def is_internal_host(self, host: str) -> bool:
        h = host.lower().rstrip(".")
        for p in self.internal:
            if "*" in p or "?" in p:
                if glob(p, h):
                    return True
            elif h == p or h.endswith("." + p):
                return True
        return False

    def scrub_host(self, host: str | None) -> str | None:
        if not host:
            return host
        h = host.lower()
        if _valid_ipv4(h) or (":" in h and _is_ipv6(h.strip("[]"))):
            self.counts["ip"] += 1
            return "[ip]"
        if self.is_internal_host(h):
            self.counts["internal_host"] += 1
            return "[internal-host]"
        return h

    # -- urls --------------------------------------------------------------
    def scrub_url(self, url: str | None) -> str | None:
        if not url:
            return url
        try:
            parts = urlsplit(url)
        except ValueError:
            self.counts["url_unparseable"] += 1
            return "[url]"
        if parts.query:
            self.counts["url_query"] += 1
        if parts.fragment:
            self.counts["url_fragment"] += 1
        host = parts.hostname or ""
        if parts.username or parts.password:
            self.counts["url_userinfo"] += 1
        shost = self.scrub_host(host) if host else ""
        port = f":{parts.port}" if parts.port and shost == host.lower() else ""
        segs = []
        for seg in parts.path.split("/"):
            if is_id_like(seg):
                self.counts["url_id_segment"] += 1
                segs.append(":id")
            else:
                segs.append(self._scrub_tokens(seg))
        path = "/".join(segs)
        scheme = parts.scheme.lower()
        return f"{scheme}://{shost}{port}{path}"

    # -- free text ---------------------------------------------------------
    def _sub(self, rx: re.Pattern[str], rule: str, repl, text: str) -> str:
        def f(m: re.Match[str]) -> str:
            r = repl(m) if callable(repl) else repl
            if r is None:
                return m.group(0)
            self.counts[rule] += 1
            return r

        return rx.sub(f, text)

    def _scrub_tokens(self, text: str) -> str:
        t = text
        t = self._sub(R_URI_CREDS, "uri_credentials", lambda m: f"{m.group(1)}://[credentials]@", t)
        t = self._sub(R_JWT, "jwt", "[jwt]", t)
        t = self._sub(R_BEARER, "bearer_token", lambda m: f"{m.group(1)} [token]", t)
        for rule, placeholder, rx in VENDOR_TOKENS:
            t = self._sub(rx, rule, placeholder, t)
        t = self._sub(R_AWS_KEY, "aws_key", "[aws-key]", t)
        t = self._sub(R_AWS_VAR, "aws_var", lambda m: f"{m.group(1)}=[redacted]", t)
        t = self._sub(R_SECRET_KV, "key_value", lambda m: f"{m.group(1)}{m.group(2)}[redacted]", t)
        t = self._sub(R_SECRET_COLON, "key_value", self._colon_secret, t)
        t = self._sub(R_SPOKEN_SECRET, "spoken_secret", self._spoken_secret, t)
        t = self._sub(R_ENV, "key_value", lambda m: None if m.group(2) == "[redacted]" else f"{m.group(1)}=[redacted]", t)
        t = self._sub(R_PIN, "pin", lambda m: f"{m.group(1)}{m.group(2)}[redacted]", t)
        t = self._sub(R_EMAIL, "email", "[email]", t)
        t = self._sub(R_IPV4, "ip", lambda m: "[ip]" if _valid_ipv4(m.group(0)) else None, t)
        t = self._sub(R_IPV6, "ip", lambda m: "[ip]" if _is_ipv6(m.group(0)) else None, t)
        t = self._sub(R_CARD, "card", lambda m: "[card]" if _luhn(m.group(0)) else None, t)
        t = self._sub(R_NIK, "nik", "[nik]", t)
        t = self._sub(R_PHONE, "phone", self._phone, t)
        if self.internal:
            t = self._sub(R_HOSTLIKE, "internal_host", lambda m: "[internal-host]" if self.is_internal_host(m.group(0)) else None, t)
        return t

    @staticmethod
    def _spoken_secret(m: re.Match[str]) -> str | None:
        raw = m.group(3)
        v = raw.rstrip(".,;:!?)\"'")
        trail = raw[len(v):]
        if not v or v.startswith("[") or len(v) < 4:
            return None
        looks = any(c.isdigit() for c in v) or (any(c.islower() for c in v) and any(c.isupper() for c in v[1:])) or any(not c.isalnum() for c in v)
        if not looks:
            return None
        return f"{m.group(1)}{m.group(2)}[redacted]{trail}"

    @staticmethod
    def _colon_secret(m: re.Match[str]) -> str | None:
        v = m.group(3).strip("\"'")
        if v.startswith("[") or not (len(v) >= 8 or any(c.isdigit() for c in v)):
            return None
        return f"{m.group(1)}: [redacted]"

    @staticmethod
    def _phone(m: re.Match[str]) -> str | None:
        s = m.group(1).strip()
        digits = sum(c.isdigit() for c in s)
        if digits < 9 or digits > 15 or R_DATE.search(s):
            return None
        if s[0] in "+0(" or (s.isdigit() and digits >= 10):
            return "[phone]"
        return None

    def scrub_text(self, text: str | None) -> str | None:
        if not text:
            return text
        out = self._sub(R_URL, "url", lambda m: self._url_in_text(m.group(0)), text)
        return self._scrub_tokens(out)

    def _url_in_text(self, raw: str) -> str:
        trail = ""
        while raw and raw[-1] in ".,);]":
            trail = raw[-1] + trail
            raw = raw[:-1]
        before = sum(self.counts.values())
        s = self.scrub_url(raw)
        if s == raw and sum(self.counts.values()) == before:
            return None  # unchanged: do not count
        return f"{s}{trail}"

    def total(self) -> int:
        return sum(self.counts.values())

    def stats(self) -> dict[str, int]:
        return dict(sorted(self.counts.items()))
