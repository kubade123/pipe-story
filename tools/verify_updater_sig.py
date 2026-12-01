#!/usr/bin/env python3
"""Check a Tauri updater signature (minisign) against a public key, the way the app
does before installing (docs/RELEASING.md). The release job runs it so a package
signed with the wrong key never reaches the feed.

    python3 tools/verify_updater_sig.py FILE FILE.sig [--pubkey-from app/src-tauri/tauri.conf.json | --pubkey-file KEY.pub] [--version 0.10.0]

Needs `cryptography` (pip install cryptography). Exit 0 = valid.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path


def _lines(b64: str) -> list[str]:
    return base64.b64decode(b64.strip()).decode("utf-8").splitlines()


def verify(data: bytes, sig_file_text: str, pubkey_b64: str, version: str | None = None) -> str:
    """Raises ValueError when the signature does not hold; returns the trusted comment."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    pk_lines = [x for x in _lines(pubkey_b64) if not x.startswith("untrusted comment:")]
    pk = base64.b64decode(pk_lines[0])
    if len(pk) != 42 or pk[:2] != b"Ed":
        raise ValueError("not a minisign public key")
    key_id, key = pk[2:10], Ed25519PublicKey.from_public_bytes(pk[10:])
    lines = _lines(sig_file_text)
    if len(lines) < 4 or not lines[2].startswith("trusted comment: "):
        raise ValueError("not a minisign signature")
    sig = base64.b64decode(lines[1])
    if len(sig) != 74 or sig[2:10] != key_id:
        raise ValueError("the signature was made with another key (key id differs)")
    alg = sig[:2]
    msg = hashlib.blake2b(data, digest_size=64).digest() if alg == b"ED" else data
    trusted = lines[2][len("trusted comment: ") :]
    try:
        key.verify(sig[10:], msg)
        key.verify(base64.b64decode(lines[3]), sig[10:] + trusted.encode("utf-8"))
    except InvalidSignature as e:
        raise ValueError("the signature does not match the file") from e
    if version is not None:
        m = re.search(r"(?:^|\t)version:([^\t]+)", trusted)
        if not m or m.group(1) != version:
            raise ValueError(f"signed for version {m.group(1) if m else '(none)'}, expected {version}")
    return trusted


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("sig")
    ap.add_argument("--pubkey-from", default=str(Path(__file__).resolve().parents[1] / "app/src-tauri/tauri.conf.json"))
    ap.add_argument("--pubkey-file", help="a .pub file (tauri signer generate) instead of tauri.conf.json")
    ap.add_argument("--version")
    a = ap.parse_args(argv)
    if a.pubkey_file:
        pub = Path(a.pubkey_file).read_text(encoding="utf-8").strip()
    else:
        pub = json.loads(Path(a.pubkey_from).read_text(encoding="utf-8"))["plugins"]["updater"]["pubkey"]
    try:
        trusted = verify(Path(a.file).read_bytes(), Path(a.sig).read_text(encoding="utf-8"), pub, a.version)
    except ValueError as e:
        print(f"signature INVALID: {e}", file=sys.stderr)
        return 1
    print(f"signature OK ({trusted})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
