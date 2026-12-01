#!/usr/bin/env python3
"""Update feeds for the apps (docs/RELEASING.md).

Desktop: Tauri's static `latest.json` (version, notes, pub_date, platforms with the
NSIS installer's URL and its updater signature). Android: `android-latest.json`
(versionCode, APK URL, SHA-256, signing certificate SHA-256). Both carry the release
notes in English (`notes`) and Indonesian (`notes_id`), read from
docs/releases/<tag>.en.md and .id.md.

    python3 tools/release_feed.py desktop --version 0.10.0 --url URL --sig PipeStory-setup.exe.sig \\
        --notes docs/releases/v0.10.0-preview --release-url URL --out latest.json
    python3 tools/release_feed.py android --version 0.9.0 --apk PipeStory.apk --url URL \\
        --signer-sha256 HEX --notes docs/releases/v0.9.0-android-preview --release-url URL --out android-latest.json
    python3 tools/release_feed.py newer FEED.json VERSION   # exit 0 if VERSION is newer than the feed's
    python3 tools/release_feed.py notes docs/releases/v0.10.0-preview   # release body (EN + ID)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bump_version import version_code  # noqa: E402

PACKAGE = "app.pipestory.companion"


def read_notes(stem: str | None) -> dict[str, str]:
    """docs/releases/<tag>.<lang>.md -> {lang: text} (the first `# title` line is dropped)."""
    out: dict[str, str] = {}
    if not stem:
        return out
    base = Path(stem)
    for f in sorted(base.parent.glob(base.name + ".*.md")):
        lang = f.name[len(base.name) + 1 : -3]
        if not re.fullmatch(r"[a-z]{2}", lang):
            continue
        lines = f.read_text(encoding="utf-8").strip().splitlines()
        if lines and lines[0].startswith("# "):
            lines = lines[1:]
        out[lang] = "\n".join(lines).strip()
    return out


def title(stem: str) -> str:
    f = Path(stem + ".en.md")
    first = f.read_text(encoding="utf-8").splitlines()[0] if f.exists() else ""
    return first[2:].strip() if first.startswith("# ") else ""


def body(stem: str) -> str:
    n = read_notes(stem)
    parts = [n.get("en", "")]
    if n.get("id"):
        parts += ["", "**Bahasa Indonesia**", "", n["id"]]
    return "\n".join(parts).strip() + "\n"


def notes_fields(notes: dict[str, str]) -> dict[str, str]:
    d = {}
    if "en" in notes:
        d["notes"] = notes["en"]
    for k, v in notes.items():
        if k != "en":
            d[f"notes_{k}"] = v
    return d


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def desktop_feed(version: str, url: str, signature: str, notes: dict[str, str], release_url: str = "", pub_date: str | None = None) -> dict:
    sig = signature.strip()
    if not sig or "\n" in sig:
        raise ValueError("the signature is the .sig file's content (one base64 line)")
    plat = {"signature": sig, "url": url}
    feed = {"version": version, **notes_fields(notes), "pub_date": pub_date or now_iso(),
            "platforms": {"windows-x86_64": plat, "windows-x86_64-nsis": dict(plat)}}
    if release_url:
        feed["release_url"] = release_url
    return feed


def norm_hex(s: str) -> str:
    h = s.replace(":", "").replace(" ", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", h):
        raise ValueError(f"not a SHA-256: {s!r}")
    return h


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def signer_from_apksigner(text: str) -> str:
    """`apksigner verify --print-certs` output -> the first signer's certificate SHA-256.
    Older apksigner: `Signer #1 certificate SHA-256 digest: ...`; newer (build-tools 37):
    `V2 Signer: certificate SHA-256 digest: ...` (also V3, V31)."""
    # the first signer's line, whatever apksigner calls it ("Signer #1", "V2 Signer", "V3.1 Signer", ...)
    m = re.search(r"^[^\n]*?[Ss]igner[^\n]*?certificate SHA-256 digest:\s*([0-9a-fA-F:]+)", text, re.M)
    if not m:
        raise ValueError("no signer certificate SHA-256 digest in the apksigner output")
    return norm_hex(m.group(1))


def android_feed(version: str, apk: Path, url: str, signer: str, notes: dict[str, str], release_url: str = "", min_sdk: int = 26, pub_date: str | None = None) -> dict:
    feed = {"version": version, "versionCode": version_code(version), "url": url, "sha256": sha256(apk), "size": apk.stat().st_size,
            "signer_sha256": norm_hex(signer), "package": PACKAGE, "min_sdk": min_sdk, **notes_fields(notes), "pub_date": pub_date or now_iso()}
    if release_url:
        feed["release_url"] = release_url
    return feed


def _semver(v: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", v.strip())
    if not m:
        raise ValueError(f"not MAJOR.MINOR.PATCH: {v!r}")
    return tuple(int(x) for x in m.groups())


def newer(version: str, feed: dict | None) -> bool:
    """A stable release goes into the preview feed too, unless the preview feed already has a newer one."""
    return not feed or _semver(version) > _semver(str(feed.get("version", "0.0.0")))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("desktop")
    d.add_argument("--version", required=True)
    d.add_argument("--url", required=True)
    d.add_argument("--sig", required=True, help="the .sig file")
    d.add_argument("--notes", default="")
    d.add_argument("--release-url", default="")
    d.add_argument("--out", required=True)
    a_ = sub.add_parser("android")
    a_.add_argument("--version", required=True)
    a_.add_argument("--apk", required=True)
    a_.add_argument("--url", required=True)
    g = a_.add_mutually_exclusive_group(required=True)
    g.add_argument("--signer-sha256")
    g.add_argument("--apksigner-certs", help="a file with `apksigner verify --print-certs` output")
    a_.add_argument("--notes", default="")
    a_.add_argument("--release-url", default="")
    a_.add_argument("--out", required=True)
    n = sub.add_parser("newer")
    n.add_argument("feed")
    n.add_argument("version")
    b = sub.add_parser("notes")
    b.add_argument("stem")
    t = sub.add_parser("title")
    t.add_argument("stem")
    a = ap.parse_args(argv)
    if a.cmd == "desktop":
        feed = desktop_feed(a.version, a.url, Path(a.sig).read_text(encoding="utf-8"), read_notes(a.notes), a.release_url)
    elif a.cmd == "android":
        signer = a.signer_sha256 or signer_from_apksigner(Path(a.apksigner_certs).read_text(encoding="utf-8"))
        feed = android_feed(a.version, Path(a.apk), a.url, signer, read_notes(a.notes), a.release_url)
    elif a.cmd == "newer":
        p = Path(a.feed)
        return 0 if newer(a.version, json.loads(p.read_text(encoding="utf-8")) if p.exists() and p.stat().st_size else None) else 1
    elif a.cmd == "notes":
        sys.stdout.write(body(a.stem))
        return 0
    else:
        print(title(a.stem))
        return 0
    Path(a.out).write_text(json.dumps(feed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in feed.items() if not k.startswith("notes")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
