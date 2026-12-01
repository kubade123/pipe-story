#!/usr/bin/env python3
"""One place to set a release's version (docs/RELEASING.md).

v0.9.1 shipped saying 0.9.0 because only some files were bumped. This script writes
the version into every file that carries it, and CI (`--check-tag`) refuses a release
whose tag does not match them.

    python3 tools/bump_version.py desktop 0.10.0     # the Windows app + pipeline
    python3 tools/bump_version.py android 0.9.0      # the phone companion (versionCode too)
    python3 tools/bump_version.py show               # what every file says now
    python3 tools/bump_version.py check              # all files of a product agree
    python3 tools/bump_version.py check-tag v0.10.0-preview   # the tag equals the files

Tags: desktop `v<ver>` (stable) or `v<ver>-preview`; Android `v<ver>-android` or
`v<ver>-android-preview`. The app versions are plain semver (no `-preview`): the
channel is where a release is published, not part of its version, so version
comparison in the updaters is a plain numeric compare.
Android versionCode = major*10000 + minor*100 + patch (0.8.0 -> 800, 0.10.2 -> 1002).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
TAG = re.compile(r"^v(\d+\.\d+\.\d+)(-android)?(-preview)?$")


class VersionError(Exception):
    pass


def _rw(rel: str, pattern: str, new: str | None, flags: int = re.M) -> str:
    """Read (and with `new`, replace) the first group of `pattern` in a file."""
    p = ROOT / rel
    text = p.read_text(encoding="utf-8")
    m = re.search(pattern, text, flags)
    if not m:
        raise VersionError(f"{rel}: no version found ({pattern})")
    if new is not None:
        text = text[: m.start(1)] + new + text[m.end(1) :]
        p.write_text(text, encoding="utf-8", newline="")
    return m.group(1)


def _json_version(rel: str, new: str | None, lock: bool = False) -> str:
    """Top-level "version" (and a lock file's packages[""] one), formatting kept."""
    p = ROOT / rel
    old = json.loads(p.read_text(encoding="utf-8"))["version"]
    if new is not None:
        text = p.read_text(encoding="utf-8")
        text = re.sub(r'("version": ")[^"]+(")', lambda m: m.group(1) + new + m.group(2), text, count=2 if lock else 1)
        p.write_text(text, encoding="utf-8", newline="")
        if json.loads(text)["version"] != new:
            raise VersionError(f"{rel}: the first \"version\" is not the top-level one")
    return old


def _cargo_lock(rel: str, crate: str, new: str | None) -> str:
    return _rw(rel, r'^name = "' + re.escape(crate) + r'"\nversion = "([^"]+)"', new)


def version_code(v: str) -> int:
    m = SEMVER.match(v)
    if not m:
        raise VersionError(f"{v!r} is not MAJOR.MINOR.PATCH")
    major, minor, patch = (int(x) for x in m.groups())
    if minor > 99 or patch > 99:
        raise VersionError("minor and patch must be below 100 (versionCode)")
    return major * 10000 + minor * 100 + patch


# (label, getter/setter) per product; each takes `new` (None = read only)
def _desktop(new: str | None) -> dict[str, str]:
    return {
        "app/src-tauri/tauri.conf.json": _json_version("app/src-tauri/tauri.conf.json", new),
        "app/src-tauri/Cargo.toml": _rw("app/src-tauri/Cargo.toml", r'^\[package\][^\[]*?^version = "([^"]+)"', new, re.M | re.S),
        "app/src-tauri/Cargo.lock": _cargo_lock("app/src-tauri/Cargo.lock", "pipestory-app", new),
        "app/package.json": _json_version("app/package.json", new),
        "app/package-lock.json": _json_version("app/package-lock.json", new, lock=True),
        "pipeline/pyproject.toml": _rw("pipeline/pyproject.toml", r'^\[project\][^\[]*?^version = "([^"]+)"', new, re.M | re.S),
        "pipeline/pipestory/__init__.py": _rw("pipeline/pipestory/__init__.py", r'^__version__ = "([^"]+)"', new),
    }


def _android(new: str | None) -> dict[str, str]:
    conf = "mobile/src-tauri/tauri.conf.json"
    got = {
        conf: _json_version(conf, new),
        f"{conf} (versionCode)": _rw(conf, r'"versionCode": (\d+)', None if new is None else str(version_code(new))),
    }
    got.update({
        "mobile/src-tauri/Cargo.toml": _rw("mobile/src-tauri/Cargo.toml", r'^\[package\][^\[]*?^version = "([^"]+)"', new, re.M | re.S),
        "mobile/src-tauri/Cargo.lock": _cargo_lock("mobile/src-tauri/Cargo.lock", "pipestory-companion", new),
        "mobile/package.json": _json_version("mobile/package.json", new),
        "mobile/package-lock.json": _json_version("mobile/package-lock.json", new, lock=True),
    })
    return got


PRODUCTS = {"desktop": _desktop, "android": _android}


def current(product: str) -> dict[str, str]:
    return PRODUCTS[product](None)


def check(product: str) -> str:
    """The one version every file of `product` agrees on (else VersionError)."""
    files = current(product)
    code = {k: v for k, v in files.items() if k.endswith("(versionCode)")}
    plain = {k: v for k, v in files.items() if k not in code}
    versions = set(plain.values())
    if len(versions) != 1:
        raise VersionError(f"{product} files disagree: " + ", ".join(f"{k}={v}" for k, v in plain.items()))
    v = versions.pop()
    if not SEMVER.match(v):
        raise VersionError(f"{product} version {v!r} is not MAJOR.MINOR.PATCH")
    for k, c in code.items():
        if int(c) != version_code(v):
            raise VersionError(f"{k} is {c}, expected {version_code(v)} for {v}")
    return v


def parse_tag(tag: str) -> tuple[str, str, str]:
    """`v0.10.0-preview` -> ("desktop", "0.10.0", "preview")."""
    m = TAG.match(tag.strip())
    if not m:
        raise VersionError(f"{tag!r} is not a release tag (v1.2.3, v1.2.3-preview, v1.2.3-android, v1.2.3-android-preview)")
    return ("android" if m.group(2) else "desktop", m.group(1), "preview" if m.group(3) else "stable")


def check_tag(tag: str) -> tuple[str, str, str]:
    product, version, channel = parse_tag(tag)
    have = check(product)
    if have != version:
        raise VersionError(f"tag {tag} says {version} but the {product} files say {have}; run tools/bump_version.py {product} {version}")
    return product, version, channel


def bump(product: str, new: str) -> None:
    if not SEMVER.match(new):
        raise VersionError(f"{new!r} is not MAJOR.MINOR.PATCH (no -preview: the channel is the tag's)")
    if product == "android":
        version_code(new)
    PRODUCTS[product](new)
    check(product)


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] in PRODUCTS:
            bump(argv[0], argv[1])
            print(f"{argv[0]} -> {argv[1]}")
            for k, v in current(argv[0]).items():
                print(f"  {k}: {v}")
            return 0
        if argv == ["show"]:
            for prod in PRODUCTS:
                for k, v in current(prod).items():
                    print(f"{prod:8} {k}: {v}")
            return 0
        if argv == ["check"]:
            for prod in PRODUCTS:
                print(f"{prod}: {check(prod)}")
            return 0
        if len(argv) == 2 and argv[0] == "check-tag":
            product, version, channel = check_tag(argv[1])
            print(json.dumps({"product": product, "version": version, "channel": channel}))
            return 0
    except VersionError as e:
        print(f"version check failed: {e}", file=sys.stderr)
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
