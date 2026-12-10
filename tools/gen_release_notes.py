#!/usr/bin/env python3
"""Make docs/releases/<tag>.{en,id}.md from the merged PR titles since the previous tag of
the same product, for a release nobody wrote notes for (docs/CI.md). Never overwrites
notes that exist; never fails because of missing notes. Indonesian reuses the English text.

    python3 tools/gen_release_notes.py v0.22.0-preview
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(-android)?(-preview)?$")


def git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def previous(tag: str) -> str | None:
    m = TAG.match(tag)
    mine = (m.group(4) or "", tuple(map(int, m.groups()[:3])))
    best = None
    for t in git("tag").split():
        n = TAG.match(t)
        if not n or t == tag or (n.group(4) or "") != mine[0]:
            continue
        v = tuple(map(int, n.groups()[:3]))
        if v < mine[1] and (best is None or v > best[0]):
            best = (v, t)
    return best[1] if best else None


def main(tag: str) -> int:
    if not TAG.match(tag):
        print(f"{tag!r} is not a release tag", file=sys.stderr)
        return 2
    out = ROOT / "docs" / "releases"
    out.mkdir(parents=True, exist_ok=True)
    en, idn = out / f"{tag}.en.md", out / f"{tag}.id.md"
    if en.is_file() and idn.is_file() and en.stat().st_size and idn.stat().st_size:
        return 0
    prev = previous(tag)
    rng = f"{prev}..HEAD" if prev else "HEAD"
    subs = [s for s in git("log", "--first-parent", "--format=%s", rng).splitlines() if s and not s.startswith(("Release desktop", "Release Android"))]
    subs = [re.sub(r"\s*\(#\d+\)$", "", s) for s in subs][:30]
    body = "\n".join(f"- {s}" for s in subs) or "- Small fixes and improvements."
    text = f"# {tag}: what changed\n{body}\n"
    for p in (en, idn):
        if not (p.is_file() and p.stat().st_size):
            p.write_text(text, encoding="utf-8")
    print(f"generated notes for {tag} from {prev or 'the start'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
