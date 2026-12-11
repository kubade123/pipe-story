"""I2: the morning episode always gets built, or you are told plainly why not.

* `with_retries` retries a build a few times with growing waits (network or LLM
  hiccups, a locked database, a crash).
* `record` / `clear` / `read` keep `last_build_failure.json` in the data folder; the
  Health page and Home show it, with a "Try again" button.
* `plain` turns a raw error into one calm sentence (the raw text stays in `details`).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

RETRY_DELAYS = (30, 120, 300)  # seconds waited before tries 2, 3 and 4
FILE = "last_build_failure.json"

_NETWORK = ("timed out", "timeout", "unreachable", "connection", "cannot reach", "did not answer", "name or service", "network", "dns", "http 5", "http 429", "rate limit", "overloaded")
_LLM = ("[llm]", "provider", "api key", "credit", "model", "narrator", "ollama", "anthropic", "openai", "fact validation")
_LOCKED = ("locked", "lock on file", "being used by another process", "could not set lock")


def kind_of(reason: str) -> str:
    """network | llm | locked | other - for the plain sentence and for deciding to retry."""
    r = (reason or "").lower()
    if any(k in r for k in _LOCKED):
        return "locked"
    if any(k in r for k in _NETWORK):
        return "network"
    if any(k in r for k in _LLM):
        return "llm"
    return "other"


def plain(reason: str, template: bool = False) -> str:
    from . import i18n  # noqa: PLC0415

    kind = kind_of(reason)
    return i18n.t(f"cli.buildfail.{kind}" + ("_template" if template and kind != "locked" else ""))


def with_retries(attempt, delays=RETRY_DELAYS, sleep=time.sleep, log=print) -> tuple[bool, int, str]:
    """`attempt(n)` -> (ok, reason). Tries once, then once after each delay while it is
    not ok. An exception counts as a failed try. Returns (ok, tries, last reason)."""
    reason = ""
    tries = 0
    for n in range(len(delays) + 1):
        if n:
            log(f"build: try {n + 1} in {delays[n - 1]} s ({reason[:120]})")
            sleep(delays[n - 1])
        tries += 1
        try:
            ok, reason = attempt(n)
        except Exception as e:  # noqa: BLE001 - a crash is a failed try, not the end
            ok, reason = False, f"{type(e).__name__}: {e}"
        if ok:
            return True, tries, ""
    return False, tries, reason


def record(home: Path, day, tries: int, reason: str, template: bool = False) -> dict:
    doc = {
        "date": str(day),
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tries": tries,
        "kind": kind_of(reason),
        "template": template,  # an episode exists, but written from the template
        "reason": (reason or "")[:1500],
    }
    try:
        (Path(home) / FILE).write_text(json.dumps(doc, indent=1), encoding="utf-8")
    except OSError:
        pass
    return doc


def clear(home: Path) -> None:
    try:
        (Path(home) / FILE).unlink()
    except OSError:
        pass


def read(home: Path) -> dict | None:
    try:
        d = json.loads((Path(home) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("date") else None
