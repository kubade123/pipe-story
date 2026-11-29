"""Case-insensitive pattern rules shared with the collector (patterns.rs).

A pattern with `*` or `?` is a glob over the whole string. Otherwise app
patterns must equal the exe name, title patterns match as a substring, and
domain patterns match the domain or any subdomain of it."""

from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=512)
def _glob_re(pattern: str) -> re.Pattern[str]:
    out = []
    for ch in pattern.lower():
        out.append(".*" if ch == "*" else "." if ch == "?" else re.escape(ch))
    return re.compile("^" + "".join(out) + "$", re.S)


def _wild(p: str) -> bool:
    return "*" in p or "?" in p


def glob(pattern: str, text: str) -> bool:
    return bool(_glob_re(pattern).match(text.lower()))


def app_matches(patterns, exe: str | None) -> bool:
    if not exe:
        return False
    for p in patterns or []:
        p = p.strip()
        if p and (glob(p, exe) if _wild(p) else p.lower() == exe.lower()):
            return True
    return False


def title_matches(patterns, title: str | None) -> bool:
    if not title:
        return False
    low = title.lower()
    for p in patterns or []:
        p = p.strip()
        if p and (glob(p, title) if _wild(p) else p.lower() in low):
            return True
    return False


def domain_matches(patterns, domain: str | None) -> bool:
    if not domain:
        return False
    d = domain.lower().rstrip(".")
    for p in patterns or []:
        p = p.strip().lower().rstrip(".")
        if not p:
            continue
        if _wild(p):
            if glob(p, d):
                return True
        elif d == p or d.endswith("." + p):
            return True
    return False
