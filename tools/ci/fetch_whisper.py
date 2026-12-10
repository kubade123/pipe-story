"""CI only: put the whisper.cpp build and the tiny model into a cache folder.

The real speech-to-text test (pipeline/tests/test_m4.py, PIPESTORY_WHISPER_TEST=1)
then installs them from that folder through the normal download path (file://
URLs, same SHA-256 checks) instead of the network. Sources, in order: the folder
itself (actions/cache), this repo's `ci-mirror` release, upstream; every source is
retried with backoff, every file is checked against the SHA-256 pinned in
pipestory/whisper.py. Usage: python tools/ci/fetch_whisper.py <folder> [model]
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from pipestory import whisper

MIRROR = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', 'kubade123/pipe-story')}/releases/download/ci-mirror/"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(dest: Path, urls: list[str], want: str, attempts: int = 4) -> None:
    if dest.exists() and sha256(dest) == want:
        print(f"cached: {dest.name}")
        return
    part = dest.with_name(dest.name + ".part")
    for url in urls:
        for i in range(attempts):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "PipeStory-CI"})
                with urllib.request.urlopen(req, timeout=120) as r, part.open("wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                got = sha256(part)
                if got == want:
                    os.replace(part, dest)
                    print(f"downloaded: {dest.name} from {url}")
                    return
                print(f"  {url}: checksum {got[:12]} instead of {want[:12]}")
                break  # a wrong file does not get better with retries: next source
            except OSError as e:
                if isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code not in (408, 429):
                    print(f"  {url}: {e}")  # not there (e.g. no mirror yet): next source
                    break
                wait = 5 * 3**i
                print(f"  {url}: attempt {i + 1}/{attempts} failed ({e}); retry in {wait} s" if i + 1 < attempts else f"  {url}: gave up ({e})")
                if i + 1 < attempts:
                    time.sleep(wait)
    part.unlink(missing_ok=True)
    sys.exit(f"could not fetch {dest.name} from {urls}")


def main() -> None:
    folder = Path(sys.argv[1])
    model = sys.argv[2] if len(sys.argv) > 2 else "tiny"
    folder.mkdir(parents=True, exist_ok=True)
    b = whisper.BINARIES[whisper.platform_key()]
    name = Path(b["url"]).name
    fetch(folder / name, [f"{MIRROR}whisper.cpp-{whisper.WHISPER_RELEASE}-{name}", b["url"]], b["sha256"])
    m = whisper.MODELS[model]
    fetch(folder / f"ggml-{model}.bin", [f"{MIRROR}ggml-{model}-{m['sha256'][:12]}.bin", whisper.MODEL_URL.format(name=model)], m["sha256"])


if __name__ == "__main__":
    main()
